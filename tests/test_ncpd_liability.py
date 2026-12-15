import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from general_insurance.commercial import ncpd_liability as n


class LiabilityTests(unittest.TestCase):
    def test_new_report_count_does_not_resolve_withheld_or_misdated_rows(self):
        band = n.LIMIT_BANDS[0]
        claims = [
            (2020, 2020, 2020, 2020, None, "PUB", "PL", band, "Trade", 3, 0, 0, 120),
            (2021, 2020, 2020, 2020, None, "PUB", "PL", band, "Trade", 1, 0, 0, -20),
            (2021, "*", 2020, 2021, None, "PUB", "PL", band, "Trade", 4, 0, 0, 9_000),
        ]
        c, audit = n.aggregate(claims, "claims")
        cell = c[2020, "PUB", band, "Trade"]
        self.assertTrue(cell.count_incomplete)
        self.assertEqual(sum(cell.values), 100)
        self.assertEqual(audit["potential_scope_unresolved_rows"], 1)

    def test_match_does_not_impute_zero_and_reports_visible_denominator(self):
        band = n.LIMIT_BANDS[0]
        policy = [
            (p, 2020, "PUB", "PL", band, occ, 100, 0, 800, 0)
            for p in range(2020, 2024) for occ in ("Matched", "No claim publication")
        ]
        claims = [
            (2020, 2020, 2020, 2020, None, "PUB", "PL", band, "Matched", 3, 0, 0, 600),
        ]
        result, audit = n.match(n.aggregate(policy, "policy")[0], n.aggregate(claims, "claims")[0])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].reports, 3)
        self.assertEqual(audit[2020]["policy_only_cells"], 1)
        self.assertEqual(audit[2020]["known_eligible_policy_weighted_risk"], 800)
        self.assertEqual(audit[2020]["paired_weighted_risk"], 400)
        with self.assertRaisesRegex(ValueError, "documented historical"):
            n.fit(result)

    def test_pin_precedes_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "bad.zip"
            source.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "Wrong APRA"):
                n.load(source, "policy")

    @unittest.skipUnless(os.environ.get("GI_NCPD_POLICY_ZIP") and os.environ.get("GI_NCPD_CLAIMS_ZIP"),
                         "set GI_NCPD_POLICY_ZIP and GI_NCPD_CLAIMS_ZIP to the official APRA archives")
    def test_public_archive_entrypoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            command = [sys.executable, "-m", "general_insurance.commercial.ncpd_liability",
                       "--policy", os.environ["GI_NCPD_POLICY_ZIP"],
                       "--claims", os.environ["GI_NCPD_CLAIMS_ZIP"], "--out", str(out)]
            subprocess.run(command, check=True, capture_output=True, text=True)
            result = json.loads((out / "result.json").read_text())
            both = result["scores"]["paired_all"]
            self.assertEqual(both["cells"], 89)
            self.assertEqual(both["incurred_aud"], 274_048_668)
            self.assertAlmostEqual(both["credibility_absolute_error_per_risk_aud"], 110.1321133)
            self.assertAlmostEqual(both["pooled_absolute_error_per_risk_aud"], 135.4454215)
            self.assertLess(both["credibility_aggregate_bias_pct"], -25)
            self.assertAlmostEqual(result["paired_share_of_known_policy_weighted_risk"]["2020"], .77890402)
            with (out / "test_cells.csv").open(newline="") as stream:
                rows = list(csv.DictReader(stream))
                self.assertEqual({row["underwriting_year"] for row in rows}, {"2020", "2021"})
                self.assertEqual({row["product"] for row in rows}, {"PUB"})
                self.assertEqual(sum(not row["visible_new_reports"] for row in rows), 12)


if __name__ == "__main__":
    unittest.main()
