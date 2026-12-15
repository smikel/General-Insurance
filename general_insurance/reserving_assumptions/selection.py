"""Review the research factors and apply a separate, finite paid-development judgement."""
import argparse
import csv
import io
import math
import re
import sys
from pathlib import Path
from urllib.error import URLError

from general_insurance.reserving.__main__ import csv_bytes, immutable_write, json_bytes, source_bytes
from general_insurance.reserving.core import RELEASE, SHA, SOURCE_UNIT, URL, digest, numeric, parse
from general_insurance.reserving.judgement import APPROVED_ROLE, date_checked

from .model import CUTOFFS, ENDPOINT, PRIMARY, choose_rule, fit, score

SCHEMA = "gi-paid-link-selection-v1"
FIELDS = ("decision_id", "entity", "opening_age", "selected_factor", "factor_set_sha256", "effective_date",
          "evidence_available_as_of", "decision_as_of", "expires", "reason", "evidence", "reviewer_role", "status")
IMPACTS = ("target", "entity", "origin", "maturity", "target_lag", "opening_paid", "opening_age",
           "decision_id", "source_factor", "selected_factor", "before_projected_cash", "after_projected_cash",
           "incremental_judgement_impact")


def envelope(grids, cutoff):
    if cutoff not in CUTOFFS:
        raise ValueError("Unknown valuation cutoff")
    previous = {year: score(fit(grids, year)["forecasts"], grids, observed_through=cutoff)
                for year in CUTOFFS if year < cutoff}
    recommendation, evidence = choose_rule(previous, cutoff)
    branch = fit(grids, cutoff)
    rule = recommendation["selected_rule"]
    source = [r for r in branch["factors"] if r["rule"] == rule]
    cohort = [r for r in branch["forecasts"] if r["rule"] == rule]
    if not cohort:
        raise ValueError("No supported paid-development forecasts in this valuation")
    return recommendation, evidence, source, cohort, branch["population_exclusions"]


def used_links(cohort):
    return {(r["entity"], age) for r in cohort for age in range(r["maturity"], r["target_lag"])}


def validate(raw, cutoff, factor_sha, available):
    """Return all decisions and only the accepted overlays, after fail-closed checks."""
    if raw is None:
        return [], {}
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise ValueError("Use the current link_judgement_template.csv columns")
    valuation = date_checked(f"{cutoff}-12-31", "valuation")
    audit, active, seen = [], {}, set()
    for original in reader:
        line = reader.line_num
        try:
            if None in original or any(v is None for v in original.values()):
                raise ValueError("Wrong number of columns")
            if any("\n" in v or "\r" in v for v in original.values()):
                raise ValueError("Keep each judgement on one line")
            row = {k: v.strip() for k, v in original.items()}
            key = row["decision_id"]
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,39}", key) or key in seen:
                raise ValueError("Supply a unique non-personal decision ID")
            entity = row["entity"]
            if entity != "*" and not re.fullmatch(r"[0-9]+", entity):
                raise ValueError("Use an exact numeric GRCODE or *")
            if row["opening_age"] not in {str(age) for age in range(1, ENDPOINT)}:
                raise ValueError("Opening age must be 1 through 6")
            age = int(row["opening_age"])
            factor = numeric(row["selected_factor"], "selected_factor")
            if not 0 < factor <= 10:
                raise ValueError("Use a positive level factor <= 10, e.g. 1.35 (not a percentage)")
            if row["factor_set_sha256"] != factor_sha:
                raise ValueError("Factor-set SHA-256 mismatch; renew the review against this valuation's source")
            effective = date_checked(row["effective_date"], "effective")
            available_date = date_checked(row["evidence_available_as_of"], "evidence available")
            decision = date_checked(row["decision_as_of"], "decision")
            expiry = date_checked(row["expires"], "expiry") if row["expires"] else None
            if effective != valuation or not available_date <= decision <= valuation or (expiry and expiry < valuation):
                raise ValueError("Wrong valuation, late evidence or decision, or expired judgement")
            if row["status"] not in {"proposed", "accepted"} or row["reviewer_role"] not in APPROVED_ROLE:
                raise ValueError("Use a recognized reviewer role and proposed or accepted")
            if not row["reason"] or (row["status"] == "accepted" and not row["evidence"]):
                raise ValueError("Provide a reason; accepted judgements also require an evidence reference")
            matched = sorted(link for link in available if link[1] == age and entity in {"*", link[0]})
            if not matched:
                raise ValueError("No supported, used baseline links match this scope")
            if row["status"] == "accepted" and any(link in active for link in matched):
                raise ValueError("Overlapping accepted decisions; no implied precedence")
            seen.add(key)
            if row["status"] == "accepted":
                active.update((link, (factor, key)) for link in matched)
            audit.append(dict(csv_line=line, **row, matched_links=len(matched), applied=row["status"] == "accepted"))
        except ValueError as exc:
            raise ValueError(f"Judgement CSV row {line}: {exc}") from exc
    return audit, active


