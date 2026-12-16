"""Reconcile APRA's published quarterly general insurance capital figures."""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.request import urlopen

PUBLICATION = "https://www.apra.gov.au/news-and-publications/quarterly-general-insurance-performance-statistics"
SOURCE_URL = "https://www.apra.gov.au/system/files/2026-12/Quarterly%20general%20insurance%20institution-level%20statistics%20database%20-%20September%202023%20to%20September%202026_0.xlsx"
SOURCE_SHA256 = "205f30708e7b057a1c3b72ff5054a8dd553c88b944621bc7c119f53c63b6331b"
SPEC_URL = "https://www.apra.gov.au/system/files/2026-12/Quarterly%20general%20insurance%20institution-level%20statistics%20-%20specifications%20%281%29.xlsx"
SPEC_SHA256 = "24462bc8808b081799bc58f32f7c19db3444acae17248850616651f1349263ca"
LICENCE = "https://creativecommons.org/licenses/by/3.0/au/"
EDITION = date(2026, 12, 14)
FIRST, LAST = date(2023, 9, 30), date(2026, 9, 30)
MAX_SOURCE_BYTES = 12 * 1024 * 1024
SHEET = "Database - general insurers"
HEADER = (
    "Reporting Period Quarter", "Insurer name", "ABN", "Industry segment", "Industry segment group",
    "Branch insurer", "Restriction on authorisation", "Data item", "Subject", "Stock or flow", "Value",
)
BASE = "Non-branch insurer capital base"
PCA = "Prescribed capital amount"
EXCESS = "Capital in excess of prescribed capital amount"
BRANCH_BASE = "Branch insurer adjusted net assets in Australia"
NON_BRANCH = "Non-branch insurer"
BRANCH = "Branch insurer"
MAX_EXCESS_RESIDUAL_AUD = 1000
OBSERVATION_HEADER = (
    "quarter_end", "abn", "insurer_as_reported", "industry_segment_as_reported",
    "industry_segment_group_as_reported",
)


@dataclass(frozen=True)
class Observation:
    quarter: date
    abn: str
    insurer: str
    segment: str
    segment_group: str

    @property
    def row(self):
        return self.quarter, self.abn, self.insurer, self.segment, self.segment_group


@dataclass(frozen=True)
class Capital:
    observation: Observation
    capital_base: int
    pca: int
    published_excess: int
    source_cells: tuple[str, str, str]

    @property
    def excess(self):
        return self.capital_base - self.pca

    @property
    def residual(self):
        return self.excess - self.published_excess

    @property
    def coverage(self):
        return coverage(self.capital_base, self.pca)


def coverage(capital_base: int, pca: int) -> str:
    return f"{Decimal(capital_base) / Decimal(pca):.6f}"


def previous_quarter(quarter: date) -> date:
    return quarter.replace(day=1, month=quarter.month - 2) - timedelta(days=1)


def read_positions(rows):
    """Extract one row per published non-branch date and ABN; keep exclusions."""
    rows = iter(rows)
    if next(rows, None) != HEADER:
        raise ValueError("APRA quarter worksheet headers do not match the reviewed publication")
    groups = {}
    for number, row in enumerate(rows, 2):
        period, name, abn, segment, segment_group, basis, _, item, subject, kind, amount = row
        if item not in (BASE, PCA, EXCESS, BRANCH_BASE):
            continue
        if not isinstance(period, datetime):
            raise ValueError(f"Missing as-at date at source row {number}")
        quarter = period.date()
        if (quarter.month, quarter.day) not in ((3, 31), (6, 30), (9, 30), (12, 31)) or not FIRST <= quarter <= LAST:
            raise ValueError(f"Unsupported as-at quarter at source row {number}")
        if (subject, kind) != ("Capital adequacy", "Stock"):
            raise ValueError(f"Wrong capital measure basis at source row {number}")
        if not re.fullmatch(r"[0-9]{11}", str(abn)) or not all(
            isinstance(field, str) and field.strip() for field in (name, segment, segment_group)
        ):
            raise ValueError(f"Missing insurer identifiers at source row {number}")
        if basis not in (BRANCH, NON_BRANCH) or (item == BASE and basis != NON_BRANCH) or (
            item == BRANCH_BASE and basis != BRANCH
        ):
            raise ValueError(f"Branch basis mismatch at source row {number}")
        if type(amount) is not int or amount % 1000:
            raise ValueError(f"Missing or non-AUD-thousand capital amount at source row {number}")
        key = quarter, str(abn)
        obs = Observation(*key, name, segment, segment_group)
        saved_obs, saved_basis, facts = groups.setdefault(key, (obs, basis, {}))
        if obs != saved_obs or basis != saved_basis or item in facts:
            raise ValueError(f"Conflicting or duplicate capital data at source row {number}")
        facts[item] = amount, f"K{number}"

    actuals, excluded = [], []
    for obs, basis, facts in (groups[key] for key in sorted(groups)):
        metrics = (BASE if basis == NON_BRANCH else BRANCH_BASE, PCA, EXCESS)
        if set(facts) != set(metrics):
            raise ValueError(f"Incomplete capital controls for ABN {obs.abn} at {obs.quarter}")
        if basis == BRANCH:
            excluded.append((*obs.row, facts[BRANCH_BASE][1], "Category C: adjusted Australian net assets, not capital base"))
            continue
        amounts, cells = zip(*(facts[item] for item in metrics))
        record = Capital(obs, *amounts, cells)
        if record.pca <= 0:
            raise ValueError(f"Non-positive PCA for ABN {obs.abn} at {obs.quarter}; ratio not defined")
        if abs(record.residual) > MAX_EXCESS_RESIDUAL_AUD:
            raise ValueError(f"Published PCA excess not reconciled for ABN {obs.abn} at {obs.quarter}")
        actuals.append(record)
    if not actuals:
        raise ValueError("No reconciled non-branch capital observations found")
    return actuals, excluded


