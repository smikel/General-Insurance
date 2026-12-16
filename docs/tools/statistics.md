# Run the general insurance statistics tool

This first slice compares **published annual non-life direct insurance premiums as a share of GDP** for Australia, Germany and the United States in 2024–25. Optionally verify a separate APRA series: **AUD insurance revenue for total direct insurers, by discrete quarter**. These two series have different definitions and are not joined. The optional OECD panel broadens the comparison to 70 reporting jurisdictions, two metrics and 2015–2025.

From the repository root (Python 3.10+):

~~~powershell
py -m general_insurance.statistics --out .\stats-run-1
~~~

If including the APRA workbook:

~~~powershell
py -m pip install openpyxl
py -m general_insurance.statistics --apra --out .\stats-run-apra
~~~

Replace the download with a local copy of the pinned APRA workbook using --apra-xlsx .\september-2026.xlsx. To run completely offline from previously saved raw files, pass both --oecd-csv .\stats-run-apra\raw-oecd.csv and --apra-xlsx .\stats-run-apra\raw-apra.xlsx. Use python or python3 instead of py if that is your launcher. Nothing is written back to the sources.

For price movements instead of premium volumes, run the separate [insurance CPI workflow](insurance-cpi.md). It keeps US motor, US renters-priced contents and the broad Australian insurance basket distinct.

## Compare OECD reporting jurisdictions and premiums per resident

~~~powershell
New-Item -ItemType Directory -Force .\runs | Out-Null
py -m general_insurance.statistics --oecd-panel --out .\runs\stats-oecd-panel
~~~

Open **summary.md** for Australia and selected peers, and use
**oecd-peer-panel.csv** for every market-year in the panel. It contains gross
non-life premiums as a percentage of GDP, nominal US-dollar gross premiums
per resident, prior-year penetration change in percentage points, and the
penetration rank among eligible reporters for each year. Neither numerator
is policy counts, claims or APRA insurance revenue. Population includes
people who do not buy coverage, and the premium numerator can include
commercial business. Nominal USD density also changes with exchange rates
and the population denominator; it is not premium growth or purchasing power.

