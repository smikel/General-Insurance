"""Command line for the public French motor research pilot."""
import argparse
from dataclasses import asdict
import csv
import hashlib
import importlib.metadata
import io
import json
import math
from pathlib import Path
import sys
from urllib.error import URLError

from threadpoolctl import threadpool_limits

from .data import FREQ, FREQ_COLUMNS, SEV, SEV_COLUMNS, coverage, parse_arff, partitions, read_source, reconcile
from .frequency_audit import BOOTSTRAP_REPEATS, audit_frequency
from .model import ALPHA, POWER, evaluate, split_counts
from .scenario import FIELDS, bridge, validate


VERSION = "retail-v1.0"
FREQUENCY_AUDIT_VERSION = "retail-frequency-audit-v1.0"
SPLIT_RULE = "BLAKE2b seed:policy_id % 100; 0-59 train, 60-79 development, 80-99 final"
SPLIT_COLUMNS = ("split", "policies", "exposure", "reported_claims", "paired_policies", "paired_exposure")
FILES = ("numpy", "pandas", "scipy", "scikit-learn", "threadpoolctl")
BRIDGE_COLUMNS = (
    "scope", "policies", "exposure", "actual_amount", "baseline_amount", "baseline_rate",
    "trend_proportion", "trend_impact", "trended_amount", "credibility_weight", "complement_rate",
    "credibility_impact", "selected_amount", "selected_rate", "bridge_residual",
)
INDICATION_COLUMNS = ("scope", "policies", "exposure", "actual_amount", "baseline_amount")


