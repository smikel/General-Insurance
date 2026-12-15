"""Read-only extraction and audit helpers for the first GI statistics slice."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

OECD_URL = (
    "https://sdmx.oecd.org/public/rest/data/OECD.DAF.CM,DSD_INS@DF_IND,1.0/"
    "AUS+USA+DEU.A.PEN.PT_B1GQ.GRS..NLIFE........"
    "?startPeriod=2024&endPeriod=2025&dimensionAtObservation=AllDimensions"
)
APRA_URL = (
    "https://www.apra.gov.au/system/files/2026-11/Quarterly%20general%20insurance"
    "%20performance%20statistics%20database%20September%202023%20to%20September%202026.xlsx"
)
APRA_SHA = "856fc9616e9a91d4638dfdb07ee10e9931b27576c19f2d0d9e494261548d0dce"
OECD_KEYS = {(country, str(year)) for country in ("AUS", "DEU", "USA") for year in (2024, 2025)}
OECD_COLS = (
    "DATAFLOW REF_AREA FREQ MEASURE UNIT_MEASURE PREMIUMS OWNERSHIP INSURANCE_TYPE "
    "INSURANCE_BUSINESS INSURER_TYPE CONTRACT_TYPE EMPLOYER_TYPE RISK_LOCATION "
    "COUNTERPART_AREA INSURANCE_CLASS DESTINATION TIME_PERIOD OBS_VALUE OBS_STATUS "
    "CONF_STATUS UNIT_MULT CURRENCY DECIMALS"
).split()
OECD_SCOPE = {
    "DATAFLOW": "OECD.DAF.CM:DSD_INS@DF_IND(1.0)", "FREQ": "A", "MEASURE": "PEN",
    "UNIT_MEASURE": "PT_B1GQ", "PREMIUMS": "GRS", "INSURANCE_TYPE": "NLIFE",
    **{key: "_Z" for key in OECD_COLS[6:16] if key != "INSURANCE_TYPE"},
}
APRA_COLS = (
    "Reporting Period", "Data item", "Category", "Subject", "Stock or flow",
    "Industry segment", "Industry segment group", "Class of business",
    "Class of business category", "Class of business group", "Counterparty grade",
    "State and territory", "Stress scenario type", "Value",
)
APRA_SCOPE = (
    "Insurance revenue", "Insurance revenue", "Financial performance", "Flow",
    "Total direct insurers", None, None, None, None, None, None, None,
)
# Release-specific controls, not a forecast or generic required date set.
APRA_CONTROL = {
    "2023-12-31": 16930000000, "2024-03-31": 16998000000,
    "2024-06-30": 17459000000, "2024-09-30": 18077000000,
    "2024-12-31": 18392000000, "2025-03-31": 18197000000,
    "2025-06-30": 18610000000, "2025-09-30": 19176000000,
    "2025-12-31": 19635000000, "2026-03-31": 19150000000,
    "2026-06-30": 19340000000, "2026-09-30": 19866000000,
}
MAX_DOWNLOAD = 12_000_000


@dataclass(frozen=True)
class Artifact:
    source: str
    url: str
    retrieval_utc: str
    mode: str
    content: bytes
    last_modified: str | None = None

    def manifest(self):
        return {
            "source": self.source, "official_url": self.url, "mode": self.mode,
            "retrieval_utc": self.retrieval_utc,
            "sha256": hashlib.sha256(self.content).hexdigest(),
            "bytes": len(self.content), "http_last_modified": self.last_modified,
            "publisher_release_date": "2026-11-27" if self.source == "apra" else None,
        }


def utc_stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def source_url(source):
    from . import claims
    from .panel import TABLES
    if source == claims.SOURCE:
        return claims.URL
    if source in TABLES:
        return TABLES[source].url
    if source == "oecd":
        return OECD_URL
    if source == "apra":
        return APRA_URL
    raise ValueError("Unsupported source")


def download(source: str, timeout: float = 20) -> Artifact:
    url, accept = source_url(source), "*/*" if source == "apra" else "text/csv"
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={
                "Accept": accept, "User-Agent": "General-Insurance-Statistics/1.0"
            })
            with urllib.request.urlopen(req, timeout=timeout) as result:
                payload = result.read(MAX_DOWNLOAD + 1)
                if len(payload) > MAX_DOWNLOAD:
                    raise ValueError(f"{source}: download exceeds size cap")
                return Artifact(source, url, utc_stamp(), "download", payload,
                                result.headers.get("Last-Modified"))
        except (urllib.error.URLError, TimeoutError) as exc:
            transient = not isinstance(exc, urllib.error.HTTPError) or exc.code in {
                429, 500, 502, 503, 504
            }
            if not transient or attempt:
                status = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
                raise ValueError(f"{source}: download failed ({status})") from exc
            time.sleep(1)
    raise AssertionError("unreachable")


def local_artifact(source: str, path) -> Artifact:
    with path.open("rb") as stream:
        content = stream.read(MAX_DOWNLOAD + 1)
    if len(content) > MAX_DOWNLOAD:
        raise ValueError(f"{source}: local file exceeds size cap")
    return Artifact(source, source_url(source),
                    utc_stamp(), "local file", content)


def number(text, label):
    if text in ("", None):
        return None
    try:
        result = Decimal(str(text))
    except InvalidOperation as exc:
        raise ValueError(f"{label}: invalid numeric observation") from exc
    if not result.is_finite():
        raise ValueError(f"{label}: non-finite observation")
    return result


def parse_oecd(artifact: Artifact):
    reader = csv.DictReader(io.StringIO(artifact.content.decode("utf-8-sig"), newline=""))
    if reader.fieldnames != OECD_COLS:
        raise ValueError("OECD: unexpected SDMX headers or ordering")
    rows = []
    digest = artifact.manifest()["sha256"]
    keys = set()
    for line, raw in enumerate(reader, 2):
        key = raw["REF_AREA"], raw["TIME_PERIOD"]
        if None in raw or any(v is None for v in raw.values()):
            raise ValueError("OECD: malformed record")
        if key not in OECD_KEYS or any(raw[k] != v for k, v in OECD_SCOPE.items()):
            raise ValueError("OECD: row is outside the fixed SDMX selector")
        if key in keys:
            raise ValueError("OECD: duplicate market-year")
        keys.add(key)
        if raw["UNIT_MULT"] != "0" or not raw["DECIMALS"].isdigit():
            raise ValueError("OECD: unexpected percent multiplier or precision")
        value = number(raw["OBS_VALUE"], "OECD")
        if value is not None and value < 0:
            raise ValueError("OECD: negative penetration")
        rows.append({
            "source": "oecd", "market": key[0], "period": key[1], "period_end": None,
            "period_basis": "published annual period", "measure": "insurance_penetration",
            "scope": "non-life direct business", "unit": "percent of GDP", "currency": None,
            "value": str(value) if value is not None else None,
            "status": raw["OBS_STATUS"], "conf_status": raw["CONF_STATUS"],
            "key": ":".join(("oecd", *key)), "source_row": line,
            "source_sha256": digest, "raw": raw,
        })
    return sorted(rows, key=lambda r: r["key"])


def period_string(value):
    if isinstance(value, datetime):
        value = value.date()
    if not isinstance(value, date):
        raise ValueError("APRA: invalid reporting date")
    return value.isoformat()


def parse_apra(artifact: Artifact):
    digest = artifact.manifest()["sha256"]
    if digest != APRA_SHA:
        raise ValueError("APRA: not the pinned November 2026 release; verify new vintage before use")
    if not zipfile.is_zipfile(io.BytesIO(artifact.content)):
        raise ValueError("APRA: invalid XLSX")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError("APRA workbook needs openpyxl: python -m pip install openpyxl") from exc
    workbook = load_workbook(io.BytesIO(artifact.content), data_only=True, read_only=True)
    rows = []
    seen = set()
    try:
        items = enumerate(workbook["Database"].values, 1)
        first = next(items, None)
        if first is None or first[1] != APRA_COLS:
            raise ValueError("APRA: unexpected Database sheet headings")
        for line, item in items:
            if item[1:13] != APRA_SCOPE:
                continue
            label = period_string(item[0])
            value = number(item[13], "APRA")
            if label in seen or label not in APRA_CONTROL or value != APRA_CONTROL[label]:
                raise ValueError(f"APRA: pinned quarterly control mismatch ({label})")
            seen.add(label)
            rows.append({
                "source": "apra", "market": "AUS", "period": label, "period_end": label,
                "period_basis": "discrete quarter", "measure": "insurance_revenue",
                "scope": "total direct insurers", "unit": "AUD", "currency": "AUD",
                "status": "reported", "conf_status": None, "value": str(value),
                "key": f"apra:AUS:{label}", "source_row": line, "source_sha256": digest,
                "raw": dict(zip(APRA_COLS, (label, *item[1:]))),
            })
        if seen != APRA_CONTROL.keys():
            raise ValueError("APRA: missing pinned quarters")
    finally:
        workbook.close()
    return sorted(rows, key=lambda r: r["key"])


@dataclass(frozen=True)
class Override:
    id: str
    key: str
    field: str
    old: str
    new: str
    effective_from: str
    effective_to: str
    recorded_on: str
    reason: str
    evidence: str
    reviewer_role: str


def check_date(raw):
    if not isinstance(raw, str):
        raise ValueError("Override: dates must be ISO YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError("Override: dates must be ISO YYYY-MM-DD") from exc
    if parsed.isoformat() != raw:
        raise ValueError("Override: dates must be ISO YYYY-MM-DD")
    return raw


def read_mapping(payload: bytes):
    try:
        document = json.loads(payload)
        rows = document["overrides"]
        version = document["version"]
        if not isinstance(version, str) or not version.strip() or not isinstance(rows, list):
            raise ValueError("Override: missing version or list")
        if set(document) != {"version", "overrides"}:
            raise ValueError("Override: unknown file field")
        items = [Override(**row) for row in rows]
    except (KeyError, TypeError) as exc:
        raise ValueError("Override: invalid mapping shape") from exc
    seen = set()
    targets = set()
    for row in items:
        if any(not isinstance(v, str) or not v.strip() for v in asdict(row).values()):
            raise ValueError("Override: empty or non-text field")
        if row.field not in {"scope", "basis_note", "comparison_break"}:
            raise ValueError("Override: only scope, basis_note and comparison_break may be reviewed")
        if not row.evidence.startswith("https://") or row.old == row.new:
            raise ValueError("Override: evidence URL and a real change are required")
        for d in (row.effective_from, row.effective_to, row.recorded_on):
            check_date(d)
        if row.effective_from > row.effective_to or row.id in seen or (row.key, row.field) in targets:
            raise ValueError("Override: invalid validity window, duplicate ID or overlapping target")
        seen.add(row.id)
        targets.add((row.key, row.field))
    return {"version": version, "sha256": hashlib.sha256(payload).hexdigest()}, items


def map_view(records, items, as_of: str):
    check_date(as_of)
    view = {r["key"]: {k: v for k, v in r.items() if k != "raw"} for r in records}
    audit = []
    for rule in items:
        if rule.recorded_on > as_of:
            audit.append({**asdict(rule), "status": "not yet known"})
            continue
        row = view.get(rule.key)
        if row is None:
            raise ValueError(f"Override {rule.id}: target observation not found")
        period = row["period"]
        if row.get("period_start") and row.get("period_end"):
            period_start, period_end = row["period_start"], row["period_end"]
        elif len(period) == 4:
            period_start, period_end = period + "-01-01", period + "-12-31"
        else:
            end = date.fromisoformat(period)
            start_month = ((end.month - 1) // 3) * 3 + 1
            period_start, period_end = date(end.year, start_month, 1).isoformat(), period
        if not (rule.effective_from <= period_start and period_end <= rule.effective_to):
            audit.append({**asdict(rule), "status": "outside observation validity"})
            continue
        before = row.get(rule.field, "unannotated")
        if before != rule.old:
            raise ValueError(f"Override {rule.id}: asserted old classification differs")
        row[rule.field] = rule.new
        if rule.field != "basis_note":
            row["comparability"] = "reviewed label; comparability not established"
        audit.append({**asdict(rule), "status": "applied", "before": before,
                      "after": row[rule.field], "value_before": row["value"],
                      "value_after": row["value"], "unit": row["unit"]})
    return list(view.values()), audit


def native_controls(records):
    """Audit coverage without adding unlike values. Penetration has no additive total."""
    keys = {}
    for record in records:
        key = record["source"], record["measure"], record["unit"]
        group = keys.setdefault(key, [0, 0, Decimal(0)])
        group[0] += 1
        if record["value"] is not None:
            group[1] += 1
            group[2] += Decimal(record["value"])
    return [
        {"source": source, "measure": measure, "unit": unit, "rows": n, "observed": observed,
         "sum_for_this_period_window": str(total) if unit == "AUD" and observed == n else None}
        for (source, measure, unit), (n, observed, total) in sorted(keys.items())
    ]


def revisions(records, previous):
    """Compare only common-source releases, independently of override labels."""
    old = {r["key"]: r for r in previous}
    new = {r["key"]: r for r in records}
    if len(old) != len(previous) or len(new) != len(records):
        raise ValueError("Revision input contains duplicate keys")
    common_sources = {r["source"] for r in previous} & {r["source"] for r in records}
    out = []
    for key in sorted(old.keys() | new.keys()):
        a, b = old.get(key), new.get(key)
        if (a or b)["source"] not in common_sources:
            continue
        # Detect raw status, definition, and precision revisions as well as values.
        if a is not None and b is not None and a["raw"] == b["raw"]:
            continue
        before, after = (row["value"] if row is not None else None for row in (a, b))
        out.append({"key": key, "change": "added" if a is None else "absent" if b is None else "revised",
                    "old_value": before, "new_value": after, "old_raw": a and a["raw"],
                    "new_raw": b and b["raw"], "old_sha256": a and a["source_sha256"],
                    "new_sha256": b and b["source_sha256"]})
    return out


def assemble(artifacts, errors=(), mapping=None, previous=None, as_of=None):
    from . import claims
    from .panel import TABLES, compare, parse_panel

    as_of = as_of or datetime.now(timezone.utc).date().isoformat()
    records, sources = [], []
    issues = list(errors)
    for item in artifacts:
        manifest = item.manifest()
        sources.append(manifest)
        try:
            if item.source == claims.SOURCE:
                records.extend(claims.parse(item))
                manifest["reviewed_canonical_sha256"] = claims.SHA
            elif item.source in TABLES:
                records.extend(parse_panel(item))
                manifest["reviewed_canonical_sha256"] = TABLES[item.source].canonical_sha256
            else:
                records.extend(parse_oecd(item) if item.source == "oecd" else parse_apra(item))
        except (ValueError, KeyError, zipfile.BadZipFile) as exc:
            issues.append(str(exc))
    found = {(row["market"], row["period"]) for row in records if row["source"] == "oecd"}
    missing = sorted(OECD_KEYS - found)
    if missing:
        issues.append("OECD: missing expected market-year rows")
    if any(row["source"] == "oecd" and row["value"] is None for row in records):
        issues.append("OECD: presence without numeric observation")
    meta, items = read_mapping(mapping) if mapping is not None else (None, [])
    mapped, audit = map_view(records, items, as_of)
    before = native_controls(records)
    after = native_controls(mapped)
    if before != after:
        raise ValueError("Reviewed mappings changed native value reconciliation")
    panel = compare(mapped)
    claims_view = claims.compare(mapped)
    if panel is not None and panel["numeric_coverage_aligned"] is False:
        issues.append("OECD panel: published numeric coverage disagrees across the pinned measures")
    return {"format_version": 1, "outcome": "partial" if issues else "complete",
            **({"oecd_panel": panel} if panel is not None else {}),
            **({"oecd_claims": claims_view} if claims_view is not None else {}),
            "issues": issues, "sources": sources, "missing_oecd_keys": missing,
            "observations": records, "comparison_view": mapped, "mapping": meta,
            "mapping_as_of": as_of, "override_audit": audit,
            "native_controls_before": before, "native_controls_after": after,
            "source_changes": revisions(records, previous) if previous is not None else None}


def _oecd_value(raw):
    return "unavailable" if raw is None else f"{raw}%"


def render_markdown(report):
    lookup = {(r["market"], r["period"]): r["value"] for r in report["observations"]
              if r["source"] == "oecd"}
    mapped = {(r["market"], r["period"]): r for r in report["comparison_view"]
              if r["source"] == "oecd"}
    lines = ["# General insurance market statistics", "",
             f"Coverage: **{report['outcome']}**.", "",
             "## OECD non-life direct insurance penetration", "",
             "| Reporting market | 2024 | 2025 | Change (percentage points) |",
             "|---|---:|---:|---:|"]
    for market in ("AUS", "DEU", "USA"):
        a, b = (lookup.get((market, year)) for year in ("2024", "2025"))
        delta = str(Decimal(b) - Decimal(a)) if a is not None and b is not None else "unavailable"
        mapped_a, mapped_b = (mapped.get((market, year), {}) for year in ("2024", "2025"))
        if ("comparison_break" in mapped_a or "comparison_break" in mapped_b
                or (mapped_a and mapped_b and mapped_a["scope"] != mapped_b["scope"])):
            delta = "not comparable (reviewed scope/break)"
        lines.append(f"| {market} | {_oecd_value(a)} | {_oecd_value(b)} | {delta} |")
    lines += ["", "Scope uses the OECD reporting-country definition, not insured-risk geography. "
              "Share of GDP is not coverage among people. Movements are observed, not causal."]
    apra = [r for r in report["observations"] if r["source"] == "apra"]
    if apra:
        latest = apra[-1]
        lines += ["", "## APRA independent control", "",
                  f"Total direct insurers, quarter ended {latest['period']}: "
                  f"AUD {Decimal(latest['value']):,.0f} insurance revenue "
                  f"({len(apra)} validated quarters).",
                  "Definition mismatch: not OECD premiums/GDP. No splice or ratio derived."]
    from .panel import markdown
    from . import claims
    lines += markdown(report.get("oecd_panel"))
    lines += claims.markdown(report.get("oecd_claims"))
    if report["issues"]:
        lines += ["", "## Coverage issues", ""] + [f"- {i}" for i in report["issues"]]
    lines += ["", "## Audit", "",
              "Source SHA-256 and raw rows, mapped classifications, before/after native controls "
              "and any source revisions are in report.json.",
              f"Reviewed overrides applied: {sum(o['status'] == 'applied' for o in report['override_audit'])}."]
    for item in report["override_audit"]:
        lines.append(f"- {item['id']}: {item['key']} / {item['field']} ({item['status']}).")
    if report["source_changes"] is not None:
        lines.append(f"Source row changes versus previous inputs: {len(report['source_changes'])}.")
    return "\n".join(lines) + "\n"
