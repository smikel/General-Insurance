"""Offline unit checks and optional official insurance CPI release replay."""
import csv
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from general_insurance.insurance_cpi import (
    ABS, AU_LABEL, BLS, Observation, at, comparison_rows, pct, read_abs, read_bls, validate_month,
)

ROOT = Path(__file__).resolve().parents[1]


def cli(*args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "general_insurance", "insurance_cpi", *args],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )


class InsuranceCPITest(unittest.TestCase):
    def test_own_base_and_nearest_date_is_not_a_substitute(self):
        # A fabricated data cohort for the arithmetic only. Official runs
        # below exercise publisher input fingerprints and observed results.
        series = BLS[0].series_id
        obs = lambda x: Observation(Decimal(x), "test cell")
        observations = {
            "2025-09": obs("200"),
            "2025-10": Observation(None, status="publisher_marked_missing"),
            "2026-09": obs("220"), "2026-10": obs("210"), "2026-11": obs("220"),
        }
        rows = {r[0]: r for r in comparison_rows({series: observations}, [(series, "sample")], "2025-09")}
        self.assertEqual(rows["2025-09"][10], Decimal("100.0000"))
        self.assertEqual(rows["2026-10"][10], Decimal("105.0000"))
        self.assertEqual(rows["2026-10"][14], Decimal("-4.5455"))
        self.assertEqual(rows["2026-10"][19:21], (None, "prior_publisher_marked_missing"))
        self.assertEqual(rows["2026-11"][19:21], (None, "prior_publisher_row_absent"))
        self.assertEqual(pct(obs("90"), obs("100")), Decimal("-10.0000"))
        self.assertEqual(at({}, ABS[0].series_id, "2026-11").status, "after_reviewed_release")
        self.assertEqual(at({}, ABS[0].series_id, "2024-01").status, "before_reviewed_history")

    def test_bls_pin_checks_observations_but_does_not_depend_on_transport_metadata(self):
        series = BLS[0].series_id
        record = {"year": "2024", "period": "M01", "value": "100.000", "footnotes": [{}]}
        fingerprint = sha256(json.dumps({"observations": [["2024-01", "100.000", []]], "series": series},
                                        sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        source = replace(BLS[0], pin=fingerprint)
        dataset = dict(seriesID=series, data=[record])
        payload = dict(status="REQUEST_SUCCEEDED", message=[], Results={"series": [dataset]}, responseTime=1)
        encode = lambda: json.dumps(payload, indent=2).encode()
        received, observed_pin = read_bls(encode(), source)
        self.assertEqual(received["2024-01"].value, Decimal("100.000"))
        self.assertEqual(observed_pin, fingerprint)
        payload["responseTime"] = 20
        self.assertEqual(read_bls(encode(), source)[1], fingerprint)
        record["value"] = "101"
        with self.assertRaisesRegex(ValueError, "differ from the reviewed"):
            read_bls(encode(), source)
        dataset["data"].append(dict(record))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            read_bls(encode(), source)
        dataset["seriesID"] = BLS[1].series_id
        with self.assertRaisesRegex(ValueError, "exact unadjusted"):
            read_bls(encode(), source)

    def test_changed_abs_edition_and_bad_base_format_stop(self):
        with self.assertRaisesRegex(ValueError, "October 2026 release"):
            read_abs(b"incorrect publisher workbook", ABS[0])
        for bad in ("2025-9", "2025-13", "2025-09-01", None):
            with self.subTest(value=bad), self.assertRaisesRegex(ValueError, "YYYY-MM"):
                validate_month(bad)

    @unittest.skipUnless(os.environ.get("GI_INSURANCE_CPI_INPUT_DIR"), "set GI_INSURANCE_CPI_INPUT_DIR to the original publisher files")
    def test_actual_publisher_input_cli_replay_and_missing_base_gate(self):
        inputs = os.environ["GI_INSURANCE_CPI_INPUT_DIR"]
        with TemporaryDirectory() as d:
            out, replay, rejected = [Path(d) / folder for folder in ("run", "replay", "reject")]
            run = cli("--input-dir", inputs, "--out", str(out))
            self.assertEqual(run.returncode, 0, run.stderr)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["latest_common_observed_month"], "2026-10")
            self.assertEqual({k: v["numeric_months"] for k, v in manifest["series"].items()},
                             {"CUUR0000SETE": 33, "CUUR0000SEHD": 34, "A130392635T": 31})
            with (out / "insurance-indexes.csv").open(encoding="utf-8", newline="") as f:
                data = {(row["month"], row["series_id"]): row for row in csv.DictReader(f)}
            self.assertEqual(len(data), 105)
            for code, value in [("CUUR0000SETE", "95.9711"), ("CUUR0000SEHD", "103.1536"), ("A130392635T", "105.7700")]:
                self.assertEqual(data["2026-10", code]["rebased_index"], value)
            for code in ("CUUR0000SETE", "CUUR0000SEHD"):
                self.assertEqual(data["2025-10", code]["observation_status"], "publisher_marked_missing")
                self.assertEqual(data["2026-10", code]["annual_pct"], "")
            self.assertEqual(data["2025-11", "CUUR0000SETE"]["observation_status"], "publisher_row_absent")
            self.assertEqual(data["2026-11", "CUUR0000SETE"]["annual_pct"], "")
            self.assertEqual(data["2026-11", "CUUR0000SETE"]["monthly_pct"], "0.4773")
            self.assertEqual(data["2026-11", "CUUR0000SEHD"]["annual_pct"], "3.1198")
            self.assertEqual(data["2026-10", "A130392635T"]["annual_pct"], "5.1287")
            with (out / "abs-headline-contributions.csv").open(encoding="utf-8", newline="") as f:
                contributions = {r["change_window_months"]: r for r in csv.DictReader(f) if r["month"] == "2026-10"}
            self.assertEqual(contributions["12"]["published_contribution_pp"], "0.069")
            self.assertEqual(contributions["1"]["published_contribution_pp"], "0.0045")
            self.assertEqual(contributions["12"]["basket"], AU_LABEL)
            result = cli("--input-dir", str(out / "inputs"), "--out", str(replay))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual({p.relative_to(out): p.read_bytes() for p in out.rglob("*") if p.is_file()},
                             {p.relative_to(replay): p.read_bytes() for p in replay.rglob("*") if p.is_file()})
            result = cli("--input-dir", inputs, "--base-month", "2025-10", "--out", str(rejected))
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("Base month must be an observed", result.stderr)
            self.assertFalse(rejected.exists())


if __name__ == "__main__":
    unittest.main()
