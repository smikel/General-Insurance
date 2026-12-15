import unittest

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from general_insurance.retail.european_motor_monitor import bridge, freeze, markdown, segment_totals
from general_insurance.retail.european_motor_time import benchmark, chronological


def fixture():
    rng = np.random.default_rng(76531)
    year = np.repeat([7, 8, 9], 1100)
    n = len(year)
    age = rng.integers(18, 84, n)
    e = rng.uniform(.15, 1, n)
    count = rng.poisson(e * np.where(age < 30, .8, .15) * (.95 - (year-7)*.08))
    return pd.DataFrame({"year": year, "policy_id": np.arange(n), "exposure": e, "num_nc": count,
                         "cost_nc": np.where(count, np.where(np.arange(n) % 3, 110, -45), 0),
                         "group": rng.choice(["train", "valid", "test"], size=n),
                         "age": age, "horsepower": rng.integers(9, 28, n),
                         "fuel_type": np.where(age%3, "gas", "diesel"), "vehicle_category": "1",
                         "vehicle_use": np.where(age%3, "1", "2")})


class EuropeanMotorTimeTest(unittest.TestCase):
    def test_source_random_fold_and_input_order_do_not_make_calendar(self):
        data = fixture().sample(frac=1, random_state=55)
        tr, va, te = chronological(data)
        for d,y in zip((tr,va,te),(7,8,9)):
            self.assertEqual(set(d.year), {y})
            self.assertEqual(len(set(d.group)), 3)
        self.assertTrue(set(tr.policy_id).isdisjoint(te.policy_id))
        data.iloc[1, data.columns.get_loc("policy_id")] = data.iloc[0].policy_id
        with self.assertRaisesRegex(ValueError, "unique policy keys"):
            chronological(data)

    def test_frozen_selection_and_calibration_ignore_final_targets(self):
        data = fixture()
        with threadpool_limits(limits=1):
            first = benchmark(data)
            data.loc[data.year.eq(9), "num_nc"] *= 3
            second = benchmark(data)
        self.assertEqual(first["selected_on_development"], second["selected_on_development"])
        self.assertEqual(first["development_calibration"], second["development_calibration"])
        self.assertNotEqual(first["final_matched_scaled_comparison"], second["final_matched_scaled_comparison"])
        self.assertTrue(all(c["negative_cost_rows_not_excluded_from_count"] > 0 for c in first["cohorts"]))

    def test_policy_denominator_common_and_no_zero_exposure(self):
        data = fixture()
        with threadpool_limits(limits=1):
            result = benchmark(data)
        final = [r for r in result["metrics"] if r["stage"] == "final_scaled"]
        self.assertEqual(len({(r["policy_count"],r["denominator"],r["actual_total"]) for r in final}), 1)
        self.assertNotIn("gender", result["feature_contract"]["numeric"])
        data.loc[7,"exposure"] = 0
        with self.assertRaisesRegex(ValueError, "Exposure"):
            chronological(data)


class EuropeanMotorMonitorTest(unittest.TestCase):
    def test_final_mix_and_labels_cannot_change_decision(self):
        d = fixture()
        final = d.year.eq(9)
        with threadpool_limits(limits=1):
            run = benchmark(d, persistence=.5)
            d.loc[final, "num_nc"] *= 2
            revised = benchmark(d, persistence=.5)["monitoring"]
            d.loc[final, "age"] = 29
            d.loc[final, "exposure"] *= .8
            shifted = benchmark(d, persistence=.5)["monitoring"]
        initial = run["monitoring"]
        for other in (revised, shifted):
            for key in ("selected_before_assessment", "frozen_plans"):
                self.assertEqual(initial[key], other[key])
        for old, new in zip(initial["assessment"], revised["assessment"]):
            self.assertAlmostEqual(old["expected_total"], new["expected_total"])
            self.assertAlmostEqual(2 * old["actual_total"], new["actual_total"])
            self.assertAlmostEqual(old["bias_over_actual"], 1 / old["actual_expected"] - 1)
        for row in initial["assessment"]:
            baseline = next(r for r in run["metrics"] if r["stage"] == "final_scaled" and r["model"] == row["model"])
            factor = initial["frozen_plans"][row["model"]]["factor_on_development_scaled"]
            self.assertAlmostEqual(row["expected_total"], baseline["expected_total"] *
                                   (factor if row["basis"] == "overlay" else 1.))
        self.assertIn("Exploratory", markdown(run))

    def test_symmetric_movement_and_unmatched(self):
        left = {("A",): (100, 1), ("B",): (100, 5)}
        both = bridge(left, {("A",): (50, 1), ("B",): (150, 9)})
        self.assertAlmostEqual(both["frequency_change"], .02)
        self.assertAlmostEqual(both["claim_parts"]["mix"], 2.)
        self.assertAlmostEqual(both["claim_parts"]["within"], 2.)
        replacement = bridge(left, {("C",): (300, 7)})
        self.assertAlmostEqual(replacement["claim_parts"]["volume"], 3.)
        self.assertAlmostEqual(replacement["claim_parts"]["entry_exit"], -2.)
        self.assertIsNone(replacement["cells"][0]["current_rate"])
        self.assertIsNone(replacement["cells"][-1]["prior_rate"])

    def test_earned_distribution_and_weight(self):
        d = pd.DataFrame({"exposure": [.25, .5, .75, .9, 1.], "num_nc": [1, 2, 0, 4, 5]})
        self.assertEqual(len(segment_totals(d, True)), 5)
        self.assertAlmostEqual(freeze(.8, .2, .5)["factor_on_development_scaled"], .5)
        self.assertEqual(freeze(.8, .2, 0.)["factor_on_development_scaled"], 1.)
        for weight in (-1., 1.2, float("nan")):
            with self.assertRaises(ValueError):
                freeze(1., .2, weight)


if __name__ == "__main__":
    unittest.main()