def read_release(raw: bytes):
    fingerprint = sha256(raw).hexdigest()
    if fingerprint != SOURCE_SHA256:
        raise ValueError("Workbook fingerprint does not match the reviewed APRA release (14 December 2026)")
    try:
        import openpyxl
    except ImportError as exc:
        raise ValueError("Install the pinned openpyxl dependency before running capital") from exc
    workbook = openpyxl.load_workbook(BytesIO(raw), read_only=True, data_only=True)
    try:
        return read_positions(workbook[SHEET].iter_rows(values_only=True))
    finally:
        workbook.close()


def movement_rows(actuals):
    """No movement is reported across an unobserved quarter."""
    indexed = {(record.observation.quarter, record.observation.abn): record for record in actuals}
    for current in actuals:
        obs = current.observation
        prior = indexed.get((previous_quarter(obs.quarter), obs.abn))
        if prior is None:
            continue
        base_change = current.capital_base - prior.capital_base
        pca_change = current.pca - prior.pca
        reported_change = current.published_excess - prior.published_excess
        yield (
            *obs.row, prior.observation.quarter, prior.coverage, current.coverage,
            base_change, pca_change, base_change - pca_change, reported_change,
            base_change - pca_change - reported_change,
        )


def write_csv(out, filename, headers, rows):
    with (out / filename).open("x", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)


