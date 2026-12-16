"""Contract tests and opt-in original Spanish portfolio acceptance."""
import csv
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from general_insurance.retail import spanish_motor_time as m


class FeatureContract(unittest.TestCase):
    def test_future_outcome_and_post_quote_fields_cannot_affect_predictors(self):
        d = {role: [40] for role in m.FEATURES if role != "licence_tenure"}
        d.update(insured_id=["x"], year=[2022], age_driving_licence=[2001], business_type=["P"],
                 liability_property_claims=[3], liability_exposure=[1.], bonus_score=["B"],
                 total_premium=[100], policy_status=["C"])
        train = pd.DataFrame(d)
        test = train.assign(year=2023)
        amended = test.assign(liability_property_claims=2000, liability_exposure=.05, insured_id="other",
                              total_premium=-2, policy_status="A", business_type="NB", bonus_score="G")
        self.assertEqual(set(m.features(test).columns), set(m.FEATURES))
        pd.testing.assert_frame_equal(m.features(test), m.features(amended))
        with patch.object(m, "forecast", side_effect=lambda kind, a, y, e, b: np.full(b.shape[0], float(y.sum()))):
            out = m.predict_fold(train, test)
            changed = m.predict_fold(train, amended)
        for pred, new in zip(out[:2], changed[:2]):
            self.assertEqual(pred.keys(), new.keys())
            for key in pred:
                np.testing.assert_array_equal(pred[key], new[key])

    def test_actual_years_and_zero_exposure_are_not_imputed(self):
        frame = pd.DataFrame({"year": [2022, 2023, 2024, 2024], "insured_id": ["a", "a", "a", "b"],
                              m.EXPOSURE: [1., .5, 1., 0.], m.COUNT: [1, 2, 3, 2]})
        cuts, audit = m.population(frame)
        self.assertEqual(cuts[2024].insured_id.tolist(), ["a"])
        self.assertEqual(cuts[2024].previously_observed.tolist(), ["previously seen"])
        self.assertEqual(audit[-1]["source_claims"], 5)
        self.assertEqual(audit[-1]["claims_on_zero_exposure"], 2)
        with self.assertRaisesRegex(ValueError, "unique policy-year"):
            m.population(pd.concat([frame, frame.iloc[[0]]], ignore_index=True))


@unittest.skipUnless(os.environ.get("GI_SPANISH_MOTOR_RELEASE"), "requires the original CC BY CSV or ZIP")
class PublishedPortfolio(unittest.TestCase):
    def test_actual_cli_pins_source_and_scores_2024(self):
        source = Path(os.environ["GI_SPANISH_MOTOR_RELEASE"])
        data = m.source_bytes(source)
        book = m.read_book(data)
        self.assertEqual(book.insured_id.nunique(), 185678)
        cuts, audit = m.population(book)
        self.assertEqual([r["eligible_policy_years"] for r in audit], [67171, 118835, 168085])
        self.assertEqual([r["eligible_claims"] for r in audit], [5748, 10727, 16394])
        self.assertEqual(audit[-1]["eligible_previous_published_year"], 105307)
        del data, book, cuts
        with tempfile.TemporaryDirectory() as folder:
            completed = subprocess.run([sys.executable, "-m", "general_insurance.retail.spanish_motor_time",
                                        "--input", str(source), "--out", folder],
                                       check=True, text=True, capture_output=True)
            self.assertIn("Spanish motor holdout:", completed.stdout)
            dest, = Path(folder).iterdir()
            with (dest / "scores.csv").open(newline="", encoding="utf-8-sig") as fh:
                rows = list(csv.DictReader(fh))
            held = [r for r in rows if r["stage"] == "2024_fixed_holdout"]
            self.assertEqual([r["model"] for r in held], ["portfolio_mean", m.BASE, m.CHALLENGER])
            self.assertEqual({int(r["policy_count"]) for r in held}, {168085})
            expected = {"portfolio_mean": .6115154, m.BASE: .6068051, m.CHALLENGER: .6068728}
            for row in held:
                self.assertAlmostEqual(float(row["actual_total"]), 16394.)
                self.assertAlmostEqual(float(row["denominator"]), 126014.36438356164)
                self.assertAlmostEqual(float(row["deviance"]), expected[row["model"]], places=5)
            for p in dest.iterdir():
                if p.suffix == ".csv":
                    self.assertNotIn("insured_id", p.read_text(encoding="utf-8-sig").splitlines()[0])
            summary = (dest / "REPORT.md").read_text(encoding="utf-8")
            self.assertIn("No Kaggle submissions or scores", summary)
            self.assertIn("keep the baseline", summary)
            self.assertIn("What the portfolio average hides", summary)


if __name__ == "__main__":
    unittest.main()