The panel uses the official
[OECD Insurance indicators](https://data-explorer.oecd.org/vis?df%5Bag%5D=OECD.DAF.CM&df%5Bds%5D=dsDisseminateFinalDMZ&df%5Bid%5D=DSD_INS%40DF_IND&df%5Bvs%5D=1.0&lc=en)
release (annual non-life `PEN/PT_B1GQ`, `DST/USD_PS`, gross premiums).
The [OECD statistical annex A.2](https://www.oecd.org/en/publications/global-insurance-market-trends-2026_c8be6585-en/full-report/component-10.html)
is a methodology and rounded-penetration cross-check; it is **not** the input
to this loader. The published OECD aggregate in the SDMX source is retained
as labelled and excluded from the jurisdiction ranks, not re-created from
country percentages or substituted for the report's averages. Risk geography
is unspecified in this selector; different national coverage, products or
insurance reporting practices can limit interpretation.

A real run verified 781 penetration rows and 746 density rows, with 629
numeric market-year observations each including the published OECD aggregate.
In 2025, 51 of 70 jurisdictions have both values. Australia has 2.415% of GDP
(+0.033pp from 2024, 18th of 51 reporting) and nominal US\$1,632.60 per person.
Canada and New Zealand are unavailable in 2025. The original three-market
probe and the broad pinned table agree on all six common values; they remain
separate sources so future differences are visible, not spliced.

Source blanks and absent source rows are distinguishable and never treated
as zero. A failed entire source is reported separately. Missing endpoint(s)
or reviewed scope breaks suppress year-over-year movement. Reviewed
comparability flags also exclude the applicable row from the ranking.
Ranks use the unrounded source values with ties and the number of eligible
reporters as denominator, not a fixed world panel. Do not read rank changes
as changes in underlying market performance.

Both broad official exports are checked against canonical SHA-256 pins over
headers, labels, dimensions, values and flags, regardless of row order/line
endings (headers separately must match exactly). The report also records the
exact raw byte hashes, not merely the canonical hashes. A changed publisher
table is not silently accepted: the command keeps unaffected sources,
returns partial status, and the future release needs review and a new pin.
Known missing observations in the pinned release are not runtime failures.
The exact raw panel files are retained locally. Replay without any network:

~~~powershell
$old = '.\runs\stats-oecd-panel'
py -m general_insurance.statistics --oecd-csv "$old\raw-oecd.csv" --panel-penetration-csv "$old\raw-oecd-pen-panel.csv" --panel-density-csv "$old\raw-oecd-density-panel.csv" --out .\runs\stats-oecd-replay
~~~

## See whether paid claims grew faster than premiums

~~~powershell
py -m general_insurance.statistics --oecd-claims --apra --out .\runs\stats-claims
~~~

Add `--oecd-claims` with or without `--apra` or the existing `--oecd-panel`.
`oecd-claims-premiums.csv` shows each jurisdiction's earlier and later gross
paid claims and gross written premiums in **millions of national currency**,
nominal changes, and the difference between the growth rates (percentage
points). Open `summary.md` for the comparison, and `report.json` for period
endpoints, source rows, explicit missingness and provenance.

In the verified 2024→2025 reference-year release, both changes are available
for **9 of 14 selected jurisdictions**. In Australia, on June year-ends,
paid claims increased **18.15%** (A$37.18bn to A$43.92bn) and gross written
premiums increased **6.14%** (A$66.20bn to A$70.26bn). The difference was
**+12.01 percentage points**. Germany separately shows +2.76% paid claims
and +7.22% gross written premiums on December year-ends. Japan's 2025 label
ends in March 2026. US direct claims have no numeric national-currency
source row in either year. The tool does not substitute US total-business
claims or another currency. Canada, Denmark, New Zealand and the UK also
lack at least one endpoint needed for the paired comparison.

Each movement uses the same OECD measure and scope on both dates, with
no exchange rate or CPI adjustment. The gap is descriptive, not a
loss/combined ratio, claims severity, causal claims inflation, or a rate
indication. Paid claims can reflect settlement timing, catastrophe activity,
mix and claims on prior business. Gross written premiums are not matched
to the same claim incidents. The **APRA card remains independent**:
quarterly AASB 17 service revenue is neither OECD gross written premium
nor a denominator for paid claims.

Replay the reviewed extraction offline (paths relative to the repository):

~~~powershell
$old = '.\runs\stats-claims'
py -m general_insurance.statistics --oecd-csv "$old\raw-oecd.csv" --oecd-claims-csv "$old\raw-oecd-claims.csv" --apra-xlsx "$old\raw-apra.xlsx" --out .\runs\stats-claims-replay
~~~

The new source validates and pins the full **44-row** official selection,
including scope, national currency, unit multiplier and flags. An upstream
revision returns partial coverage without altering the other requested panels.
Expected observation gaps in that release remain visible without turning a
successful retrieval into an error. Read the [source method and comparison
limits](../research/industry-statistics.md#direct-non-life-paid-claims-and-written-premium-growth).

## Read the results

- **summary.md**: three-country comparison with percentage-point changes, visible coverage warnings, and optional APRA control. It is descriptive: no causal drivers, no claim-frequency calculation, no estimate of insured people. Explicit reviewed breaks or changed scopes suppress the cross-period comparison, while published levels remain visible.
- **published.csv** and **reviewed.csv**: original normalised observations and, separately, the reviewed comparison view. Missing values remain empty. No additive total for percent-of-GDP. These are observations, not lines of business or policy counts.
- **report.json**: normalized and original parsed values together with all raw selector dimensions, row numbers, statuses, source SHA-256, original HTTP metadata when available, comparison views, missing keys and override/revision audit.
- **raw-oecd.csv** and optionally **raw-apra.xlsx**: exact source bytes in this run. **mapping.json** is additionally saved if passed. Use a new output directory: the tool refuses to overwrite a previous run. Keep these bulky outputs local; they're not needed in GitHub.
- **--stdout** writes the JSON report to standard output instead of files. Status codes: **0** completed requested sources, **1** coverage missing/partial (keeps successfully obtained source data), **2** invalid configuration/output. An unexpected input schema, unavailable source or APRA checksum mismatch is not a success.
- The APRA workbook is intentionally specific to the November 2026 release. It validates all 12 directly published discrete quarters from December 2023 through September 2026 against exact controls. No re-differencing or automatic conversion to annual periods. The APRA native sum in report.json is only a control over that exact workbook window, not an annual or calendar-year number. A different hash needs an independently validated new release definition, not a rubber-stamped override.
- **--previous .\stats-run-1\report.json** compares raw published rows separately against a prior run for sources present in both. Reordered input does not count as a revision. New, absent or revised rows retain both artifact checksums and raw records; a row becoming absent is not zero and could reflect incomplete coverage. HTTP Last-Modified is transport metadata, not a publisher's official vintage. Raw bytes and their checksum identify what was used.

## Review a comparison without rewriting original observations

Create a JSON file with a version and each explicit, dated review decision. This example demonstrates how a break is recorded, **not a factual claim that Australia has a break**:

~~~json
{
  "version": "example-v1",
  "overrides": [
    {
      "id": "aus-break-example",
      "key": "oecd:AUS:2025",
      "field": "comparison_break",
      "old": "unannotated",
      "new": "Example only: withhold cross-period movement",
      "effective_from": "2025-01-01",
      "effective_to": "2025-12-31",
      "recorded_on": "2026-12-15",
      "reason": "Demonstrate a separately reviewed comparison break",
      "evidence": "https://www.oecd.org/en/publications/global-insurance-market-trends-2026_c8be6585-en/full-report/component-11.html",
      "reviewer_role": "statistics reviewer"
    }
  ]
}
~~~

~~~powershell
py -m general_insurance.statistics --overrides .\review.json --as-of 2026-12-15 --out .\stats-run-reviewed
~~~

Allowed fields: scope (classification label), basis_note (annotation, not a change to measurement basis), comparison_break. Setting a scope label does **not** prove equivalence or remap values. An override is applied only to the exact target when the validity window covers its full source period and the decision was known by the selected as-of date; for window matching, an OECD calendar label occupies its labelled year but no day-precise accounting end date is fabricated. An asserted previous label must match. Numbers, units, dates, source revisions, and missing values are not overrideable. Use a new version for changed decisions; retain earlier mappings with earlier runs. The audit includes rationale/evidence plus before and after native-unit controls and does not treat changes in scope, FX, inflation, or revisions as real market drivers.

## Verify or extend

~~~powershell
py -m unittest discover -s tests -p "test_statistics*.py"
$env:GI_STATS_LIVE = '1'
$env:GI_STATS_LIVE_APRA = '1'   # only when openpyxl is installed
py -m unittest discover -s tests -p "test_statistics*.py"
~~~

See the [source research and definitions](../research/industry-statistics.md). OECD underlying payloads may be revised; real download acceptance protects the schema and six expected market/year observations, not undisclosed edits to a fixed snapshot. The APRA live check deliberately requires a pinned definition. EIOPA, NAIC, nominal local-currency premium growth, calendar-to-fiscal alignment and economic drivers are follow-on work, not included.
