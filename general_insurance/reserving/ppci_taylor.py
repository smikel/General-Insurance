"""Benchmark one-year paid chain ladder and PPCI on real Australian motor injury data."""
import argparse
import hashlib
import io
import sys
from collections import defaultdict
from dataclasses import dataclass
from importlib.metadata import version
from math import fsum, isfinite, isnan, prod
from pathlib import Path
from urllib.request import urlopen

from ..ncpd_count_reserving import model
from .__main__ import csv_bytes, immutable_write, json_bytes

REVISION = "a609b07b3a72acde087e2aba54544f5ad30fbb79"
OBJECT = "austri1autoBI7895"
SOURCE = f"https://raw.githubusercontent.com/dutangc/CASdatasets/{REVISION}/data/{OBJECT}.rda"
CATALOGUE = "https://dutangc.github.io/CASdatasets/reference/austriLob.html"
TAYLOR = "https://doi.org/10.1007/978-1-4615-4583-5"
SIZE, SHA256 = 2038, "5bfbb733b4f94e592b520c4e44339ece0a3223743fc9f9203e4913f9cae212cb"
FIRST, LAST, ENDPOINT = 1978, 1995, 7
CUTOFFS = tuple(range(1986, 1995))
METHODS = ("paid_cl", "ppci")
UNIT = "nominal source monetary units (currency and scale not verified)"


@dataclass(frozen=True)
class Flow:
    origin: int
    age: int
    paid: float
    reports: int

    @property
    def calendar(self):
        return self.origin + self.age - 1


@dataclass(frozen=True)
class Cum:
    paid: float
    reports: int


def read_bytes(path):
    if path is not None:
        with path.open("rb") as source:
            return source.read(SIZE + 1)
    with urlopen(SOURCE, timeout=35) as source:
        return source.read(SIZE + 1)


def load_pinned(raw):
    if len(raw) != SIZE or hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Source RDA SHA-256 mismatch; use the pinned original data")
    try:
        import rdata
    except ImportError as exc:
        raise ValueError("Install the Python reader from general_insurance/reserving/requirements-ppci.txt") from exc
    decoded = rdata.read_rda(io.BytesIO(raw))
    if set(decoded) != {OBJECT}:
        raise ValueError("Unexpected CASdatasets R object")
    book = decoded[OBJECT]
    if set(book) != {"paid", "nb", "incur", "expo", "infl"}:
        raise ValueError("Unexpected book measures")
    # Only two incremental observed measures enter the exercise. No incurred
    # amounts, exposure, inflation or table estimates are model inputs.
    origins = tuple(range(FIRST, LAST + 1))
    ages = tuple(range(1, len(origins) + 1))
    for array in (book["paid"], book["nb"]):
        if (tuple(array.dims) != ("orig", "dev") or
                tuple(map(int, array.coords["orig"].values)) != origins or
                tuple(map(int, array.coords["dev"].values)) != ages or
                array.shape != (len(origins), len(ages))):
            raise ValueError("Age/origin matrix labels do not match the original data")
    paid, reports = (book[key].values for key in ("paid", "nb"))
    out = {}
    for row, origin in enumerate(origins):
        for col, age in enumerate(ages):
            cash, n = float(paid[row, col]), float(reports[row, col])
            if origin + age - 1 > LAST:
                if not (isnan(cash) and isnan(n)):  # explicit NA, not zero or infinity
                    raise ValueError("Unexpected observation outside the published calendar triangle")
                continue
            if not isfinite(cash) or not isfinite(n) or n < 0 or not n.is_integer():
                raise ValueError("Missing or invalid signed cash or integer notifications")
            out[origin, age] = Flow(origin, age, cash, int(n))
    return out