def run(out, workbook, abns=None, shock=None, shock_date=None, rationale=None):
    if out.exists():
        raise ValueError("Choose a new output directory")
    abns = set(abns or ())
    if any(x is not None for x in (shock, shock_date, rationale)):
        if shock is None or shock <= 0 or shock_date is None or not rationale or len(abns) != 1:
            raise ValueError("A sensitivity requires one --abn, --stress-date, --stress-loss-aud and --stress-rationale")
        rationale = rationale.strip()
        if not 1 <= len(rationale) <= 500:
            raise ValueError("Supply a non-blank sensitivity rationale of at most 500 characters")
    if workbook is not None:
        with workbook.open("rb") as f:
            raw = f.read(MAX_SOURCE_BYTES + 1)
    else:
        with urlopen(SOURCE_URL, timeout=30) as f:
            raw = f.read(MAX_SOURCE_BYTES + 1)
    if len(raw) > MAX_SOURCE_BYTES:
        raise ValueError("APRA release exceeds the expected file size")
    actuals, excluded = read_release(raw)
    source_count, source_excluded_count = len(actuals), len(excluded)
    unsupported = abns.difference(record.observation.abn for record in actuals)
    if unsupported:
        raise ValueError("No non-branch capital observations for ABN(s): " + ", ".join(sorted(unsupported)))
    if abns:
        actuals = [record for record in actuals if record.observation.abn in abns]
        excluded = [row for row in excluded if row[1] in abns]

    sensitivity = None
    if shock is not None:
        matches = [record for record in actuals if record.observation.quarter == shock_date]
        if len(matches) != 1:
            raise ValueError("No reconciled observation for the selected stress date and ABN")
        sensitivity = matches[0]

    out.mkdir(parents=True, exist_ok=False)
    write_csv(out, "capital.csv", OBSERVATION_HEADER + (
        "capital_base_aud", "pca_aud", "coverage_x", "reported_excess_aud", "calculated_excess_aud",
        "calculated_less_reported_aud", "capital_base_cell", "pca_cell", "reported_excess_cell",
    ), ((*r.observation.row, r.capital_base, r.pca, r.coverage, r.published_excess, r.excess, r.residual,
         *r.source_cells) for r in actuals))
    write_csv(out, "movements.csv", OBSERVATION_HEADER + (
        "previous_quarter_end", "previous_coverage_x", "current_coverage_x", "capital_base_change_aud",
        "pca_change_aud", "calculated_excess_change_aud", "reported_excess_change_aud",
        "calculated_less_reported_change_aud",
    ), movement_rows(actuals))
    write_csv(out, "scope_exclusions.csv", OBSERVATION_HEADER + ("branch_net_assets_cell", "reason"), excluded)

    stress = None
    if sensitivity:
        r = sensitivity
        stressed_base = r.capital_base - shock
        write_csv(out, "sensitivity.csv", OBSERVATION_HEADER + (
            "actual_capital_base_aud", "capital_base_reduction_aud", "sensitivity_capital_base_aud",
            "unchanged_pca_aud", "actual_coverage_x", "sensitivity_coverage_x", "sensitivity_excess_to_pca_aud",
        ), [(*r.observation.row, r.capital_base, shock, stressed_base, r.pca, r.coverage,
             coverage(stressed_base, r.pca), stressed_base - r.pca)])
        stress = {
            "abn": r.observation.abn, "quarter_end": shock_date.isoformat(),
            "capital_base_reduction_aud": shock, "rationale": rationale,
            "interpretation": "Use reported PCA unchanged; arithmetic sensitivity only, not a regulatory model.",
        }
    exact = sum(record.residual == 0 for record in actuals)
    manifest = {
        "source": SOURCE_URL, "source_sha256": SOURCE_SHA256, "publication": PUBLICATION,
        "publisher": "Australian Prudential Regulation Authority (APRA)", "licence": LICENCE,
        "release_date": EDITION.isoformat(), "sheet": SHEET, "specification": SPEC_URL,
        "specification_sha256": SPEC_SHA256,
        "tool_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "basis": ("APRA quarterly Level 1 insurer accounts, non-branch only, unaudited; "
                  "not consolidated groups, domestic-only business or industry totals."),
        "vintage_limit": "All quarters are as reported in this edition, not point-in-time filing history.",
        "measurement_limit": ("Coverage = reported capital base / reported PCA; not PCR or an ICAAP target. "
                              "The published excess is not distributable capital or a compliance check."),
        "monetary_unit": "Whole Australian dollars, rounded to the nearest thousand by APRA",
        "capital_fields": {"capital_base_aud": BASE, "pca_aud": PCA, "reported_excess_aud": EXCESS},
        "excel_value_cell_sheet": SHEET,
        "abn_filter": sorted(abns), "source_non_branch_rows": source_count,
        "source_branch_exclusions": source_excluded_count,
        "observed_first_quarter": actuals[0].observation.quarter.isoformat(),
        "observed_last_quarter": actuals[-1].observation.quarter.isoformat(),
        "quarter_count": len({r.observation.quarter for r in actuals}),
        "insurer_count": len({r.observation.abn for r in actuals}),
        "reconciliation": {"exact_rows": exact, "rounding_rows": len(actuals) - exact,
                           "maximum_allowed_excess_residual_aud": MAX_EXCESS_RESIDUAL_AUD},
        "sensitivity": stress,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return (f"APRA Level 1 non-branch: {len(actuals)} insurer-quarters; "
            f"{exact} exact, {len(actuals) - exact} within A$1,000 rounding. "
            f"{source_excluded_count} branch insurer-quarters excluded in the source. Not a compliance assessment.")


def abn_arg(value):
    if not re.fullmatch(r"[0-9]{11}", value):
        raise argparse.ArgumentTypeError("ABN must be 11 digits without spaces")
    return value


def loss_arg(value):
    if not re.fullmatch(r"[1-9][0-9]{0,14}", value):
        raise argparse.ArgumentTypeError("Enter a positive whole-dollar loss in AUD without separators")
    return int(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--workbook", type=Path, help="Local original APRA 14 December 2026 quarterly workbook")
    source.add_argument("--download", action="store_true", help="Read the pinned public APRA workbook over HTTPS")
    parser.add_argument("--out", type=Path, required=True, help="New local output directory")
    parser.add_argument("--abn", type=abn_arg, action="append", help="Repeat to select multiple non-branch insurers")
    parser.add_argument("--stress-date", type=date.fromisoformat, help="Exact observed quarter end, YYYY-MM-DD")
    parser.add_argument("--stress-loss-aud", type=loss_arg, help="Positive whole-dollar reduction to capital base")
    parser.add_argument("--stress-rationale", help="Document why this hypothetical reduction was selected")
    args = parser.parse_args()
    try:
        print(run(args.out, args.workbook, args.abn, args.stress_loss_aud, args.stress_date, args.stress_rationale))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
