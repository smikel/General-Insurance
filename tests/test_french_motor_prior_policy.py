"""Tests for cutoff-safe prior-policy calibration and the original French run."""
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from general_insurance.retail import french_motor_prior_policy as f


class CalibrationContract(unittest.TestCase):
    def test_prior_multipliers_center_to_portfolio_and_need_support(self):
        frame = pd.DataFrame({"PolicyID": [1, 2], "Exposure": [10., 10.],
                              f.TARGET: [140, 110], "prior_group": [f.SEEN, f.UNSEEN]})
        pooled, rows = f.calibration_group(frame, np.array([12., 14.]))
        self.assertAlmostEqual(pooled, 250 / 260)
        self.assertAlmostEqual(sum(x["frozen_segment_multiplier"] * x["expected_from_2011_glm"] for x in rows), 250)
        self.assertLess(rows[1]["frozen_segment_multiplier"], pooled)
        self.assertGreater(rows[0]["frozen_segment_multiplier"], pooled)
        small = frame.assign(**{f.TARGET: [140, 99]})
        with self.assertRaisesRegex(ValueError, "lacks predeclared"):
            f.calibration_group(small, np.array([12., 14.]))

    def test_features_use_neither_raw_ids_nor_earned_exposure_or_outcomes(self):
        d = pd.DataFrame({**{x: ["original"] for x in f.FEATURES}, "PolicyID": [11], "LicNb": [20],
                          "Exposure": [.1], "Year": [2013], f.TARGET: [5], "SettlYear": [2013]})
        other = d.assign(PolicyID=100, LicNb=8, Year=2012, SettlYear=9999, Exposure=.9, **{f.TARGET: 90})
        pd.testing.assert_frame_equal(f.design(d), f.design(other))
        self.assertEqual(list(f.design(d)), f.FEATURES)


@unittest.skipUnless(os.environ.get("GI_FRENCH_MOTOR_PRIOR_DATA"), "requires the two original CASdatasets RDA files")
class RealFrenchMotor(unittest.TestCase):
    def test_published_coverage_join_and_future_outcome_separation(self):
        path = Path(os.environ["GI_FRENCH_MOTOR_PRIOR_DATA"])
        raw = {name: f.decode(name, f.read_source(name, path)) for name in f.OBJECTS}
        published, claims = raw["pg16trainpol"], raw["pg16trainclaim"]
        cuts, population = f.reconcile(published, claims)
        self.assertEqual(sum(r["source_reported_claims"] for r in population), 4568)
        self.assertEqual(sum(r["target_in_year_settlements"] for r in population), 2786)
        self.assertEqual(sum(r["unknown_settlement_zero_code"] for r in population), 41)
        self.assertEqual([r["prior_year_seen_records"] for r in population], [None, 19933, 21759])
        later = claims.copy()
        later.loc[later.SettlYear.gt(later.Year), "SettlYear"] += 50
        changed, _ = f.reconcile(published, later)
        for y in f.YEARS:
            pd.testing.assert_series_equal(cuts[y][f.TARGET], changed[y][f.TARGET])
        latest_with_changed_target = dict(cuts)
        latest_with_changed_target[2013] = cuts[2013].assign(**{f.TARGET: cuts[2013][f.TARGET] + 1})
        # Both forecasts and the calibrated factors remain strict functions of earlier targets.
        with threadpool_limits(limits=1):
            baseline, inputs = f.fit_frozen(cuts)
            revised, inputs_after = f.fit_frozen(latest_with_changed_target)
        self.assertEqual(inputs, inputs_after)
        for k in baseline:
            np.testing.assert_array_equal(baseline[k], revised[k])
        original_scores, *_ = f.assess(cuts[2013], baseline)
        altered_scores, *_ = f.assess(latest_with_changed_target[2013], revised)
        self.assertNotEqual(original_scores, altered_scores)

    def test_real_user_entry_writes_unchanged_receipt(self):
        local = os.environ["GI_FRENCH_MOTOR_PRIOR_DATA"]
        with TemporaryDirectory() as root:
            cmd = [sys.executable, "-m", "general_insurance.retail.french_motor_prior_policy",
                   "--data-dir", local, "--out", root]
            for _ in range(2):
                run = subprocess.run(cmd, text=True, check=True, capture_output=True)
                self.assertIn("French prior-policy benchmark:", run.stdout)
            result, = Path(root).iterdir()
            with (result / "held_out_2013.csv").open(encoding="utf-8-sig") as stream:
                rows = [r for r in csv.DictReader(stream) if r["cohort"] == "all"]
            self.assertEqual([r["model"] for r in rows], [f.UNADJUSTED, f.PORTFOLIO, f.PRIOR_GROUP])
            self.assertEqual({int(r["policy_count"]) for r in rows}, {31050})
            expected_deviance = (0.4564749, 0.4564692, 0.4564133)
            for row, deviance in zip(rows, expected_deviance):
                self.assertAlmostEqual(float(row["actual_total"]), 1002.)
                self.assertAlmostEqual(float(row["denominator"]), 13864.2)
                self.assertAlmostEqual(float(row["deviance"]), deviance, places=6)
            receipt = json.loads((result / "manifest.json").read_bytes())
            self.assertFalse(receipt["research_screen"]["research_screen_passed"])
            self.assertNotIn("PolicyID", (result / "held_out_2013.csv").read_text(encoding="utf-8-sig").splitlines()[0])


if __name__ == "__main__":
    unittest.main()
