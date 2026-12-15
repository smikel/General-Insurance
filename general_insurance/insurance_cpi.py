"""Compare only published non-seasonally-adjusted insurance CPI series."""
import argparse
import csv
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.request import urlopen

ABS_RELEASE = ("https://www.abs.gov.au/statistics/economy/price-indexes-and-inflation/"
               "consumer-price-index-australia/oct-2026")
BLS_RELEASE = "https://www.bls.gov/news.release/archives/cpi_12102026.htm"
ABS_METHOD = ("https://www.abs.gov.au/statistics/detailed-methodology-information/information-papers/"
              "introducing-consumer-price-indexes-new-monthly-time-series")
BLS_SHUTDOWN = ("https://www.bls.gov/cpi/additional-resources/"
                "2025-federal-government-shutdown-impact-cpi-faq.htm")
FIRST, LAST = "2024-01", "2026-11"
ABS_LAST, DEFAULT_BASE = "2026-10", "2025-09"
MAX_BYTES = 1_000_000
FOUR = Decimal("0.0001")


@dataclass(frozen=True)
class BLSSource:
    suffix: str
    label: str
    method: str
    scope: str
    pin: str

    @property
    def filename(self):
        return f"bls-{self.suffix}.json"

    @property
    def series_id(self):
        return f"CUUR0000{self.suffix}"

    @property
    def url(self):
        return f"https://api.bls.gov/publicAPI/v2/timeseries/data/{self.series_id}?startyear=2024&endyear=2026"


BLS = (
    BLSSource("SETE", "US private-passenger motor insurance",
              "https://www.bls.gov/cpi/factsheets/motor-vehicle-insurance.htm",
              "CPI-U, US city average, private passenger vehicle cover; excludes commercial vehicle pricing.",
              "b221369231305909d1ae68054a6328bd6bbe04919240307b6151e07e39bb0411"),
    BLSSource("SEHD", "US tenants' and household contents insurance",
              "https://www.bls.gov/cpi/factsheets/tenants-household-insurance.htm",
              "CPI-U, US city average, contents priced from renters' policies; excludes buildings and homeowners liability.",
              "8cebee425632c48e95b15c63064bafe55698b522d9488287da0d6f1a57956eb0"),
)


@dataclass(frozen=True)
class ABSSource:
    table: int
    series_id: str
    label: str
    unit: str
    kind: str
    start: str
    pin: str

    @property
    def filename(self):
        return f"abs-t{self.table}.xlsx"

    @property
    def url(self):
        return f"{ABS_RELEASE}/64010{self.table}.xlsx"


ABS = (
    ABSSource(3, "A130392635T", "Index Numbers", "Index Numbers", "INDEX", "2024-04",
              "49b4fa4689f00f699eae22f794ffb6551f6ae434ec91ddef1408038bbfae73eb"),
    ABSSource(4, "A130392641L", "Contribution to All groups CPI Annual Percentage Points Change",
              "% pts", "DERIVED", "2025-04", "25fd60d3167b6439b1d372863c528b1fc954a560f76a181f938b3da2cbfbf66d"),
    ABSSource(5, "A130392640K", "Contribution to All groups CPI Percentage Points Change from Previous Period",
              "% pts", "DERIVED", "2024-05", "615151f3a2556d7b4dab64b0a91591793b862be73c6e0c3435f6a3572cdc69d5"),
)
AU_LABEL = "Australia broad insurance expenditure class"
AU_SCOPE = ("Weighted average of eight capital cities; buildings, household contents, "
            "compulsory third-party and comprehensive motor insurance. No health or financial services.")

# October is explicitly marked X in both BLS series. November's motor row
# is absent, and the BLS method note confirms it was inadequate for publication.
MOTOR_NOV_NOTE = "November 2025 motor insurance was inadequate for publication (BLS shutdown FAQ)."


@dataclass(frozen=True)
class Observation:
    value: Decimal | None
    reference: str = ""
    status: str = "published"
    note: str = ""


def validate_month(month):
    if not isinstance(month, str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month):
        raise ValueError("Use YYYY-MM for a calendar month")
    return month


