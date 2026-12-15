import csv
from decimal import Decimal
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from general_insurance.statistics import Artifact, OECD_COLS, assemble
from general_insurance.statistics import claims


def row(market, year, measure, value):
    return {**claims.SCOPE, "REF_AREA": market, "TIME_PERIOD": year, "MEASURE": measure,
            "CONTRACT_TYPE": claims.CONTRACTS[measure], "OBS_VALUE": value, "OBS_STATUS": "A",
            "CONF_STATUS": "F", "CURRENCY": claims.CURRENCIES[market]}


def artifact(rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=OECD_COLS)
    writer.writeheader()
    writer.writerows(rows)
    return Artifact(claims.SOURCE, claims.URL, "2026-12-16T00:00:00Z", "fixture", stream.getvalue().encode())


class ClaimsTest(unittest.TestCase):
    def test_native_growth_keeps_fiscal_dates_and_does_not_impute(self):
        raw = [row("AUS", "2024", "CLM", "100"), row("AUS", "2025", "CLM", "118"),
               row("AUS", "2024", "GRS", "200"), row("AUS", "2025", "GRS", "212"),
               row("USA", "2024", "CLM", ""), row("JPN", "2025", "GRS", "400")]
        with patch.multiple(claims, ROWS=len(raw), SHA=claims.canonical_sha(raw)):
            records = claims.parse(artifact(raw[::-1]))
            result = claims.compare(records)
            aus, usa, jpn = [next(r for r in result["data"] if r["market"] == m) for m in ("AUS", "USA", "JPN")]
            self.assertEqual(aus["later_period_end"], "2025-06-30")
            self.assertEqual(jpn["later_period_end"], "2026-03-31")
            self.assertEqual(aus["paid_minus_written_growth_pp"], "+12.000000")
            self.assertIsNone(usa["paid_minus_written_growth_pp"])
            self.assertEqual(usa["paid_claims_comparison"], "2024 source blank; 2025 has no source row")
            self.assertIn("Not comparable", result["apra_join"])
            self.assertIn("Not calculated", result["combined_ratio"])
            reviewed = {"version": "fiscal-test-v1", "overrides": [{
                "id": "reviewed-break", "key": "oecd-claims:AUS:2025:CLM", "field": "comparison_break",
                "old": "unannotated", "new": "Review basis", "effective_from": "2024-07-01",
                "effective_to": "2025-06-30", "recorded_on": "2026-12-16",
                "reason": "Illustrative audit", "evidence": "https://example.com",
                "reviewer_role": "statistics reviewer",
            }]}
            report = assemble([artifact(raw)], mapping=json.dumps(reviewed).encode(), as_of="2026-12-16")
            r = report["oecd_claims"]["data"][0]
            self.assertEqual(r["gross_paid_2025_millions"], "118")
            self.assertIsNone(r["paid_minus_written_growth_pp"])
            self.assertIsNotNone(r["written_premiums_growth_pct"])
            self.assertEqual(report["override_audit"][0]["status"], "applied")

    def test_pin_and_selector_fail_closed(self):
        r = row("DEU", "2025", "CLM", "100")
        with patch.multiple(claims, ROWS=1, SHA=claims.canonical_sha([r])):
            for field, value in (("CURRENCY", "USD"), ("UNIT_MULT", "0"), ("INSURANCE_BUSINESS", "_T"),
                                 ("OWNERSHIP", "DOM"), ("CONTRACT_TYPE", "_T")):
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "outside"):
                    claims.parse(artifact([dict(r, **{field: value})]))
            with self.assertRaisesRegex(ValueError, "duplicate"):
                claims.parse(artifact([r, r]))
            with self.assertRaisesRegex(ValueError, "canonical"):
                claims.parse(artifact([dict(r, OBS_VALUE="200")]))
            records = claims.parse(artifact([r]))
            self.assertEqual(records[0]["source_row"], 2)

    @unittest.skipUnless(os.environ.get("GI_STATS_CLAIMS_CSV") and os.environ.get("GI_STATS_BASE_CSV"),
                         "set GI_STATS_CLAIMS_CSV and GI_STATS_BASE_CSV to verified OECD files")
    def test_cli_against_published_oecd_extract(self):
        base = Path(os.environ["GI_STATS_BASE_CSV"])
        values = Path(os.environ["GI_STATS_CLAIMS_CSV"])
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "result"
            run = [sys.executable, "-m", "general_insurance.statistics", "--oecd-csv", str(base),
                   "--oecd-claims-csv", str(values), "--out", str(out)]
            subprocess.run(run, check=True, capture_output=True, text=True)
            report = json.loads((out / "report.json").read_text())
            self.assertEqual(report["outcome"], "complete")
            self.assertEqual(len(report["observations"]), 50)
            lens = report["oecd_claims"]
            self.assertEqual(lens["both_movements"], 9)
            markets = {r["market"]: r for r in lens["data"]}
            self.assertEqual(markets["AUS"]["gross_paid_2025_millions"], "43924")
            self.assertEqual(markets["AUS"]["gross_written_2025_millions"], "70262.092")
            gap = Decimal(100) * (Decimal("43924") / Decimal("37177.436")
                                  - Decimal("70262.092") / Decimal("66200"))
            self.assertEqual(markets["AUS"]["paid_minus_written_growth_pp"], f"{gap:+.6f}")
            self.assertIsNone(markets["USA"]["paid_claims_growth_pct"])
            self.assertEqual(markets["JPN"]["later_period_end"], "2026-03-31")
            self.assertEqual((out / "raw-oecd-claims.csv").read_bytes(), values.read_bytes())
            self.assertIn("2025 **reference years**", (out / "summary.md").read_text())
            with (out / "oecd-claims-premiums.csv").open(newline="") as f:
                self.assertEqual(len(list(csv.DictReader(f))), 14)


if __name__ == "__main__":
    unittest.main()