def bridge(cohort, factors, active):
    rows, moves = [], []
    for record in cohort:
        entity, origin, start, end = (record[k] for k in ("entity", "origin", "maturity", "target_lag"))
        opening = record["opening_paid"]
        ages = range(start, end)
        chain = {age: factors[entity, age] for age in ages}

        def projected():
            return opening * (math.prod(chain[age] for age in ages) - 1)

        base = projected()
        if base != record["expected_paid"]:
            raise ValueError("Review calculation does not reproduce the frozen baseline")
        common = {"target": record["target"], "entity": entity, "origin": origin, "maturity": start,
                  "target_lag": end, "opening_paid": opening}
        selected, impacts, ids = base, [], []
        for age in ages:
            if (entity, age) not in active:
                continue
            original, before = chain[age], selected
            chain[age], decision_id = active[entity, age]
            selected = projected()
            impact = selected - before
            impacts.append(impact)
            ids.append(decision_id)
            moves.append(dict(common, opening_age=age, decision_id=decision_id, source_factor=original,
                              selected_factor=chain[age], before_projected_cash=before,
                              after_projected_cash=selected, incremental_judgement_impact=impact))
        if not math.isclose(math.fsum(impacts), selected-base, abs_tol=1e-8, rel_tol=1e-10):
            raise ValueError("Per-origin development impact does not reconcile")
        rows.append(dict(common, source_projected_cash=base, source_endpoint_paid=opening+base,
                         selected_projected_cash=selected, selected_endpoint_paid=opening+selected,
                         signed_judgement_impact=selected-base, applied_decisions=";".join(ids)))
    return rows, moves


def summarize(rows, moves):
    summary = []
    for target in sorted({r["target"] for r in rows}):
        subset = [r for r in rows if r["target"] == target]
        total = lambda key: math.fsum(r[key] for r in subset)
        movement = math.fsum(r["incremental_judgement_impact"] for r in moves if r["target"] == target)
        baseline_cash, selected_cash = total("source_projected_cash"), total("selected_projected_cash")
        impact = total("signed_judgement_impact")
        if (not math.isclose(impact, movement, abs_tol=1e-7, rel_tol=1e-10)
                or not math.isclose(impact, selected_cash-baseline_cash, abs_tol=1e-7, rel_tol=1e-10)):
            raise ValueError("Portfolio development impact does not reconcile")
        summary.append({"target": target, "entities": len({r["entity"] for r in subset}), "origins": len(subset),
                        "adjusted_origins": sum(bool(r["applied_decisions"]) for r in subset),
                        "opening_paid": total("opening_paid"), "source_projected_cash": baseline_cash,
                        "selected_projected_cash": selected_cash, "signed_judgement_impact": impact,
                        "sum_of_link_impacts": movement})
    return summary


