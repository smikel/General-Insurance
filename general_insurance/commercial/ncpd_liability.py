"""Matched public/APRA liability cohorts, not policy-level rating or market totals."""

import argparse
from collections import defaultdict, Counter
import csv
from dataclasses import dataclass, field
import hashlib
import io
import json
import math
from pathlib import Path
import sys
from zipfile import ZipFile

from general_insurance.commercial.ncpd_drift import diagnose
from general_insurance.ncpd_count_reserving.source import PIN as CLAIMS_SHA256, SOURCE as CLAIMS_URL, numeric

POLICY_URL = "https://www.apra.gov.au/system/files/2026-07/Policy%20Reports%20Masked%20December%202024.zip"
POLICY_SHA256 = "2c9a0352229b1875b23aa6d411d91baf7d845d3b734a05879c087a4b4ee740bc"
SOURCES = {
    "policy": (POLICY_URL, POLICY_SHA256, "Policy_by_OCC_LOI_Masked", 9_516_697),
    "claims": (CLAIMS_URL, CLAIMS_SHA256, "Claim_by_OCC_LOI_Masked", 29_165_245),
}
YEARS = {"fit": (2009, 2010, 2011, 2012, 2013), "test": (2020, 2021)}
REPORT_YEARS = {y: set(range(y, y + 4)) for years in YEARS.values() for y in years}
PRODUCT = {"PUB": "PL"}
LIMIT_BANDS = ("(a) 0 to 5m", "(b) 5m to 10m", "(c) 10m or more")
NAMED = {"policy": (
    "Reporting Year", "Underwriting Year", "Product Type", "Class of Business",
    "Limit of Indemnity (Band)", "Industry/Occupation (Group)", "Risk In Force (weighted)",
    "Number of Risks Written1", "Gross Earned Premium ($)", "Gross Written Premium ($)1",
), "claims": (
    "Reporting Year", "Underwriting Year", "Accident Year", "Reported Year", "Finalised Year",
    "Product Type", "Class of Business", "Limit of Indemnity (Band)", "Industry/Occupation (Group)",
    "Number of claims reported1", "Number of claims finalised", "Gross claim Payments ($)",
    "Gross claims Incurred ($)",
)}
PRIOR = 5000.0
MIN_RISK = 100.0
MIN_TRAIN_YEARS = 3
MIN_TRAIN_RISK = 1000.0
MASKED = (None, "", "*", "unknown")


@dataclass
class Cell:
    periods: set = field(default_factory=set)
    values: list = field(default_factory=list)  # weighted risk or incremental case incurred
    premium: list = field(default_factory=list)
    reported: list = field(default_factory=list)
    payments: list = field(default_factory=list)
    payments_incomplete: bool = False
    cost_incomplete: bool = False
    count_incomplete: bool = False


@dataclass(frozen=True)
class Cohort:
    year: int
    product: str
    limit_band: str
    occupation: str
    risk: float
    premium: float
    incurred: float
    reports: int | None
    paid: float | None = None

    @property
    def group(self):
        return self.product, self.limit_band, self.occupation


def aggregate(rows, role):
    cells, audit = defaultdict(Cell), Counter()
    window = set().union(*REPORT_YEARS.values())
    for r in rows:
        period, uw = r[:2]
        if type(period) is not int or period not in window:
            continue
        if role == "policy":
            prod, line, band, occupation, risk, _, gep, _ = r[2:]
        else:
            _, event, _, prod, line, band, occupation, count, _, paid, incurred = r[2:]
        exact_origin = type(uw) is int and period in REPORT_YEARS.get(uw, ())
        if not exact_origin and uw not in MASKED:
            continue
        if not any((prod == p or prod in MASKED) and (line == cls or line in MASKED)
                   for p, cls in PRODUCT.items()):
            continue
        if band not in LIMIT_BANDS and band not in MASKED:
            continue
        named = prod in PRODUCT and PRODUCT[prod] == line and band in LIMIT_BANDS and occupation not in MASKED
        if not named or not exact_origin:
            audit["potential_scope_unresolved_rows"] += 1
            audit["unresolved_underwriting_year_rows"] += not exact_origin
            audit["unresolved_segment_rows"] += not named
            continue  # withheld dimensions are never reverse mapped or reallocated
        if not isinstance(occupation, str):
            raise ValueError("Unexpected occupation-group type")
        aggregate_cell = cells[uw, prod, band, occupation]
        aggregate_cell.periods.add(period)
        audit["named_source_rows"] += 1
        if role == "policy":
            if not numeric(risk) or not numeric(gep):
                aggregate_cell.cost_incomplete = True
                audit["unavailable_exposure_or_premium_rows"] += 1
            else:
                aggregate_cell.values.append(risk)
                aggregate_cell.premium.append(gep)
        else:
            if not numeric(incurred):
                aggregate_cell.cost_incomplete = True
                audit["unavailable_incurred_rows"] += 1
            else:
                aggregate_cell.values.append(incurred)
                audit["signed_negative_incurred_rows"] += incurred < 0
            if numeric(paid):
                aggregate_cell.payments.append(paid)
            else:
                aggregate_cell.payments_incomplete = True
                audit["unavailable_payments_rows"] += 1
            if not numeric(count) or count < 0 or int(count) != count:
                aggregate_cell.count_incomplete = True
                audit["unavailable_count_rows"] += 1
            elif count and event != period:
                aggregate_cell.count_incomplete = True
                audit["nonmatching_claim_event_count_rows"] += 1
            else:
                aggregate_cell.reported.append(int(count))
    return cells, audit


