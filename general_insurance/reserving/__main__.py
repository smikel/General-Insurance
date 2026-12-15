"""Run the pinned Commercial Auto reserving baseline or rolling benchmark."""
import argparse
import csv
import hashlib
import io
import json
import math
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from .core import (AS_OF, RELEASE, SHA, SOURCE_UNIT, URL, digest, fit, freeze, matched_metrics,
                   parse, score_backtest)
from .judgement import JUDGEMENT, overlays, selection
from .rolling import BOOTSTRAP_DRAWS, CUTOFFS, ENDPOINT, rolling_fold
from .pce import ACCOUNTING, PCE_METHOD, SCHEDULE_P, SOURCE_BASIS

SCHEMA = "gi-reserving-research-v1"
DRIVER_EVIDENCE = [
    {"driver": "eligibility and paid/reported observed development", "hypothesis":
     "Stable observed age-to-age emergence projects short-run development",

     "held_out_evidence": "matched_metrics.csv; paid cash and reported emergence are separate",
     "ablation_or_sensitivity": "paired CL and BF; no independent calendar or case-mix ablation",
     "reliance_decision": "finite-horizon predictive benchmark only; no causal or regime claim"},
    {"driver": "peer mature expected loss ratio", "hypothesis":
     "Pre-cutoff exposure and peer mature loss can stabilize sparse immature indications",
     "held_out_evidence": "matched_metrics.csv on cohorts with both CL and BF",
     "ablation_or_sensitivity": "volume-weighted CL comparison on exactly the same target and rows",
     "reliance_decision": "prediction comparison; prior is not an independent causal driver"},
    {"driver": "calendar effects and claims inflation", "hypothesis":
     "A diagonal shock can change loss emergence across multiple origins",
     "held_out_evidence": "not estimated from this single benchmark vintage",
     "ablation_or_sensitivity": "direct calendar model and regime-sensitivity checks not implemented",
     "reliance_decision": "not supported; investigate before relying on this as a driver"},
    {"driver": "tail beyond lag 10", "hypothesis":
     "Slow-paid claims may still have post-benchmark losses",
     "held_out_evidence": "no observations beyond age 10 in source",
     "ablation_or_sensitivity": "baseline-to-judgement bridge only; not calibrated",
     "reliance_decision": "judgement scenario only, not evidence of ultimate loss"},
]


def csv_bytes(rows, fields=None):
    fields = tuple(fields or (tuple(rows[0]) if rows else ()))
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow({k: "'" + v if isinstance(v, str) and v[:1] in {"=", "+", "-", "@"} else v
                         for k, v in row.items()})
    return stream.getvalue().encode("utf-8-sig")


