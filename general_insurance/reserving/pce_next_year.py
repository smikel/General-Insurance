"""Audit one-year cash PCE on pinned external Schedule P lines by maturity."""
import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path
from urllib.error import URLError

from . import core, pce, rolling
from .__main__ import csv_bytes, immutable_write, json_bytes
from ..reserving_assumptions import external


SCHEMA = "gi-pce-next-year-v1"
MATURE = 10
BANDS = ("All", "1", "2–3", "4–6", "7–9")
PAID_CL = "paid_cl"
PCE = "paid_pce"
PEER_CL = "peer_paid_cl"
FALLBACK = "pce_or_local_cl"
METHODS = (PAID_CL, PCE, PEER_CL)
# This is a report contract, not a set of windows searched on the 2008 outcomes.
CUTOFFS = (2004, 2005, 2006, 2007)


def band(age):
    return BANDS[1 if age == 1 else 2 if age <= 3 else 3 if age <= 6 else 4]


def selected_links(training):
    """Add a paid control using the same peer transitions as the unchanged PCE fit."""
    fitted, audit = pce.pce_factors(training, MATURE)
    cells = defaultdict(lambda: defaultdict(list))
    for peer, grid in sorted(training.items()):
        for (origin, age), opening in grid.items():
            closing = grid.get((origin, age + 1))
            if closing is None:
                continue
            x, y = pce.case_proxy(opening), pce.case_proxy(closing)
            if x is not None and y is not None and x > 0 and y >= 0:
                cells[age][peer].append((opening.paid, closing.paid - opening.paid))
    peer_paid = defaultdict(dict)
    for row in audit:
        entity, age = row["entity"], row["from_lag"]
        peers = [v for k, records in cells[age].items() if k != entity for v in records]
        paid = math.fsum(a for a, _ in peers)
        movement = math.fsum(b for _, b in peers)
        if (len(peers) != row["eligible_peer_pairs"]
                or not math.isclose(movement, row["incremental_paid_sum"], abs_tol=1e-8, rel_tol=1e-12)):
            raise ValueError("Paid control does not reconcile with the PCE training population")
        ratio = movement / paid if row["accepted"] and paid > 0 else None
        if ratio is not None:
            peer_paid[entity][age] = ratio
        row["matched_peer_opening_paid"] = paid
        row["matched_peer_paid_growth"] = ratio
    return fitted, peer_paid, audit


def forecast(training, cutoff):
    """Eligibility and factors cannot read the next year's cells."""
    if any(c.calendar > cutoff for grid in training.values() for c in grid.values()):
        raise ValueError("Forecast input contains cells after the cutoff")
    fitted, peer_paid, pce_links = selected_links(training)
    out, local_links = [], []
    for entity, grid in sorted(training.items()):
        local, audit = core.development(grid, "paid", MATURE)
        local_links.extend({"entity": entity, **r} for r in audit)
        for (origin, lag), x in sorted(grid.items()):
            if x.calendar != cutoff or lag >= MATURE:
                continue
            case = pce.case_proxy(x)
            pce_link = fitted.get(entity, {}).get(lag)
            peer_link = peer_paid.get(entity, {}).get(lag)
            case_reason = ("missing opening bulk" if case is None else
                           "negative opening case" if case < 0 else
                           "zero opening case" if case == 0 else
                           "unsupported peer PCE link" if pce_link is None else "")
            cl_reason = ("negative opening paid" if x.paid < 0 else
                         "unsupported own paid link" if lag not in local else "")
            peer_reason = ("negative opening paid" if x.paid < 0 else
                           "unsupported paid control link" if peer_link is None else "")
            out.append({"entity": entity, "origin": origin, "lag_at_cutoff": lag,
                        "maturity": band(lag), "target_lag": lag + 1, "target_calendar": cutoff + 1,
                        "opening_paid": x.paid, "opening_incurred": x.reported,
                        "opening_bulk": x.bulk, "opening_case_proxy": case,
                        PAID_CL: None if cl_reason else x.paid * (local[lag] - 1),
                        PCE: None if case_reason else case * pce_link[0],
                        "pce_closing_case_proxy": None if case_reason else case * pce_link[1],
                        PEER_CL: None if peer_reason else x.paid * peer_link,
                        "cl_exclusion": cl_reason, "pce_exclusion": case_reason, "peer_cl_exclusion": peer_reason})
    return out, local_links, pce_links


def observed(predictions, withheld):
    out = []
    for row in predictions:
        key = (row["origin"], row["target_lag"])
        cell = withheld[row["entity"]].get(key)
        if cell is not None and cell.calendar != row["target_calendar"]:
            raise ValueError("Withheld cash is not on the following calendar diagonal")
        out.append({**row, "outcome": "observed" if cell is not None else "missing target",
                    "signed_paid_change": cell.paid - row["opening_paid"] if cell is not None else None})
    return out


