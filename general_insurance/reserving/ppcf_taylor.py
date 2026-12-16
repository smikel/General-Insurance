"""Compare one-year paid CL and PPCF on the historical ACT CTP portfolio."""
import argparse
import hashlib
import io
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from importlib.metadata import version
from math import fsum
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from ..ncpd_count_reserving import model
from .__main__ import csv_bytes, immutable_write, json_bytes

SOURCE = ("https://www.cambridge.org/core/services/aop-cambridge-core/content/view/"
          "840261FD2682FF1B8B55F4ADC9A18A09/S0515036100007030a.pdf/"
          "speed-of-finalization-of-claims-and-claims-runoff-analysis.pdf")
DOI = "https://doi.org/10.1017/S0515036100007030"
SHA256 = "351219d84ee5593e15f821e9c30aae21c2373a2661df59413a88fa6a08d22447"
SIZE = 894945
CUTOFFS = tuple(range(1974, 1979))
FIRST, LAST, MAX_AGE = 1969, 1979, 9
METHODS = ("paid_cl", "ppcf")
SCHEMA = "act-ctp-paid-closure-v1"


@dataclass(frozen=True)
class Flow:
    origin: int
    age: int
    paid: int
    closures: int

    @property
    def calendar(self):
        # The paper numbers development years 0–8. Internal age 1 is lag 0.
        return self.origin + self.age - 1


@dataclass(frozen=True)
class Cumulative:
    paid: float
    closures: int


def read_bytes(path):
    if path is not None:
        with path.open("rb") as source:
            return source.read(SIZE + 1)
    with urlopen(SOURCE, timeout=35) as source:
        return source.read(SIZE + 1)


def table(text, *, closures=False):
    rows = {}
    for line in text.splitlines():
        cells = line.split()
        if not cells or not re.fullmatch(r"\d{4}", cells[0], flags=re.ASCII):
            continue
        year, *values = cells
        year = int(year)
        if not FIRST <= year <= LAST or year in rows:
            raise ValueError("Unexpected or repeated accident year in Appendix A")
        # PDF's searchable OCR reads the printed 30 as 3°; the rendered A2
        # last row was checked independently. Repair this single pinned cell.
        if closures and year == LAST and values == ["3°"]:
            values = ["30"]
        expected = min(MAX_AGE, LAST - year + 1)
        if len(values) != expected or any(not re.fullmatch(r"\d+", x, flags=re.ASCII) for x in values):
            raise ValueError(f"Appendix A {year}: expected {expected} intact integer entries")
        rows[year] = list(map(int, values))
    if set(rows) != set(range(FIRST, LAST + 1)):
        raise ValueError("Appendix A accident-year coverage incomplete")
    return rows


def load_pinned(raw):
    if len(raw) != SIZE or hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Source PDF SHA-256 mismatch. Use the original publisher PDF, not a re-saved copy")
    try:
        import pdfplumber
    except ImportError as exc:
        raise ValueError("Install pdfplumber==0.11.9 to read the original PDF") from exc
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        text = pdf.pages[15].extract_text(x_tolerance=2, y_tolerance=4)
    if not text or text.count("A2.") != 1 or text.count("A3.") != 1:
        raise ValueError("Expected both original Appendix A tables on PDF page 16")
    a2, a3 = text.split("A2.", 1)[1].split("A3.", 1)
    if "Numbers of claims finalized" not in a2 or "Claim payments" not in a3:
        raise ValueError("Appendix A table roles do not match the source")
    closed, paid = table(a2, closures=True), table(a3)
    return {(year, age): Flow(year, age, paid_amt, closed_n)
            for year in sorted(paid)
            for age, (paid_amt, closed_n) in enumerate(zip(paid[year], closed[year], strict=True), 1)}


