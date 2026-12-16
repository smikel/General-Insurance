"""Matched cohort, calibration and read-only benchmark tests."""
import unittest

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from general_insurance.retail.data import partitions, reconcile
from general_insurance.retail.paired_pricing import (SEED, calibration_factor, exposure_gini, paired_comparison)


def fixture():
    rng = np.random.default_rng(829)
    n = 3200
    age = rng.integers(18, 82, n)
    e = rng.uniform(.12, 1.02, n)
    count = rng.poisson(e*np.where(age < 30, .6, .23))
    f = pd.DataFrame(dict(IDpol=np.arange(1, n+1), ClaimNb=count, Exposure=e,
                          Area=np.where(age % 2, "A", "B"), VehPower=rng.integers(4, 13, n),
                          VehAge=rng.integers(1, 19, n), DrivAge=age, BonusMalus=rng.integers(40, 140, n),
                          VehBrand=np.where(age % 3, "B1", "B2"), VehGas=np.where(age % 4, "Diesel", "Regular"),
                          Density=rng.integers(1, 1200, n), Region=np.where(age % 5, "R11", "R24")))
    ids = np.repeat(f.IDpol, count)[4:]  # exclusions include count mismatch or missing amounts
    sev = pd.DataFrame(dict(IDpol=ids, ClaimAmount=rng.gamma(2., 500., len(ids))))
    return reconcile(f, sev)[0]


class PairedPricingTest(unittest.TestCase):
    def test_scale_uses_totals_and_gini_handles_ties(self):
        actual, pred, exp = map(np.array, ([0., 10.], [2., 4.], [.5, .25]))
        self.assertAlmostEqual(calibration_factor(actual, pred, exp), 1.25)
        self.assertAlmostEqual(exposure_gini(actual, np.ones(2), exp), 0.)
        self.assertGreater(exposure_gini(actual, pred, exp), 0.)

    def test_every_final_model_shares_the_same_reconciled_target(self):
        data = fixture()
        with threadpool_limits(limits=1):
            out = paired_comparison(data)
        final = [r for r in out["metrics"] if r["split"] == "final"]
        for key in ("actual_total", "policy_count", "denominator"):
            self.assertEqual(len({r[key] for r in final}), 1)
        dev = [r for r in out["metrics"] if r["split"] == "development" and r["calibration"] == "development_total"]
        self.assertTrue(all(abs(r["actual_expected"]-1) < 1e-12 for r in dev))
        self.assertTrue(any(r["cohort"] == "positive_no_amount" for r in out["attrition"]))
        self.assertEqual(out["chosen_on_development"], min(dev, key=lambda r:(r["deviance"], r["model"]))["model"])

    def test_holdout_labels_do_not_select_or_calibrate(self):
        data = fixture()
        with threadpool_limits(limits=1):
            first = paired_comparison(data)
            data.loc[partitions(data, SEED)[2].index, "amount"] *= 1.9
            second = paired_comparison(data)
        for identity in ("chosen_on_development", "global_calibration", "matched_cohorts"):
            self.assertEqual(first[identity], second[identity])
        self.assertNotEqual(first["final_calibrated_comparison"], second["final_calibrated_comparison"])


if __name__ == "__main__":
    unittest.main()