def offset(month, count):
    year, part = map(int, month.split("-"))
    year, part = divmod(year * 12 + part - 1 + count, 12)
    return f"{year:04}-{part + 1:02}"


def months(first, last):
    while first <= last:
        yield first
        first = offset(first, 1)


def read_bls(raw, source):
    result = json.loads(raw)
    if result.get("status") != "REQUEST_SUCCEEDED" or result.get("message"):
        raise ValueError(f"BLS could not provide the reviewed {source.series_id} series")
    records = result["Results"]["series"]
    if len(records) != 1 or records[0]["seriesID"] != source.series_id:
        raise ValueError(f"Expected the exact unadjusted BLS series {source.series_id}")
    evidence, observations = [], {}
    for record in records[0]["data"]:
        period = record["period"]
        if period == "M13":  # Annual average, not a month.
            continue
        if not re.fullmatch(r"M(0[1-9]|1[0-2])", period):
            raise ValueError("Unexpected BLS period")
        month = validate_month(f"{record['year']}-{period[1:]}")
        if not FIRST <= month <= LAST:
            continue
        if month in observations:
            raise ValueError(f"Duplicate {source.series_id} month {month}")
        raw_value = record["value"]
        footnotes = sorted((item.get("code", ""), item.get("text", ""))
                           for item in record.get("footnotes", []) if item)
        evidence.append([month, raw_value, footnotes])
        value = None if raw_value == "-" else Decimal(raw_value)
        if value is not None and (not value.is_finite() or value <= 0):
            raise ValueError(f"Invalid BLS index at {month}")
        observations[month] = Observation(
            value, f"{source.series_id} {record['year']} {period}",
            "published" if value is not None else "publisher_marked_missing",
            "; ".join(f"{code}: {note}".strip(": ") for code, note in footnotes),
        )
    canonical = json.dumps({"series": source.series_id, "observations": sorted(evidence)},
                           separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")
    fingerprint = sha256(canonical).hexdigest()
    if fingerprint != source.pin:
        raise ValueError(f"BLS observations for {source.series_id} differ from the reviewed 2024–November 2026 series")
    return observations, fingerprint


def read_abs(raw, source):
    if sha256(raw).hexdigest() != source.pin:
        raise ValueError(f"ABS Table {source.table} does not match the original October 2026 release")
    try:
        import openpyxl
    except ImportError as err:
        raise ValueError("Install the pinned openpyxl dependency to read ABS workbooks") from err
    workbook = openpyxl.load_workbook(BytesIO(raw), read_only=True, data_only=True)
    try:
        rows = iter(workbook["Data1"].values)
        header = [next(rows) for _ in range(10)]
        indices = [i for i, series in enumerate(header[9]) if series == source.series_id]
        if len(indices) != 1:
            raise ValueError(f"Expected the exact reviewed ABS series {source.series_id}")
        at = indices[0]
        if tuple(row[at] for row in header[:5]) != (
            f"{source.label} ;  Insurance ;  Australia ;", source.unit, "Original", source.kind, "Month",
        ):
            raise ValueError(f"Unexpected ABS geography, coverage or unit for {source.series_id}")
        col = openpyxl.utils.get_column_letter(at + 1)
        observations = {}
        for number, row in enumerate(rows, 11):
            if not isinstance(row[0], datetime) or row[0].day != 1:
                raise ValueError("Expected ABS monthly dates")
            month = row[0].strftime("%Y-%m")
            if not source.start <= month <= ABS_LAST:
                continue
            if month in observations or type(row[at]) not in (int, float):
                raise ValueError(f"Missing or duplicate {source.series_id} month {month}")
            value = Decimal(str(row[at]))
            if not value.is_finite() or (source.kind == "INDEX" and value <= 0):
                raise ValueError(f"Invalid ABS value at {month}")
            observations[month] = Observation(value, f"Data1!{col}{number}")
        if set(observations) != set(months(source.start, ABS_LAST)):
            raise ValueError(f"Incomplete reviewed ABS {source.series_id} series")
        return observations
    finally:
        workbook.close()


def pct(current, previous):
    if current.value is None or previous.value is None:
        return None
    return ((current.value / previous.value - 1) * 100).quantize(FOUR, rounding=ROUND_HALF_UP)


def at(observations, series, month):
    if month in observations:
        return observations[month]
    if month < (ABS[0].start if series == ABS[0].series_id else FIRST):
        return Observation(None, status="before_reviewed_history")
    if month > (ABS_LAST if series == ABS[0].series_id else LAST):
        return Observation(None, status="after_reviewed_release")
    note = MOTOR_NOV_NOTE if (series, month) == ("CUUR0000SETE", "2025-11") else ""
    return Observation(None, status="publisher_row_absent", note=note)


def growth_status(current, prior):
    if current.value is None:
        return "current_" + current.status
    if prior.value is None:
        return "prior_" + prior.status
    return "derived_from_same_series"


def encode_csv(destination, headers, rows):
    with destination.open("x", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows([format(x, "f") if isinstance(x, Decimal) else x for x in row] for row in rows)


def comparison_rows(panel, descriptors, base):
    for month in months(FIRST, LAST):
        for series, label in descriptors:
            data = panel[series]
            current = at(data, series, month)
            mom = at(data, series, offset(month, -1))
            yoy = at(data, series, offset(month, -12))
            rebased = None if current.value is None else (current.value * 100 / data[base].value).quantize(
                FOUR, rounding=ROUND_HALF_UP)
            yield (
                month, series, label, current.reference, current.value, current.status, current.note, base,
                data[base].value, data[base].reference, rebased,
                offset(month, -1), mom.value, mom.reference, pct(current, mom), growth_status(current, mom),
                offset(month, -12), yoy.value, yoy.reference, pct(current, yoy), growth_status(current, yoy),
            )


def snapshot(out, inputs, base):
    base = validate_month(base)
    if out.exists():
        raise ValueError("Choose a new output directory")
    raw, receipts = {}, {}
    for source in (*BLS, *ABS):
        if inputs is not None:
            handle = (inputs / source.filename).open("rb")
        else:
            handle = urlopen(source.url, timeout=35)
        with handle as f:
            contents = f.read(MAX_BYTES + 1)
        if len(contents) > MAX_BYTES:
            raise ValueError(f"Official input {source.filename} exceeds the reviewed size")
        raw[source.filename] = contents
        us = isinstance(source, BLSSource)
        receipts[source.filename] = {
            "url": source.url, "raw_sha256": sha256(contents).hexdigest(), "series": source.series_id,
            "publication": BLS_RELEASE if us else ABS_RELEASE, "reference_period": LAST if us else ABS_LAST,
            "release_date": "2026-12-10" if us else "2026-11-25",
            "rights": "US BLS public domain" if us else "ABS CC BY 4.0, Commonwealth of Australia",
            "rights_policy": ("https://www.bls.gov/opub/copyright-information.htm" if us else
                              "https://www.abs.gov.au/website-privacy-copyright-and-disclaimer"),
        }
    panel = {}
    for source in BLS:
        panel[source.series_id], checksum = read_bls(raw[source.filename], source)
        receipts[source.filename]["canonical_scope_sha256"] = checksum
    index, annual, monthly = (read_abs(raw[source.filename], source) for source in ABS)
    panel[ABS[0].series_id] = index
    descriptors = [(s.series_id, s.label) for s in BLS] + [(ABS[0].series_id, AU_LABEL)]
    if any(at(panel[key], key, base).value is None for key, _ in descriptors):
        raise ValueError("Base month must be an observed positive index month in all three series; none was substituted")
    common = max(month for month in months(FIRST, LAST) if all(
        at(panel[s], s, month).value is not None for s, _ in descriptors))

    out.mkdir(parents=True, exist_ok=False)
    inputs_dir = out / "inputs"
    inputs_dir.mkdir()
    for filename, contents in raw.items():
        (inputs_dir / filename).write_bytes(contents)
    headers = (
        "month", "series_id", "basket", "source_observation", "published_index", "observation_status", "source_note",
        "base_month", "base_published_index", "base_source_observation", "rebased_index",
        "monthly_reference_month", "monthly_reference_index", "monthly_source_observation", "monthly_pct", "monthly_status",
        "annual_reference_month", "annual_reference_index", "annual_source_observation", "annual_pct", "annual_status",
    )
    rows = list(comparison_rows(panel, descriptors, base))
    encode_csv(out / "insurance-indexes.csv", headers, rows)
    encode_csv(out / "abs-headline-contributions.csv", (
        "month", "basket", "change_window_months", "published_contribution_pp", "series_id", "table", "source_cell",
    ), (
        (month, AU_LABEL, window, obs.value, source.series_id, source.table, obs.reference)
        for data, window, source in ((monthly, 1, ABS[2]), (annual, 12, ABS[1]))
        for month, obs in sorted(data.items())
    ))
    manifest = {
        "base_month": base, "latest_common_observed_month": common, "output_scope": [FIRST, LAST],
        "release_basis": ("ABS archived October edition; BLS official API observations pinned through November 2026. "
                          "Historical rows are not reconstructed as-of vintages."),
        "basket_limit": ("Unlike baskets and geographies. No like-for-like rates, average or price levels, "
                         "cross-market differences, premium volumes, claims conclusions or causal model."),
        "calculation": "Each observed index divided by its own base times 100; same-series month and year growth only.",
        "missing_policy": "No filling, neighbouring-month borrowing or annualization. Publisher rows and gaps stay distinct.",
        "series": {s: {"basket": label, "scope": next((b.scope for b in BLS if b.series_id == s), AU_SCOPE),
                       "method": next((b.method for b in BLS if b.series_id == s), ABS_METHOD),
                       "numeric_months": sum(x.value is not None for x in panel[s].values())}
                   for s, label in descriptors},
        "bls_missing_data": BLS_SHUTDOWN, "inputs": receipts,
        "tool_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    aligned = []
    for row in rows:
        record = dict(zip(headers, row))
        if record["month"] == common:
            mom, yoy = (record[f"{window}_pct"] for window in ("monthly", "annual"))
            display = lambda val: "Unavailable" if val is None else f"{val:+.4f}%"
            aligned.append(f"| {record['basket']} | {record['rebased_index']} | {display(mom)} | {display(yoy)} |")
    summary = "\n".join([
        "# Insurance price pressure in three published baskets", "",
        "**These are not like-for-like baskets, premium levels or a market ranking.** "
        "Each index is divided by its own published index in the base month.", "",
        f"Latest month observed in all three reviewed series: **{common}**. Common index base: **{base} = 100**.", "",
        "| Basket | Rebased index | Same-series monthly | Same-series annual |",
        "| --- | ---: | ---: | ---: |", *aligned, "",
        f"In the separate ABS October 2026 release, the broad insurance class contributed "
        f"**{annual[ABS_LAST].value:+.4f} percentage points** to annual all-groups CPI change and "
        f"**{monthly[ABS_LAST].value:+.4f} percentage points** to the monthly change. "
        "Those published contributions are not insurance's own percentage changes.", "",
        "The U.S. release extends to November 2026; Australia ends in October for this review. "
        "The BLS has no numeric October 2025 observation in either selected series and withheld November 2025 motor. "
        "Missing changes remain blank; the tool does not fill or interpolate them.", "",
        "Source: U.S. Bureau of Labor Statistics (public domain) and Australian Bureau of Statistics "
        "(CC BY 4.0, Commonwealth of Australia). See manifest.json for exact releases and rights, and the CSV files for source observations.", "",
    ])
    (out / "summary.md").write_text(summary, encoding="utf-8")
    return f"Three verified insurance CPI baskets through common month {common}; see summary.md. Not like for like."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--download", action="store_true", help="Read original ABS workbooks and BLS API data")
    source.add_argument("--input-dir", type=Path, help="Replay from the inputs folder of a previous run")
    parser.add_argument("--base-month", default=DEFAULT_BASE, help="Rebase all indexes to this YYYY-MM; default 2025-09")
    parser.add_argument("--out", type=Path, required=True, help="New local output directory")
    args = parser.parse_args()
    try:
        print(snapshot(args.out, args.input_dir, args.base_month))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, InvalidOperation) as err:
        parser.error(str(err))


if __name__ == "__main__":
    main()