def json_bytes(obj):
    return (json.dumps(obj, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def source_bytes(path):
    if path:
        raw = path.read_bytes()
    else:
        with urlopen(URL, timeout=35) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("CAS download exceeded the research dataset size ceiling")
    if digest(raw) != SHA:
        raise ValueError("CAS source SHA-256 mismatch. Use the pinned Commercial Auto release, not a revised or resaved CSV")
    return raw


def baseline_outputs(raw, code_revision):
    if digest(raw) != SHA:
        raise ValueError("Unrecognized Commercial Auto source bytes")
    train, holdout, population = freeze(parse(raw))
    indications, options, priors, exceptions, recs = fit(train)
    held = score_backtest(indications, holdout)
    metrics = matched_metrics(held)
    if not indications or not metrics:
        raise ValueError("No model indications or comparable held-out rows")
    geometrical = [r for r in population if r["complete_rectangle"]]
    manifest = {"schema": SCHEMA, "code_revision": code_revision, "release": RELEASE, "source_uri": URL,
                "source_sha256": digest(raw), "source_bytes": len(raw), "as_of": AS_OF,
                "basis": "cumulative, net of reinsurance, losses and allocated expense",
                "unit": SOURCE_UNIT, "max_observed_development_lag": 10, "post_lag_10_validated": False,
                "split": "training calendar <= 2007; scoring calendar > 2007; complete origin-lag squares required",
                "population_audit_note": "Complete-square filter uses source row presence only; not an as-reported prospective population.",
                "count_entities": len(population), "count_complete_entities": len(geometrical),
                "count_incomplete_entities": len(population) - len(geometrical),
                "count_raw_fit_cells": sum(r["fit_cells"] for r in population),
                "count_raw_withheld_cells": sum(r["holdout_cells"] for r in population),
                "count_eligible_fit_cells": sum(r["fit_cells"] for r in geometrical),
                "count_eligible_withheld_cells": sum(r["holdout_cells"] for r in geometrical),
                "count_indications": len(indications), "count_withheld_predictions": len(held),
                "count_method_exclusions": len(exceptions),
                "prior": "peer-only 1998 origin age-10 cumulative loss / net earned premium, computed separately for paid and reported, available in 2007, held-out group and future cells excluded",
                "matched_metrics": "same entity/origin/target; WAPE denominator = sum absolute actual; signed bias = projected minus actual",
                "tiers_or_causal_assertions": "none; no Kaggle comparable benchmark"}
    baseline = {
        "run_manifest.json": json_bytes(manifest),
        "population.csv": csv_bytes(population),
        "origin_reconciliation.csv": csv_bytes(recs),
        "factor_diagnostics.csv": csv_bytes(options),
        "peer_priors.csv": csv_bytes(priors),
        "method_exclusions.csv": csv_bytes(exceptions, ("entity", "origin", "model", "reason")),
        "baseline_indications.csv": csv_bytes(selection(indications, {})),
        "holdout_predictions.csv": csv_bytes(held),
        "matched_metrics.csv": csv_bytes(metrics),
        "driver_evidence.csv": csv_bytes(DRIVER_EVIDENCE),
        "judgement_template.csv": csv_bytes([], JUDGEMENT),
        "REPORT.md": ("# Reserving benchmark\n\n"
                      f"Pinned {RELEASE}; valuation {AS_OF}. {len(train)} complete entity grids; "
                      f"{len(population) - len(train)} incomplete grids excluded. "
                      f"{len(indications)} reported indications before common-cohort scoring.\n\n"
                      "Age 10 is a fixed maturity, not true ultimate. Distinguish paid cash, "
                      "reported emergence, and age-10 cash proxies. Review matched_metrics.csv and "
                      "method_exclusions.csv together. No discounting, capital requirements or "
                      "production selection is implied.\n").encode(),
    }
    return indications, baseline


def immutable_write(target, outputs):
    if target.exists():
        if not target.is_dir() or {p.name for p in target.iterdir()} != set(outputs):
            raise ValueError(f"Immutable run folder has unexpected entries: {target.name}")
        if any((target / name).read_bytes() != content for name, content in outputs.items()):
            raise ValueError(f"Immutable output mismatch; no files overwritten: {target.name}")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=".pending-", dir=target.parent))
    try:
        for name, content in sorted(outputs.items()):
            (temp / name).write_bytes(content)
        temp.rename(target)
    finally:
        if temp.exists():
            shutil.rmtree(temp)


def run_rolling(raw, out, revision):
    if digest(raw) != SHA:
        raise ValueError("Unrecognized Commercial Auto source bytes")
    grouped = parse(raw)
    tables = {}
    for cutoff in CUTOFFS:
        fold = rolling_fold(grouped, cutoff, enable_pce=True)
        for key, rows in fold.items():
            tables.setdefault(key, []).extend(dict(cutoff=f"{cutoff}-12-31", **row) for row in rows)
    if not all(any(row["cutoff"] == f"{year}-12-31" for row in tables["matched_metrics"])
               for year in CUTOFFS):
        raise ValueError("At least one rolling cutoff had no comparable held-out rows")
    manifest = {
        "schema": "gi-reserving-rolling-v2", "code_revision": revision, "release": RELEASE,
        "source_uri": URL, "source_sha256": digest(raw), "source_bytes": len(raw), "unit": SOURCE_UNIT,
        "cutoffs": [f"{y}-12-31" for y in CUTOFFS], "endpoint_lag": ENDPOINT, "bootstrap_draws": BOOTSTRAP_DRAWS,
        "basis": "cumulative, net of reinsurance, losses and allocated expense",
        "fit_mask": "calendar <= cutoff; fit inclusion requires complete visible triangle only",
        "score_mask": "calendar > cutoff; missing targets audited, never zero-filled",
        "prior": "all visible age-7 peer cumulative loss divided by positive net earned premium, leave one entity out",
        "compared_units": "same entity, origin, cutoff and target; folds not pooled or treated as independent",
        "uncertainty": "paired entity resampling, fixed models within each fold; conditional sensitivity, not process or reserve intervals",
        "pce": {"mode": "nominal finite-horizon payment proxy, no inflation, discount or additional unreported allowance",
                "source_accounting_basis": SOURCE_BASIS,
                "accounting_definition": ACCOUNTING, "source_field_definitions": SCHEDULE_P,
                "method_reference": PCE_METHOD,
                "selection": "pooled opening-case-weighted factors, leave-one-entity-out, at least two eligible peers",
                "eligibility": "positive opening case, nonnegative closing case for factor pairs, signed paid movements retained; no clipping"},
        "use_limit": "single retrospective data release; not an as-reported vintage, Kaggle entry or estimate of true ultimate",
    }
    empty_fields = {
        "method_exclusions": ("cutoff", "entity", "origin", "model", "reason"),
        "target_exclusions": ("cutoff", "entity", "origin", "lag_at_cutoff", "model", "target", "reason")
    }
    outputs = {name + ".csv": csv_bytes(rows, empty_fields.get(name)) for name, rows in tables.items()}
    outputs["run_manifest.json"] = json_bytes(manifest)
    outputs["REPORT.md"] = (
        "# Rolling reserving benchmark\n\n"
        "Compare CL and BF across four cutoffs; add PCE to common paid targets only. "
        "Age 7 is a finite proxy; next-year results cover only origins immature at age 7. "
        "Failures to fit and missing outcomes are separate. Use the paired sensitivity table to compare "
        "the methods without averaging across overlapping folds. No judgement overlay was scored.\n"
    ).encode()
    target = out / "rolling" / digest(outputs["run_manifest.json"])
    immutable_write(target, outputs)
    return target


