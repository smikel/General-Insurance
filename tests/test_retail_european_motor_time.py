import unittest

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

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


if __name__ == "__main__":
    unittest.main()
