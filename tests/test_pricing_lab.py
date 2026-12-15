import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import pandas as pd

from general_insurance.pricing_lab import Config, PricingLab
from general_insurance.pricing_lab.__main__ import main


def example_csv(path):
    rows = []
    for yr in (2022, 2023, 2024):
        for i in range(160):
            age = 18 + (i + 7 * yr) % 61
            count = int(i % (3 if age < 35 else 7) == 0)
            rows.append(dict(policy=f"g{yr}-{i}" if i != 0 else "same-yearly", date=yr,
                             age=age, vehicle_age=i % 19, area="C" if yr == 2024 else ("A" if i%2 else "B"),
                             count=count, loss=count*(100+age), exposure=.5+.5*(i%2)))
    pd.DataFrame(rows).to_csv(path, index=False)


class PricingLabTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.source = Path(self.folder.name) / "smoke.csv"
        example_csv(self.source)

    def cfg(self, **kwargs):
        return Config(**{**dict(path=str(self.source), objective="frequency", count="count",
                                exposure="exposure", group="policy", date="date",
                                date_format="%Y", validation_start="2023", test_start="2024",
                                numeric=["age", "vehicle_age"], categorical=["area"], bands={"age": [25, 40, 60]},
                                splines={"vehicle_age": 4}, min_segment_weight=2,
                                available_at_quote=True), **kwargs})

    def test_temporal_group_purge_and_sealed_holdout(self):
        lab = PricingLab(self.cfg())
        self.assertEqual(lab.split["earlier_group_rows_purged"], 2)
        self.assertEqual((lab.split["training_rows"], lab.split["validation_rows"], lab.split["test_rows"]),
                         (159, 159, 160))
        self.assertEqual(lab.prepare()["training_rows"], 159)
        contenders = lab.fit()
        self.assertEqual(len(contenders), 2)
        self.assertEqual({r["policies_or_claim_rows"] for r in contenders}, {159})
        self.assertEqual(len({r["weight"] for r in contenders}), 1)
        self.assertEqual(lab.report()["test_state"], "sealed")
        with self.assertRaisesRegex(ValueError, "sealed"):
            lab.open_test("incorrect")
        test = lab.open_test(lab.freeze_id)
        self.assertEqual(test["metrics"]["policies_or_claim_rows"], 160)
        self.assertTrue(any(row["segment"] == "(unseen)" for row in test["segments"]))
        self.assertEqual(lab.report()["test_state"], "released")

    def test_severity_and_pure_premium(self):
        for objective in ("severity", "pure_premium"):
            with self.subTest(objective=objective):
                lab = PricingLab(self.cfg(objective=objective, loss="loss"))
                lab.fit()
                final = lab.open_test(lab.freeze_id)
                self.assertGreater(final["metrics"]["actual_expected"], 0)
                self.assertEqual(final["excluded_test_rows"] == 0, objective == "pure_premium")

    def test_training_fit_unaffected_by_changed_holdout_outcomes(self):
        cfg = self.cfg()
        a = PricingLab(cfg)
        scores_a = a.fit()
        changed = pd.read_csv(self.source)
        changed.loc[changed.date == 2024, "count"] = 8
        changed.to_csv(self.source, index=False)
        b = PricingLab(cfg)
        scores_b = b.fit()
        self.assertEqual(scores_a, scores_b)
        self.assertEqual(a.split, b.split)
        self.assertNotEqual(a.freeze_id, b.freeze_id)

    def test_judgement_separate_and_unseen_features_go_unseen(self):
        lab = PricingLab(self.cfg())
        lab.fit()
        self.assertFalse(lab.driver_stability()["rows"])  # one date in validation
        out = lab.judgement_bridge([dict(feature="age", segment="[25, 40)", multiplier=1.1,
                                         reference="REVIEW", reason="Documented sensitivity")])
        self.assertGreater(out["adjusted"]["predicted_total"], out["technical"]["predicted_total"])
        self.assertEqual(lab.report()["test_state"], "sealed")
        self.assertEqual(out["technical"], lab.judgement_bridge([])["technical"])
        json.dumps(lab.report(), allow_nan=False)

    def test_reviewed_model_choice_is_recorded_not_inferred(self):
        lab = PricingLab(self.cfg(selection_model="constant", selection_reason="Approved benchmark control"))
        lab.fit()
        self.assertEqual(lab.report()["selected_model"], "constant")
        self.assertEqual(lab.report()["selection_rule"], "reviewed choice after common validation")
        self.assertEqual(lab.open_test(lab.freeze_id)["model"], "constant")
        with self.assertRaisesRegex(ValueError, "selection_reason"):
            self.cfg(selection_model="constant")

    def test_cli_releases_only_matching_selected_fit_and_never_overwrites(self):
        from dataclasses import asdict
        config = self.source.with_suffix(".json")
        cfg = {**asdict(self.cfg()), "path": self.source.name}
        config.write_text(json.dumps(cfg), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(main(["--config", str(config)]), 0)
        interim = json.loads(stdout.getvalue())
        self.assertIsNone(interim["test"])
        self.assertEqual(interim["test_state"], "sealed")
        output = config.with_suffix(".out.json")
        args = ["--config", str(config), "--holdout", interim["freeze_id"], "--out", str(output)]
        self.assertEqual(main(args), 0)
        final = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(final["test"]["model"], interim["selected_model"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(args)

    def test_leakage_roles_and_invalid_losses_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "quote-time"):
            self.cfg(numeric=["age", "count"], splines={})
        data = pd.read_csv(self.source)
        data.loc[(data.date == 2022) & (data["count"] == 1), "loss"] = -1
        data.to_csv(self.source, index=False)
        lab = PricingLab(self.cfg(objective="severity", loss="loss"))
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            lab.prepare()


if __name__ == "__main__":
    unittest.main()
