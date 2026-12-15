"""Fixed-sample audit of reporting maturity in the public APRA liability benchmark."""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
import json
from math import fsum, isclose
from pathlib import Path
import sys

from general_insurance.commercial.ncpd_liability import (
    LIMIT_BANDS, MASKED, PRODUCT, SOURCES, YEARS, aggregate, csv_text, load, match, numeric,
)

RELEASE = "https://www.apra.gov.au/news-and-publications/national-claims-and-policies-database-statistics"
NOTES = "https://www.apra.gov.au/national-claims-and-policies-database-ncpd-explanatory-notes"
LAST_REPORT_YEAR = 2024
TEST = YEARS["test"]
WINDOWS = ((3, 4), (4, 5))
ROUNDING_TOLERANCE_AUD = 0.005


@dataclass
class ClaimYear:
    rows: int = 0
    incurred: list = field(default_factory=list)
    paid: list = field(default_factory=list)

    def add(self, incurred, paid):
        self.rows += 1
        if numeric(incurred):
            self.incurred.append(incurred)
        if numeric(paid):
            self.paid.append(paid)

    @property
    def gross_incurred(self):
        return fsum(self.incurred) if self.rows and len(self.incurred) == self.rows else None

    @property
    def gross_paid(self):
        return fsum(self.paid) if self.rows and len(self.paid) == self.rows else None


def aggregate_claim_years(rows, role):
    """Tap the same verified source stream before the existing fixed-age aggregation."""
    if role != "claims":
        raise ValueError("The maturity reader requires the APRA claim workbook")
    periods = defaultdict(lambda: defaultdict(ClaimYear))

    # Each named group can have many accident/report/finalisation rows in a
    # reporting year. Preserve every signed observed movement in that group.
    def add_years():
        for row in rows:
            report, uw, _, _, _, product, line, band, group, _, _, paid, incurred = row
            if (type(uw) is int and uw in TEST and type(report) is int and uw <= report <= LAST_REPORT_YEAR
                    and product in PRODUCT and PRODUCT[product] == line and band in LIMIT_BANDS
                    and isinstance(group, str) and group not in MASKED):
                periods[(uw, product, band, group)][report].add(incurred, paid)
            yield row

    cells, audit = aggregate(add_years(), role)
    return cells, audit, periods


def cumulative_visible(periods, through):
    years = sorted(y for y in periods if y <= through)
    published = [periods[y].gross_incurred for y in years]
    if not published or any(x is None for x in published):
        return None, years
    return fsum(published), years


def reconcile(left, right):
    if not isclose(left, right, rel_tol=0, abs_tol=ROUNDING_TOLERANCE_AUD):
        raise ValueError("Reporting-age incurred bridge does not reconcile")


def inspect_cell(cohort, periods, before_age, later_age):
    """Compare only exact named endpoints, using the original age-four risk base."""
    year = cohort.year
    before_year, later_year = year + before_age - 1, year + later_age - 1
    base_incurred, base_years = cumulative_visible(periods, year + 3)
    if base_incurred is None:
        raise ValueError("The original age-four visible benchmark is unavailable")
    reconcile(base_incurred, cohort.incurred)

    old, earlier_years = cumulative_visible(periods, before_year)
    later, later_years = cumulative_visible(periods, later_year)
    previous, current = periods.get(before_year), periods.get(later_year)
    if later_year > LAST_REPORT_YEAR:
        status = "after_release"
    elif previous is None:
        status = "no_named_earlier_endpoint"
    elif current is None:
        status = "no_named_later_endpoint"
    elif old is None or later is None:
        status = "published_incurred_unavailable"
    else:
        status = "paired_published"
    paired = status == "paired_published"
    change = current.gross_incurred if paired else None
    paid = current.gross_paid if paired else None
    case = change - paid if paid is not None else None
    if paired:
        reconcile(later - old, change)

    return {
        "underwriting_year": year, "product": cohort.product, "indemnity_limit_band": cohort.limit_band,
        "occupation_group": cohort.occupation, "frozen_age4_weighted_risk": cohort.risk,
        "frozen_age4_incurred_aud": cohort.incurred, "baseline_visible_years": ";".join(map(str, base_years)),
        "from_reporting_age": before_age, "to_reporting_age": later_age,
        "from_reporting_year": before_year, "to_reporting_year": later_year, "status": status,
        "from_visible_years": ";".join(map(str, earlier_years)),
        "to_visible_years": ";".join(map(str, later_years)) if later_year <= LAST_REPORT_YEAR else None,
        "earlier_endpoint_rows": previous.rows if previous else None,
        "later_endpoint_rows": current.rows if current else None,
        "earlier_cumulative_incurred_aud": old if paired else None,
        "later_cumulative_incurred_aud": later if paired else None,
        "reported_incurred_movement_aud": change, "reported_paid_movement_aud": paid,
        "implied_case_movement_aud": case, "unsplit_movement_aud": change if paired and paid is None else None,
    }