def forecast(visible, cutoff):
    """As-of-only paid and count models with no access to outcome rows."""
    if any(row.calendar > cutoff for row in visible.values()):
        raise ValueError("Forecast input contains a cell after the cutoff")
    cum = defaultdict(dict)
    for (origin, age), row in sorted(visible.items()):
        if (row.origin, row.age) != (origin, age) or age < 1:
            raise ValueError("Flow key does not match source year and age")
        prev = cum[origin].get(age - 1)
        if age > 1 and prev is None:
            raise ValueError("Missing visible development age; no zero imputation")
        cum[origin][age] = Cum(fsum((prev.paid if prev else 0, row.paid)), (prev.reports if prev else 0) + row.reports)
    factors, factor_audit = model.fit_factors(cum, ENDPOINT)
    prefix = {origin: {age: row for age, row in g.items() if age <= ENDPOINT} for origin, g in cum.items()}
    # An age-7 estimate is a model exposure, never a scored actual.
    finite = model.final_report_proxy(prefix, factors["reports"], ENDPOINT)
    rates, rate_audit = {}, []
    for age in range(1, ENDPOINT + 1):
        origins = [origin for origin in finite if (origin, age) in visible]
        paid = fsum(visible[origin, age].paid for origin in origins)
        reports = fsum(finite[origin] for origin in origins)
        if len(origins) >= model.MIN_ORIGINS and reports > 0:
            rates[age] = paid / reports
        rate_audit.append({"payment_age": age, "visible_origins": len(origins),
            "with_observed_age7_counts": sum(ENDPOINT in cum[o] for o in origins),
            "paid_source_units": paid, "age7_notification_exposure_fitted": reports,
            "paid_per_age7_notification": rates.get(age)})
    predictions = []
    for (origin, age), row in sorted(visible.items()):
        if row.calendar != cutoff:
            continue
        current = cum[origin][age]
        within = age < ENDPOINT
        paid_factor = factors["paid"].get(age) if within else None
        count_factor = factors["reports"].get(age) if within else None
        paid_cl = current.paid * (paid_factor - 1) if current.paid > 0 and paid_factor is not None else None
        next_reports = current.reports * count_factor if current.reports > 0 and count_factor is not None else None
        est7 = finite.get(origin) if within else None
        rate = rates.get(age + 1) if within else None
        remaining_links = range(age + 1, ENDPOINT)
        remaining_factor = (prod(factors["reports"][a] for a in remaining_links)
                            if est7 is not None and next_reports is not None else None)
        effective_rate = rate * remaining_factor if rate is not None and remaining_factor is not None else None
        ppci = est7 * rate if est7 is not None and rate is not None else None
        predictions.append({"origin": origin, "opening_age": age, "target_age": age + 1, "in_scope": within,
            "target_calendar_year": cutoff + 1, "opening_paid": current.paid, "opening_notifications": current.reports,
            "paid_cl": paid_cl, "ppci": ppci, "paid_link": paid_factor, "notification_link": count_factor,
            "forecast_next_cumulative_notifications": next_reports,
            "forecast_next_new_notifications": next_reports - current.reports if next_reports is not None else None,
            "estimated_age7_notifications": est7, "paid_per_age7_notification": rate,
            "remaining_count_development_from_target_age": remaining_factor,
            "implied_cash_per_next_cumulative_notification": effective_rate,
            "paid_cl_status": ("outside fixed ages" if not within else "forecast" if paid_cl is not None
                               else "opening paid or paid link unavailable"),
            "ppci_status": ("outside fixed ages" if not within else "forecast" if ppci is not None
                            else "age-7 notification estimate or paid rate unavailable")})
    return predictions, factor_audit, rate_audit


def observed(predictions, outcomes):
    audit = []
    for r in predictions:
        match = outcomes.get((r["origin"], r["target_age"]))
        if match is not None and match.calendar != r["target_calendar_year"]:
            raise ValueError("Holdout cell is not the following calendar year's observed cash")
        paired = match is not None and all(r[k] is not None for k in METHODS)
        count = r["opening_notifications"] + match.reports if match is not None else None
        # The implied unit cost uses fitted future development. The count it
        # multiplies in the bridge is actually observed at the target date.
        fitted_on_actual = count * r["implied_cash_per_next_cumulative_notification"] if paired else None
        audit.append({**r, "actual_next_paid": match.paid if match is not None else None,
            "actual_next_new_notifications": match.reports if match is not None else None,
            "actual_next_cumulative_notifications": count, "matched_for_score": paired,
            "cash_at_actual_next_count": fitted_on_actual,
            "ppci_notification_volume_effect": r["ppci"] - fitted_on_actual if paired else None,
            "ppci_cash_per_notification_residual": fitted_on_actual - match.paid if paired else None})
    return audit