def load(path, role, *, summarise=aggregate):
    """Give a reducer the original hash- and header-checked APRA rows."""
    from openpyxl import load_workbook
    _, digest, stem, size = SOURCES[role]
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Wrong APRA December 2024 {role} archive")
    with ZipFile(io.BytesIO(raw)) as archive:
        with archive.open(stem + ".xlsx") as member:
            book = load_workbook(io.BytesIO(member.read()), read_only=True, data_only=True)
        try:
            rows = book[stem].iter_rows(max_col=len(NAMED[role]), values_only=True)
            if next(rows) != NAMED[role]:
                raise ValueError(f"Wrong {role} workbook header")
            return summarise(rows, role)
        finally:
            book.close()


def eligible_policy(year, cell):
    """Apply the policy denominator rules independently of claims availability."""
    if cell is None or cell.cost_incomplete or cell.periods != REPORT_YEARS[year]:
        return None
    risk, premium = math.fsum(cell.values), math.fsum(cell.premium)
    return (risk, premium) if risk >= MIN_RISK and premium > 0 else None


def match(policy, claims):
    cohorts = []
    audit = defaultdict(Counter)
    for key in sorted(policy.keys() | claims.keys()):
        y, *labels = key
        left, right = policy.get(key), claims.get(key)
        counts = audit[y]
        eligible = eligible_policy(y, left)
        if eligible is not None:
            counts["known_eligible_policy_cells"] += 1
            counts["known_eligible_policy_weighted_risk"] += eligible[0]
        if left is None:
            counts["claim_only_cells"] += 1
        elif right is None:
            counts["policy_only_cells"] += 1
        elif left.cost_incomplete or right.cost_incomplete:
            counts["missing_measure_cells"] += 1
        elif left.periods != REPORT_YEARS[y]:
            counts["partial_policy_period_cells"] += 1
        elif eligible is None:
            counts["thin_or_nonpositive_exposure_cells"] += 1
        else:
            risk, premium = eligible
            reports = None if right.count_incomplete else sum(right.reported)
            incurred = math.fsum(right.values)
            paid = None if right.payments_incomplete or not right.payments else math.fsum(right.payments)
            cohorts.append(Cohort(y, *labels, risk, premium, incurred, reports, paid))
            counts["paired_cells"] += 1
            counts["paired_weighted_risk"] += risk
            counts["paired_with_available_report_count"] += reports is not None
            counts["paired_with_signed_negative_incurred"] += incurred < 0
    return cohorts, dict(audit)


def fit(cohorts):
    if {r.year for r in cohorts} != set(YEARS["fit"]):
        raise ValueError("Fit is limited to the documented historical underwriting cohorts")
    product, segments = defaultdict(list), defaultdict(list)
    for cell in cohorts:
        product[cell.product].append(cell)
        segments[cell.group].append(cell)
    if set(product) != set(PRODUCT):
        raise ValueError("Training data must contain the documented public liability product")
    base = {p: math.fsum(r.incurred for r in cs) / math.fsum(r.risk for r in cs)
            for p, cs in product.items()}
    selected = {}
    audit = []
    for key, rows in sorted(segments.items()):
        p, band, occ = key
        risk = math.fsum(r.risk for r in rows)
        n = len({r.year for r in rows})
        amount = math.fsum(r.incurred for r in rows)
        has_support = n >= MIN_TRAIN_YEARS and risk >= MIN_TRAIN_RISK and amount >= 0
        if has_support:
            selected[key] = (amount + PRIOR * base[p]) / (risk + PRIOR)
        audit.append({"product": p, "indemnity_limit_band": band, "occupation_group": occ,
                      "fitted_years": n, "fitted_weighted_risk": risk, "adopt_segment": has_support,
                      "pooled_incurred_per_risk": base[p],
                      "credibility_incurred_per_risk": selected.get(key, base[p])})
    if any(x <= 0 for x in base.values()):
        raise ValueError("Nonpositive pooled fit cost")
    return base, selected, audit


