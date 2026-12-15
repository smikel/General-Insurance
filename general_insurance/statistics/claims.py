"""Direct non-life paid claims and written premiums in nominal national currency."""
import csv
import hashlib
import io
import json
from decimal import Decimal

from . import OECD_COLS, number


SOURCE = "oecd-claims"
FLOW = "OECD.DAF.CM:DSD_INS@DF_UNDERWRITING(1.0)"
REPORT = ("https://www.oecd.org/en/publications/global-insurance-market-trends-2026_"
          "c8be6585-en/full-report/component-4.html")
NOTES = REPORT.replace("component-4.html", "component-11.html")
CURRENCIES = {
    "AUS": "AUD", "AUT": "EUR", "CAN": "CAD", "CHE": "CHF", "DEU": "EUR", "DNK": "DKK",
    "FIN": "EUR", "FRA": "EUR", "GBR": "GBP", "JPN": "JPY", "NOR": "NOK", "NZL": "NZD",
    "SWE": "SEK", "USA": "USD",
}
YEARS = ("2024", "2025")
MEASURES = {"CLM": "gross_claims_paid", "GRS": "gross_written_premium"}
CONTRACTS = {"CLM": "_Z", "GRS": "_T"}
URL = ("https://sdmx.oecd.org/public/rest/data/OECD.DAF.CM,DSD_INS@DF_UNDERWRITING,1.0/"
       f"{'+'.join(CURRENCIES)}.A.GRS+CLM.XDC._Z.UND_T.NLIFE.DINS._Z._T+_Z._Z._Z._Z._Z._Z"
       "?startPeriod=2024&endPeriod=2025&dimensionAtObservation=AllDimensions")
ROWS = 44
SHA = "126de5b28ccdf6d74ee882e6039fcf74daeb0a34a3d6e054e26ec14df0340829"
SCOPE = {
    "DATAFLOW": FLOW, "FREQ": "A", "UNIT_MEASURE": "XDC", "OWNERSHIP": "UND_T",
    "INSURANCE_TYPE": "NLIFE", "INSURANCE_BUSINESS": "DINS", "UNIT_MULT": "6", "DECIMALS": "0",
    **{k: "_Z" for k in ("PREMIUMS", "INSURER_TYPE", "EMPLOYER_TYPE", "RISK_LOCATION",
                         "COUNTERPART_AREA", "INSURANCE_CLASS", "DESTINATION")},
}


def _key(raw):
    return (raw["REF_AREA"], raw["TIME_PERIOD"], raw["MEASURE"])


