"""Pinned OECD reporting-jurisdiction non-life panel, 2015–2025."""
import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from decimal import Decimal

from . import OECD_COLS, OECD_SCOPE, number


YEARS = tuple(str(y) for y in range(2015, 2026))
PEERS = ("AUS", "NZL", "CAN", "DEU", "GBR", "JPN", "USA", "OECD")
BASE = "https://sdmx.oecd.org/public/rest/data/OECD.DAF.CM,DSD_INS@DF_IND,1.0/"
PARAMS = "?startPeriod=2015&endPeriod=2025&dimensionAtObservation=AllDimensions"


@dataclass(frozen=True)
class Table:
    kind: str
    measure_code: str
    unit_code: str
    measure: str
    unit: str
    decimals: str
    rows: int
    canonical_sha256: str

    @property
    def url(self):
        return f"{BASE}.A.{self.measure_code}.{self.unit_code}.GRS..NLIFE........{PARAMS}"


PEN = Table("oecd-pen-panel", "PEN", "PT_B1GQ", "insurance_penetration", "percent of GDP", "1", 781,
            "7281a975310dc9e09c08017a0e6d34b06419e772c470061b8067789ddcb16a53")
DENS = Table("oecd-density-panel", "DST", "USD_PS", "insurance_density", "nominal USD per person", "0", 746,
             "cbb4f4bc75feea5dda45ec4f9b608525f319f43829e0364c4c4d66bef01fa68a")
TABLES = {r.kind: r for r in (PEN, DENS)}