def measures(c, base, selected):
    count = c.reports
    used = c.group in selected
    return {
        "underwriting_year": c.year, "class": PRODUCT[c.product], "product": c.product,
        "indemnity_limit_band": c.limit_band, "occupation_group": c.occupation,
        "segmented_prediction": used, "weighted_risks": c.risk, "gross_earned_premium_aud": c.premium,
        "gross_incurred_aud": c.incurred, "visible_new_reports": count,
        "earned_premium_per_weighted_risk_aud": c.premium / c.risk,
        "incurred_per_weighted_risk_aud": c.incurred / c.risk,
        "incurred_to_earned_premium": c.incurred / c.premium,
        "new_reports_per_1000_weighted_risks": 1000 * count / c.risk if count is not None else None,
        "incurred_per_new_report_aud": c.incurred / count if count else None,
        "pooled_prediction_aud": c.risk * base[c.product],
        "credibility_prediction_aud": c.risk * selected.get(c.group, base[c.product]),
    }


def score(rows):
    risk = math.fsum(r["weighted_risks"] for r in rows)
    actual = math.fsum(r["gross_incurred_aud"] for r in rows)
    case = {"cells": len(rows), "segmented_cells": sum(r["segmented_prediction"] for r in rows),
            "weighted_risks": risk, "incurred_aud": actual}
    for name in ("pooled", "credibility"):
        predicted = math.fsum(r[name + "_prediction_aud"] for r in rows)
        case[name + "_prediction_aud"] = predicted
        case[name + "_aggregate_bias_pct"] = 100 * (predicted / actual - 1) if actual > 0 else None
        case[name + "_absolute_error_per_risk_aud"] = (
            math.fsum(abs(r[name + "_prediction_aud"] - r["gross_incurred_aud"]) for r in rows) / risk
        )
    return case


def csv_text(rows):
    target = io.StringIO(newline="")
    writer = csv.DictWriter(target, fieldnames=tuple(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return target.getvalue()


def run(policy_path, claims_path, out):
    if out.exists():
        raise ValueError("Output directory already exists")
    policy, policy_audit = load(policy_path, "policy")
    claims, claims_audit = load(claims_path, "claims")
    cohorts, join_audit = match(policy, claims)
    base, selected, fits = fit([c for c in cohorts if c.year in YEARS["fit"]])
    test = [measures(c, base, selected) for c in cohorts if c.year in YEARS["test"]]
    scores = {}
    for y in YEARS["test"]:
        for p in PRODUCT:
            subset = [r for r in test if r["underwriting_year"] == y and r["product"] == p]
            if not subset:
                raise ValueError(f"No matched published records for {p} in {y}")
            scores[f"{p}_{y}"] = score(subset)
    scores["paired_all"] = score(test)
    eligible = {k: pair for k, cell in policy.items()
                if (pair := eligible_policy(k[0], cell)) is not None}
    diagnostics, bridge = diagnose(cohorts, eligible, base, selected, YEARS, scores)
    outputs = {"test_cells.csv": csv_text(test), "fit_support.csv": csv_text(fits),
               "shortfall_bridge.csv": csv_text(bridge)}
    report = {
        "retrospective_diagnostics": diagnostics,
        "underwriting_years": YEARS, "reporting_year_age_window": "UW+0 to UW+3 inclusive",
        "policy_audit": dict(policy_audit), "claims_audit": dict(claims_audit), "join_audit": join_audit,
        "sources": {k: {"url": v[0], "sha256": v[1], "workbook": v[2]} for k, v in SOURCES.items()},
        "support": {"minimum_cell_weighted_risk": MIN_RISK, "minimum_fitted_years": MIN_TRAIN_YEARS,
                    "minimum_fitted_weighted_risk": MIN_TRAIN_RISK, "prior_weighted_risk": PRIOR},
        "paired_share_of_known_policy_weighted_risk": {
            y: values["paired_weighted_risk"] / values["known_eligible_policy_weighted_risk"]
            if values["known_eligible_policy_weighted_risk"] else None for y, values in join_audit.items()
        },
        "scores": scores, "limitations": [
            "Australian APRA-regulated insurers; named visible aggregates in PUB only, not market totals.",
            "Rows with hidden underwriting years or dimensions are excluded, not recovered or assumed zero.",
            "Missing or unavailable claims cells are not zero; a named cell with numeric amounts only covers its published entries.",
            "Later single-release revisions, masking and known mix mean retrospective cohort comparison, not prospective validation.",
            "Case-based reported incurred at fixed age, no IBNR/IBNER; nominal AUD per prorated published risk, not a quote or policy-year.",
        ], "output_hashes": {k: hashlib.sha256(v.encode()).hexdigest() for k, v in outputs.items()},
    }
    outputs["result.json"] = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    out.mkdir(parents=True, exist_ok=False)
    for name, payload in outputs.items():
        with (out / name).open("xb") as handle:
            handle.write(payload.encode())


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--policy", required=True, type=Path)
    p.add_argument("--claims", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args(argv)
    try:
        run(args.policy, args.claims, args.out)
    except (OSError, ValueError) as exc:
        print(f"APRA liability: {exc}", file=sys.stderr)
        return 2
    print("APRA matched cohort comparison written; see result.json, test_cells.csv and shortfall_bridge.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