def fold(cells, cutoff):
    fit_rows = {k: r for k, r in cells.items() if r.calendar <= cutoff}
    predictions, factors, rates = forecast(fit_rows, cutoff)
    held = observed(predictions, {k: r for k, r in cells.items() if r.calendar == cutoff + 1})
    common = [r for r in held if r["matched_for_score"]]
    maturity_scope = [r for r in held if r["in_scope"] and r["actual_next_paid"] is not None]
    absolute = fsum(abs(r["actual_next_paid"]) for r in common)
    source_abs = fsum(abs(r["actual_next_paid"]) for r in maturity_scope)
    all_abs = fsum(abs(r["actual_next_paid"]) for r in held if r["actual_next_paid"] is not None)
    metrics = []
    largest = max(common, key=lambda r: (abs(r["actual_next_paid"]), -r["origin"]), default=None)
    for label, group, omitted in (("all_matched", common, None),
                                  ("omit_largest_actual_origin", [r for r in common if r is not largest], largest)):
        if not group:
            continue
        actual = fsum(r["actual_next_paid"] for r in group)
        denom = fsum(abs(r["actual_next_paid"]) for r in group)
        for method in METHODS:
            errors = [r[method] - r["actual_next_paid"] for r in group]
            metrics.append({"cohort": label, "omitted_origin": omitted["origin"] if omitted is not None else None,
                "model": method, "matched_origins": len(group), "actual_cash": actual,
                "actual_abs_cash": denom, "forecast_cash": fsum(r[method] for r in group),
                "signed_bias": fsum(errors), "wape": fsum(abs(e) for e in errors) / denom if denom else None})
    observed_new = sum(r["actual_next_new_notifications"] for r in common)
    coverage = {"training_cells": len(fit_rows), "current_origins": len(held),
                "in_scope_with_target": len(maturity_scope), "matched_origins": len(common),
                "matched_share_of_abs_in_scope_cash": absolute / source_abs if source_abs else None,
                "matched_share_of_abs_all_current_origin_cash": absolute / all_abs if all_abs else None,
                "new_notifications": observed_new,
                "new_notification_wape": fsum(abs(r["forecast_next_new_notifications"] - r["actual_next_new_notifications"])
                                             for r in common) / observed_new if observed_new else None,
                "ppci_notification_volume_effect": fsum(r["ppci_notification_volume_effect"] for r in common),
                "abs_ppci_notification_volume_effect": fsum(abs(r["ppci_notification_volume_effect"]) for r in common),
                "ppci_cash_per_notification_residual": fsum(r["ppci_cash_per_notification_residual"] for r in common),
                "abs_ppci_cash_per_notification_residual":
                    fsum(abs(r["ppci_cash_per_notification_residual"]) for r in common)}
    return {"forecasts": predictions, "factors": factors, "paid_per_notification": rates,
            "holdout": held, "metrics": metrics, "coverage": [coverage]}


def report(tables):
    lines = ["# Australian motor injury | Paid CL and PPCI", "",
             "Actual one-year paid cash on the same six origin ages. Monetary quantities are in nominal published source units.", "",
             "| Valuation | Stage | Matched origins | Actual paid | Paid CL WAPE | PPCI WAPE |",
             "|---|---|---:|---:|---:|---:|"]
    for cv in tables["coverage"]:
        cutoff = cv["cutoff_year"]
        s = {r["model"]: r for r in tables["metrics"]
             if r["cutoff_year"] == cutoff and r["cohort"] == "all_matched"}
        lines.append(f"| {cutoff} | {cv['stage']} | {cv['matched_origins']} | {s['paid_cl']['actual_cash']:,.0f} | "
                     f"{s['paid_cl']['wape']:.2%} | {s['ppci']['wape']:.2%} |")
    final = tables["coverage"][-1]
    volume, residual = final["ppci_notification_volume_effect"], final["ppci_cash_per_notification_residual"]
    omit = {r["model"]: r for r in tables["metrics"]
            if r["stage"] == "final_test" and r["cohort"] == "omit_largest_actual_origin"}
    lines += ["", f"The matched six origins account for {final['matched_share_of_abs_all_current_origin_cash']:.1%} "
              "of all observed cash from accident years already in the portfolio. "
              f"Omitting AY{omit['paid_cl']['omitted_origin']}, the largest actual origin, without refitting: "
              f"CL {omit['paid_cl']['wape']:.2%} vs PPCI {omit['ppci']['wape']:.2%} WAPE.", "",
              f"The 1995 held-out PPCI cash error was {volume + residual:+,.1f} source units: "
              f"{volume:+,.1f} due to predicted vs observed next-year cumulative notification volume "
              f"and {residual:+,.1f} cash-per-notification residual. These signed components can cancel across origins "
              "and do not establish causation.", "", "WAPE divides absolute cash errors by absolute matched cash. "
              "One-year out-of-period cash, not an ultimate reserve, Kaggle score, or contemporaneous account vintage. "
              "No inflation, discounting, or tail. The age-7 estimate is used only to fit and forecast. "
              "No future estimated or imputed count is a benchmark actual.", "", f"[Published source]({CATALOGUE})."]
    return ("\n".join(lines) + "\n").encode()