def metrics(rows, methods, scope):
    if not rows:
        return []
    actual = math.fsum(r["signed_paid_change"] for r in rows)
    basis = math.fsum(abs(r["signed_paid_change"]) for r in rows)
    output = []
    for model in methods:
        p = [r[model] if model != FALLBACK else r[PCE] if r[PCE] is not None else r[PAID_CL] for r in rows]
        err = [x - r["signed_paid_change"] for x, r in zip(p, rows)]
        wape = math.fsum(abs(x) for x in err) / basis if basis else None
        bias = math.fsum(err)
        output.append({"population": scope, "model": model, "origins": len(rows),
                       "entities": len({r["entity"] for r in rows}), "signed_actual": actual,
                       "absolute_actual": basis, "predicted": math.fsum(p), "signed_bias": bias,
                       "bias_over_absolute_actual": bias / basis if basis else None, "wape": wape})
    return output


def rollup(rows):
    coverage, scorecard = [], []
    for maturity in BANDS:
        candidates = [r for r in rows if maturity == "All" or r["maturity"] == maturity]
        actuals = [r for r in candidates if r["signed_paid_change"] is not None]
        anchor = [r for r in actuals if r[PAID_CL] is not None]
        pair = [r for r in anchor if r[PCE] is not None]
        control = [r for r in pair if r[PEER_CL] is not None]
        cash = math.fsum(abs(r["signed_paid_change"]) for r in anchor)
        included = math.fsum(abs(r["signed_paid_change"]) for r in pair)
        coverage.append({"maturity": maturity, "as_of_origins": len(candidates), "observed_origins": len(actuals),
                         "missing_future": len(candidates) - len(actuals),
                         "negative_actual_origins": sum(r["signed_paid_change"] < 0 for r in actuals),
                         "cl_forecastable_as_of": sum(r[PAID_CL] is not None for r in candidates),
                         "pce_forecastable_as_of": sum(r[PCE] is not None for r in candidates),
                         "zero_case_as_of": sum(r["pce_exclusion"] == "zero opening case" for r in candidates),
                         "negative_case_as_of": sum(r["pce_exclusion"] == "negative opening case" for r in candidates),
                         "missing_bulk_as_of": sum(r["pce_exclusion"] == "missing opening bulk" for r in candidates),
                         "unsupported_pce_link_as_of": sum(r["pce_exclusion"] == "unsupported peer PCE link" for r in candidates),
                         "cl_scored": len(anchor), "pce_scored": sum(r[PCE] is not None for r in actuals),
                         "common_scored": len(pair), "triple_scored": len(control),
                         "cl_absolute_actual": cash, "common_absolute_actual": included,
                         "common_share_of_cl_cash": included / cash if cash else None})
        for cohort, models, label in ((anchor, (PAID_CL, FALLBACK), "all_cl_scoreable"),
                                      (pair, (PAID_CL, PCE), "pce_cl_overlap"),
                                      (control, METHODS, "pce_and_both_cl_overlap")):
            scorecard.extend({"maturity": maturity, **x} for x in metrics(cohort, models, label))
    return coverage, scorecard


def audit_fold(grouped, cutoff):
    training, withheld, population = rolling.rolling_freeze(grouped, cutoff)
    forecasts, cl_links, pce_links = forecast(training, cutoff)
    assessed = observed(forecasts, withheld)
    coverage, scorecard = rollup(assessed)
    return {"as_of_population": [{k: v for k, v in r.items() if k != "withheld_cells"} for r in population],
            "as_of_forecasts": forecasts, "local_cl_links": cl_links, "peer_links": pce_links,
            "assessment_rows": assessed, "coverage": coverage, "scorecard": scorecard}


def pct(value):
    return "n/a" if value is None else f"{100 * value:.2f}%"


