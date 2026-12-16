"""Chronological loss-cost comparison on the published Wisconsin property sample."""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
from pathlib import Path
import re
import sys


SOURCE_URL = (
    "https://raw.githubusercontent.com/OpenActTextDev/LDA_Ed2/"
    "4675ee4390f5b9f27ec8e5522b0f3553f2f2eee7/Data/WiscPropFund.csv"
)
SOURCE_SHA256 = "36b1e151728c25bd2467582f08e51d64fd5c83533e879c81edb2602b2c594b75"
SOURCE_BYTES = 247981
EXPECTED_COUNTS = {2006: 1154, 2007: 1138, 2008: 1125, 2009: 1112, 2010: 1110}
FIELDS = (
    "PolicyNum", "Year", "Premium", "Deduct", "BCcov", "Freq", "Fire5",
    "NoClaimCredit", "EntityType", "AlarmCredit", "BCClaim",
)
DEVELOPMENT = (2006, 2007, 2008)
VALIDATION, HOLDOUT = 2009, 2010
MODELS = {
    "pooled_coverage_rate": dict.fromkeys(DEVELOPMENT, 1),
    "recency_coverage_rate": {2006: 1, 2007: 2, 2008: 4},
}
MIN_POLICIES, MIN_POSITIVE = 20, 5
ZERO = Decimal(0)
MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class PolicyYear:
    key: str
    year: int
    deductible: int
    insured_value: int
    claim_count: int
    loss: Decimal


def number(token, *, integral=False):
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:e\+[0-9]{1,2})?", token):
        raise ValueError("Invalid numeric field")
    value = Decimal(token)
    if value > 100_000_000_000 or (integral and value != value.to_integral_value()):
        raise ValueError("Invalid numeric range or unit")
    if not integral and value != value.quantize(Decimal("0.01")):
        raise ValueError("Non-cent loss")
    return int(value) if integral else value


def parse(source):
    grouped = defaultdict(list)
    seen = set()
    reader = csv.reader(io.StringIO(source.decode("utf-8-sig"), newline=""), strict=True)
    if tuple(next(reader, ())) != FIELDS:
        raise ValueError("Unexpected Wisconsin header")
    for row in reader:
        if len(row) != len(FIELDS):
            raise ValueError("Unexpected Wisconsin column count")
        key, raw_year, premium, deductible, coverage, frequency, fire, prior, entity, alarm, raw_loss = row
        year = int(raw_year) if raw_year in {str(x) for x in EXPECTED_COUNTS} else None
        if not re.fullmatch(r"[0-9]{6}", key) or year is None or (key, year) in seen:
            raise ValueError("Invalid or duplicate policy-year key")
        if fire not in {"0", "1"} or prior not in {"0", "1"}:
            raise ValueError("Invalid fire or no-claims code")
        if entity not in {"1", "2", "3", "4", "5", "6"} or alarm not in {"1", "2", "3", "4"}:
            raise ValueError("Invalid entity or alarm code")
        number(premium, integral=True)  # Validated but never a predictor.
        d = number(deductible, integral=True)
        insured = number(coverage, integral=True)
        count = number(frequency, integral=True)
        loss = number(raw_loss)
        if d <= 0 or insured <= 0:
            raise ValueError("Deductible and insured value must be positive")
        if bool(count) != bool(loss):
            raise ValueError("Zero claim count and zero reported loss disagree")
        seen.add((key, year))
        grouped[year].append(PolicyYear(key, year, d, insured, count, loss))
    if set(grouped) != set(EXPECTED_COUNTS):
        raise ValueError("One or more frozen periods absent")
    return {year: sorted(rows, key=lambda row: row.key) for year, rows in grouped.items()}


def load(path):
    with path.open("rb") as stream:
        source = stream.read(SOURCE_BYTES + 1)
    if len(source) != SOURCE_BYTES or hashlib.sha256(source).hexdigest() != SOURCE_SHA256:
        raise ValueError("Input is not the pinned Wisconsin Property Fund CSV")
    grouped = parse(source)
    if {year: len(rows) for year, rows in grouped.items()} != EXPECTED_COUNTS:
        raise ValueError("Unexpected policy-year reconciliation")
    return grouped


