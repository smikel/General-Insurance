"""Paired Wisconsin buildings-and-contents loss-cost benchmark with a 2011 test."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import sys

from .property_benchmark import csv_bytes


DEVELOPMENT = {2006: 1162, 2007: 1147, 2008: 1134, 2009: 1117, 2010: 1117}
HOLDOUT = {2011: 1098}
SOURCES = {
    "fit": ("data", 179126, "8e34172d401f0fa5ced66f5f62e609cebfe03fb587be1ae1de5f9e92ee351e8d",
            "https://drive.google.com/file/d/1NiKookB452_-hpqYkyGddU6eA_iyOUlc/view?usp=sharing"),
    "holdout": ("dataout", 45316, "911ca59583ca69c3e7abebf2f9dc74effbb1e9cf42321deda227195fd7b6e491",
                "https://drive.google.com/file/d/17jBqXm_SXnW1NVeA2teprThygSE7ud0L/view?usp=sharing"),
}
ENTITIES = ("City", "County", "Misc", "School", "Town", "Village")
CODES = tuple("Type" + name for name in ENTITIES)
FIELDS = ("PolicyNum", "Year", "CoverageBC", "lnDeductBC", *CODES, "ClaimBC", "FreqBC", "yAvgBC")
PRIOR_COVERAGE_M = 1000.0
MIN_POLICIES, MIN_POSITIVE = 20, 5


@dataclass(frozen=True)
class Record:
    policy: int
    year: int
    coverage_m: float
    deductible_band: str
    entity: str
    loss: float

    @property
    def group(self):
        return self.entity, self.deductible_band


def deductible_band(log_deductible):
    if not 0 < log_deductible <= math.log(10_000_000):
        raise ValueError("Invalid original deductible on positive coverage")
    dollars = math.exp(log_deductible)
    if not math.isclose(dollars, round(dollars), rel_tol=0, abs_tol=1e-5):
        raise ValueError("Unexpected deductible unit")
    if round(dollars) < 1000:
        return "under_1000"
    if round(dollars) < 5000:
        return "1000_to_4999"
    return "5000_or_more"


def parse(frame, expected):
    if not set(FIELDS).issubset(frame.columns) or not frame.columns.is_unique:
        raise ValueError("Unexpected RData field layout")
    seen, source_counts, eligible_counts = set(), Counter(), Counter()
    records = []
    for row in frame[list(FIELDS)].itertuples(index=False, name=None):
        policy, year, covered_m, deduct, *other = row
        codes, (loss, count, average) = other[:-3], other[-3:]
        if not all(math.isfinite(x) for x in row):
            raise ValueError("Nonfinite value in published input")
        if policy <= 0 or int(policy) != policy or year not in expected or (policy, year) in seen:
            raise ValueError("Unexpected or duplicate policy-year")
        if any(x not in (0, 1) for x in codes) or sum(codes) != 1:
            raise ValueError("Expected one entity type")
        if min(covered_m, loss, count, average) < 0 or int(count) != count:
            raise ValueError("Negative coverage/claims or fractional frequency")
        if not math.isclose(loss, count * average, abs_tol=0.01) or bool(count) != bool(loss):
            raise ValueError("Claim dollars, frequency and average do not reconcile")
        seen.add((policy, year))
        source_counts[int(year)] += 1
        if covered_m == 0:
            if loss != 0:
                raise ValueError("Positive claims without buildings-and-contents coverage")
            continue
        records.append(Record(int(policy), int(year), covered_m, deductible_band(deduct),
                              ENTITIES[codes.index(1)], loss))
        eligible_counts[int(year)] += 1
    if source_counts != expected or set(eligible_counts) != set(expected):
        raise ValueError("Unexpected calendar-year reconciliation")
    return sorted(records, key=lambda r: (r.year, r.policy)), source_counts


def load(path, role):
    obj_name, size, sha256, _ = SOURCES[role]
    with path.open("rb") as stream:
        blob = stream.read(size + 1)
    if len(blob) != size or hashlib.sha256(blob).hexdigest() != sha256:
        raise ValueError(f"Not the pinned {role} RData release")
    try:
        import pyreadr
    except ImportError as exc:
        raise ValueError("Install pyreadr==0.5.4 before reading the RData benchmark") from exc
    # pyreadr requires a path: parse the verified bytes, not a second read of the source.
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        copy = Path(tmp) / "source.RData"
        copy.write_bytes(blob)
        frames = pyreadr.read_r(str(copy))
    if list(frames) != [obj_name]:
        raise ValueError(f"Unexpected {role} RData object")
    return parse(frames[obj_name], DEVELOPMENT if role == "fit" else HOLDOUT)


def support(rows):
    return len(rows) >= MIN_POLICIES and sum(r.loss > 0 for r in rows) >= MIN_POSITIVE


def fit(train):
    if {r.year for r in train} != set(DEVELOPMENT) or not support(train):
        raise ValueError("Expected supported development only; refusing to fit with test data")
    amount = math.fsum(r.loss for r in train)
    portfolio = amount / math.fsum(r.coverage_m for r in train)
    groups = defaultdict(list)
    for r in train:
        groups[r.group].append(r)
    rates, audit = {}, []
    for key, rows in sorted(groups.items()):
        volume = math.fsum(r.coverage_m for r in rows)
        losses = math.fsum(r.loss for r in rows)
        rates[key] = (losses + PRIOR_COVERAGE_M * portfolio) / (volume + PRIOR_COVERAGE_M)
        audit.append({
            "entity": key[0], "deductible_usd_band": key[1], "fit_policy_years": len(rows),
            "fit_positive_loss_rows": sum(r.loss > 0 for r in rows), "fit_coverage_usd_m": volume,
            "credibility_weight": volume / (volume + PRIOR_COVERAGE_M), "raw_prior_blend_rate": rates[key],
        })
    raw_total = math.fsum(r.coverage_m * rates[r.group] for r in train)
    if raw_total <= 0:
        raise ValueError("No positive loss support during development")
    normalizer = amount / raw_total
    for row in audit:
        row["normalized_rate"] = row["raw_prior_blend_rate"] * normalizer
        row["factor_vs_pooled"] = row["normalized_rate"] / portfolio
    return portfolio, {k: r * normalizer for k, r in rates.items()}, audit, normalizer


def unit_deviance(actual, pred):
    # Unit Tweedie deviance for p=1.5, including the exact limit at zero actual.
    return 4 * (math.sqrt(actual) - math.sqrt(pred)) ** 2 / math.sqrt(pred)


def compare(rows, base, rates, *, supported=True):
    volume = math.fsum(r.coverage_m for r in rows)
    actual = math.fsum(r.loss for r in rows)
    result = {
        "policy_years": len(rows), "positive_loss_rows": sum(r.loss > 0 for r in rows),
        "insured_value_usd_m": volume, "actual_loss_usd": actual,
        "calibration_status": "reported" if supported else "thin_or_unseen",
    }
    for name, rate in (("pooled", lambda r: base), ("credibility", lambda r: rates.get(r.group, base))):
        forecast = math.fsum(r.coverage_m * rate(r) for r in rows) if supported else None
        result[name + "_predicted_loss_usd"] = forecast
        result[name + "_actual_to_expected"] = actual / forecast if forecast else None
        result[name + "_bias_pct"] = (forecast / actual - 1) * 100 if forecast and actual else None
        result[name + "_tweedie_mean_deviance"] = (
            math.fsum(r.coverage_m * unit_deviance(r.loss / r.coverage_m, rate(r)) for r in rows) / volume
            if supported and volume else None
        )
    return result


def holdout_report(train, test, model):
    if {r.year for r in test} != set(HOLDOUT) or not support(test):
        raise ValueError("Expected supported 2011 holdout rows only")
    base, rates, fit_audit, normalizer = model
    overall = compare(test, base, rates)
    largest = max(test, key=lambda r: r.loss)
    sensitivity = compare([r for r in test if r != largest], base, rates)
    earlier_ids = {r.policy for r in train}
    groups = defaultdict(list)
    train_group_sizes = defaultdict(list)
    for r in train:
        train_group_sizes[r.group].append(r)
    for r in test:
        cohort = "previously_observed" if r.policy in earlier_ids else "not_previously_observed"
        for family, level in (
            ("entity", r.entity), ("deductible_band", r.deductible_band),
            ("entity_deductible_cell", "/".join(r.group)), ("observed_policy_history", cohort),
        ):
            groups[family, level].append(r)
    calibration = [
        {"dimension": family, "level": level, **compare(
            rows, base, rates,
            supported=support(rows) and (
                family != "entity_deductible_cell" or support(train_group_sizes[rows[0].group])
            ),
        )}
        for (family, level), rows in sorted(groups.items())
    ]
    return {
        "holdout": overall,
        "excluded_largest_policy_year_sensitivity_only": sensitivity,
        "largest_policy_year_loss_share_pct": 100 * largest.loss / overall["actual_loss_usd"],
        "training_normalization_factor": normalizer,
        "unseen_cell_fallback_rows": sum(r.group not in rates for r in test),
        "passes_both_comparisons_on_2011": (
            overall["credibility_tweedie_mean_deviance"] < overall["pooled_tweedie_mean_deviance"]
            and abs(overall["credibility_bias_pct"]) < abs(overall["pooled_bias_pct"])
        ),
        "fit_audit": fit_audit,
        "calibration": calibration,
    }


def publish(out, train, test, model, fit_counts, test_counts):
    result = holdout_report(train, test, model)
    eligibility = [
        {"year": year, "role": role, "source_rows": total, "eligible_positive_coverage_rows": count,
         "excluded_zero_coverage_rows": total - count}
        for role, counts, records in (("fit", fit_counts, train), ("holdout", test_counts, test))
        for year, total in sorted(counts.items())
        for count in [sum(r.year == year for r in records)]
    ]
    output = {
        "eligibility.csv": csv_bytes(eligibility),
        "holdout_calibration.csv": csv_bytes(result.pop("calibration")),
        "training_cells.csv": csv_bytes(result.pop("fit_audit")),
    }
    result.update({
        "version": 1, "fit_years": list(DEVELOPMENT), "test_year": 2011,
        "sources": {
            role: {"original_object": obj, "bytes": size, "sha256": digest, "publisher_url": url}
            for role, (obj, size, digest, url) in SOURCES.items()
        },
        "target": "published annual buildings-and-contents ClaimBC, nominal USD under original observed terms",
        "coverage": "raw CoverageBC, recorded insured value in millions of USD; no time exposure",
        "model": "fixed entity x original deductible cells with portfolio prior, fit-total normalization",
        "prior_coverage_usd_m": PRIOR_COVERAGE_M,
        "selection": "no tuning, no model choice or treatment change from the 2011 holdout",
        "score": "insured-value weighted mean Tweedie unit deviance on USD loss per USD 1m cover, p=1.5; lower is better",
        "qualification": "one historical test; no causal deduction, prospective validation, transfer or Kaggle claim",
        "files_sha256": {n: hashlib.sha256(b).hexdigest() for n, b in output.items()},
    })
    output["result.json"] = (json.dumps(result, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()
    out.mkdir(parents=True, exist_ok=False)
    for name, data in output.items():
        with (out / name).open("xb") as stream:
            stream.write(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, required=True, help="Official author in-sample data.RData")
    parser.add_argument("--holdout", type=Path, required=True, help="Official author out-of-sample dataout.RData")
    parser.add_argument("--out", type=Path, required=True, help="New local directory")
    args = parser.parse_args(argv)
    try:
        if args.out.exists():
            raise ValueError("Output directory already exists")
        train, fit_counts = load(args.train, "fit")
        model = fit(train)
        test, test_counts = load(args.holdout, "holdout")
        publish(args.out, train, test, model, fit_counts, test_counts)
    except ValueError as exc:
        print(f"Property 2011 benchmark: {exc}", file=sys.stderr)
        return 2
    except OSError:
        print("Property 2011 benchmark: local file operation failed; incomplete runs lack result.json",
              file=sys.stderr)
        return 2
    print("Paired 2011 benchmark written; see result.json and holdout_calibration.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