def summarise(rows):
    if not rows:
        raise ValueError("No fixed benchmark cells for the requested transition")
    paired = [r for r in rows if r["status"] == "paired_published"]
    benchmark_risk = fsum(r["frozen_age4_weighted_risk"] for r in rows)
    paired_risk = fsum(r["frozen_age4_weighted_risk"] for r in paired)
    report = {
        "benchmark_cells": len(rows), "benchmark_age4_weighted_risk": benchmark_risk,
        "benchmark_age4_incurred_aud": fsum(r["frozen_age4_incurred_aud"] for r in rows),
        "statuses": dict(sorted(Counter(r["status"] for r in rows).items())),
        "paired_cells": len(paired), "paired_age4_weighted_risk": paired_risk,
        "share_of_frozen_age4_risk": paired_risk / benchmark_risk if benchmark_risk else None,
        "paired_with_complete_paid_data": sum(r["reported_paid_movement_aud"] is not None for r in paired),
    }
    keys = (
        "earlier_cumulative_incurred_aud", "later_cumulative_incurred_aud", "reported_incurred_movement_aud",
        "reported_paid_movement_aud", "implied_case_movement_aud", "unsplit_movement_aud",
    )
    for name in keys:
        known = [r[name] for r in paired if r[name] is not None]
        report[name] = fsum(known) if known else None
    old, later, change = (report[k] for k in keys[:3])
    if paired:
        reconcile(later - old, change)
        reconcile(fsum(report[k] for k in keys[3:] if report[k] is not None), change)
    report["reported_incurred_change_pct"] = 100 * change / old if old is not None and old > 0 else None
    report["reported_incurred_change_per_fixed_weighted_risk_aud"] = change / paired_risk if paired_risk else None
    return report


def summary_text(summary):
    lines = [
        "# Public liability reporting-maturity audit", "",
        "Named visible cells only, with risk held at the original age-four exposure. "
        "Different transitions can cover different cells. No model or ultimate estimate.", "",
        "| UW year | Reporting ages | Paired / original cells | Earlier incurred | Later incurred | Movement |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for year, transitions in summary.items():
        for (before, later), r in zip(WINDOWS, transitions.values()):
            earlier_aud = r["earlier_cumulative_incurred_aud"]
            prior, after, change = ("Unavailable",) * 3 if earlier_aud is None else tuple(
                f"A${value / 1e6:,.3f}m"
                for value in (earlier_aud, r["later_cumulative_incurred_aud"], r["reported_incurred_movement_aud"]))
            lines.append(f"| {year} | {before} to {later} | {r['paired_cells']} / {r['benchmark_cells']} | "
                         f"{prior} | {after} | {change} |")
    lines.extend(("", "Unpublished and after-release observations stay blank in the audited data. "
                  "See maturity.json for basis, coverage and paid-versus-case movements.", ""))
    return "\n".join(lines)


def run(policy_path, claims_path, out):
    if out.exists():
        raise ValueError("Use an empty destination path that does not already exist")
    policy, _ = load(policy_path, "policy")
    claims, _, periods = load(claims_path, "claims", summarise=aggregate_claim_years)
    selected, audit = match({k: v for k, v in policy.items() if k[0] in TEST},
                            {k: v for k, v in claims.items() if k[0] in TEST})
    details, summary = [], {}
    for year in TEST:
        cohort = [c for c in selected if c.year == year]
        summary[str(year)] = {}
        for before_age, later_age in WINDOWS:
            rows = [
                inspect_cell(c, periods.get((c.year, *c.group), {}), before_age, later_age)
                for c in cohort
            ]
            details.extend(rows)
            summary[str(year)][f"age{before_age}_to_{later_age}"] = summarise(rows)
    csv = csv_text(details)
    result = {
        "basis": "APRA December 2024 single-release public PL/PUB, named occupation and limit-band aggregates",
        "scope": "The existing benchmark's fixed 2020–21 matched test cells only. No models fitted or scored.",
        "age_definition": "Reporting year minus underwriting year plus one; not elapsed individual claim age.",
        "selection": ("Both named reporting-year endpoints required. Keep the original age-four policy risk denominator "
                      "for all paired cells; percentages compare the very same cells."),
        "missing_policy": ("No age or amount substituted. Published years are listed and amounts cover visible source rows only. "
                           "Distinguish no named disclosure, unavailable incurred and after-release."),
        "interpretation": ("Signed incremental incurred equals published payments plus case-estimate movement when both are available. "
                           "No IBNR/IBNER. This is same-release sensitivity to maturity, not a revision of the source release, "
                           "ultimate loss, inflation, insurer profitability or evidence of individual pricing skill."),
        "publication": RELEASE, "published_on": "2026-07-03", "explanatory_notes": NOTES,
        "licence": "APRA, CC BY 4.0; no endorsement",
        "sources": {k: {"url": v[0], "sha256": v[1], "workbook": v[2]} for k, v in SOURCES.items()},
        "benchmark_selection_audit": audit, "transitions": summary,
        "csv_sha256": sha256(csv.encode()).hexdigest(),
    }
    out.mkdir(parents=True, exist_ok=False)
    (out / "maturity-cells.csv").write_bytes(csv.encode())
    (out / "maturity.json").write_bytes((json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n").encode())
    (out / "summary.md").write_bytes(summary_text(summary).encode())
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--claims", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        run(args.policy, args.claims, args.out)
    except (ValueError, OSError) as exc:
        print(f"APRA liability maturity: {exc}", file=sys.stderr)
        return 2
    print("Fixed public liability cohort maturity audit written; see summary.md and its audited CSV and JSON.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
