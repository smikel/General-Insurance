"""Check the unchanged paid-development selection rule on two separate CAS lines."""
import argparse
from collections import Counter
import csv
from dataclasses import dataclass
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from general_insurance.reserving.__main__ import csv_bytes, immutable_write, json_bytes
from general_insurance.reserving.core import SOURCE_UNIT, digest, parse
from .model import (BIAS_TOLERANCE, CUTOFFS, ENDPOINT, MIN_COVERAGE, MIN_DATES, MIN_GAIN,
                    MIN_MATCHED_GROUPS, MIN_TRAINING_FOLDS, NEAR_TIE, PRIMARY, RULES,
                    choose_rule, common_tables, fit, score)

SCHEMA = "gi-paid-assumption-transfer-v1"
INDEX = "https://www.casact.org/publications-research/research/research-resources/loss-reserving-data-pulled-naic-schedule-p"
URL_ROOT = "https://www.casact.org/sites/default/files/2026-03/"
MAX_BYTES = 2_000_000


@dataclass(frozen=True)
class Spec:
    name: str
    title: str
    filename: str
    sha256: str


SPECS = (
    Spec("private-auto", "Private passenger auto liability/medical",
         "ppauto_pos98-07%20%281%29.csv", "6e838f1e44c67218133ef1c8e28ca2b34b9f21ba4ee94de408c412638f798d96"),
    Spec("workers-comp", "Workers’ compensation",
         "wkcomp_pos_98-07.csv", "8d0b02bed0939e932f9078f65266e9a398f580f90e5227cde053dd5b520affef"),
)


def payload(spec, directory):
    if directory:
        with (directory / (spec.name + ".csv")).open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
    else:
        with urlopen(URL_ROOT + spec.filename, timeout=35) as response:
            raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or digest(raw) != spec.sha256:
        raise ValueError(f"{spec.name}: wrong source size or SHA-256; use the unmodified pinned CAS CSV")
    return raw


def future_rows(forecasts, grids, cutoff, observed_through):
    if observed_through < cutoff + 1:
        return []
    primary = [f for f in forecasts if f["target"] == PRIMARY and f["label_calendar"] == cutoff + 1]
    return score(primary, grids, observed_through=observed_through)


def evaluate(grids):
    fits = {year: fit(grids, year) for year in CUTOFFS}
    tables = {n: [] for n in ("decisions", "decision_evidence", "next_year_scorecard", "eligible_cohorts",
                              "unsupported_links", "population_exclusions", "missing_next_year_outcomes", "frozen_outcome_rows")}
    for vintage in CUTOFFS:
        # Do not read the current fold's outcome until the recommendation for
        # that fold is fixed; neither the 2008 outcome nor age-7 targets enter.
        histories = {p: future_rows(fits[p]["forecasts"], grids, p, vintage) for p in CUTOFFS if p < vintage}
        decision, evidence = choose_rule(histories, vintage)
        tables["decisions"].append({**decision, "selection_scope": "one paid-development rule within this line"})
        tables["decision_evidence"].extend(dict(cutoff=vintage, **r) for r in evidence)
        results = fits[vintage]
        predictions = [f for f in results["forecasts"] if f["target"] == PRIMARY]
        actual = future_rows(predictions, grids, vintage, vintage + 1)
        if vintage == CUTOFFS[-1]:
            actual_by_origin = Counter((r["entity"], r["origin"]) for r in actual)
            tables["frozen_outcome_rows"].extend(dict(cutoff=vintage, **r)
                                                   for r in actual
                                                   if actual_by_origin[r["entity"], r["origin"]] == len(RULES))
        actual_keys = {(r["rule"],r["entity"],r["origin"]) for r in actual}
        predicted_counts = Counter(r["rule"] for r in predictions)
        actual_counts = Counter(r["rule"] for r in actual)
        tables["eligible_cohorts"].extend(
            {"cutoff": vintage, "rule": rule, "source_entities": len(grids),
             "eligible_visible_entities": results["eligible_entities"], "prediction_rows": predicted_counts[rule],
             "with_observed_outcome": actual_counts[rule],
             "no_observed_outcome": predicted_counts[rule] - actual_counts[rule]} for rule in RULES)
        tables["missing_next_year_outcomes"].extend(
            dict(cutoff=vintage, rule=r["rule"], entity=r["entity"], origin=r["origin"], target_lag=r["target_lag"])
            for r in predictions if (r["rule"],r["entity"],r["origin"]) not in actual_keys)
        tables["next_year_scorecard"].extend(dict(cutoff=vintage, test_window="final_frozen_readout" if vintage == CUTOFFS[-1]
                                                    else "earlier_as_of_validation", selected=r["rule"] == decision["selected_rule"], **r)
                                             for r in common_tables(actual))
        tables["unsupported_links"].extend(dict(cutoff=vintage, **r) for r in results["factors"] if not r["accepted"])
        tables["population_exclusions"].extend(dict(cutoff=vintage, **r) for r in results["population_exclusions"])
    return tables