def canonical_sha(raw):
    ordered = sorted(raw, key=lambda r: (r["REF_AREA"], r["TIME_PERIOD"]))
    payload = json.dumps(ordered, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def parse_panel(artifact):
    spec = TABLES[artifact.source]
    reader = csv.DictReader(io.StringIO(artifact.content.decode("utf-8-sig"), newline=""))
    if reader.fieldnames != OECD_COLS:
        raise ValueError(f"{spec.kind}: unexpected SDMX schema")
    source_digest = artifact.manifest()["sha256"]
    raw_rows, out, keys = [], [], set()
    scope = OECD_SCOPE | {"MEASURE": spec.measure_code, "UNIT_MEASURE": spec.unit_code}
    for i, raw in enumerate(reader, 2):
        if None in raw or any(v is None for v in raw.values()):
            raise ValueError(f"{spec.kind}: malformed SDMX record")
        market, year = key = (raw["REF_AREA"], raw["TIME_PERIOD"])
        if ((market != "OECD" and not re.fullmatch(r"[A-Z]{3}", market))
                or year not in YEARS or any(raw[k] != v for k, v in scope.items())
                or raw["CURRENCY"] != "USD" or raw["UNIT_MULT"] != "0" or raw["DECIMALS"] != spec.decimals):
            raise ValueError(f"{spec.kind}: record outside the pinned market/year/metric contract")
        if key in keys:
            raise ValueError(f"{spec.kind}: duplicate market-year")
        keys.add(key)
        num = number(raw["OBS_VALUE"], spec.kind)
        if num is not None and num < 0:
            raise ValueError(f"{spec.kind}: negative observation")
        raw_rows.append(raw)
        out.append({
            "source": spec.kind, "market": market, "period": year, "period_end": None,
            "period_basis": "published annual period", "measure": spec.measure,
            "scope": "OECD non-life gross written premiums", "unit": spec.unit,
            "currency": "USD" if spec == DENS else None, "value": str(num) if num is not None else None,
            "status": raw["OBS_STATUS"], "conf_status": raw["CONF_STATUS"],
            "key": ":".join((spec.kind, market, year)), "source_row": i,
            "source_sha256": source_digest, "raw": raw,
        })
    if len(raw_rows) != spec.rows or canonical_sha(raw_rows) != spec.canonical_sha256:
        raise ValueError(f"{spec.kind}: canonical table differs from the reviewed snapshot; no values accepted")
    return sorted(out, key=lambda row: row["key"])


def _value(row):
    return row.get("value") if row is not None else None


def _publication(row):
    if row is None:
        return "no source row"
    return "source blank" if row["value"] is None else "published"


def _difference(a, b):
    if _value(a) is None or _value(b) is None:
        return None, "missing endpoint"
    if "comparison_break" in a or "comparison_break" in b or a["scope"] != b["scope"]:
        return None, "reviewed scope/break"
    return str(Decimal(b["value"]) - Decimal(a["value"])), "published endpoint difference"


def _rank_eligible(row):
    return _value(row) is not None and row.get("comparability") is None


def compare(mapped):
    pen = {(r["market"], r["period"]): r for r in mapped if r["source"] == PEN.kind}
    den = {(r["market"], r["period"]): r for r in mapped if r["source"] == DENS.kind}
    if not (pen or den):
        return None
    markets = sorted({m for m, _ in (pen.keys() | den.keys())})
    coverage = []
    records = []
    for year in YEARS:
        cohort = [m for m in markets if m != "OECD"]
        rows = {m: pen.get((m, year)) for m in cohort}
        cohort_rank = sorted(Decimal(_value(r)) for r in rows.values() if _rank_eligible(r))
        den_count = sum(_value(den.get((m, year))) is not None for m in cohort)
        coverage.append({"year": year, "jurisdictions_in_snapshot": len(cohort),
                         "numeric_penetration": sum(_value(r) is not None for r in rows.values()) if pen else None,
                         "numeric_density": den_count if den else None,
                         "ranked_penetration": len(cohort_rank) if pen else None})
        for market in markets:
            a, b = pen.get((market, year)), den.get((market, year))
            back = pen.get((market, str(int(year)-1)))
            diff, state = _difference(back, a)
            pos = _value(a)
            rank_eligible = market != "OECD" and _rank_eligible(a)
            records.append({
                "market": market, "year": year,
                "market_kind": "publisher aggregate; not ranked" if market == "OECD" else "reporting jurisdiction",
                "penetration_pct_gdp": pos, "penetration_status": _publication(a) if pen else "source not loaded",
                "density_nominal_usd_per_person": _value(b), "density_status": _publication(b) if den else "source not loaded",
                "penetration_previous_year_change_pp": diff,
                "penetration_previous_year_comparison": state,
                "penetration_rank_of_reporters": 1 + sum(v > Decimal(pos) for v in cohort_rank) if rank_eligible else None,
                "reporters_ranked_for_penetration": len(cohort_rank) if pen else None,
            })
    observed = lambda r: {k for k, v in r.items() if _value(v) is not None}
    overlap = []
    for r in mapped:
        row = pen.get((r["market"], r["period"]))
        if r["source"] == "oecd" and row is not None:
            a, b = _value(r), _value(row)
            same = (Decimal(a) == Decimal(b)) if a is not None and b is not None else a == b
            overlap.append({"market": r["market"], "year": r["period"], "small_probe_value": a,
                            "pinned_panel_value": b, "numerically_equal": same})
    return {"period": [YEARS[0], YEARS[-1]], "coverage": coverage,
            "numeric_coverage_aligned": observed(pen) == observed(den) if pen and den else None,
            "small_oecd_probe_comparison": overlap, "data": records}


def markdown(panel):
    latest = YEARS[-1]
    if panel is None:
        return []
    slice_ = {r["market"]: r for r in panel["data"] if r["year"] == latest}
    cov = panel["coverage"][-1]
    lines = ["", "## OECD reporting-jurisdiction non-life panel", "",
             f"2015–{latest}; {cov['jurisdictions_in_snapshot']} reporting jurisdictions in the pinned snapshot.",
             f"{latest} reporting counts: penetration {cov['numeric_penetration'] if cov['numeric_penetration'] is not None else 'source not loaded'}, "
             f"density {cov['numeric_density'] if cov['numeric_density'] is not None else 'source not loaded'}. "
             "Publisher OECD aggregate excluded from both counts and ranks.", "",
             f"| Selected reporting markets | {latest} gross premiums / GDP | Change vs prior year (pp) | "
             f"{latest} nominal USD premiums per resident | Rank: penetration, available jurisdictions |",
             "|---|---:|---:|---:|---:|"]
    for market in PEERS:
        r = slice_.get(market, {})
        p, d = r.get("penetration_pct_gdp"), r.get("density_nominal_usd_per_person")
        delta, rank = r.get("penetration_previous_year_change_pp"), r.get("penetration_rank_of_reporters")
        rank_text = f"{rank}/{r['reporters_ranked_for_penetration']}" if rank else "—"
        p_text = f"{Decimal(p):.2f}%" if p is not None else "unavailable"
        d_text = f"{Decimal(d):,.0f}" if d is not None else "unavailable"
        diff = f"{Decimal(delta):+.2f}" if delta is not None else r.get("penetration_previous_year_comparison", "unavailable")
        label = "OECD (published aggregate)" if market == "OECD" else market
        lines.append(f"| {label} | {p_text} | {diff} | {d_text} | {rank_text} |")
    lines += ["", "Ranking uses unrounded published values and tied ranks within each year; the reporting set changes. "
              "The OECD row is the Data Explorer's published aggregate, not an arithmetic average of the table.",
              "Risk location is unspecified in this selector. Coverage, product mix and statutory market scope differ by jurisdiction. "
              "Density uses nominal USD and can move with FX or population; it is not inflation-adjusted local premium growth. "
              "APRA revenue is not a premium numerator for either series."]
    overlap = panel["small_oecd_probe_comparison"]
    if overlap:
        agreeing = sum(r["numerically_equal"] for r in overlap)
        lines.append(f"Independent three-market OECD probe: {agreeing}/{len(overlap)} overlapping levels agree. "
                     "The probe and pinned panel remain separately sourced; were they to differ, neither replaces the other.")
    return lines
