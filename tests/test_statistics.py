import csv
import hashlib
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from decimal import Decimal
from unittest.mock import patch

from general_insurance import statistics as stats
from general_insurance.statistics.__main__ import main, write_rows

STAMP = "2026-12-15T10:00:00+00:00"
PINNED_OECD = {
    ("AUS", "2024"): "2.382", ("AUS", "2025"): "2.415",
    ("DEU", "2024"): "3.831", ("DEU", "2025"): "3.978",
    ("USA", "2024"): "7.763", ("USA", "2025"): "8.174",
}


def artifact(values=None, update=None, first_headers=None):
    data = io.StringIO(newline="")
    rows = csv.DictWriter(data, fieldnames=first_headers or stats.OECD_COLS)
    rows.writeheader()
    for (country, year), value in (values if values is not None else PINNED_OECD).items():
        row = {**stats.OECD_SCOPE, "REF_AREA": country, "TIME_PERIOD": year,
               "OBS_VALUE": value, "OBS_STATUS": "A", "CONF_STATUS": "F", "UNIT_MULT": "0",
               "CURRENCY": "USD", "DECIMALS": "1"}
        if update:
            row.update(update)
        rows.writerow(row)
    return stats.Artifact("oecd", stats.OECD_URL, STAMP, "test fixture", data.getvalue().encode())


def mapping(**kwargs):
    return json.dumps({"version": "sample-v1", "overrides": [{
        "id": "aus-2025-note", "key": "oecd:AUS:2025", "field": "scope",
        "old": "non-life direct business", "new": "reviewed non-life perimeter",
        "effective_from": "2025-01-01", "effective_to": "2025-12-31",
        "recorded_on": "2026-12-15", "reason": "Example judgment; published scope remains available",
        "evidence": "https://www.oecd.org/en/publications/global-insurance-market-trends-2026_c8be6585-en.html",
        "reviewer_role": "statistics reviewer", **kwargs,
    }]}).encode()


