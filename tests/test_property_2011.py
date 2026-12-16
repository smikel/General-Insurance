import csv
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pandas as pd

from general_insurance.commercial import property_2011 as p


class Property2011Tests(unittest.TestCase):
    def test_original_term_bounds(self):
        for term, band in [(500, "under_1000"), (999, "under_1000"), (1000, "1000_to_4999"),
                           (4999, "1000_to_4999"), (5000, "5000_or_more")]:
            self.assertEqual(p.deductible_band(math.log(term)), band)
        with self.assertRaisesRegex(ValueError, "original deductible"):
            p.deductible_band(0)

    def test_coverage_and_claim_components_reconcile(self):
        rows = [
            [1, 2006, 2.0, math.log(500), 1, 0, 0, 0, 0, 0, 100, 2, 50],
            [2, 2006, 0.0, 0.0, 0, 1, 0, 0, 0, 0, 0, 0, 0],
        ]
        frame = pd.DataFrame(rows, columns=p.FIELDS)
        records, counts = p.parse(frame, {2006: 2})
        self.assertEqual(counts, {2006: 2})
        self.assertEqual(records, [p.Record(1, 2006, 2.0, "under_1000", "City", 100.0)])
        for field, value, error in (
            ("ClaimBC", 1, "do not reconcile"), ("TypeCity", 1, "entity"),
            ("PolicyNum", 1, "duplicate"),
        ):
            malformed = frame.copy()
            malformed.loc[1, field] = value
            with self.assertRaisesRegex(ValueError, error):
                p.parse(malformed, {2006: 2})

    def test_fixed_credibility_balances_training_and_uses_pooled_for_unseen(self):
        train = [
            p.Record(k, y, 200.0, "under_1000", "City" if k < 5 else "County", 10000 if k < 5 else 100)
            for y in p.DEVELOPMENT for k in range(10)
        ]
        base, rates, _, _ = p.fit(train)
        actual = math.fsum(r.loss for r in train)
        self.assertAlmostEqual(math.fsum(r.coverage_m * rates[r.group] for r in train), actual)
        self.assertGreater(rates["City", "under_1000"], base)
        self.assertLess(rates["County", "under_1000"], base)
        record = p.Record(90, 2011, 1.0, "5000_or_more", "Town", 0.0)
        report = p.compare([record], base, rates)
        self.assertEqual(report["pooled_predicted_loss_usd"], report["credibility_predicted_loss_usd"])
        self.assertEqual(report["pooled_tweedie_mean_deviance"], 4 * math.sqrt(base))
        with self.assertRaisesRegex(ValueError, "refusing to fit with test"):
            p.fit(train + [record])

    def test_official_hash_guard_runs_before_parse(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.RData"
            path.write_bytes(b"not the right file")
            with self.assertRaisesRegex(ValueError, "pinned holdout"):
                p.load(path, "holdout")

    @unittest.skipUnless(
        os.environ.get("GI_WISCONSIN_TRAIN") and os.environ.get("GI_WISCONSIN_TEST"),
        "Set both GI_WISCONSIN_TRAIN and GI_WISCONSIN_TEST to the official files",
    )
    def test_genuine_author_chronology_via_entry_point(self):
        train_file, test_file = os.environ["GI_WISCONSIN_TRAIN"], os.environ["GI_WISCONSIN_TEST"]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            command = [sys.executable, "-m", "general_insurance.commercial.property_2011",
                       "--train", train_file, "--holdout", test_file, "--out", str(out)]
            run = subprocess.run(command, check=True, capture_output=True, text=True)
            self.assertIn("Paired 2011 benchmark written", run.stdout)
            result = json.loads((out / "result.json").read_text())
            self.assertEqual(result["fit_years"], list(range(2006, 2011)))
            self.assertEqual(result["test_year"], 2011)
            self.assertTrue(result["passes_both_comparisons_on_2011"])
            score = result["holdout"]
            self.assertEqual(score["policy_years"], 1095)
            self.assertAlmostEqual(score["actual_loss_usd"], 22326349.58, places=2)
            self.assertAlmostEqual(score["pooled_tweedie_mean_deviance"], 78.24975013, places=6)
            self.assertAlmostEqual(score["credibility_tweedie_mean_deviance"], 75.41296169, places=6)
            self.assertAlmostEqual(score["credibility_bias_pct"], -2.96407151, places=6)
            self.assertEqual(result["excluded_largest_policy_year_sensitivity_only"]["policy_years"], 1094)
            for name, expected in result["files_sha256"].items():
                path = out / name
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), expected)
                with path.open(newline="") as stream:
                    self.assertNotIn("policy_id", next(csv.reader(stream)))
            repeat = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(repeat.returncode, 2)
            self.assertIn("already exists", repeat.stderr)


if __name__ == "__main__":
    unittest.main()