def fit(visible, cutoff):
    if any(cell.calendar > cutoff for cell in visible.values()):
        raise ValueError("Forecast input contains an observation after its valuation")
    cum = defaultdict(dict)
    by_age = defaultdict(list)
    for (origin, age), cell in sorted(visible.items()):
        if origin != cell.origin or age != cell.age or not 1 <= age <= MAX_AGE:
            raise ValueError("Misaligned payment/finalisation cell")
        if cell.closures < 0:
            raise ValueError("Negative finalisations cannot calibrate PPCF")
        opening = cum[origin].get(age - 1)
        if age > 1 and opening is None:
            raise ValueError(f"Missing visible prior cell for accident year {origin}")
        cum[origin][age] = Cumulative((opening.paid if opening else 0) + cell.paid,
                                      (opening.closures if opening else 0) + cell.closures)
        by_age[age].append(cell)

    factors, factor_audit = model.fit_factors(cum, MAX_AGE, measures=("paid", "closures"))
    rates, cash_per_closure = {}, []
    for age, cells in sorted(by_age.items()):
        paid = sum(cell.paid for cell in cells)
        n = sum(cell.closures for cell in cells)
        accepted = sum(cell.closures > 0 for cell in cells) >= model.MIN_ORIGINS and n > 0
        if accepted:
            rates[age] = paid / n
        cash_per_closure.append({"target_age": age, "origin_cells": len(cells),
            "positive_closure_origins": sum(cell.closures > 0 for cell in cells),
            "paid_aud": paid, "number_finalised": n, "paid_on_zero_finalisation_cells_aud":
            sum(cell.paid for cell in cells if cell.closures == 0),
            "paid_per_closure_aud": rates.get(age), "accepted": accepted})

    predictions = []
    for (origin, age), cell in sorted(visible.items()):
        if cell.calendar != cutoff:
            continue
        current = cum[origin][age]
        paid_factor, closure_factor = factors["paid"].get(age), factors["closures"].get(age)
        severity = rates.get(age + 1)
        paid_cl = current.paid * (paid_factor - 1) if paid_factor is not None and current.paid > 0 else None
        closures = (current.closures * (closure_factor - 1)
                    if closure_factor is not None and current.closures > 0 else None)
        ppcf = closures * severity if closures is not None and severity is not None else None
        predictions.append({"origin": origin, "opening_age": age, "target_age": age + 1,
            "target_calendar_year": cutoff + 1, "opening_cumulative_paid_aud": current.paid,
            "opening_cumulative_finalisations": current.closures, "paid_factor": paid_factor,
            "closure_factor": closure_factor, "forecast_incremental_finalisations": closures,
            "paid_per_closure_aud": severity, "paid_cl": paid_cl, "ppcf": ppcf,
            "paid_cl_status": ("forecast" if paid_cl is not None else
                               "nonpositive opening paid" if current.paid <= 0 else "no supported paid link"),
            "ppcf_status": ("forecast" if ppcf is not None else "nonpositive opening finalisations"
                            if current.closures <= 0 else "no supported count link"
                            if closure_factor is None else "no supported cash per closure")})
    return predictions, factor_audit, cash_per_closure


def score(rows, methods=METHODS):
    actual = fsum(r["actual_paid_aud"] for r in rows)
    denominator = fsum(abs(r["actual_paid_aud"]) for r in rows)
    for method in methods:
        errors = [r[method] - r["actual_paid_aud"] for r in rows]
        yield {"model": method, "matched_origins": len(rows), "actual_aud": actual,
               "abs_actual_aud": denominator, "forecast_aud": fsum(r[method] for r in rows),
               "bias_aud": fsum(errors), "wape": fsum(abs(e) for e in errors) / denominator if denominator else None}