def summary(rows):
    return {
        "policy_years": len(rows),
        "positive_policy_years": sum(r.loss > 0 for r in rows),
        "reported_claim_count": sum(r.claim_count for r in rows),
        "insured_value_usd": sum(r.insured_value for r in rows),
        "reported_loss_usd": sum((r.loss for r in rows), ZERO),
    }


def adequate(s):
    return s["policy_years"] >= MIN_POLICIES and s["positive_policy_years"] >= MIN_POSITIVE


def stats(rows, rates, *, usable=True):
    s = summary(rows)
    usable = usable and adequate(s)
    value, actual = s["insured_value_usd"], s["reported_loss_usd"]
    s["calibration_status"] = "supported_descriptively" if usable else "thin_or_unseen"
    s["actual_loss_per_million_usd"] = actual / value * MILLION if usable else None
    for model, rate in rates.items():
        # Keep estimates out of thin segment tables, not out of overall totals.
        pred = rate * value if usable else None
        s[model + "_predicted_usd"] = pred
        s[model + "_ae"] = actual / pred if pred else None
        s[model + "_bias_pct"] = (pred / actual - 1) * 100 if pred is not None and actual else None
    return s


def compare(grouped):
    base = [r for y in DEVELOPMENT for r in grouped[y]]
    if not adequate(summary(base)):
        raise ValueError("Insufficient development rows or positive losses")
    rates = {}
    for model, weights in MODELS.items():
        numerator = sum((r.loss * weights[r.year] for r in base), ZERO)
        denominator = sum(r.insured_value * weights[r.year] for r in base)
        rates[model] = numerator / denominator
    validation = stats(grouped[VALIDATION], rates)
    if validation["calibration_status"] != "supported_descriptively":
        raise ValueError("Insufficient validation rows or positive losses")
    selected = min(rates, key=lambda model: abs(validation[model + "_bias_pct"]))
    # The holdout is not consulted until the choice is frozen.
    holdout = stats(grouped[HOLDOUT], rates)
    if holdout["calibration_status"] != "supported_descriptively":
        raise ValueError("Insufficient holdout rows or positive losses")
    return rates, selected, validation, holdout


def calibration(grouped, year, rates):
    earlier = {r.key for y, rows in grouped.items() if y < year for r in rows}
    prior_deductible = {r.key: r.deductible for r in grouped[year - 1]}
    exact_development = defaultdict(list)
    for y in DEVELOPMENT:
        for r in grouped[y]:
            exact_development[r.deductible].append(r)
    groups = defaultdict(list)
    for r in grouped[year]:
        if r.key not in prior_deductible:
            term = "no_prior_year_record"
        elif r.deductible == prior_deductible[r.key]:
            term = "same_recorded_deductible"
        else:
            term = "changed_recorded_deductible"
        cohort = "seen_in_earlier_file_year" if r.key in earlier else "first_observed_in_file"
        for group, level in (
            ("exact_deductible_usd", str(r.deductible)),
            ("prior_year_deductible_comparison", term),
            ("policy_history_cohort", cohort),
        ):
            groups[(group, level)].append(r)
        if term == "same_recorded_deductible":
            groups[("unchanged_exact_deductible_usd", str(r.deductible))].append(r)

    for (group, level), rows in sorted(groups.items()):
        dev = summary(exact_development[int(level)]) if group.endswith("_usd") else None
        yield {
            "year": year, "group": group, "level": level,
            "exact_deductible_dev_rows": dev["policy_years"] if dev else None,
            "exact_deductible_dev_positive_rows": dev["positive_policy_years"] if dev else None,
            **stats(rows, rates, usable=dev is None or adequate(dev)),
        }