class StatisticsTests(unittest.TestCase):
    def test_original_values_and_units(self):
        stream = artifact()
        report = stats.assemble([stream])
        self.assertEqual(report["outcome"], "complete")
        self.assertEqual({(r["market"], r["period"]): r["value"] for r in report["observations"]},
                         PINNED_OECD)
        row = report["observations"][0]
        self.assertEqual(row["raw"]["CURRENCY"], "USD")
        self.assertIsNone(row["currency"])
        self.assertEqual(row["unit"], "percent of GDP")
        self.assertIsNone(report["native_controls_before"][0]["sum_for_this_period_window"])
        self.assertEqual(report["sources"][0]["sha256"], hashlib.sha256(stream.content).hexdigest())
        self.assertIn("| AUS | 2.382% | 2.415% | 0.033 |", stats.render_markdown(report))

    def test_alignment_policy_preserves_raw_and_audits_break(self):
        report = stats.assemble([artifact()], mapping=mapping(), as_of="2026-12-16")
        published = report["observations"][1]
        self.assertEqual(published["scope"], "non-life direct business")
        self.assertEqual(published["raw"]["OBS_VALUE"], "2.415")
        self.assertEqual(report["comparison_view"][1]["scope"], "reviewed non-life perimeter")
        audit = report["override_audit"][0]
        self.assertEqual((audit["before"], audit["value_before"], audit["value_after"]),
                         ("non-life direct business", "2.415", "2.415"))
        self.assertIn("| AUS | 2.382% | 2.415% | not comparable", stats.render_markdown(report))
        self.assertEqual(report["native_controls_before"], report["native_controls_after"])
        self.assertIsNone(report["source_changes"])

    def test_future_and_partial_period_overrides_are_never_applied(self):
        f = stats.assemble([artifact()], mapping=mapping(), as_of="2026-12-14")
        h = stats.assemble([artifact()], mapping=mapping(effective_from="2025-06-01"), as_of="2026-12-16")
        self.assertEqual(f["override_audit"][0]["status"], "not yet known")
        self.assertEqual(h["override_audit"][0]["status"], "outside observation validity")

    def test_value_changes_and_wrong_prior_scope_rejected(self):
        with self.assertRaisesRegex(ValueError, "only scope"):
            stats.read_mapping(mapping(field="value"))
        with self.assertRaisesRegex(ValueError, "asserted old"):
            stats.assemble([artifact()], mapping=mapping(old="unknown"), as_of="2026-12-16")

    def test_coverage_missing_is_not_zero(self):
        changed = {**PINNED_OECD, ("AUS", "2025"): ""}
        changed.pop(("DEU", "2024"))
        report = stats.assemble([artifact(changed)])
        self.assertEqual(report["outcome"], "partial")
        self.assertEqual(report["missing_oecd_keys"], [("DEU", "2024")])
        self.assertIsNone(report["observations"][1]["value"])
        self.assertEqual(report["observations"][1]["conf_status"], "F")

    def test_bad_scope_units_headers_and_duplicates_fail_closed(self):
        for stream in (artifact(update={"UNIT_MULT": "6"}), artifact(update={"PREMIUMS": "NET"}),
                       artifact(first_headers=list(reversed(stats.OECD_COLS)))):
            with self.subTest(stream=stream.mode), self.assertRaises(ValueError):
                stats.parse_oecd(stream)
        source = artifact()
        data = source.content
        bad = replace(source, content=data + data.splitlines(keepends=True)[1])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            stats.parse_oecd(bad)

    def test_revision_is_separate_from_scope_edit(self):
        prior = stats.assemble([artifact()])["observations"]
        now = artifact({**PINNED_OECD, ("AUS", "2025"): "2.416"})
        result = stats.assemble([now], previous=prior, mapping=mapping(), as_of="2026-12-16")
        revisions = result["source_changes"]
        self.assertEqual([r["key"] for r in revisions], ["oecd:AUS:2025"])
        self.assertEqual((revisions[0]["old_value"], revisions[0]["new_value"]), ("2.415", "2.416"))
        self.assertEqual(result["override_audit"][0]["value_before"], "2.416")

    def test_requested_apra_failure_produces_partial_existing_oecd(self):
        bad = stats.Artifact("apra", stats.APRA_URL, STAMP, "test bad", b"not the workbook")
        report = stats.assemble([artifact(), bad])
        self.assertEqual(report["outcome"], "partial")
        self.assertEqual(len(report["observations"]), 6)
        self.assertIn("pinned November", report["issues"][0])

    def test_apra_discrete_quarters_are_not_differenced(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl optional for APRA")
        from xml.sax.saxutils import escape
        from zipfile import ZipFile

        def xml_row(i, values):
            out = []
            for j, v in enumerate(values):
                if v is None:
                    continue
                ref = f"{chr(65+j)}{i}"
                if j == 0 and i > 1:
                    out.append(f'<c r="{ref}" t="d"><v>{v}</v></c>')
                elif isinstance(v, int):
                    out.append(f'<c r="{ref}" t="n"><v>{v}</v></c>')
                else:
                    out.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(v)}</t></is></c>')
            return f'<row r="{i}">' + ''.join(out) + '</row>'

        ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        rows = [xml_row(1, stats.APRA_COLS), *(
            xml_row(i, (period, *stats.APRA_SCOPE, value))
            for i, (period, value) in enumerate(stats.APRA_CONTROL.items(), 2)
        )]
        stream = io.BytesIO()
        with ZipFile(stream, "w") as book:
            book.writestr("[Content_Types].xml",
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                '</Types>')
            book.writestr("xl/workbook.xml",
                f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets><sheet name="Database" sheetId="1" r:id="rId1"/></sheets></workbook>')
            book.writestr("xl/_rels/workbook.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="/xl/worksheets/sheet1.xml"/></Relationships>')
            book.writestr("xl/worksheets/sheet1.xml",
                f'<worksheet xmlns="{ns}"><dimension ref="A1:N13"/><sheetData>{"".join(rows)}</sheetData></worksheet>')
        data = stream.getvalue()
        fixture = stats.Artifact("apra", stats.APRA_URL, STAMP, "test APRA", data)
        with patch.object(stats, "APRA_SHA", hashlib.sha256(data).hexdigest()):
            report = stats.assemble([artifact(), fixture])
        self.assertEqual(report["outcome"], "complete")
        apra = [r for r in report["observations"] if r["source"] == "apra"]
        self.assertEqual(len(apra), 12)
        self.assertEqual(apra[-1]["value"], "19866000000")
        self.assertEqual(apra[-1]["period_basis"], "discrete quarter")
        self.assertIn("Definition mismatch", stats.render_markdown(report))
        self.assertIn("AUD 19,866,000,000", stats.render_markdown(report))

    def test_csv_does_not_execute_override_as_formula(self):
        report = stats.assemble([artifact()], mapping=mapping(new=" =1+1"), as_of="2026-12-16")
        stream = io.StringIO(newline="")
        write_rows(stream, report["comparison_view"])
        csv_rows = list(csv.DictReader(io.StringIO(stream.getvalue())))
        self.assertEqual(csv_rows[1]["scope"], "' =1+1")
        self.assertEqual(csv_rows[1]["value"], "2.415")

    def test_cli_output(self):
        buf = io.StringIO()
        with patch("general_insurance.statistics.__main__.download", return_value=artifact()), redirect_stdout(buf):
            outcome = main(["--stdout"])
        self.assertEqual(outcome, 0)
        self.assertEqual(json.loads(buf.getvalue())["outcome"], "complete")

    @unittest.skipUnless(os.environ.get("GI_STATS_LIVE") == "1", "live OECD test is opt-in")
    def test_live_oecd(self):
        report = stats.assemble([stats.download("oecd")])
        self.assertEqual(report["outcome"], "complete", report["issues"])
        self.assertEqual(len(report["observations"]), 6)
        self.assertTrue(all(0 < Decimal(r["value"]) < 100 for r in report["observations"]))

    @unittest.skipUnless(os.environ.get("GI_STATS_LIVE_APRA") == "1", "live APRA test is opt-in")
    def test_live_apra_pinned_control(self):
        rows = stats.parse_apra(stats.download("apra", timeout=30))
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[-1]["value"], "19866000000")


if __name__ == "__main__":
    unittest.main()