def fold(cells, cutoff):
    visible = {key: cell for key, cell in cells.items() if cell.calendar <= cutoff}
    predictions, factors, rates = fit(visible, cutoff)
    # Open the scoring diagonal only after fit and predictions are fixed.
    evaluated = []
    for r in predictions:
        match = cells.get((r["origin"], r["target_age"]))
        if match is not None and match.calendar != cutoff + 1:
            raise ValueError("Outcome has the wrong valuation diagonal")
        paired = match is not None and all(r[key] is not None for key in METHODS)
        # Score-only error bridge. Realised counts never enter the forecast.
        at_actual_count = match.closures * r["paid_per_closure_aud"] if paired else None
        evaluated.append({**r, "actual_paid_aud": match.paid if match is not None else None,
                          "actual_finalisations": match.closures if match is not None else None,
                          "matched_for_score": paired, "paid_at_actual_finalisations_aud": at_actual_count,
                          "ppcf_finalisation_count_effect_aud": r["ppcf"] - at_actual_count if paired else None,
                          "ppcf_cash_per_finalisation_residual_aud": at_actual_count - match.paid if paired else None})
    common = [r for r in evaluated if r["matched_for_score"]]
    youngest = [r for r in common if r["opening_age"] <= 3]
    metrics = [{"cohort": label, **row} for group, label in ((common, "all_matched"), (youngest, "ages_1_to_3"))
               for row in score(group) if group]
    sums = lambda records: sum(abs(r["actual_paid_aud"]) for r in records)
    observed = [r for r in evaluated if r["actual_paid_aud"] is not None]
    n = sum(r["actual_finalisations"] for r in common)
    coverage = {"fit_cells": len(visible), "diagonal_origins": len(predictions),
                "target_observed_origins": len(observed), "paired_origins": len(common),
                "cl_scoreable_origins": sum(r["paid_cl"] is not None for r in observed),
                "ppcf_scoreable_origins": sum(r["ppcf"] is not None for r in observed),
                "paired_abs_paid_aud": sums(common),
                "matched_share_of_observed_abs_paid": sums(common) / sums(observed) if sums(observed) else None,
                "matched_actual_finalisations": n,
                "ppcf_finalisation_count_effect_aud": fsum(r["ppcf_finalisation_count_effect_aud"] for r in common),
                "ppcf_absolute_count_effect_aud": fsum(abs(r["ppcf_finalisation_count_effect_aud"]) for r in common),
                "ppcf_cash_per_finalisation_residual_aud": fsum(r["ppcf_cash_per_finalisation_residual_aud"] for r in common),
                "ppcf_absolute_cash_per_finalisation_residual_aud":
                fsum(abs(r["ppcf_cash_per_finalisation_residual_aud"]) for r in common),
                "matched_closure_count_wape": (fsum(abs(r["forecast_incremental_finalisations"] -
                                                       r["actual_finalisations"]) for r in common) / n if n else None)}
    return {"forecasts": predictions, "factor_audit": factors, "cash_per_closure": rates,
            "holdout": evaluated, "coverage": [coverage], "metrics": metrics}


def make_report(tables):
    lines = ["# Historical ACT CTP | One-year paid cash", "",
             "Observed paid cash versus paid chain ladder and payments per claim finalised (PPCF). "
             "Both fit only through each valuation year. Monetary amounts are nominal AUD.", "",
             "| Valuation | Matched origins | Actual AUD | Cash coverage | Paid CL WAPE | PPCF WAPE |",
             "|---|---:|---:|---:|---:|---:|"]
    for cov in tables["coverage"]:
        cutoff = cov["cutoff_year"]
        pairs = {r["model"]: r for r in tables["metrics"] if r["cutoff_year"] == cutoff and r["cohort"] == "all_matched"}
        actual = pairs["paid_cl"]["actual_aud"]
        lines.append(f"| {cutoff} | {cov['paired_origins']} | {actual:,.0f} | "
                     f"{cov['matched_share_of_observed_abs_paid']:.1%} | {pairs['paid_cl']['wape']:.2%} | "
                     f"{pairs['ppcf']['wape']:.2%} |")
    latest = tables["coverage"][-1]
    count = latest["ppcf_finalisation_count_effect_aud"]
    residual = latest["ppcf_cash_per_finalisation_residual_aud"]
    lines += ["", "WAPE = sum of absolute cash errors / sum of absolute matched cash. "
              "See the ages 1–3 control, signed bias, count errors and exclusions in the CSVs. "
              "The age mix varies by cutoff. Do not pool the overlapping origin cohorts.", "",
              f"Final cutoff PPCF bias (forecast less actual) is AUD {count + residual:,.0f}: "
              f"AUD {count:,.0f} from the number of finalisations and AUD {residual:,.0f} "
              "from dollars paid at the fitted amount per finalisation versus actual paid. "
              "These are signed totals; origin errors can cancel. This is a score-only arithmetic bridge, "
              "not a causal split or evidence of inflation alone.", "",
              "The archived aggregate triangle is masked retrospectively, not contemporaneous filing vintages. "
              "No tail, inflation adjustment, discounting, PPCI, open claims, or ultimate is inferred. "
              f"[Primary source, Appendix A2–A3, p. 96]({SOURCE}#page=16)."]
    return ("\n".join(lines) + "\n").encode()


