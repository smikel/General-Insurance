"""Compare and recommend audit-ready annual paid-development assumptions."""
import argparse
import csv
import hashlib
import sys
from pathlib import Path
from urllib.error import URLError

from general_insurance.reserving.__main__ import csv_bytes, immutable_write, json_bytes, source_bytes
from general_insurance.reserving.core import RELEASE, SHA, SOURCE_UNIT, URL, digest, parse

from .model import (BIAS_TOLERANCE, CUTOFFS, ENDPOINT, MIN_COVERAGE, MIN_DATES, MIN_GAIN,
                    MIN_MATCHED_GROUPS, MIN_TRAINING_FOLDS, NEAR_TIE, PRIMARY, RULES,
                    choose_rule, common_tables, fit, score)

SCHEMA = "gi-reserving-assumption-selector-v1"


def code_digest():
    sha = hashlib.sha256()
    for name in ("__main__.py", "model.py"):
        sha.update((Path(__file__).parent / name).read_bytes())
    return sha.hexdigest()


def run(raw, out):
    if digest(raw) != SHA:
        raise ValueError("Unrecognized Commercial Auto source bytes")
    grids = parse(raw)
    fits = {year: fit(grids, year) for year in CUTOFFS}
    cutoffs, decisions, decision_evidence, baseline_rows = [], [], [], []
    selected_audit, all_audit, predictions, outcomes, scorecards, excluded = [], [], [], [], [], []
    for outer in CUTOFFS:
        prior_histories = {vintage: score(b["forecasts"], grids, observed_through=outer)
                           for vintage, b in fits.items() if vintage < outer}
        rec, details = choose_rule(prior_histories, outer)
        chosen = rec["selected_rule"]
        decisions.append(rec)
        decision_evidence.extend(dict(outer_cutoff=outer, **row) for row in details)
        info = fits[outer]
        cutoffs.append({"cutoff": outer, "eligible_entities": info["eligible_entities"],
                       "excluded_entities": len(info["population_exclusions"]), "forecasts": len(info["forecasts"]),
                       "anchor_next_year_forecasts": sum(r["rule"] == RULES[0] and r["target"] == PRIMARY
                                                         for r in info["forecasts"]),
                       "anchor_age7_forecasts": sum(r["rule"] == RULES[0] and r["target"] != PRIMARY
                                                    for r in info["forecasts"])})
        excluded.extend(dict(cutoff=outer, **row) for row in info["population_exclusions"])
        all_audit.extend(dict(cutoff=outer, **row) for row in info["factors"])
        selected_audit.extend(dict(cutoff=outer, selection_status=rec["status"], **row)
                              for row in info["factors"] if row["rule"] == chosen)
        predictions.extend(dict(cutoff=outer, **row) for row in info["forecasts"])
        held = score(info["forecasts"], grids, observed_through=9999)
        outcomes.extend(dict(cutoff=outer, **row) for row in held)
        scored = list(common_tables(held))
        scorecards.extend(dict(cutoff=outer, **row) for row in scored)
        baseline_rows.extend(dict(cutoff=outer, selection_status=rec["status"], **row) for row in scored
                             if row["rule"] in (RULES[0], chosen))
    manifest = {
        "schema": SCHEMA, "code_sha256": code_digest(), "source_sha256": SHA, "source_uri": URL, "release": RELEASE,
        "basis": "nominal signed net paid loss and DCC; no auto inflation or ultimate", "unit": SOURCE_UNIT,
        "cutoffs": CUTOFFS, "endpoint_lag": ENDPOINT, "primary_selection_target": PRIMARY,
        "age7_is_selection_target": False, "candidates_in_tie_break_order": RULES,
        "link": "weighted closing cumulative / weighted opening cumulative on eligible dates; positive opening and link",
        "window_basis": "closing calendar of observed transition; last 3 and 5 eligible dates, or exponential half-life of 3 calendar years",
        "fit_population": "complete visible geometry through age 7; unobserved future shape has no role",
        "minimum_distinct_link_dates": MIN_DATES, "minimum_mature_prior_folds": MIN_TRAINING_FOLDS,
        "minimum_matched_entities": MIN_MATCHED_GROUPS, "minimum_matched_rows_fraction": MIN_COVERAGE,
        "minimum_matched_cash_fraction": MIN_COVERAGE, "minimum_mean_improvement_wape_ratio": MIN_GAIN,
        "maximum_worst_fold_absolute_bias_ratio_deterioration": BIAS_TOLERANCE, "near_tie_wape_ratio": NEAR_TIE,
        "other_selection_gate": "must strictly win majority of supported earlier folds; equal-weight folds",
        "as_of_selection": "earlier forecast cutoff and actual next-year observation both matured by outer cutoff",
        "limitations": "retrospective release; narrow one-line test; no independent eras, actuarial approval or leaderboard",
    }
    outputs = {
        "run_manifest.json": json_bytes(manifest), "cutoffs.csv": csv_bytes(cutoffs),
        "recommendation.csv": csv_bytes(decisions), "selection_evidence.csv": csv_bytes(decision_evidence),
        "recommended_factors.csv": csv_bytes(selected_audit), "candidate_factors.csv": csv_bytes(all_audit),
        "population_exclusions.csv": csv_bytes(excluded, ("cutoff","entity","visible_cells","expected_cells","reason")),
        "conditional_forecasts.csv": csv_bytes(predictions), "observed_score_rows.csv": csv_bytes(outcomes),
        "matched_scorecard.csv": csv_bytes(scorecards), "anchor_and_recommended_scorecard.csv": csv_bytes(baseline_rows),
        "REPORT.md": ("# Paid assumption research selector\n\n"
                      "Read recommendation.csv with selection_evidence.csv. A fallback to full history "
                      "means the data did not establish a practical forward advantage, not that the historical "
                      "pattern is universally best. Candidate and selected factor tables retain window dates, "
                      "numerators and denominators. See matched scorecard by maturity. No estimate of ultimate, "
                      "inflation or production selection is provided.\n").encode(),
    }
    path = out / "reserving_assumptions" / digest(outputs["run_manifest.json"])
    immutable_write(path, outputs)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Pinned local CAS Commercial Auto CSV, or download if omitted")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        path = run(source_bytes(args.input), args.out)
    except (ValueError, OSError, csv.Error, URLError) as exc:
        print(f"Reserving assumption research stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Reserving assumption selector: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
