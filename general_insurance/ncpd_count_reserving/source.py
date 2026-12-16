"""Read one pinned APRA disclosure without trying to disaggregate suppressed records."""
import hashlib
import io
import math
import numbers
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from urllib.request import urlopen

SOURCE = "https://www.apra.gov.au/system/files/2026-07/Claims%20Reports%20Masked%20December%202024.zip"
PIN = "cc5c197d5d2f2e51e0e8bdf5b3bd0449398ded18d27f352a36d6b30e826aba55"
APRA = "https://www.apra.gov.au/national-claims-and-policies-database-ncpd-explanatory-notes"
WORKBOOK = "Claim_by_state_LOI_Masked.xlsx"
SHEET = "Claim_by_state_LOI_Masked"
LIMIT = 36_000_000
HEADERS = ("Reporting Year", "Underwriting Year", "Accident Year", "Reported Year", "Finalised Year",
           "Product Type", "Class of Business", "State/Jurisdiction", "Limit of Indemnity (Band)",
           "Number of claims reported1", "Number of claims finalised", "Gross claim Payments ($)",
           "Gross claims Incurred ($)")
SCOPE = {"Product Type": "PUB", "Class of Business": "PL", "State/Jurisdiction": "VIC",
         "Limit of Indemnity (Band)": "(c) 10m or more"}
FLOW_AUDIT_FIELDS = ("reporting_year", "paid", "new_reports", "finalisations", *(
    f"{measure}_{reason}_{unit}" for measure in ("reported", "finalised")
    for reason in ("non_numeric_event_year", "earlier_event_year", "later_event_year")
    for unit in ("rows", "count")
))
EXPECTED = frozenset((origin, age) for origin in range(2010, 2025)
                     for age in range(1, min(10, 2025 - origin) + 1))


@dataclass(frozen=True)
class Flow:
    origin: int
    period: int
    paid: float
    new_reports: int
    finalisations: int

    @property
    def age(self):
        return self.period - self.origin + 1


def input_bytes(path):
    if path:
        with path.open("rb") as stream:
            raw = stream.read(LIMIT + 1)
    else:
        with urlopen(SOURCE, timeout=60) as stream:
            raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT or hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("Not the pinned APRA masked December 2024 claims ZIP")
    return raw


def numeric(value):
    return isinstance(value, numbers.Real) and not isinstance(value, bool) and math.isfinite(value)


def _count(value):
    return numeric(value) and int(value) == value and value >= 0


def _event_flags(audit, name, amount, event, period):
    if amount == 0:
        return
    if type(event) is not int:
        reason = "non_numeric_event_year"
    elif event < period:
        reason = "earlier_event_year"
    elif event > period:
        reason = "later_event_year"
    else:
        return
    audit[name + "_" + reason + "_rows"] += 1
    audit[name + "_" + reason + "_count"] += amount


def aggregate_rows(rows, expected=EXPECTED):
    cells = defaultdict(lambda: [[], 0, 0, 0])
    check = Counter()
    masks = Counter()
    by_period = defaultdict(Counter)
    first_period = min(y for y, _ in expected)
    last_period = max(y + age - 1 for y, age in expected)
    for row in rows:
        period, _, origin, reported_year, finalised_year, *rest = row
        if type(period) is not int:
            continue  # workbook footnotes are outside the table
        tags, (reports, closed, paid, _) = rest[:4], rest[4:]
        # Count potentially compatible hidden dimensions without assigning an
        # anonymous bucket or assuming it belongs to the named portfolio.
        exact = tuple(tags) == tuple(SCOPE.values())
        known_compatible = all(value == required or value in ("*", None, "")
                               for value, required in zip(tags, SCOPE.values()))
        good_period = first_period <= period <= last_period
        age = period - origin + 1 if type(origin) is int else None
        exact_axes = age is not None and (origin, age) in expected
        if good_period and known_compatible and ((exact_axes and not exact) or
                                               (age is None and origin in ("*", None, ""))):
            masks["compatible_unresolved_rows"] += 1
            masks["unresolved_scope_rows"] += not exact
            masks["unresolved_origin_rows"] += age is None
            masks["compatible_unresolved_nonnumeric_amount_rows"] += not all(
                (numeric(paid), _count(reports), _count(closed)))
        if not exact or not exact_axes:
            continue
        if not (numeric(paid) and _count(reports) and _count(closed)):
            raise ValueError(f"Selected cohort has an unavailable measure at origin {origin}, period {period}; no imputation")
        subtotal = cells[origin, age]
        subtotal[0].append(paid)
        subtotal[1] += int(reports)
        subtotal[2] += int(closed)
        subtotal[3] += 1
        check["selected_source_rows"] += 1
        check["negative_cash_source_rows"] += paid < 0
        p = by_period[period]
        p["paid"] += paid
        p["new_reports"] += int(reports)
        p["finalisations"] += int(closed)
        for audit in (check, p):
            _event_flags(audit, "reported", int(reports), reported_year, period)
            _event_flags(audit, "finalised", int(closed), finalised_year, period)
    if cells.keys() != expected:
        raise ValueError(f"Expected {len(expected)} observed named-cohort cells; found {len(cells)}; no imputation")
    flows = {}
    for (origin, age), (paid_values, reported, finalised, _) in sorted(cells.items()):
        paid = math.fsum(paid_values)
        flows[origin, age] = Flow(origin, origin + age - 1, paid, reported, finalised)
        check["total_paid"] += paid
        check["total_new_reports"] += reported
        check["total_finalisations"] += finalised
        check["signed_negative_cash_cells"] += paid < 0
        check["nonzero_cash_zero_finalisations_cells"] += paid != 0 and finalised == 0
        check["observed_zero_cash_cells"] += paid == 0
    for origin in sorted({o for o, _ in flows}):
        reported = finalised = 0
        for (o, _), flow in flows.items():
            if o != origin:
                continue
            reported += flow.new_reports
            finalised += flow.finalisations
            check["cum_finalisations_exceed_cum_reported_cells"] += finalised > reported
    check["triangle_cells"] = len(flows)
    check.update(masks)
    return flows, dict(check), [{"reporting_year": k, **{name: values[name] for name in FLOW_AUDIT_FIELDS[1:]}}
                                for k, values in sorted(by_period.items())]


def load_pinned(raw):
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("Unexpected APRA ZIP bytes")
    try:
        import openpyxl
    except ImportError as exc:
        raise ValueError("Install openpyxl 3.1.x to read the APRA workbook") from exc
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        member = archive.getinfo(WORKBOOK)
        if member.file_size > 8_000_000 or archive.namelist().count(WORKBOOK) != 1:
            raise ValueError("Unexpected APRA workbook member")
        workbook = openpyxl.load_workbook(io.BytesIO(archive.read(member)), read_only=True, data_only=True)
    try:
        sheet = workbook[SHEET]
        if sheet.max_row != 118853 or sheet.max_column != len(HEADERS):
            raise ValueError("Unexpected APRA workbook shape")
        rows = sheet.values
        if next(rows) != HEADERS:
            raise ValueError("Unexpected APRA headers")
        return aggregate_rows(rows)
    finally:
        workbook.close()
