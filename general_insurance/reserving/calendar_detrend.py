"""Compare the same cutoff-safe cash-intensity adjustment for paid CL and PPCI."""
import argparse
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
import hashlib
from importlib.metadata import version
import io
from math import exp, fsum, isfinite, isnan, log
from pathlib import Path
from statistics import median
import sys
import tarfile
from urllib.error import HTTPError
from urllib.request import urlopen

from . import ppci_taylor as base
from .__main__ import csv_bytes, immutable_write, json_bytes

DCL_SOURCE = "https://cran.r-project.org/src/contrib/DCL_0.1.2.tar.gz"
DCL_ARCHIVE = "https://cran.r-project.org/src/contrib/Archive/DCL/DCL_0.1.2.tar.gz"
DCL_CATALOGUE = "https://cran.r-project.org/package=DCL"
DCL_PAPER = "https://openaccess.city.ac.uk/id/eprint/4629/"
DCL_SIZE = 40460
DCL_SHA256 = "a69967aaebd31a4fb507f584d3b3fb371f727df350c71a40413c29d5d78b3f65"
DCL_MEMBERS = {
    "XtriangleBDCL": (870, "75aaacdebe9264c6c95b12c7c16407dbaea1c5051eae11171fa76b926b1c902d"),
    "NtriangleBDCL": (489, "8575eaabf8b08a4b86e68b86c7fb613db066da42805a82a294a7e1f31fe03d00"),
}
DCL_FIRST, DCL_LAST = 1, 19
DCL_CUTOFFS = tuple(range(9, DCL_LAST))
TREND_AGES = tuple(range(2, 7))
MIN_PAIRS = 3
FORWARD_LINKS = 3
VARIANTS = ("nominal_paid_cl", "nominal_ppci", "adjusted_paid_cl", "adjusted_ppci")


@dataclass(frozen=True)
class Portfolio:
    title: str
    catalogue: str
    paper: str
    source: str
    source_size: int
    source_sha256: str
    time_axis: str
    cutoffs: tuple[int, ...]
    last_period: int
    loader: Callable[[bytes], dict[tuple[int, int], base.Flow]]


def load_dcl(raw):
    if len(raw) != DCL_SIZE or hashlib.sha256(raw).hexdigest() != DCL_SHA256:
        raise ValueError("CRAN source archive SHA-256 mismatch; use the pinned DCL release")
    try:
        import rdata
    except ImportError as exc:
        raise ValueError("Install general_insurance/reserving/requirements-ppci.txt") from exc
    size = DCL_LAST - DCL_FIRST + 1
    arrays = []
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for name, (nbytes, digest) in DCL_MEMBERS.items():
            member = archive.getmember(f"DCL/data/{name}.rda")
            if not member.isfile() or member.size != nbytes:
                raise ValueError(f"Unexpected original DCL data member: {name}")
            with archive.extractfile(member) as file:
                payload = file.read(nbytes + 1)
            if hashlib.sha256(payload).hexdigest() != digest:
                raise ValueError(f"Unexpected original DCL data member digest: {name}")
            decoded = rdata.read_rda(io.BytesIO(payload))
            array = decoded[name]
            if (set(decoded) != {name} or array.shape != (size, size)
                    or tuple(array.dims) != ("dim_0", "dim_1") or set(array.coords) != {"dim_1"}
                    or tuple(array.coords["dim_1"].values) != tuple(f"V{age}" for age in range(1, size + 1))):
                raise ValueError(f"Unexpected DCL development matrix or source labels: {name}")
            arrays.append(array.values)
    paid, reports = arrays
    cells = {}
    for row in range(size):
        for col in range(size):
            origin, age = row + DCL_FIRST, col + 1
            cash, count = float(paid[row, col]), float(reports[row, col])
            if origin + age - 1 > DCL_LAST:
                if not (isnan(cash) and isnan(count)):
                    raise ValueError("Unexpected DCL row beyond the last observed calendar period")
                continue
            if not isfinite(cash) or not isfinite(count) or count < 0 or not count.is_integer():
                raise ValueError("Missing or invalid DCL paid cash or reported counts")
            cells[origin, age] = base.Flow(origin, age, cash, int(count))
    return cells