def run(raw, out):
    cells = load_pinned(raw)
    tables = defaultdict(list)
    for year in CUTOFFS:
        stage = "final_test" if year == CUTOFFS[-1] else "rolling_check"
        for key, rows in fold(cells, year).items():
            tables[key].extend({"cutoff_year": year, "stage": stage, **r} for r in rows)
    if any(r["matched_origins"] != ENDPOINT - 1 or r["matched_share_of_abs_in_scope_cash"] != 1
           for r in tables["coverage"]):
        raise ValueError("Pinned benchmark support differs; expected all six fixed-age outcomes in each fold")
    code = [Path(__file__), Path(model.__file__), Path(__file__).with_name("__main__.py")]
    manifest = {"schema": "gi-taylor-motor-ppci-v1", "source": SOURCE, "source_catalogue": CATALOGUE,
        "source_book": TAYLOR, "source_revision": REVISION, "source_sha256": SHA256, "source_bytes": SIZE,
        "decoders": {p: version(p) for p in ("rdata", "xarray", "numpy", "pandas")},
        "code_sha256": hashlib.sha256(b"\x00".join(p.read_bytes() for p in code)).hexdigest(),
        "source_cells": len(cells), "source_incremental_notified": sum(x.reports for x in cells.values()),
        "source_incremental_paid": fsum(x.paid for x in cells.values()),
        "zero_incremental_paid_cells": sum(x.paid == 0 for x in cells.values()),
        "monetary_unit": UNIT, "rolling_valuations": CUTOFFS[:-1],
        "final_test_valuation": CUTOFFS[-1], "final_test_cash_calendar_year": LAST,
        "opening_age_range": [1, ENDPOINT - 1], "finite_estimated_count_age": ENDPOINT,
        "min_origins_per_fit": model.MIN_ORIGINS,
        "fit_mask": "accident year + age - 1 <= valuation year",
        "target": "actual cash increment in the single calendar year after valuation",
        "bridge": "PPCI estimate less estimated cash at actual next cumulative notifications, plus that cash less actual next paid",
        "sensitivity": "Score-only removal of the same largest actual origin from both methods; not a fitted scenario",
        "limits": "retrospective single triangle; no inferred unit multiplier, exposure inflation, tail, or ultimate",
    }
    outputs = {f"{k}.csv": csv_bytes(v) for k, v in tables.items()}
    outputs["run_manifest.json"] = json_bytes(manifest)
    outputs["REPORT.md"] = report(tables)
    dest = out / "taylor_motor_ppci" / hashlib.sha256(outputs["run_manifest.json"]).hexdigest()
    immutable_write(dest, outputs)
    return dest


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, help="Unchanged source RDA. Omit to fetch the pinned public release.")
    p.add_argument("--out", type=Path, default=Path("runs/reserving"), help="Immutable result root.")
    args = p.parse_args(argv)
    try:
        output = run(read_bytes(args.input), args.out)
    except (OSError, ValueError) as exc:
        print(f"Australian motor PPCI benchmark stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Australian motor PPCI benchmark: {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