def args_for(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Local unchanged CAS Commercial Auto CSV; omit to download")
    parser.add_argument("--as-of", choices=[AS_OF], default=AS_OF)
    parser.add_argument("--out", type=Path, required=True, help="Folder for immutable baseline and selection runs")
    parser.add_argument("--rolling", action="store_true",
                        help="Compare 2004–2007 cutoffs at fixed age 7; no selection overlay")
    parser.add_argument("--judgements", type=Path, help="Optional local CSV using the generated template")
    args = parser.parse_args(argv)
    if args.rolling and args.judgements:
        parser.error("--rolling scores an unaltered research benchmark; omit --judgements")
    return args


def code_digest():
    package = Path(__file__).parent
    sha = hashlib.sha256()
    for name in ("__main__.py", "core.py", "judgement.py", "rolling.py", "pce.py"):
        sha.update(name.encode())
        sha.update((package / name).read_bytes())
    return sha.hexdigest()


def run(args, revision=None):
    raw = source_bytes(args.input)
    indications, baseline = baseline_outputs(raw, revision or code_digest())
    judgements = args.judgements.read_bytes() if args.judgements else None
    checks, active = overlays(judgements, indications, as_of=args.as_of)
    base_id = digest(baseline["run_manifest.json"])
    base = args.out / "baselines" / base_id
    selected_path = None
    if judgements is not None:
        bridge = selection(indications, active)
        fields = ("csv_line", *JUDGEMENT, "matching_indications", "applied", "interpretation")
        selection_manifest = json_bytes({"baseline_id": base_id, "judgement_sha256": digest(judgements),
                                         "applied_indications": len(active), "as_of": args.as_of,
                                         "basis": "local review only; baseline metric outputs unchanged",
                                         "bridge_attribution": "ELR applied first; tail impact includes their interaction"})
        selected_outputs = {
            "selection_manifest.json": selection_manifest,
            "judgement_review.csv": csv_bytes(checks, fields),
            "selection_bridge.csv": csv_bytes(bridge),
            "selection_totals_by_model.csv": csv_bytes([{
                "model": model, "rows": len(rows),
                **{field: math.fsum(row[field] for row in rows) for field in
                   ("age10_baseline_unpaid", "elr_impact", "tail_impact_including_interaction",
                    "total_impact", "selected_unpaid")}
            } for model in sorted({row["model"] for row in bridge})
              for rows in ([row for row in bridge if row["model"] == model],)]),
            "REPORT.md": ("# Local reserving selection\n\n"
                          "Starting estimates and held-out metrics remain in the immutable baseline. "
                          "Proposed judgements are not applied. Accepted entries change only the listed "
                          "scope and do not represent production approval. Tail movement is a scenario "
                          "beyond the observed benchmark maturity.\n").encode(),
        }
        selected_path = args.out / "selections" / digest(selection_manifest)
    immutable_write(base, baseline)
    if selected_path is not None:
        immutable_write(selected_path, selected_outputs)
    return base, selected_path


def main(argv=None):
    args = args_for(argv)
    try:
        if args.rolling:
            rolling = run_rolling(source_bytes(args.input), args.out, code_digest())
            print(f"Rolling benchmark: {rolling}")
            return 0
        base, selected = run(args)
    except (ValueError, OSError, URLError, csv.Error) as exc:
        print(f"Reserving benchmark stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Baseline: {base}")
    if selected:
        print(f"Selection: {selected}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