PORTFOLIOS = {
    "taylor": Portfolio("Taylor Australian motor injury", base.CATALOGUE, base.TAYLOR, base.SOURCE, base.SIZE,
                        base.SHA256, "calendar year (accident-year origins)", base.CUTOFFS, base.LAST, base.load_pinned),
    "dcl": Portfolio("DCL example motor portfolio", DCL_CATALOGUE, DCL_PAPER, DCL_SOURCE, DCL_SIZE, DCL_SHA256,
                      "relative annual period (underwriting-year origins)", DCL_CUTOFFS, DCL_LAST, load_dcl),
}


def read_source(dataset, path):
    spec = PORTFOLIOS[dataset]
    if path is not None:
        with path.open("rb") as file:
            return file.read(spec.source_size + 1)
    try:
        with urlopen(spec.source, timeout=35) as response:
            return response.read(spec.source_size + 1)
    except HTTPError as exc:
        if dataset != "dcl" or exc.code != 404:
            raise
    with urlopen(DCL_ARCHIVE, timeout=35) as response:
        return response.read(spec.source_size + 1)


def build_index(visible, cutoff):
    """Estimate calendar normalization from the visible triangle only."""
    if not visible or any(r.calendar > cutoff for r in visible.values()):
        raise ValueError("Trend fit requires observed cells through, and never after, the valuation cutoff")
    first = min(r.calendar for r in visible.values())
    cum, pairs, links = {}, [], {}
    for (origin, age), row in sorted(visible.items()):
        if ((row.origin, row.age) != (origin, age) or row.age < 1
                or (age > 1 and (origin, age - 1) not in cum)):
            raise ValueError("Incomplete or mislabelled development prefix")
        cum[origin, age] = row.reports + cum.get((origin, age - 1), 0)

    for period in range(first + 1, cutoff + 1):
        values = []
        for age in TREND_AGES:
            origin = period - age + 1
            before, after = (origin - 1, age), (origin, age)
            prior, current = visible.get(before), visible.get(after)
            old_n, new_n = cum.get(before), cum.get(after)
            change = None
            if prior is None or current is None:
                status = "pair not yet observed"
            elif prior.paid <= 0 or current.paid <= 0 or old_n <= 0 or new_n <= 0:
                status = "nonpositive cash or cumulative reports"
            else:
                # Holding development age fixed, compare adjacent calendar periods.
                change = log(current.paid / new_n) - log(prior.paid / old_n)
                status = "eligible"
                values.append(change)
            pairs.append({"previous_period": period - 1, "period": period, "age": age,
                          "previous_origin": origin - 1, "current_origin": origin,
                          "previous_paid": prior.paid if prior is not None else None,
                          "current_paid": current.paid if current is not None else None,
                          "previous_cumulative_reports": old_n, "current_cumulative_reports": new_n,
                          "log_intensity_change": change, "status": status})
        if len(values) >= MIN_PAIRS:
            links[period] = median(values)
        elif links:
            raise ValueError(f"Calendar proxy link at {period} lacks three eligible same-age pairs after startup")

    recent = tuple(range(cutoff - FORWARD_LINKS + 1, cutoff + 1))
    if not all(period in links for period in recent):
        raise ValueError("Calendar proxy requires the three latest consecutive observed annual links")
    # No future cash or actual future price index crosses this boundary.
    factor = exp(median(links[period] for period in recent))
    levels = {cutoff: 1.}
    for period in range(cutoff, first, -1):
        levels[period - 1] = levels[period] / exp(links.get(period, 0.))
    audit = [{"period": period, "calendar_level_relative_to_cutoff": levels[period],
              "multiplier_to_cutoff_money": 1. / levels[period],
              "log_change_from_previous_period": links.get(period),
              "annual_multiplier": exp(links[period]) if period in links else None,
              "used_for_prospective_factor": period in recent,
              "status": ("anchor" if period == first else "matched age pairs" if period in links else "startup flat")}
             for period in range(first, cutoff + 1)]
    return levels, factor, pairs, audit