def canonical_sha(rows):
    payload = json.dumps(sorted(rows, key=_key), ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def period(market, year):
    # Endpoints follow the reference conventions in Annex B; not separate insurer filing dates.
    if market == "AUS":
        return f"{int(year)-1}-07-01", year + "-06-30", "year ended June"
    if market == "JPN":
        return year + "-04-01", f"{int(year)+1}-03-31", "year ended following March"
    return year + "-01-01", year + "-12-31", "calendar year"


def parse(artifact):
    reader = csv.DictReader(io.StringIO(artifact.content.decode("utf-8-sig"), newline=""))
    if reader.fieldnames != OECD_COLS:
        raise ValueError(f"{SOURCE}: unexpected SDMX header")
    raw_rows, out, keys = [], [], set()
    digest = artifact.manifest()["sha256"]
    for line, raw in enumerate(reader, 2):
        if None in raw or any(v is None for v in raw.values()):
            raise ValueError(f"{SOURCE}: malformed SDMX record")
        market, year, measure = key = _key(raw)
        if (market not in CURRENCIES or year not in YEARS or measure not in CONTRACTS
                or raw["CURRENCY"] != CURRENCIES.get(market)
                or raw["CONTRACT_TYPE"] != CONTRACTS.get(measure)
                or any(raw[k] != v for k, v in SCOPE.items())):
            raise ValueError(f"{SOURCE}: record outside the reviewed market, measure or unit scope")
        if key in keys:
            raise ValueError(f"{SOURCE}: duplicate market-year-measure")
        keys.add(key)
        raw_rows.append(raw)
        num = number(raw["OBS_VALUE"], SOURCE)
        start, end, basis = period(market, year)
        out.append({
            "source": SOURCE, "market": market, "period": year, "period_start": start, "period_end": end,
            "period_basis": basis, "measure": MEASURES[measure], "scope": "OECD all undertakings, direct non-life",
            "unit": "millions of national currency", "currency": raw["CURRENCY"],
            "value": str(num) if num is not None else None,
            "status": raw["OBS_STATUS"], "conf_status": raw["CONF_STATUS"], "source_sha256": digest,
            "key": ":".join((SOURCE, *key)), "source_row": line, "raw": raw,
        })
    if len(raw_rows) != ROWS or canonical_sha(raw_rows) != SHA:
        raise ValueError(f"{SOURCE}: canonical table differs from the reviewed snapshot; no values accepted")
    return sorted(out, key=lambda r: r["key"])


def _value(row):
    return row["value"] if row is not None else None


def _growth(old, new):
    a, b = _value(old), _value(new)
    if a is None or b is None:
        missing = "; ".join(
            f"{year} {'has no source row' if row is None else 'source blank'}"
            for year, row in zip(YEARS, (old, new)) if _value(row) is None
        )
        return None, missing
    if any(row.get("comparability") for row in (old, new)) or any(
        old[k] != new[k] for k in ("scope", "unit", "currency", "period_basis", "measure")
    ):
        return None, "reviewed scope/basis break"
    if Decimal(a) <= 0 or Decimal(b) < 0:
        return None, "nonpositive base or negative endpoint"
    return (Decimal(b) / Decimal(a) - 1) * 100, "published endpoint comparison"


def _format_growth(rate):
    return f"{rate:+.6f}" if rate is not None else None


def compare(rows):
    native = {(r["market"], r["period"], r["measure"]): r for r in rows if r["source"] == SOURCE}
    if not native:
        return None
    data = []
    for market, currency in CURRENCIES.items():
        a, b = (native.get((market, y, MEASURES["CLM"])) for y in YEARS)
        x, z = (native.get((market, y, MEASURES["GRS"])) for y in YEARS)
        paid, paid_status = _growth(a, b)
        premiums, premium_status = _growth(x, z)
        data.append({
            "market": market, "currency": currency, "period_basis": period(market, YEARS[-1])[2],
            "earlier_period_end": period(market, YEARS[0])[1], "later_period_end": period(market, YEARS[1])[1],
            "gross_paid_2024_millions": _value(a), "gross_paid_2025_millions": _value(b),
            "gross_written_2024_millions": _value(x), "gross_written_2025_millions": _value(z),
            "paid_claims_growth_pct": _format_growth(paid), "paid_claims_comparison": paid_status,
            "written_premiums_growth_pct": _format_growth(premiums), "written_premiums_comparison": premium_status,
            "paid_minus_written_growth_pp": _format_growth(paid - premiums) if paid is not None and premiums is not None else None,
            "source_keys": [r["key"] for r in (a, b, x, z) if r is not None],
        })
    return {
        "report": REPORT, "period_notes": NOTES, "year_labels": list(YEARS),
        "both_movements": sum(r["paid_minus_written_growth_pp"] is not None for r in data),
        "apra_join": "Not comparable: APRA insurance revenue is not OECD gross written premium; no APRA paid-claims counterpart validated.",
        "combined_ratio": "Not calculated: no reconciled incurred claims, expenses and matching premium basis.",
        "data": data,
    }


def markdown(lens):
    if lens is None:
        return []
    lines = ["", "## OECD direct non-life claims paid and written premiums", "",
             "2024 to 2025 **reference years**. Nominal growth in each jurisdiction’s own currency, without FX conversion. "
             f"Both movements available for {lens['both_movements']}/{len(lens['data'])} selected jurisdictions. "
             "Fiscal and calendar periods are labelled, not lined up as contemporaneous peers.", "",
             "| Reporting jurisdiction | Period basis | Gross paid claims | Gross written premiums | Claims less premium growth (pp) |",
             "|---|---|---:|---:|---:|"]

    def percentage(r, value, status):
        return f"{Decimal(r[value]):+.2f}%" if r[value] is not None else r[status]

    for r in lens["data"]:
        gap = r["paid_minus_written_growth_pp"]
        gap_text = f"{Decimal(gap):+.2f}" if gap is not None else "—"
        lines.append(f"| {r['market']} | {r['period_basis']} | "
                     f"{percentage(r, 'paid_claims_growth_pct', 'paid_claims_comparison')} | "
                     f"{percentage(r, 'written_premiums_growth_pct', 'written_premiums_comparison')} | {gap_text} |")
    lines += ["", f"[OECD source analysis]({REPORT}) and [country reporting notes]({NOTES}). " +
              "This is a difference of observed growth rates, not a loss ratio, an underwriting margin, "
              "paid-cost inflation, or evidence of pricing adequacy.",
              lens["apra_join"], lens["combined_ratio"],
              "Product mixes and reporting perimeters can differ. No country ranks, averages or missing-value substitutions."]
    return lines
