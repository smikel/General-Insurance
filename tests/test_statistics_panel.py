import csv
import io
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from general_insurance.statistics import Artifact, OECD_COLS, OECD_SCOPE
from general_insurance.statistics.__main__ import main
from general_insurance.statistics.panel import DENS, PEN, TABLES, canonical_sha, compare, parse_panel


def raw(spec, market, year, value):
    return {
        **OECD_SCOPE, "REF_AREA": market, "TIME_PERIOD": year, "OBS_VALUE": value,
        "OBS_STATUS": "A", "CONF_STATUS": "F", "DECIMALS": spec.decimals,
        "MEASURE": spec.measure_code, "UNIT_MEASURE": spec.unit_code, "UNIT_MULT": "0", "CURRENCY": "USD",
    }


def encode(rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=OECD_COLS)
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def fixture():
    pen = [raw(PEN, "AUS", "2024", "2.0"), raw(PEN, "AUS", "2025", "2.3"),
           raw(PEN, "CAN", "2025", ""), raw(PEN, "JPN", "2025", "2.3"),
           raw(PEN, "OECD", "2025", "5.0")]
    den = [raw(DENS, "AUS", "2024", "1400"), raw(DENS, "AUS", "2025", "1500"),
           raw(DENS, "JPN", "2025", "800"), raw(DENS, "OECD", "2025", "1950")]
    overrides = {s.kind: replace(s, rows=len(rows), canonical_sha256=canonical_sha(rows))
                 for s, rows in ((PEN, pen), (DENS, den))}
    return pen, den, overrides


def art(spec, rows):
    return Artifact(spec.kind, spec.url, "2026-12-15T00:00:00+00:00", "fixture", encode(rows))


class PanelTest(unittest.TestCase):
    def test_canonical_pin_ignores_row_order_but_refuses_revisions_and_duplicates(self):
        pen, _, pins = fixture()
        with patch.dict(TABLES, pins):
            self.assertEqual(len(parse_panel(art(PEN, list(reversed(pen))))), len(pen))
            amended = [{**pen[0], "OBS_VALUE": "3.1"}, *pen[1:]]
            with self.assertRaisesRegex(ValueError, "canonical"):
                parse_panel(art(PEN, amended))
            with self.assertRaisesRegex(ValueError, "duplicate market-year"):
                parse_panel(art(PEN, pen+[pen[0]]))

    def test_counts_ties_and_source_missingness_are_distinct(self):
        pen, den, pins = fixture()
        with patch.dict(TABLES, pins):
            pr, dr = parse_panel(art(PEN, pen)), parse_panel(art(DENS, den))
        p = compare(pr+dr)
        self.assertTrue(p["numeric_coverage_aligned"])
        self.assertEqual(p["coverage"][-1]["numeric_penetration"], 2)
        self.assertEqual(p["coverage"][-1]["numeric_density"], 2)
        mp = {r["market"]: r for r in p["data"] if r["year"] == "2025"}
        self.assertEqual(mp["CAN"]["penetration_status"], "source blank")
        self.assertEqual(mp["CAN"]["density_status"], "no source row")
        self.assertIsNone(mp["OECD"]["penetration_rank_of_reporters"])
        self.assertEqual(mp["AUS"]["penetration_rank_of_reporters"], mp["JPN"]["penetration_rank_of_reporters"])
        self.assertEqual(mp["AUS"]["penetration_previous_year_change_pp"], "0.3")
        self.assertIsNone(compare(pr)["coverage"][-1]["numeric_density"])
        self.assertEqual(compare(pr)["data"][-1]["density_status"], "source not loaded")
        next(r for r in pr if r["market"]=="AUS" and r["period"]=="2025").update(
            comparison_break="example review", comparability="reviewed label")
        amended = {r["market"]: r for r in compare(pr+dr)["data"] if r["year"] == "2025"}
        self.assertIsNone(amended["AUS"]["penetration_rank_of_reporters"])
        self.assertIsNone(amended["AUS"]["penetration_previous_year_change_pp"])

    def test_cli_local_writes_panel_while_preserving_base_sources(self):
        pen, den, pins = fixture()
        small = [raw(PEN, c, y, "2.0") for c in ("AUS", "DEU", "USA") for y in ("2024", "2025")]
        with TemporaryDirectory() as path, patch.dict(TABLES, pins):
            root = Path(path)
            for name, rows in zip(("small.csv","pen.csv","den.csv"), (small, pen, den)):
                (root / name).write_bytes(encode(rows))
            args = ["--oecd-csv", str(root/"small.csv"), "--panel-penetration-csv", str(root/"pen.csv"),
                    "--panel-density-csv", str(root/"den.csv"), "--out", str(root/"out")]
            self.assertEqual(main(args), 0)
            report = json.loads((root/"out"/"report.json").read_text())
            self.assertEqual(report["outcome"], "complete")
            self.assertIn("oecd_panel", report)
            self.assertEqual([r["numerically_equal"] for r in report["oecd_panel"]["small_oecd_probe_comparison"]],
                             [True, False])
            self.assertTrue((root/"out"/"oecd-peer-panel.csv").is_file())
            self.assertEqual((root/"out"/"raw-oecd-density-panel.csv").read_bytes(), encode(den))
            self.assertEqual(len([r for r in report["observations"] if r["source"]=="oecd"]), 6)


if __name__ == "__main__":
    unittest.main()