def observed_source_counts(raw):
    # Presence of this exact schema—not the number of policies, claimants or
    # payments—is the basis for screening the required count-triangle inputs.
    cols = next(csv.reader(raw.decode("utf-8-sig").splitlines()))
    return {"bulk_ibnr_column": "BulkLoss" in cols, "claim_counts_provided": False,
            "closure_counts_provided": False,
            "PCE": "Paid, incurred and bulk fields present; no external PCE fit or eligibility conclusion in this benchmark.",
            "PPCI_PPCF": "Not testable: no reported-claim or finalisation count triangles in this extract."}


def run(out, directory=None):
    inputs, report, rows = [], [], {}
    for spec in SPECS:
        raw = payload(spec, directory)
        inputs.append({"line": spec.name, "title": spec.title, "url": URL_ROOT + spec.filename,
                       "sha256": spec.sha256, "bytes": len(raw), **observed_source_counts(raw)})
        for key, table in evaluate(parse(raw)).items():
            rows.setdefault(key, []).extend(dict(line=spec.name, **r) for r in table)
    for spec in SPECS:
        chosen = next(r for r in rows["decisions"] if r["line"] == spec.name and r["outer_cutoff"] == CUTOFFS[-1])
        final = {r["rule"]:r for r in rows["next_year_scorecard"]
                 if r["line"] == spec.name and r["cutoff"] == CUTOFFS[-1] and r["maturity_bucket"] == "all"}
        if not all(r in final and final[r]["wape"] is not None for r in RULES):
            report.append(f"- **{spec.title}:** insufficient common final outcome support across all candidates; no WAPE league table.")
            continue
        score_line = "; ".join(f"{r}: {final[r]['wape']:.2%}" for r in RULES)
        report.append(f"- **{spec.title}:** selected `{chosen['selected_rule']}` ({chosen['status']}); "
                      f"{final[RULES[0]]['matched_rows']:,} origins / {final[RULES[0]]['matched_groups']:,} entities; "
                      f"2007→08 WAPE on identical rows: {score_line}.")
    selection = Path(__file__).with_name("model.py")
    manifest = {"schema": SCHEMA, "source_catalogue": INDEX, "sources": inputs,
                "code_sha256": {p.name: digest(p.read_bytes()) for p in (
                    Path(__file__), selection, Path(__file__).parents[1] / "reserving" / "core.py")},
                "source_release": "CAS December 2025 update, AY 1998–2007, development ages 1–10",
                "cutoffs": CUTOFFS, "first_unseen_primary_outcome_of_final_decision": CUTOFFS[-1]+1,
                "model": "fixed commercial-auto rule family and threshold transfer; refit factors inside each external line, never pool lines",
                "candidates": RULES, "endpoint_lag_cap": ENDPOINT, "target": "next_year_paid_only",
                "mask": "fit only cells with calendar at or before cutoff; all eligible visible geometry only; later outcomes used for assessment",
                "scoring": "match target/entity/origin across all four candidates within line and cutoff; WAPE is absolute error / absolute actual cash; signed bias is forecast minus actual",
                "selection": {"minimum_closing_diagonals": MIN_DATES, "minimum_mature_folds": MIN_TRAINING_FOLDS,
                              "minimum_matched_entities": MIN_MATCHED_GROUPS, "minimum_matched_rows_and_cash": MIN_COVERAGE,
                              "minimum_mean_wape_ratio_gain": MIN_GAIN, "must_strictly_win_majority": True,
                              "maximum_bias_ratio_deterioration": BIAS_TOLERANCE, "near_tie_wape_ratio": NEAR_TIE},
                "units_for_amounts": SOURCE_UNIT,
                "limitations": "Retrospective US Schedule P, same era and potential insurer overlap. No pooled conclusion, full ultimate, resampling intervals, count triangle or cross-line causal claim."}
    all_outputs = {name+".csv":csv_bytes(data, tuple(data[0]) if data else
                                        {"population_exclusions":("line","cutoff","entity","visible_cells","expected_cells","reason"),
                                         "missing_next_year_outcomes":("line","cutoff","rule","entity","origin","target_lag"),
                                         "frozen_outcome_rows":("line","cutoff","entity","origin","maturity","bucket","rule",
                                                                "target","target_lag","label_calendar","opening_paid",
                                                                "expected_paid","actual_paid","error")}.get(name))
                   for name,data in rows.items()}
    all_outputs["run_manifest.json"] = json_bytes(manifest)
    all_outputs["REPORT.md"] = ("# External-line paid development check\n\n"
                                "The model and research decision gates were held fixed. The 2007 decision uses earlier matured "
                                "cash only; the 2008 observations cannot select it. Values below are same-row WAPE, not predicted gains.\n\n"
                                + "\n".join(report) + "\n\n"
                                "The two lines share CAS publication and periods, and may share insurers. Do not pool results or "
                                "claim independence of errors. Any underlying cash amount is in the source monetary units "
                                "(USD currency; scale unverified). No claim or closure counts support PPCI/PPCF here.\n").encode()
    path = out / "reserving_external" / digest(all_outputs["run_manifest.json"])
    immutable_write(path, all_outputs)
    return path


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input-dir", type=Path, help="Optional unchanged private-auto.csv and workers-comp.csv; otherwise downloads both")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        run_path = run(args.out, args.input_dir)
    except (OSError, ValueError, csv.Error, URLError) as exc:
        print(f"External reserving check stopped: {exc}", file=sys.stderr)
        return 1
    print(f"External reserving check: {run_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