def json_bytes(obj):
    return (json.dumps(obj, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def excel_cell(value):
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def csv_bytes(rows, columns=None):
    stream = io.StringIO(newline="")
    cols = columns or (tuple(rows[0]) if rows else ())
    if not cols:
        raise ValueError("Empty CSV needs a column contract")
    writer = csv.DictWriter(stream, fieldnames=cols, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows({k: excel_cell(v) for k, v in row.items()} for row in rows)
    return stream.getvalue().encode("utf-8-sig")


def csv_records(bytes_data, columns):
    stream = io.StringIO(bytes_data.decode("utf-8-sig"), newline="")
    reader = csv.DictReader(stream)
    if reader.fieldnames != list(columns):
        raise ValueError("CSV columns or order do not match the provided template")
    return list(reader)


def build_outputs(freq, sev, seed):
    joined, reconciliation = reconcile(freq, sev)
    with threadpool_limits(limits=1):
        reports = evaluate(joined, seed)
    output = {
        "join_audit.csv": csv_bytes(reconciliation),
        "coverage.csv": csv_bytes(coverage(joined)),
        "splits.csv": csv_bytes(reports["splits"]),
        "metrics.csv": csv_bytes(reports["metrics"]),
        "calibration.csv": csv_bytes(reports["calibration"]),
        "holdout_comparison.csv": csv_bytes(reports["comparison"]),
        "drivers.csv": csv_bytes(reports["drivers"]),
        "driver_slices.csv": csv_bytes(reports["driver_slices"]),
        "indication_by_region.csv": csv_bytes(reports["indication"], INDICATION_COLUMNS),
        "judgement_template.csv": csv_bytes([], FIELDS),
    }
    summary = {
        "kind": "retail_public_baseline",
        "version": VERSION,
        "fitted": True,
        "dataset_inputs": [dict(**asdict(s), version=1, license="CC0", format="ARFF") for s in (FREQ, SEV)],
        "seed": seed,
        "split": SPLIT_RULE,
        "model_parameters": {"alpha": ALPHA, "evaluation_tweedie_power": POWER},
        "unit": "source claim amount and recorded exposure; no valuation date",
        "fitting_runtime": {name: importlib.metadata.version(name) for name in FILES},
        "artifacts": {name: sha(content) for name, content in sorted(output.items())},
        "limitations": ["Policy-ID grouped and non-temporal; no household or vehicle grouping.",
                        "Paired pure premium is selected and cannot represent complete portfolio losses.",
                        "Policy bootstrap is conditional on fitted models; no temporal/geographic inference.",
                        "No demand estimate, causality claim, regulatory review or Kaggle scoring."],
    }
    summary["baseline_id"] = sha(json_bytes(summary))
    output["manifest.json"] = json_bytes(summary)
    output["README.txt"] = (
        "French motor third-party liability public research pilot. No chronology or UK/Australian rate implication.\r\n"
        "Read join_audit.csv and coverage.csv first. Frequency includes valid recorded frequency rows; the pure premium\r\n"
        "and severity results cover only the reconciled cohort. See metrics.csv for weighted results, holdout_comparison.csv\r\n"
        "for uncertainty against the constant floor, drivers.csv for fixed feature ablations, and calibration.csv for A/E.\r\n"
        "Amounts are in source monetary units. The indicated claim costs are not customer premiums. No Kaggle ranking.\r\n"
        "Create a separate scenario with the supplied judgement template; do not edit this baseline.\r\n"
    ).encode("utf-8")
    return output


def baseline_frequency_seed(manifest, split_data):
    if (not isinstance(manifest, dict) or not isinstance(manifest.get("artifacts"), dict)
            or not isinstance(manifest.get("model_parameters"), dict)):
        raise ValueError("Expected a complete retail baseline manifest")
    summary = dict(manifest)
    baseline_id = summary.pop("baseline_id", None)
    if (summary.get("kind") != "retail_public_baseline" or summary.get("version") != VERSION
            or not baseline_id or sha(json_bytes(summary)) != baseline_id
            or summary.get("artifacts", {}).get("splits.csv") != sha(split_data)):
        raise ValueError("Baseline manifest/split checksum or version mismatch")
    inputs = [dict(**asdict(src), version=1, license="CC0", format="ARFF") for src in (FREQ, SEV)]
    seed = summary.get("seed")
    if (summary.get("dataset_inputs") != inputs or summary.get("split") != SPLIT_RULE
            or summary.get("model_parameters", {}).get("alpha") != ALPHA
            or type(seed) is not int or not 0 <= seed < 2**32):
        raise ValueError("Baseline source, split or estimator contract mismatch")
    return baseline_id, seed


def verify_recomputed_splits(split_data, observed):
    stored = csv_records(split_data, SPLIT_COLUMNS)
    if len(stored) != len(observed):
        raise ValueError("Recomputed policy split count differs from the baseline")
    for row, expected in zip(stored, observed):
        for col in SPLIT_COLUMNS:
            same = math.isclose(float(row[col]), expected[col], rel_tol=1e-12, abs_tol=1e-10) if (
                col in {"exposure", "paired_exposure"}
            ) else row[col] == str(expected[col])
            if not same:
                raise ValueError(f"Recomputed policy splits differ from the baseline ({col})")


def frequency_audit_outputs(freq, sev, manifest, split_data):
    baseline_id, seed = baseline_frequency_seed(manifest, split_data)
    joined, _ = reconcile(freq, sev)
    frames = partitions(joined, seed)
    verify_recomputed_splits(split_data, split_counts(frames))
    with threadpool_limits(limits=1):
        drivers, regions, selection = audit_frequency(frames, seed)
    outputs = {
        "frequency_drivers.csv": csv_bytes(drivers),
        "frequency_region_slices.csv": csv_bytes(regions),
        "frequency_selection.csv": csv_bytes(selection),
        "README.txt": (
            "French motor claim-frequency driver audit; no claim amounts or policy identifiers exported.\r\n"
            "Read frequency_drivers.csv first. Positive gain is dropped-family minus full model Poisson deviance\r\n"
            "on the same final policies and exposure within the stated cohort. Both fits use only that cohort's\r\n"
            "training split and fixed regularisation. The cohorts overlap but differ in positive-count selection.\r\n"
            "Do not compare their raw deviances or interpret the gain difference as the effect of missing amounts.\r\n"
            "Intervals resample final policies with fits fixed; they give no time/geography/model-selection assurance.\r\n"
            "The driver-history family is joint (age and bonus-malus); no individual-variable or causal conclusion.\r\n"
            "Region rows are slices of already held-out policies, not out-of-region validation.\r\n"
            "Frequency selection rows show broad, retained, and excluded counts and exposures. Each dimension is a\r\n"
            "separate view; do not add portfolio, marginal, and joint bands. Blank shares have zero denominators.\r\n"
            "The existing baseline and judgement files are unchanged. No rate or Kaggle result is inferred.\r\n"
        ).encode("utf-8"),
    }
    audit = {
        "kind": "retail_frequency_driver_audit",
        "version": FREQUENCY_AUDIT_VERSION,
        "baseline_id": baseline_id,
        "baseline_splits_sha256": sha(split_data),
        "seed": seed,
        "split": SPLIT_RULE,
        "model": {"name": "Poisson exposure-weighted fixed GLM", "alpha": ALPHA},
        "bootstrap_repeats": BOOTSTRAP_REPEATS,
        "interval_scope": "Fixed-model paired policy bootstrap; no time/geography/model-selection inference",
        "fitting_runtime": {name: importlib.metadata.version(name) for name in FILES},
        "artifacts": {name: sha(content) for name, content in sorted(outputs.items())},
    }
    audit["audit_id"] = sha(json_bytes(audit))
    outputs["manifest.json"] = json_bytes(audit)
    return outputs


def scenario_outputs(manifest, indication, scenario_bytes, valuation, cutoff):
    copied = dict(manifest)
    baseline_id = copied.pop("baseline_id", None)
    if (copied.get("kind") != "retail_public_baseline" or not baseline_id
            or sha(json_bytes(copied)) != baseline_id
            or copied.get("artifacts", {}).get("indication_by_region.csv") != sha(indication)):
        raise ValueError("Baseline manifest/indication checksum mismatch")
    rows = csv_records(indication, INDICATION_COLUMNS)
    scopes = [r["scope"] for r in rows]
    if not scopes or "ALL" in scopes or len(set(scopes)) != len(scopes):
        raise ValueError("Baseline region scopes are empty or duplicate")
    adjustments, audit = validate(csv_records(scenario_bytes, FIELDS), scopes, valuation, cutoff)
    output = {
        "judgement_review.csv": csv_bytes(audit, ("source_csv_line", *FIELDS, "applied", "interpretation")),
        "judgement_bridge.csv": csv_bytes(bridge(rows, adjustments), BRIDGE_COLUMNS),
    }
    summary = {
        "kind": "retail_judgement_sensitivity_only",
        "version": VERSION,
        "baseline_id": baseline_id,
        "assumption_sha256": sha(scenario_bytes),
        "valuation": valuation,
        "cutoff": cutoff,
        "selection_status": "approved_sensitivity" if adjustments else "no_approved_adjustment",
        "approved_adjustments": len(adjustments),
        "artifacts": {k: sha(v) for k, v in sorted(output.items())},
    }
    summary["scenario_id"] = sha(json_bytes(summary))
    output["manifest.json"] = json_bytes(summary)
    output["README.txt"] = (
        "Sensitivity only. No model refit and no inferred trend from undated public training data.\r\n"
        "Review status applies to adjustments, not market, regulatory or production approval.\r\n"
        "Portfolio rates are total amount divided by the same total exposure, not averages of regional rates.\r\n"
    ).encode("utf-8")
    return output


def write_outputs(destination, outputs):
    # Reserve a new directory, never overwrite a prior run. Manifest is written last.
    destination.mkdir(parents=True, exist_ok=False)
    order = [k for k in outputs if k != "manifest.json"] + ["manifest.json"]
    for filename in order:
        with (destination / filename).open("xb") as f:
            f.write(outputs[filename])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Public French motor underwriting pricing research")
    commands = parser.add_subparsers(dest="command", required=True)
    bench = commands.add_parser("benchmark", help="fit and write a new immutable public baseline")
    bench.add_argument("--data-dir", required=True, type=Path)
    bench.add_argument("--output-dir", required=True, type=Path)
    bench.add_argument("--download", action="store_true", help="opt in to OpenML HTTPS downloads if pinned files are absent")
    bench.add_argument("--seed", type=int, default=20261215)
    audit = commands.add_parser("frequency-audit", help="audit family gains within broad and paired count cohorts")
    audit.add_argument("--baseline-dir", required=True, type=Path)
    audit.add_argument("--data-dir", required=True, type=Path)
    audit.add_argument("--output-dir", required=True, type=Path)
    audit.add_argument("--download", action="store_true", help="opt in to OpenML HTTPS downloads if pinned files are absent")
    judge = commands.add_parser("scenario", help="apply a reviewed local judgement CSV without refitting")
    judge.add_argument("--baseline-dir", required=True, type=Path)
    judge.add_argument("--assumptions", required=True, type=Path)
    judge.add_argument("--output-dir", required=True, type=Path)
    judge.add_argument("--valuation", required=True)
    judge.add_argument("--cutoff", required=True)
    args = parser.parse_args(argv)
    try:
        if args.output_dir.exists():
            raise ValueError("Output folder already exists; use a new folder to preserve the original run")
        if args.command == "benchmark":
            if args.seed < 0 or args.seed >= 2**32:
                raise ValueError("Seed must be from 0 to 2**32−1")
            f = parse_arff(read_source(args.data_dir, FREQ, args.download), FREQ_COLUMNS)
            s = parse_arff(read_source(args.data_dir, SEV, args.download), SEV_COLUMNS)
            outputs = build_outputs(f, s, args.seed)
        elif args.command == "frequency-audit":
            manifest = json.loads((args.baseline_dir / "manifest.json").read_bytes())
            split_data = (args.baseline_dir / "splits.csv").read_bytes()
            baseline_frequency_seed(manifest, split_data)
            f = parse_arff(read_source(args.data_dir, FREQ, args.download), FREQ_COLUMNS)
            s = parse_arff(read_source(args.data_dir, SEV, args.download), SEV_COLUMNS)
            outputs = frequency_audit_outputs(f, s, manifest, split_data)
        else:
            manifest = json.loads((args.baseline_dir / "manifest.json").read_bytes())
            indication = (args.baseline_dir / "indication_by_region.csv").read_bytes()
            outputs = scenario_outputs(manifest, indication, args.assumptions.read_bytes(), args.valuation, args.cutoff)
        write_outputs(args.output_dir, outputs)
    except URLError as error:
        code = getattr(error, "code", None)
        print(f"OpenML download failed{' (HTTP ' + str(code) + ')' if code else ''}; use verified local source files.", file=sys.stderr)
        return 2
    except (ValueError, csv.Error) as error:
        print(str(error), file=sys.stderr)
        return 2
    except OSError:
        print("I/O failed. Check permission, free space and file/folder availability; a partial run has no manifest.", file=sys.stderr)
        return 2
    print("Retail research pack written. Start with README.txt.")
    return 0