def csv_bytes(rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({
            k: format(v, ".8f") if isinstance(v, Decimal) else v for k, v in row.items()
        })
    return output.getvalue().encode("utf-8")


def build(grouped):
    rates, selected, validation, holdout = compare(grouped)
    inventory = []
    for year, rows in sorted(grouped.items()):
        s = summary(rows)
        actual = s["reported_loss_usd"]
        biggest = max(r.loss for r in rows)
        inventory.append({
            "year": year, "period": "fit" if year in DEVELOPMENT else
            ("choose_only" if year == VALIDATION else "holdout_only"),
            **s, "largest_policy_year_loss_usd": biggest,
            "largest_policy_year_share_pct": biggest / actual * 100 if actual else None,
        })
    calibration_rows = [
        contrast for year in (VALIDATION, HOLDOUT) for contrast in calibration(grouped, year, rates)
    ]
    outputs = {
        "year_inventory.csv": csv_bytes(inventory),
        "period_comparison.csv": csv_bytes([
            {"year": VALIDATION, "purpose": "choose_only", **validation},
            {"year": HOLDOUT, "purpose": "holdout_only", **holdout},
        ]),
        "calibration.csv": csv_bytes(calibration_rows),
    }
    named_holdout_comparator = next(model for model in rates if model != selected)
    manifest = {
        "version": 1,
        "source": {"url": SOURCE_URL, "sha256": SOURCE_SHA256, "bytes": SOURCE_BYTES},
        "basis": "historical Wisconsin buildings-and-contents published insurer-side reported loss, as observed under original terms",
        "units": "nominal USD; BCcov is the recorded insured value, not annual earned exposure or a verified claim limit",
        "fit_years": DEVELOPMENT,
        "choose_year": VALIDATION,
        "holdout_year": HOLDOUT,
        "weights_by_fit_year": MODELS,
        "rate_usd_per_million_insured_value": {k: format(v * MILLION, ".8f") for k, v in rates.items()},
        "choice_rule": "minimum absolute aggregate bias in 2009; ties keep the pooled baseline; never refit after choosing",
        "chosen_on_2009": selected,
        "chosen_has_lower_abs_2010_bias": abs(holdout[selected + "_bias_pct"]) < abs(
            holdout[named_holdout_comparator + "_bias_pct"]
        ),
        "calibration_guard": {
            "minimum_policy_years": MIN_POLICIES, "minimum_positive_policy_years": MIN_POSITIVE,
            "also_apply_to_exact_deductible_in_development": True,
        },
        "output_hashes": {k: hashlib.sha256(v).hexdigest() for k, v in outputs.items()},
        "limitations": [
            "One retrospective validation year and one chronological holdout. Bias improvement alone is not evidence of prospective superiority.",
            "No policy identifier, premium, current mix, outcome count or other rating variables enter fitting apart from coverage and fixed historical weights.",
            "No excess layer rerating, reconstruction of ground-up losses, deductible effect, projection to current terms, or casualty transfer.",
            "First observed ID is not confirmed new business; same recorded deductible is not a matched policy wording or limit.",
            "Calendar vintage, inflation, catastrophe and maturity are not controlled; no causal or competition claim.",
        ],
    }
    outputs["manifest.json"] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    return outputs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Exact official textbook WiscPropFund.csv")
    parser.add_argument("--out", required=True, type=Path, help="New output directory")
    args = parser.parse_args(argv)
    try:
        if args.out.exists():
            raise ValueError("Output directory already exists")
        outputs = build(load(args.input))
        args.out.mkdir(parents=True, exist_ok=False)
        for name, payload in outputs.items():
            with (args.out / name).open("xb") as stream:
                stream.write(payload)
    except (ValueError, UnicodeError, csv.Error, InvalidOperation) as exc:
        print(f"Property benchmark: {exc}", file=sys.stderr)
        return 2
    except OSError:
        print("Property benchmark: local file operation failed; a partial run has no manifest", file=sys.stderr)
        return 2
    print("Property benchmark written; see period_comparison.csv and manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