def run(raw, out, cutoff, judgement=None):
    if digest(raw) != SHA:
        raise ValueError("Unrecognized Commercial Auto source bytes")
    rec, evidence, source, cohort, rejected = envelope(parse(raw), cutoff)
    factors = {(r["entity"], r["lag"]): r["factor"] for r in source if r["accepted"]}
    used = used_links(cohort)
    if not used <= factors.keys():
        raise ValueError("Frozen cohort uses unsupported links")
    # The sign-off fingerprint covers all research factors and the exact outcome-free cohort.
    snapshot = {"source_sha256": SHA, "valuation_year": cutoff, "research_decision": rec, "source_factors": source,
                "frozen_cohort": cohort}
    factor_sha = digest(json_bytes(snapshot))
    audit, active = validate(judgement, cutoff, factor_sha, used)
    rows, moves = bridge(cohort, factors, active)
    totals = summarize(rows, moves)
    factor_review = []
    for r in source:
        link = r["entity"], r["lag"]
        selected, decision_id = active.get(link, (factors.get(link), ""))
        factor_review.append(dict(r, factor_set_sha256=factor_sha, used_on_frozen_cohort=link in used,
                                  applied_decision=decision_id, selected_factor=selected))
    manifest = {
        "schema": SCHEMA, "release": RELEASE, "source_uri": URL, "source_sha256": SHA,
        "valuation_year": cutoff, "source_rule": rec["selected_rule"], "research_decision_status": rec["status"],
        "factor_set_sha256": factor_sha, "review_input_sha256": digest(judgement) if judgement is not None else None,
        "code_sha256": {str(p.name): digest(p.read_bytes()) for p in
                        [Path(__file__), Path(__file__).with_name("model.py"),
                         Path(__file__).parents[1] / "reserving" / "core.py",
                         Path(__file__).parents[1] / "reserving" / "judgement.py",
                         Path(__file__).parents[1] / "reserving" / "__main__.py"]},
        "accepted_decisions": sum(r["applied"] for r in audit), "review_records": len(audit),
        "status": "role-attested retrospective judgement; not production sign-off" if active else "unadjusted indication",
        "cohort": "identical baseline and review rows within each target; no new eligible rows from overrides",
        "basis": "paid CL; nominal signed net loss and DCC", "unit": SOURCE_UNIT, "finite_endpoint": ENDPOINT,
        "years_used_to_choose": rec["supported_cutoffs"], "holdout_evaluation": "none; review never rescored",
        "bridge_order": "ascending opening age; later links include interactions with earlier changes",
        "signoff": "role-based CSV attestation; not authenticated identity or time-stamped proof",
    }
    desc = ["# Paid development review", "", f"31 December {cutoff}, {rec['selected_rule']} "
            f"({rec['status']}). {SOURCE_UNIT}.", "",
            "Figures compare the same baseline origins within each target. Next-year cash and unpaid to "
            "age 7 are alternative horizons and must not be added. Role-attested inputs are retrospective "
            "judgements, not production approval, observations after the cutoff, or benchmark improvement.", ""]
    for r in totals:
        label = "Next-year cash" if r["target"] == PRIMARY else "Unpaid cash to age 7"
        desc.append(f"- {label} ({r['origins']:,} origin rows, {r['adjusted_origins']:,} affected): "
                    f"{r['source_projected_cash']:,.2f} → {r['selected_projected_cash']:,.2f}; "
                    f"judgement impact {r['signed_judgement_impact']:+,.2f}.")
    desc.extend(["", "See `factor_review.csv` for source numerator, denominator, original and selected factor; "
                 "`judgement_audit.csv` for dated status; `origin_bridge.csv` and `link_impact.csv` for balances."])
    outputs = {
        "run_manifest.json": json_bytes(manifest), "REPORT.md": ("\n".join(desc)+"\n").encode(),
        "research_recommendation.csv": csv_bytes([rec]), "research_evidence.csv": csv_bytes(evidence),
        "population_exclusions.csv": csv_bytes(rejected, ("entity","visible_cells","expected_cells","reason")),
        "factor_review.csv": csv_bytes(factor_review), "origin_bridge.csv": csv_bytes(rows),
        "link_impact.csv": csv_bytes(moves, IMPACTS), "portfolio_bridge.csv": csv_bytes(totals),
        "judgement_audit.csv": csv_bytes(audit, ("csv_line",*FIELDS,"matched_links","applied")),
        "link_judgement_template.csv": csv_bytes([], FIELDS),
    }
    if judgement is not None:
        outputs["review_input.txt"] = judgement
    target = out / "paid_factor_review" / digest(outputs["run_manifest.json"])
    immutable_write(target, outputs)
    return target


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, help="Unchanged pinned CAS CSV; omit to download")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--cutoff", type=int, choices=CUTOFFS, default=CUTOFFS[-1])
    p.add_argument("--judgements", type=Path, help="Local copy of the generated CSV template")
    args = p.parse_args(argv)
    try:
        review = args.judgements.read_bytes() if args.judgements else None
        path = run(source_bytes(args.input), args.out, args.cutoff, review)
    except (UnicodeError, ValueError, OSError, csv.Error, URLError) as exc:
        print(f"Paid factor review stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Paid factor review: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
