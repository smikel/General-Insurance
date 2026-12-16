"""Offline Porto Seguro claim-probability benchmark; never submits or fetches data."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from pathlib import Path

COMPETITION = "porto-seguro-safe-driver-prediction"
TEST_ROWS = 892_816
TEST_FEATURES = 57
PROBABILITY_HEADER = ["id", "target"]
FIELD_ID = re.compile(r"(?:0|[1-9][0-9]*)")
FEATURE = re.compile(r"ps_(?:ind|reg|car|calc)_[0-9]{2}(?:_(?:bin|cat))?")


def source_rows(path, role, parse_header):
    """Read a complete, rectangular CSV. The only emitted row identifiers are line numbers."""
    with Path(path).open(encoding="utf-8-sig", newline="") as src:
        reader = csv.reader(src, strict=True)
        header = next(reader, [])
        parse_header(header)
        for line, row in enumerate(reader, start=2):
            if len(row) != len(header):
                raise ValueError(f"{role}: wrong column count at data line {line}")
            if len(row[0]) > 18 or not FIELD_ID.fullmatch(row[0]):
                raise ValueError(f"{role}: invalid id at data line {line}")
            yield int(row[0]), row, line


def pair_header(header):
    if header != PROBABILITY_HEADER:
        raise ValueError("expected the exact CSV header id,target")


def test_header(header):
    if (len(header) != TEST_FEATURES + 1 or header[0] != "id"
            or len(set(header)) != len(header)
            or any(FEATURE.fullmatch(col) is None for col in header[1:])):
        raise ValueError("expected id and the 57 distinct Porto Seguro feature columns, without target")


def probability(value, role, line):
    try:
        x = float(value)
    except ValueError:
        x = math.nan
    if not math.isfinite(x) or not 0 <= x <= 1:
        raise ValueError(f"{role}: probability must be finite and in [0, 1] at data line {line}")
    return x


def read_pairs(path, role, *, labels=False):
    pairs = {}
    for key, row, line in source_rows(path, role, pair_header):
        if key in pairs:
            raise ValueError(f"{role}: duplicate id at data line {line}")
        if labels:
            if row[1] not in ("0", "1"):
                raise ValueError(f"{role}: label must be 0 or 1 at data line {line}")
            pairs[key] = int(row[1])
        else:
            pairs[key] = probability(row[1], role, line)
    if not pairs:
        raise ValueError(f"{role}: no rows")
    return pairs


def digest(path):
    sha = hashlib.sha256()
    with Path(path).open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def align(expected, observed, role):
    references = expected.keys() if isinstance(expected, dict) else expected
    missing = len(references - observed.keys())
    extra = len(observed.keys() - references)
    if missing or extra:
        raise ValueError(f"{role}: ids do not match exactly ({missing} missing, {extra} extra)")


def normalized_gini(target, scores):
    """Binary rank Gini via wins and ties in positive/negative pairs.

    Give each mixed-class score tie half credit (2 * standard ROC AUC - 1).
    Also report the deterministic lower and upper envelope under arbitrary tie
    breaking. This does not guess the competition server's tie ordering.
    """
    if not target or target.keys() != scores.keys():
        raise ValueError("local scoring needs identical nonempty label/prediction id sets")
    if any(x not in (0, 1) for x in target.values()):
        raise ValueError("local scoring requires binary labels")
    if any(not math.isfinite(p) or not 0 <= p <= 1 for p in scores.values()):
        raise ValueError("local scoring requires probabilities in [0, 1]")
    positives = sum(target.values())
    negatives = len(target) - positives
    if not positives or not negatives:
        raise ValueError("normalized Gini requires at least one row of each label")
    wins = tied_pairs = earlier_negatives = 0
    ids = sorted(target, key=scores.__getitem__)
    i = 0
    while i < len(ids):
        reference = scores[ids[i]]
        group_positives = group_negatives = 0
        while i < len(ids) and scores[ids[i]] == reference:
            if target[ids[i]]:
                group_positives += 1
            else:
                group_negatives += 1
            i += 1
        wins += group_positives * earlier_negatives
        tied_pairs += group_positives * group_negatives
        earlier_negatives += group_negatives
    pairs = positives * negatives
    return {
        "normalized_gini": (2 * wins + tied_pairs) / pairs - 1,
        "sample_rows": len(target),
        "positive_rows": positives,
        "mixed_class_tied_pair_fraction": tied_pairs / pairs,
        "tie_order_bounds": [2 * wins / pairs - 1, 2 * (wins + tied_pairs) / pairs - 1],
    }


def score_local(labels_path, predictions_path):
    labels = read_pairs(labels_path, "local labels", labels=True)
    predictions = read_pairs(predictions_path, "local predictions")
    align(labels, predictions, "local predictions")
    return {
        "competition": COMPETITION,
        "evidence": "local_labelled_validation_only",
        "leaderboard_comparable": False,
        "metric": "binary_normalized_gini_half_credit_for_mixed_class_ties",
        "inputs_sha256": {
            "labels": digest(labels_path),
            "predictions": digest(predictions_path),
        },
        **normalized_gini(labels, predictions),
    }


def check_submission(test_path, sample_path, submission_path):
    ids = set()
    for key, _, line in source_rows(test_path, "competition test", test_header):
        if key in ids:
            raise ValueError(f"competition test: duplicate id at data line {line}")
        ids.add(key)
    if len(ids) != TEST_ROWS:
        raise ValueError(
            f"competition test: expected the full {TEST_ROWS} Porto Seguro rows, got {len(ids)}"
        )
    sample = read_pairs(sample_path, "sample submission")
    align(ids, sample, "sample submission")
    del sample
    submission = read_pairs(submission_path, "predictions")
    align(ids, submission, "predictions")
    return {
        "competition": COMPETITION,
        "evidence": "competition_format_id_and_file_checks_only",
        "leaderboard_comparable": False,
        "normalized_gini": None,
        "data_origin_verified_by_tool": False,
        "sample_rows": len(ids),
        "inputs_sha256": {
            "test": digest(test_path),
            "sample_submission": digest(sample_path),
            "submission": digest(submission_path),
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    local = commands.add_parser("score-local", help="score a labelled validation split, not Kaggle")
    local.add_argument("--labels", type=Path, required=True)
    local.add_argument("--predictions", type=Path, required=True)
    check = commands.add_parser(
        "check-submission", help="validate format and IDs against full test and sample files; no score"
    )
    check.add_argument("--test", type=Path, required=True)
    check.add_argument("--sample", type=Path, required=True)
    check.add_argument("--submission", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "score-local":
            result = score_local(args.labels, args.predictions)
        else:
            result = check_submission(args.test, args.sample, args.submission)
    except (OSError, UnicodeError, csv.Error):
        parser.exit(2, "Could not read the inputs as UTF-8 CSV files.\n")
    except ValueError as e:
        parser.exit(2, f"{e}\n")
    print(json.dumps(result, indent=2, allow_nan=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
