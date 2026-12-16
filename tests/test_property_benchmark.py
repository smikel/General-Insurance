"""Run the rule checks and, optionally, the exact public property benchmark."""

from contextlib import redirect_stderr
import csv
from dataclasses import replace
from decimal import Decimal
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from general_insurance.commercial import property_benchmark as prop


def sample():
    return {
        year: [
            prop.PolicyYear(
                str(100000 + key), year, 500, 2_000, 1,
                Decimal(10 * (year - 2005)),
            )
            for key in range(30)
        ]
        for year in prop.EXPECTED_COUNTS
    }


class PropertyBenchmarkTests(unittest.TestCase):
    def test_period_firewalls_do_not_leak_loss_or_policy_id(self):
        data = sample()
        rates, chosen, validation, holdout = prop.compare(data)
        changed = dict(data)
        changed[2010] = [
            replace(row, key=str(int(row.key) + 50), loss=row.loss * 12)
            for row in data[2010]
        ]
        same_rates, same_chosen, same_validation, different_holdout = prop.compare(changed)
        self.assertEqual((rates, chosen, validation), (same_rates, same_chosen, same_validation))
        self.assertNotEqual(holdout, different_holdout)
        changed[2009] = [replace(row, loss=row.loss * 2) for row in data[2009]]
        self.assertEqual(rates, prop.compare(changed)[0])
        self.assertEqual(rates["pooled_coverage_rate"], Decimal("0.01"))
        self.assertAlmostEqual(rates["recency_coverage_rate"], Decimal(17) / 1400)

    def test_exact_deductible_and_thin_support_are_not_imputed(self):
        data = sample()
        data[2010][0] = replace(data[2010][0], key="999999", deductible=750)
        rates, *_ = prop.compare(data)
        rows = {
            (r["group"], r["level"]): r
            for r in prop.calibration(data, 2010, rates)
        }
        small = rows["exact_deductible_usd", "750"]
        self.assertEqual(small["exact_deductible_dev_rows"], 0)
        self.assertEqual(small["calibration_status"], "thin_or_unseen")
        self.assertIsNone(small["pooled_coverage_rate_ae"])
        self.assertEqual(rows["policy_history_cohort", "first_observed_in_file"]["policy_years"], 1)
        supported = rows["unchanged_exact_deductible_usd", "500"]
        self.assertEqual(supported["policy_years"], 29)
        self.assertEqual(supported["calibration_status"], "supported_descriptively")

    def test_duplicate_and_incompatible_units_fail(self):
        header = ",".join(prop.FIELDS)
        row = "120002,2006,999,500,285000,1,1,0,3,1,221.50"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            prop.parse((header + "\n" + row + "\n" + row + "\n").encode())
        with self.assertRaisesRegex(ValueError, "insured value"):
            prop.parse((header + "\n" + row.replace("285000", "0") + "\n").encode())
        with self.assertRaisesRegex(ValueError, "zero reported loss"):
            prop.parse((header + "\n" + row.replace("221.50", "0") + "\n").encode())

    def test_wrong_source_stops_before_writing(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            source, out = root / "source.csv", root / "out"
            source.write_bytes(b"not the pinned source")
            with redirect_stderr(io.StringIO()):
                self.assertEqual(prop.main(["--input", str(source), "--out", str(out)]), 2)
            self.assertFalse(out.exists())

    @unittest.skipUnless(os.environ.get("GI_PROPERTY_SOURCE"), "exact textbook CSV is optional")
    def test_real_source_through_cli_reconciles_and_fails_holdout(self):
        source = Path(os.environ["GI_PROPERTY_SOURCE"]).resolve(strict=True)
        grouped = prop.load(source)
        self.assertEqual({k: len(v) for k, v in grouped.items()}, prop.EXPECTED_COUNTS)
        self.assertEqual(sum(map(len, grouped.values())), 5639)
        with TemporaryDirectory() as work:
            out = Path(work) / "benchmark"
            args = [
                sys.executable, "-B", "-m", "general_insurance.commercial.property_benchmark",
                "--input", str(source), "--out", str(out),
            ]
            run = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            manifest = json.loads((out / "manifest.json").read_bytes())
            self.assertEqual(manifest["chosen_on_2009"], "recency_coverage_rate")
            self.assertFalse(manifest["chosen_has_lower_abs_2010_bias"])
            for name, digest in manifest["output_hashes"].items():
                self.assertEqual(hashlib.sha256((out / name).read_bytes()).hexdigest(), digest)
            with (out / "period_comparison.csv").open(newline="") as stream:
                choice, final = list(csv.DictReader(stream))
            self.assertEqual(choice["year"], "2009")
            self.assertEqual(final["year"], "2010")
            self.assertEqual(final["reported_claim_count"], "1377")
            self.assertEqual(final["insured_value_usd"], "45778697669")
            self.assertEqual(Decimal(final["reported_loss_usd"]), Decimal("36659305.92"))
            self.assertAlmostEqual(float(final["pooled_coverage_rate_bias_pct"]), -48.01481213)
            self.assertAlmostEqual(float(final["recency_coverage_rate_bias_pct"]), -54.84563217)
            self.assertEqual(subprocess.run(args, capture_output=True).returncode, 2)
            self.assertEqual(json.loads((out / "manifest.json").read_bytes()), manifest)


if __name__ == "__main__":
    unittest.main()
