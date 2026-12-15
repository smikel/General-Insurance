import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from general_insurance.pricing_lab import Config, PricingLab
from general_insurance.pricing_lab.__main__ import main
from general_insurance.pricing_lab.review import validation_halves


class DriverReviewTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"portfolio.csv"
        self.settings = dict(path=str(self.path), objective="frequency", count="claims", exposure="earned",
                             group="policy", date="year", date_format="%Y", validation_start="2022",
                             test_start="2024", numeric=["age"], bands={"age": [25, 45]},
                             categorical=["zone"], segments=["age"], min_segment_weight=6,
                             available_at_quote=True)
        rows = []
        for year in (2021, 2022, 2023, 2024):
            for i in range(120):
                age = (20, 40, 70)[i % 3]
                zone = ("A" if i % 4 else "B") if i < 117 else "rare"
                if year == 2023 and 80 <= i < 100:
                    zone = "new"
                rows.append(dict(year=year, policy=f"ref-{year}-{i}", age=age, zone=zone,
                                 earned=.5 if age == 70 else 1., claims=int(i % 5 == 0 or age == 40)))
        self.data = pd.DataFrame(rows)
        self.data.to_csv(self.path, index=False)

    def lab(self, **options):
        lab = PricingLab(Config(**(self.settings | options)))
        lab.fit()
        return lab

    def test_calibration_reconciles_and_common_mix_is_not_an_observed_rate(self):
        lab = self.lab()
        result = lab.driver_review()
        self.assertIn("not causation", result["method"])
        self.assertIn("earlier and later", result["split_method"])
        self.assertEqual(result["reference_profiles"], 240)
        self.assertEqual(result["reference_segment"], "[-inf, 25)")
        for fitted in lab.report()["validation"]:
            rows = [r for r in result["rows"] if r["model"] == fitted["model"]]
            self.assertEqual([r["profile_value"] for r in rows], [20, 40, 70])
            self.assertAlmostEqual(sum(r["validation_weight"] for r in rows), fitted["weight"])
            self.assertAlmostEqual(sum(r["observed_minus_expected"] for r in rows),
                                   fitted["observed_total"]-fitted["predicted_total"])
            self.assertEqual(rows[0]["fixed_mix_relativity"], 1)
            self.assertAlmostEqual(rows[2]["observed_rate"], .4)
            self.assertTrue(all(row["half_1_ae"] > 0 and row["half_2_ae"] > 0 for row in rows))
            if fitted["model"] == "constant":
                self.assertAlmostEqual(rows[1]["half_1_ae"], rows[1]["half_2_ae"])
                self.assertTrue(all(r["fixed_mix_relativity"] == 1 for r in rows))
                self.assertEqual(rows[1]["ae_pattern"], "both above 1")
        self.assertEqual(lab.report()["test_state"], "sealed")
        with self.assertRaisesRegex(ValueError, "configured"):
            lab.driver_review("claims")

    def test_unseen_and_thin_levels_suppressed_and_one_date_not_split(self):
        lab = self.lab()
        result = lab.driver_review("zone")
        self.assertEqual(result["suppressed_validation_rows"], 26)
        self.assertEqual({r["segment"] for r in result["rows"]}, {"value: A", "value: B"})
        self.assertFalse(self.lab(min_segment_weight=1000).driver_review()["rows"])
        priority = self.lab(selection_model="constant", selection_reason="Lock benchmark").driver_review()
        self.assertEqual(priority["review_first"]["segment"], "[25, 45)")
        self.assertEqual(priority["review_first"]["observed_total"], 80)
        self.assertIsNone(self.lab(validation_start="2023").driver_review()["review_first"])
        rows = self.lab(validation_start="2023").driver_review()["rows"]
        self.assertTrue(all(r["half_1_ae"] is None and r["half_2_ae"] is None for r in rows))

    def test_same_data_before_and_after_separate_judgement_or_holdout_change(self):
        lab = self.lab()
        before = lab.driver_review()
        lab.judgement_bridge([dict(feature="age", segment="[25, 45)", multiplier=.9,
                                    reference="CASE-01", reason="Separate scenario")])
        self.assertEqual(before, lab.driver_review())
        self.data.loc[self.data.year == 2024, ["age", "claims"]] = [500, -999]
        self.data.to_csv(self.path, index=False)
        self.assertEqual(before, self.lab().driver_review())

    def test_halves_keep_repeat_groups_together_without_dates(self):
        data = pd.DataFrame({"policy": np.repeat(range(12), 3)})
        cfg = Config(**(self.settings | dict(date=None, validation_start=None, test_start=None)))
        (left, right), method = validation_halves(data, cfg)
        self.assertIn("not temporal", method)
        self.assertFalse(set(data.policy.iloc[left]) & set(data.policy.iloc[right]))
        self.assertEqual(len(left)+len(right), len(data))

    def test_cli_severity_review_uses_claim_not_policy_weights(self):
        self.data["loss"] = self.data.claims * self.data.age * 50
        self.data.to_csv(self.path, index=False)
        settings = self.settings | dict(objective="severity", loss="loss", models={"constant": {}})
        config, output = self.path.with_suffix(".json"), self.path.with_suffix(".out.json")
        config.write_text(json.dumps(settings))
        self.assertEqual(main(["--config", str(config), "--driver", "zone", "--out", str(output)]), 0)
        result = json.loads(output.read_text())
        review = result["driver_review"]
        self.assertEqual(review["feature"], "zone")
        self.assertEqual(review["weight_basis"], "claim count")
        self.assertEqual(result["test_state"], "sealed")
        self.assertEqual(review, self.lab(**settings).driver_review("zone"))
        self.assertEqual(sum(r["validation_weight"] for r in review["rows"])+review["suppressed_validation_weight"],
                         self.data.loc[self.data.year.isin((2022, 2023)), "claims"].sum())


if __name__ == "__main__":
    unittest.main()
