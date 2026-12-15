"""No redistribution: the full-filing regression runs when the local source exists."""

import csv
from datetime import date
from decimal import Decimal as D
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from general_insurance import planning as p

FILING = Path(__file__).resolve().parents[1] / "data" / "afg-20251231.htm"
HEADER = ",".join(p.HEADER) + "\n"
ROW = "casualty,claims_lae,5,2026-12-31,2026-02-25,2026-12-31,scenario,actuarial,Stress,Illustrative\n"


class Planning(unittest.TestCase):
    def test_amount_bridge_recomputes_without_touching_baseline_or_inventing_other_premium(self):
        base = {line: p.Account(D(100), D(60), D(20)) for line in ("property_transport", "casualty", "financial")}
        base["other_lines"] = p.Account(None, D(6), None)
        base["pc_total"] = p.aggregate(base)
        changes = {("casualty", "claims_lae"): D("0.05"), ("financial", "premium"): D("-1"),
                   ("other_lines", "claims_lae"): D("-0.5"), ("property_transport", "expenses"): D("0.25")}
        selected = p.scenario(base, changes)
        self.assertEqual(base["pc_total"].result, 54)
        self.assertEqual(selected["pc_total"].result, -51)
        self.assertEqual(selected["pc_total"].margin_pct, D("-25.5"))
        self.assertIsNone(selected["other_lines"].premium)
        self.assertIsNone(selected["financial"].margin_pct)
        self.assertEqual(list(p.bridge("test", base, selected))[-1][2:8], (54, -100, 0, -5, -51, 0))
        self.assertEqual(p.scenario(base, {}), base)

    def test_reject_late_mixed_unsupported_and_duplicate_changes(self):
        for change in ("", ROW * 2, ROW.replace("casualty", "pc_total"),
                       ROW.replace("casualty,claims_lae", "other_lines,premium"),
                       ROW.replace(",5,", ",NaN,"), ROW.replace(",5,", ",-100.1,"),
                       ROW.replace("2026-02-25", "2026-02-26"), ROW.replace("2026-12-31,scenario", "2026-02-24,scenario"),
                       ROW.replace("2026-12-31", "2027-12-31"), ROW.replace("Stress", ""),
                       ROW + ROW.replace("scenario", "approved").replace("casualty", "financial")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                p.selections((HEADER + change).encode(), p.FILED)
        with self.assertRaises(ValueError):
            p.selections(None, date(2026, 2, 24))
        rates, _ = p.selections((HEADER + ROW).encode(), p.FILED)
        self.assertEqual(rates, {("casualty", "claims_lae"): D("0.05")})

    def test_wrong_filing_stops_before_output(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / "wrong.htm"
            source.write_bytes(b"<html/>")
            out = Path(folder) / "out"
            with self.assertRaisesRegex(ValueError, "original SEC"):
                p.run(source, out, p.FILED)
            self.assertFalse(out.exists())

    @unittest.skipUnless(FILING.is_file(), "Supply original 10-K in data/ as documented")
    def test_original_filing_double_reconciliation_and_scenario(self):
        with TemporaryDirectory() as folder:
            flat, stress, csv_path = [Path(folder) / name for name in ("flat", "stress", "stress.csv")]
            csv_path.write_text(HEADER + ROW, encoding="utf-8")
            p.run(FILING, flat, p.FILED)
            p.run(FILING, stress, p.FILED, csv_path)
            self.assertEqual((flat / "history.csv").read_bytes(), (stress / "history.csv").read_bytes())
            with (stress / "history.csv").open() as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 15)
            self.assertTrue(all(r["reported_f15_m"] == r["result_m"] == r["reported_f14_m"] for r in rows))
            self.assertEqual([r["result_m"] for r in rows if r["line"] == "pc_total"], ["631", "620", "629"])
            with (stress / "bridge.csv").open() as f:
                total = list(csv.DictReader(f))[-1]
            self.assertEqual(total["closing_result_m"], "521.45")
            self.assertEqual(json.loads((stress / "manifest.json").read_text())["selection"], "scenario")
            with self.assertRaises(FileExistsError):
                p.run(FILING, flat, p.FILED)