def report(tables, lines):
    sections = ["# One-year PCE | external-line comparison", "",
                "Fixed as-of forecasts vs the following year's observed paid cash. Nothing was fitted or selected "
                "using 2008 outcomes. The earliest folds are shown separately in the CSV, not pooled.",
                "", "## 31 December 2007 valuation → 2008 cash", ""]
    final = CUTOFFS[-1]
    for spec in lines:
        coverage = [r for r in tables["coverage"] if r["line"] == spec.name and r["cutoff_year"] == final]
        scores = {(r["maturity"], r["population"], r["model"]): r for r in tables["scorecard"]
                  if r["line"] == spec.name and r["cutoff_year"] == final}
        sections += [f"### {spec.title}", "",
                     "| Starting age | CL origins | Paired origins | Share of CL cash | CL WAPE | PCE WAPE | CL bias | PCE bias |",
                     "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for r in coverage:
            m = r["maturity"]
            cl, case = [scores.get((m, "pce_cl_overlap", model), {}) for model in (PAID_CL, PCE)]
            sections.append(f"| {m} | {r['cl_scored']} | {r['common_scored']} | {pct(r['common_share_of_cl_cash'])} | "
                            f"{pct(cl.get('wape'))} | {pct(case.get('wape'))} | "
                            f"{pct(cl.get('bias_over_absolute_actual'))} | {pct(case.get('bias_over_absolute_actual'))} |")
        sections.append("")
        p = [scores.get(("All", "all_cl_scoreable", model), {}).get("wape") for model in (PAID_CL, FALLBACK)]
        q = [scores.get(("All", "pce_and_both_cl_overlap", model), {}).get("wape") for model in (PAID_CL, PCE, PEER_CL)]
        sections.append(f"All CL-scoreable rows: CL **{pct(p[0])}** vs PCE where supported, otherwise CL **{pct(p[1])}** WAPE. "
                        "This routing rule is a fixed scenario, not a recommendation.")
        sections.append("")
        sections.append(f"On the three-way common sample: own CL {pct(q[0])}, peer PCE {pct(q[1])}, "
                        f"matched-training peer CL {pct(q[2])} WAPE. The peer control checks whether the result "
                        "merely reflects pooling; neither is a causal test.")
        sections.append("")
    sections += ["## How to read this", "",
                 "- WAPE divides absolute errors by absolute observed signed cash movements. Bias is "
                 "forecast less actual over that denominator; positive means overprediction.",
                 "- Forecast only the link starting at the valuation diagonal. Earlier cutoffs have "
                 "no mature example for some older links. Missing cash is not zero or used for eligibility.",
                 "- Retain every signed actual, but a positive opening case proxy and eligible peer link "
                 "are required to use PCE. A large share of rows can represent little cash or vice versa.",
                 "- Compare maturity or methods only on their stated row sets. Do not pool overlapping "
                 "calendar cutoffs or assume either line's insurers are independent of the other.",
                 "- Historical, restated research extracts, not auditable as-filed vintages. Case is "
                 "inferred, not independently observed. One-year net paid cash is not ultimate, "
                 "PPCI/PPCF, discounting, a Kaggle result or a reserve recommendation."]
    return "\n".join(sections) + "\n"


def run(out, input_dir, lines):
    inputs = []
    tables = defaultdict(list)
    for spec in lines:
        raw = external.payload(spec, input_dir)
        grouped = core.parse(raw)
        inputs.append({"line": spec.name, "url": external.URL_ROOT + spec.filename,
                       "sha256": spec.sha256, "bytes": len(raw), "source_entities": len(grouped)})
        for year in CUTOFFS:
            for name, rows in audit_fold(grouped, year).items():
                tables[name].extend({"line": spec.name, "cutoff_year": year, "as_of": f"{year}-12-31", **r}
                                    for r in rows)
        if not any(r["line"] == spec.name and r["cutoff_year"] == CUTOFFS[-1]
                   and r["common_scored"] and r["common_absolute_actual"] for r in tables["coverage"]):
            raise ValueError(f"{spec.name}: no usable final PCE/CL overlap; PCE not benchmarked")
    code = [Path(__file__), Path(core.__file__), Path(pce.__file__), Path(rolling.__file__),
            Path(external.__file__), Path(__file__).with_name("__main__.py")]
    manifest = {"schema": SCHEMA, "sources": inputs, "source_release": "CAS December 2025 historical update",
                "catalogue": pce.SCHEDULE_P, "accounting_instructions": pce.ACCOUNTING, "method": pce.PCE_METHOD,
                "source_basis": pce.SOURCE_BASIS,
                "code_sha256": {"/".join(path.parts[-2:]): core.digest(path.read_bytes()) for path in code},
                "training_and_scoring": "Fit complete as-of triangles by line, own paid or leave-one-entity-out PCE "
                "with >=2 eligible peer groups; score only same-origin signed paid increments the following year. "
                "Peer paid control reuses PCE pairs. No selected or tuned challenger.",
                "cutoffs": CUTOFFS, "assessment_calendar": CUTOFFS[-1] + 1, "maturity_bands": BANDS,
                "basis": core.SOURCE_UNIT, "horizon": "next year only at observed lags 1–9, no requirement for a longer link chain",
                "limitations": "Retrospective same-era data, no claim-level linkage, maturity vintages, "
                "ultimate cash, count method, Kaggle comparison or production advice."}
    outputs = {f"{n}.csv": csv_bytes(rows) for n, rows in tables.items()}
    outputs["run_manifest.json"] = json_bytes(manifest)
    outputs["REPORT.md"] = report(tables, lines).encode("utf-8")
    path = out / "pce-next-year" / core.digest(outputs["run_manifest.json"])
    immutable_write(path, outputs)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, help="Optional folder containing the unmodified pinned CAS CSVs")
    parser.add_argument("--line", choices=[s.name for s in external.SPECS], action="append",
                        help="Run one line only (default: both external lines)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        path = run(args.out, args.input_dir, tuple(s for s in external.SPECS if not args.line or s.name in args.line))
    except (ValueError, OSError, URLError, csv.Error) as exc:
        parser.error(str(exc))
    print(f"PCE next-year audit: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