def fit(visible, cutoff):
    levels, factor, pairs, index = build_index(visible, cutoff)
    normalized = {key: replace(r, paid=r.paid / levels[r.calendar]) for key, r in visible.items()}
    nominal_rows, nominal_links, nominal_rates = base.forecast(visible, cutoff)
    adjusted_rows, adjusted_links, adjusted_rates = base.forecast(normalized, cutoff)
    if ([r for r in nominal_links if r["measure"] == "reports"]
            != [r for r in adjusted_links if r["measure"] == "reports"]):
        raise ValueError("Cash adjustment changed reported-count factors")
    adjusted = {r["origin"]: r for r in adjusted_rows}
    forecasts = []
    for nominal in nominal_rows:
        detrended = adjusted[nominal["origin"]]
        row = {key: nominal[key] for key in
               ("origin", "opening_age", "target_age", "target_calendar_year", "in_scope",
                "opening_paid", "opening_notifications", "forecast_next_cumulative_notifications")}
        row["target_period"] = row.pop("target_calendar_year")
        row.update({"opening_paid_at_valuation_prices": detrended["opening_paid"], "prospective_factor": factor})
        for method in base.METHODS:
            before = nominal[method]
            revalued = detrended[method]
            row.update({f"nominal_{method}": before, f"before_prospective_{method}": revalued,
                        f"adjusted_{method}": (revalued * factor if revalued is not None else None),
                        f"historical_revaluation_shift_{method}": (revalued - before if
                                                                    revalued is not None and before is not None else None),
                        f"prospective_shift_{method}": (revalued * (factor - 1.) if revalued is not None else None),
                        f"nominal_{method}_status": nominal[f"{method}_status"],
                        f"adjusted_{method}_status": detrended[f"{method}_status"]})
        forecasts.append(row)
    return {"forecasts": forecasts, "calendar_pairs": pairs, "calendar_index": index,
            "factors": [dict(r, cash_basis=basis) for basis, rows in
                        (("nominal", nominal_links), ("cutoff_prices", adjusted_links)) for r in rows],
            "paid_per_notification": [dict(r, cash_basis=basis) for basis, rows in
                                      (("nominal", nominal_rates), ("cutoff_prices", adjusted_rates)) for r in rows]}


def assess(forecasts, outcomes):
    held = []
    for row in forecasts:
        target = outcomes.get((row["origin"], row["target_age"]))
        if target is not None and target.calendar != row["target_period"]:
            raise ValueError("Assessment cell is not on the next calendar diagonal")
        actual = target.paid if target is not None else None
        matched = actual is not None and row["in_scope"] and all(row[key] is not None for key in VARIANTS)
        held.append(dict(row, actual_paid=actual, matched_for_score=matched))
    common = [r for r in held if r["matched_for_score"]]
    largest = max(common, key=lambda r: (abs(r["actual_paid"]), -r["origin"]), default=None)
    stats = []
    for label, group, omitted in (("all_matched", common, None),
                                  ("omit_largest_actual_origin", [r for r in common if r is not largest], largest)):
        actual = fsum(r["actual_paid"] for r in group)
        absolute = fsum(abs(r["actual_paid"]) for r in group)
        for key in VARIANTS:
            errors = [r[key] - r["actual_paid"] for r in group]
            absolute_error = fsum(abs(e) for e in errors)
            stats.append({"cohort": label, "omitted_origin": omitted["origin"] if omitted is not None else None,
                          "model": key, "matched_origins": len(group), "actual_cash": actual,
                          "actual_abs_cash": absolute, "forecast_cash": fsum(r[key] for r in group),
                          "signed_error": fsum(errors), "absolute_error": absolute_error,
                          "wape": absolute_error / absolute if absolute else None})
    abs_scope = fsum(abs(r["actual_paid"]) for r in held if r["in_scope"] and r["actual_paid"] is not None)
    abs_current = fsum(abs(r["actual_paid"]) for r in held if r["actual_paid"] is not None)
    abs_matched = fsum(abs(r["actual_paid"]) for r in common)
    cv = {"existing_origins_with_actual": sum(r["actual_paid"] is not None for r in held),
          "matched_origins": len(common), "matched_share_abs_in_scope": abs_matched / abs_scope if abs_scope else None,
          "matched_share_abs_current_origins": abs_matched / abs_current if abs_current else None,
          "prospective_factor": forecasts[0]["prospective_factor"]}
    return {"holdout": held, "metrics": stats, "coverage": [cv]}


