"""Cutoff and original CAS other-liability calibration verification."""
import csv
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from threadpoolctl import threadpool_limits

from general_insurance.reserving import lagged_paid_gbm as base, paid_aggregate_calibration as m


class CalibrationContract(unittest.TestCase):
    def test_positive_multiplier_preserves_every_sign_and_zero(self):
        values = {base.CL: -20., base.BASE: 0.}
        after = m.apply_factors(values, {base.CL: 1.3, base.BASE: .5})
        self.assertEqual(after, {base.CL: -20., base.BASE: 0., m.PAIRED[base.CL]: -26., m.PAIRED[base.BASE]: 0.})
        with self.assertRaisesRegex(ValueError, "strictly positive"):
            m.apply_factors(values, {base.CL: 1.1, base.BASE: 0.})


@unittest.skipUnless(os.environ.get("GI_CAS_OTHER_LIABILITY"), "requires the original CAS other-liability file")
class RealOtherLiability(unittest.TestCase):
    def setUp(self):
        self.path = Path(os.environ["GI_CAS_OTHER_LIABILITY"])
        self.raw = m.read_source(self.path)
        self.cells = base.parse_paid(self.raw)

    def test_no_future_cash_affects_calibration_or_forecast(self):
        with self.assertRaisesRegex(ValueError, "past the frozen"):
            m.fit_factors(self.cells)
        changed = {k: replace(c, paid=c.paid * 50 + 5_000_000) if c.calendar > base.FINAL else c
                   for k, c in self.cells.items()}
        a, b = (base.cut(cells, base.FINAL) for cells in (self.cells, changed))
        self.assertEqual(a, b)
        with threadpool_limits(limits=1):
            before, after = (m.fit_factors(visible) for visible in (a, b))
            self.assertEqual(before, after)
            shape, factors, _, _, evidence = before
            self.assertEqual({r["cash_calendar"] for r in evidence}, {2005, 2006, 2007})
            self.assertTrue(all(r["training_label_calendar_limit"] <= r["valuation"] for r in evidence))
            demand = {shape: (base.BASE,)}
            anchors, pred, _ = base.forecast(a, base.FINAL, demand)
            _, other_preds, _ = base.forecast(b, base.FINAL, demand)
        self.assertEqual(pred, other_preds)
        sample, _ = base.assessment(self.cells, base.FINAL, anchors, pred, shape)
        changed_sample, _ = base.assessment(changed, base.FINAL, anchors, other_preds, shape)
        self.assertNotEqual([r[1] for r in sample], [r[1] for r in changed_sample])
        for _, cash, v in sample:
            p = m.apply_factors(v, factors)
            for model in m.RAW:
                self.assertEqual(v[model] < 0, p[m.PAIRED[model]] < 0)

    def test_actual_cli_reports_same_holdout_rows_and_frozen_source(self):
        self.assertEqual(len(self.cells), 22020)
        with TemporaryDirectory() as output:
            run = subprocess.run([sys.executable, "-m", "general_insurance.reserving.paid_aggregate_calibration",
                                  "--input", str(self.path), "--out", output], text=True, check=True, capture_output=True)
            self.assertIn("Paid cash calibration:", run.stdout)
            folder, = (Path(output) / "paid_aggregate_calibration").iterdir()
            manifest = json.loads((folder / "run_manifest.json").read_bytes())
            self.assertEqual(manifest["source_sha256"], m.SHA)
            self.assertEqual(manifest["calibration_cash_years"], [2005, 2006, 2007])
            self.assertEqual(manifest["frozen_cash_year"], 2008)
            self.assertIn("No predictions or negative recoveries were clipped", (folder / "REPORT.md").read_text())
            with (folder / "fixed_holdout.csv").open(encoding="utf-8-sig") as stream:
                final = [r for r in csv.DictReader(stream) if r["cohort"] == "all"]
            self.assertEqual([r["model"] for r in final], list(m.METHODS))
            self.assertEqual({int(r["matched"]) for r in final}, {1253})
            self.assertEqual({int(r["matched_entities"]) for r in final}, {220})
            self.assertEqual({float(r["actual_cash"]) for r in final}, {928857.})
            self.assertEqual({int(r["negative_actual_increments"]) for r in final}, {26})
            for row, expected in zip(final, (.43446511, .43564175, .39952119, .41318733)):
                self.assertAlmostEqual(float(row["wape"]), expected, places=6)
            with (folder / "bias_bridge.csv").open(encoding="utf-8-sig") as stream:
                bridge = list(csv.DictReader(stream))
            self.assertEqual({r["local_screen"] for r in bridge}, {"False"})
            rejected = Path(output) / "tampered.csv"
            rejected.write_bytes(self.raw + b"x")
            with self.assertRaisesRegex(ValueError, "pinned original"):
                m.read_source(rejected)


if __name__ == "__main__":
    unittest.main()