def run(raw, out):
    cells = load_pinned(raw)
    tables = defaultdict(list)
    for year in CUTOFFS:
        for key, rows in fold(cells, year).items():
            tables[key].extend({"cutoff_year": year, **r} for r in rows)
    if any(r["paired_origins"] < 3 for r in tables["coverage"]):
        raise ValueError("Too little matched published cash for one or more fixed holdouts")
    code = [Path(__file__).read_bytes(), Path(model.__file__).read_bytes(),
            Path(__file__).with_name("__main__.py").read_bytes()]
    manifest = {
        "schema": SCHEMA, "source": SOURCE, "source_doi": DOI, "source_bytes": SIZE,
        "source_sha256": SHA256, "source_pdf_page": 16, "printed_page": 96,
        "source_tables": "A2 observed annual finalisations and A3 nominal paid cash only",
        "scope": "single ACT compulsory third-party motor bodily injury insurer; accident years 1969–1979",
        "source_ocr_repair": "Visually verified A2 accident year 1979 lag 0: 30, not OCR 3°",
        "source_cells": len(cells), "source_finalisations": sum(c.closures for c in cells.values()),
        "source_paid_aud": sum(c.paid for c in cells.values()), "fit_decoder_version": version("pdfplumber"),
        "code_sha256": hashlib.sha256(b"\x00".join(code)).hexdigest(),
        "valuation_years": CUTOFFS, "min_training_origins": model.MIN_ORIGINS,
        "fit_mask": "accident year + zero-based development year <= valuation year",
        "target": "nominal AUD incremental paid next calendar year, to valuation-diagonal accident years",
        "paid_cl": "existing volume-weighted positive-opening paid chain ladder",
        "ppcf": "volume-weighted cumulative closure link × opening count yields projected incremental "
                "closures via (factor − 1), multiplied by fitted paid per finalised claim at the target age",
        "score_only_error_bridge": "PPCF error = (forecast minus observed finalisations) × fitted cash per closure "
                                  "+ (observed finalisations × fitted cash per closure minus observed paid cash)",
        "limits": "retrospective published-flow masking only; no Appendix A1 author ultimate counts, "
                  "no Appendix B fitted observations, no future inflation indices, not a PPCI, tail or reserve opinion",
    }
    outputs = {f"{k}.csv": csv_bytes(rows) for k, rows in tables.items()}
    outputs["REPORT.md"] = make_report(tables)
    outputs["run_manifest.json"] = json_bytes(manifest)
    target = out / "act_ctp_ppcf" / hashlib.sha256(outputs["run_manifest.json"]).hexdigest()
    immutable_write(target, outputs)
    return target


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, help="Pinned original PDF. Omit to download the public publisher file.")
    p.add_argument("--out", type=Path, default=Path("runs/reserving"), help="Immutable output root.")
    args = p.parse_args(argv)
    try:
        path = run(read_bytes(args.input), args.out)
    except (OSError, ValueError, URLError) as exc:
        print(f"ACT CTP PPCF benchmark stopped: {exc}", file=sys.stderr)
        return 1
    print(f"ACT CTP PPCF benchmark: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