def fold(cells, cutoff):
    visible = {key: r for key, r in cells.items() if r.calendar <= cutoff}
    result = fit(visible, cutoff)
    result.update(assess(result["forecasts"], {key: r for key, r in cells.items() if r.calendar == cutoff + 1}))
    return result


def report(spec, tables):
    lines = [f"# {spec.title}: calendar-adjusted paid CL vs PPCI", "",
             f"Time axis: {spec.time_axis}. Cash in nominal source units (currency and scale not verified).",
             "No later cash, notifications or CPI were used in estimation. This is a paid-intensity proxy, not inflation attribution.", "",
             "| Valuation → actual | Stage | Same origins | Forward multiplier | Actual paid | CL WAPE | PPCI WAPE | Adjusted CL WAPE | Adjusted PPCI WAPE |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for row in tables["coverage"]:
        val = row["valuation"]
        s = {r["model"]: r for r in tables["metrics"] if r["valuation"] == val and r["cohort"] == "all_matched"}
        wapes = " | ".join(f"{s[key]['wape']:.2%}" for key in VARIANTS)
        lines.append(f"| {val} → {val+1} | {row['stage']} | {row['matched_origins']} | {row['prospective_factor']:.4f} | "
                     f"{s['nominal_paid_cl']['actual_cash']:,.0f} | {wapes} |")

    initial = [r for r in tables["metrics"] if r["stage"] == "rolling_check" and r["cohort"] == "all_matched"]
    lines += ["", "## Earlier rolling checks", "",
              "| Adjustment vs its own nominal baseline | Improved folds | Pooled descriptive WAPE, nominal → adjusted |",
              "|---|---:|---:|"]
    for method, label in zip(base.METHODS, ("Paid CL", "PPCI")):
        before, after = ([r for r in initial if r["model"] == f"{basis}_{method}"]
                         for basis in ("nominal", "adjusted"))
        wins = sum(b["wape"] > a["wape"] for b, a in zip(before, after))
        pooled = [fsum(r["absolute_error"] for r in rows) / fsum(r["actual_abs_cash"] for r in rows)
                  for rows in (before, after)]
        lines.append(f"| {label} | {wins}/{len(before)} | {pooled[0]:.2%} → {pooled[1]:.2%} |")
    lines += ["", "The pooling describes cash errors, not independent trials: folds share origin histories."]
    final = tables["coverage"][-1]
    score = {r["model"]: r for r in tables["metrics"] if r["stage"] == "final_test" and r["cohort"] == "all_matched"}
    omit = {r["model"]: r for r in tables["metrics"] if r["stage"] == "final_test" and r["cohort"] == "omit_largest_actual_origin"}
    labels = ("Paid CL", "PPCI", "Calendar-adjusted paid CL", "Calendar-adjusted PPCI")
    lines += ["", "## Frozen final period: forecast and signed error", "",
              "| Model | Forecast cash | Signed error | WAPE omitting largest actual origin |",
              "|---|---:|---:|---:|"]
    for key, label in zip(VARIANTS, labels):
        lines.append(f"| {label} | {score[key]['forecast_cash']:,.1f} | {score[key]['signed_error']:+,.1f} | {omit[key]['wape']:.2%} |")
    lines += ["", f"Matched cash covers {final['matched_share_abs_in_scope']:.1%} of the fixed-age cohort and "
              f"{final['matched_share_abs_current_origins']:.1%} of the cash on the whole next diagonal "
              f"from origins that already existed. Omission is score-only (origin {omit['nominal_paid_cl']['omitted_origin']}).",
              "", "The run shows one-year historical evidence, not an ultimate reserve, a Kaggle benchmark, "
              "or a recommendation to prefer either adjustment. The same normalization and prospective factor "
              "are applied to both models.", "", f"[Data catalogue]({spec.catalogue}) · [Research source]({spec.paper})"]
    return ("\n".join(lines) + "\n").encode()


def run(dataset, payload, out):
    spec = PORTFOLIOS[dataset]
    cells = spec.loader(payload)
    tables = defaultdict(list)
    for period in spec.cutoffs:
        stage = "final_test" if period == spec.cutoffs[-1] else "rolling_check"
        for name, rows in fold(cells, period).items():
            tables[name].extend({"valuation": period, "stage": stage, **row} for row in rows)
    if any(r["matched_origins"] != base.ENDPOINT - 1 or r["matched_share_abs_in_scope"] != 1
           for r in tables["coverage"]):
        raise ValueError("Published benchmark support changed; expected all six matched origins")
    code = [Path(__file__), Path(base.__file__), Path(base.model.__file__), Path(__file__).with_name("__main__.py")]
    manifest = {"schema": "gi-reserving-calendar-detrend-v1", "dataset": dataset,
                "source": spec.source, "source_sha256": spec.source_sha256, "source_bytes": spec.source_size,
                "source_catalogue": spec.catalogue, "source_paper": spec.paper, "time_axis": spec.time_axis,
                "source_description": ("author-distributed CRAN package GPL-2; real paid and reported triangles only"
                                       if dataset == "dcl" else "public CASdatasets record of Taylor paid and notified triangles"),
                "source_members_sha256": {name: item[1] for name, item in DCL_MEMBERS.items()} if dataset == "dcl" else {},
                "source_observed_cells": len(cells), "source_observed_paid": fsum(r.paid for r in cells.values()),
                "source_observed_reported": sum(r.reports for r in cells.values()),
                "source_negative_paid_cells": sum(r.paid < 0 for r in cells.values()),
                "source_zero_paid_cells": sum(r.paid == 0 for r in cells.values()),
                "code_sha256": hashlib.sha256(b"\x00".join(p.read_bytes() for p in code)).hexdigest(),
                "decoders": {p: version(p) for p in ("rdata", "xarray", "numpy", "pandas")},
                "opening_ages": [1, base.ENDPOINT - 1],
                "trend_ages": TREND_AGES, "minimum_eligible_ages_per_link": MIN_PAIRS,
                "trailing_links_for_prospective_uplift": FORWARD_LINKS,
                "retrospective_proxy": "median of paired same-age log changes in cash per cumulative notification",
                "missing_trend_links": "startup flat only; later gaps stop the run",
                "external_cpi": "not used", "forecast_target": "actual next-period nominal payments on matched existing origins",
                "rolling_valuations": spec.cutoffs[:-1], "final_test_valuation": spec.cutoffs[-1],
                "final_test_cash_period": spec.last_period, "output_basis": base.UNIT}
    outputs = {f"{name}.csv": csv_bytes(rows) for name, rows in tables.items()}
    outputs["run_manifest.json"] = json_bytes(manifest)
    outputs["REPORT.md"] = report(spec, tables)
    dest = out / f"calendar_detrend_{dataset}" / hashlib.sha256(outputs["run_manifest.json"]).hexdigest()
    immutable_write(dest, outputs)
    return dest


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset", choices=PORTFOLIOS, default="taylor")
    p.add_argument("--input", type=Path, help="Original, unmodified RDA (Taylor) or published CRAN tar.gz (DCL). Defaults to downloading the source.")
    p.add_argument("--out", type=Path, default=Path("runs/reserving"), help="Immutable result root.")
    args = p.parse_args(argv)
    try:
        path = run(args.dataset, read_source(args.dataset, args.input), args.out)
    except (OSError, ValueError) as exc:
        print(f"Calendar cash benchmark stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Calendar cash benchmark ({args.dataset}): {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
