# Worldwide general insurance statistics: sources and first build

**Research snapshot:** December 2026. This is a sourcing and verification contract, not an implemented pipeline, a census of the world, or a set of comparable underwriting ratios. Start with OECD annual **non-life direct insurance penetration**; keep regulatory control series on separate measurement bases.

## Recommended sources

| Source | Release, access and scope | How to use it |
|---|---|---|
| OECD Global Insurance Statistics | [2026 report, 2025 reference year](https://www.oecd.org/en/publications/global-insurance-market-trends-2026_c8be6585-en.html); [insurance indicators](https://data-explorer.oecd.org/vis?df%5Bag%5D=OECD.DAF.CM&df%5Bid%5D=DSD_INS%40DF_IND&df%5Bvs%5D=1.0), [underwriting](https://data-explorer.oecd.org/vis?df%5Bag%5D=OECD.DAF.CM&df%5Bid%5D=DSD_INS%40DF_UNDERWRITING&df%5Bvs%5D=1.0), [classes](https://data-explorer.oecd.org/vis?df%5Bag%5D=OECD.DAF.CM&df%5Bid%5D=DSD_INS%40DF_CLASSES&df%5Bvs%5D=1.0), [SDMX API guide](https://www.oecd.org/en/data/insights/data-explainers/2024/09/api.html). Annual, latest indicators flow metadata observed 10 Nov 2026, 50+ jurisdictions in the 2025 report. Historical start varies by market and series; only 2024–25 directly verified for the initial three-market selection. | Annual cross-country spine. Keep the [country/figure reporting exceptions](https://www.oecd.org/en/publications/global-insurance-market-trends-2026_c8be6585-en/full-report/component-11.html) next to the data. OECD [data terms](https://www.oecd.org/en/about/terms-conditions.html) normally permit reuse with attribution and exceptions. Check series-level notices; no implied right to redistribute third-party charts or data. |
| Australia, APRA | [Quarterly GI Performance Statistics](https://www.apra.gov.au/news-and-publications/quarterly-general-insurance-performance-statistics): modern [aggregate XLSX Sep 2023–Sep 2026](https://www.apra.gov.au/system/files/2026-11/Quarterly%20general%20insurance%20performance%20statistics%20database%20September%202023%20to%20September%202026.xlsx) published 27 Nov 2026; earlier reporting is separate. [Resumption of quarterly institution-level releases](https://www.apra.gov.au/news-and-publications/apra-releases-quarterly-insurance-statistics-september-2026), and twice-yearly institution reports as described there. [Intermediated GI](https://www.apra.gov.au/news-and-publications/intermediated-general-insurance-statistics) semiannual, Dec 2010–Jun 2026 shown. | Primary local control; industry segments, class/state when actually reported, and institutional data separately. Intermediated figures are a distinct perimeter, not additive to direct market totals. Flag July 2023 regime transition; AASB 17 insurance revenue is not legacy premium. [APRA rights](https://www.apra.gov.au/copyright): CC BY 4.0 unless otherwise noted; apply attribution and per-item exceptions. |
| EEA, EIOPA | [Solvency II insurance statistics](https://www.eiopa.europa.eu/tools-and-data/insurance-statistics_en#premiums-claims-and-expenses): annual solo 2016–25 and quarterly solo from 2016 Q3; 2026 Q3 provisional posted 2 Dec. Separate annual group 2016–25, quarterly group from 2018 Q2. Verified [annual solo CSV](https://www.eiopa.europa.eu/assets/insurance-statistics/SA_Premiums_Claims_Expenses.csv). Cross-border publication separately lists geographic data for 2023 onward and older series. | S.05.01 premiums/claims/expenses by reporting country, type and item; reporting country is not country of risk. S.05.02 is a separate cross-border series. Never sum solo and group. Read units from release metadata, not numerical magnitude. [Legal notice](https://www.eiopa.europa.eu/legal-notice_en): attribution and third-party exclusions. |
| US, NAIC | [Industry Snapshots and Analysis](https://content.naic.org/industry/insurance-industry-snapshots-analysis-reports) midyear and annual; [2025 Annual P&C and Title](https://content.naic.org/sites/default/files/2025-annual-property-and-casualty-and-title-insurance-industries-analysis-report.pdf#page=2); [2025 Top 25 group/company, state and line report](https://content.naic.org/sites/default/files/research-actuarial-property-casualty-market-share.pdf#page=1). Calendar 2025 statutory P&C **direct written premiums** about US$1.1tn per annual report. | Independently reported US statutory control only. Top 25 are not the market, and group/individual views overlap. Separate Title where shown. NAIC public report access does not establish public access or redistribution rights for bulk filings; not verified, so link to reports rather than copying bulk data. |
| UK, PRA/Bank of England | [Quarterly insurance aggregates](https://www.bankofengland.co.uk/statistics/insurance-aggregate-data-report) incl. underlying CSV and 2026 Q2; [annual aggregates](https://www.bankofengland.co.uk/statistics/insurance-aggregate-annual-data-report). Check current published release schedule. | Scope by template and authorized firms/branches; document Q2 2022 branch change and taxonomy 2.0.1 from 31 Dec 2024 where applicable. Source may carry forward some non-reporters, not authority to impute elsewhere. Check [BoE legal/OGL notices](https://www.bankofengland.co.uk/legal) per item. |
| Canada, OSFI | [P&C financial data](https://ws.osfi-bsif.gc.ca/WebApps/FINDAT/Insurance.aspx?LANG=E&T=2) public Beyond 20/20 quarterly/annual view; [filing instructions](https://www.osfi-bsif.gc.ca/en/data-forms/reporting-returns/filing-financial-returns/financial-reporting-instructions/pc-insurance-return-section-introduction). | Federally regulated P&C companies/branches, not necessarily all provincial business; company year-ends can differ and 2023 fiscal IFRS 17 transition is a seam. First historical period, unattended bulk endpoint, and dataset-specific redistribution not verified. |
| Singapore, MAS | [Quarterly unaudited statistics](https://www.mas.gov.sg/statistics/insurance-statistics/quarterly-unaudited-statistics), Q3 2026 general insurance workbook listed; [annual statistics](https://www.mas.gov.sg/statistics/insurance-statistics/annual-statistics) 2016–20 and 2021–25 groups; [company returns](https://www.mas.gov.sg/statistics/insurance-statistics/insurance-company-returns). | Keep Singapore/offshore insurance funds and direct/inward reinsurance separate; company filing dates vary. Raw workbook rows and reuse rights not tested. |
| Hong Kong, Insurance Authority | [Quarterly provisional general business releases](https://www.ia.org.hk/en/infocenter/statistics/quarterly_release_of_provisional_statistics_for_general_business.html); [Jan–Dec 2025 annual-period release](https://www.ia.org.hk/en/infocenter/statistics/Market_6_2025Q4.html). | Choose onshore direct when appropriate. Flag new reporting following risk-based capital in July 2024. Cumulative YTD is not a quarterly flow. Stable bulk endpoint and reuse rights unverified. |
| Japan, FSA | [Selected annual results to 31 March 2026](https://www.fsa.go.jp/en/news/2026/20260619/20260619.html). | Major non-life insurers, not nationwide market totals. State fiscal dates and sample; treat as supplementary until market-wide official series is validated. |
| Brazil, SUSEP | [SES statistical system](https://www2.susep.gov.br/menuestatistica/SES/principal.aspx/download/principal.aspx); [official open-data catalog](https://www.gov.br/susep/pt-br/acesso-a-informacao/dados-abertos). Portal showed data through Oct 2026, database generated 14 Dec; release dates and revisions are separate from coverage. | Promising monthly premium/claim, line/entity/geography source; separate insurance, pensions, capitalisation and reinsurance. [ANS health data](https://www.gov.br/ans/pt-br/acesso-a-informacao/perfil-do-setor/dados-e-indicadores-do-setor) sits outside the same portfolio. Exact machine schema, historical start and resource licence still to verify. |
| IAIS, IMF and World Bank | [IAIS GIMAR](https://www.iais.org/publications/gimar/) annual monitoring, 2026 edition published; [IMF FSI](https://data.imf.org/Datasets/FSIC) and annual [FAS](https://data.imf.org/Datasets/FAS) macro/prudential/access reporting; [World Bank WDI](https://datacatalog.worldbank.org/search/dataset/0037712/world-development-indicators), [indicator API guide](https://datahelpdesk.worldbank.org/knowledgebase/articles/898599-indicator-api-queries). | IAIS monitored insurer sample and supervisor aggregates are context, not interchangeable market data. IMF insurer indicators do not generally establish a comparable non-life claims or underwriting numerator. WDI can add same-country annual GDP (NY.GDP.MKTP.CN), CPI (FP.CPI.TOTL), local currency per USD (PA.NUS.FCRF), and population (SP.POP.TOTL); apply dataset attribution and indicator-specific exceptions. WDI API download was not verified (timeout); not required for the first slice. |

Open source links above do not guarantee full history, unrestricted reuse, or an automation contract. Keep a source registry with last verification, earliest/latest **observed** period per key, coverage definition, observability/reuse status and release URL. For unverified scopes, use a separate candidate flag, not inferred coverage.

## Reproducible source checks

### OECD: exact annual penetration query

```sh
curl -fsSL -H 'Accept: text/csv' 'https://sdmx.oecd.org/public/rest/data/OECD.DAF.CM,DSD_INS@DF_IND,1.0/AUS+USA+DEU.A.PEN.PT_B1GQ.GRS..NLIFE........?startPeriod=2024&endPeriod=2025&dimensionAtObservation=AllDimensions'
```

[Dataflow and referenced code lists](https://sdmx.oecd.org/public/rest/dataflow/OECD.DAF.CM/DSD_INS@DF_IND/1.0?references=all). Verified real CSV held these six values on the researched release:

| Reporting market | 2024 | 2025 |
|---|---:|---:|
| AUS | 2.382% | 2.415% |
| DEU | 3.831% | 3.978% |
| USA | 7.763% | 8.174% |

Keys: annual, PEN, PT_B1GQ (percentage of GDP), GRS, NLIFE. UNIT_MULT = 0; metadata USD does **not** make these observations dollars. OBS_VALUE carries three decimal places in this slice even where the display-precision attribute is smaller. Retain publisher period labels; don't silently fabricate insurer fiscal endpoints for OECD annual observations. The report characterises penetration as direct premiums relative to GDP; do not convert this percentage to a share of households, policies, people, or a fixed risk-territory definition. OECD's annex notes e.g. Ireland/Luxembourg cross-border business and jurisdiction-dependent branches and health. Display each relevant note next to the comparator.

Separate experimental raw series query (verified HTTP response; not the penetration denominator or a compatible ratio):

```sh
curl -fsSL -H 'Accept: text/csv' 'https://sdmx.oecd.org/public/rest/data/OECD.DAF.CM,DSD_INS@DF_UNDERWRITING,1.0/AUS+USA+DEU.A.GRS+CLM+EXP.USD...NLIFE........?startPeriod=2025&endPeriod=2025&dimensionAtObservation=AllDimensions'
```

There are ownership/business/risk dimensions even if not used as key filters in the query. Select explicit codes, e.g. UND_T all undertakings and DINS direct business, not all records. USA 2025 gross direct (all undertakings, all contracts, risk location not applicable) was USD 2,515,106 **million** (UNIT_MULT = 6); direct claims were blank on this scope even with status flags present. USA claims across total business were USD 1,935,499 million and cannot fill that blank. The OECD measure populations are not established as comparable to U.S. statutory P&C, and the significant divergence from the NAIC published US figure must not be presented as a reconciliation error to correct with a multiplier.

### Direct non-life paid claims and written premium growth

Use `--oecd-claims` for the reviewed national-currency extract, not the
experimental US-dollar query above. The official [OECD underwriting
flow](https://data-explorer.oecd.org/vis?df%5Bag%5D=OECD.DAF.CM&df%5Bid%5D=DSD_INS%40DF_UNDERWRITING&lc=en)
labels `CLM` gross claims payments and `GRS` gross written premiums. The
implemented selector fixes annual `A`, national currency `XDC`,
`UNIT_MULT=6` (values already in millions), `UND_T` all undertakings,
`NLIFE` non-life, `DINS` direct business, and risk location unspecified.
Contract type is `_T` all contracts for `GRS`, unspecified `_Z` for
`CLM`. Retain both definitions; the tool calculates each series' movement
on its own bases instead of making a claims-to-premium ratio.
The underlying reporting jurisdiction is not translated to location of risk,
and domestic-only or total-business fallbacks are not inferred.

The [2025 reference-year chapter and Figure 2.3](https://www.oecd.org/en/publications/global-insurance-market-trends-2026_c8be6585-en/full-report/component-4.html)
are a methodology reference, not a second values source. The chapter's
percentages can use a different sample or adjusted basis; the loader
computes nominal movements directly from the selected original series.
[Annex B](https://www.oecd.org/en/publications/global-insurance-market-trends-2026_c8be6585-en/full-report/component-11.html)
interprets annual labels for Australia as 12 months ending June and Japan
as 12 months ending March of the following year. Those are comparison
conventions, not individual insurer filing dates; the other selected
reporting jurisdictions use calendar years. Country reporting may differ
in inclusion of international branches, health and composites. Do not
rank or aggregate the growth differences or compare fiscal and calendar
periods as if they ended together.

The reviewed table has **20 paid-claims rows and 24 premium rows**.
No ratio substitutes missing claims, and the OECD's supervisor-reported
combined ratios in Figure 2.4 vary in formula and perimeter by jurisdiction.
APRA's workbook Information sheet describes local AASB 17 accounting and
discrete quarterly flows for all operations of authorised insurers.
Renaming a series or lining up dates cannot reconcile those bases,
and no APRA claims-paid counterpart was validated in this slice.

### Australia: APRA modern aggregate workbook control

Download the modern aggregate XLSX linked above, verify ZIP/XLSX signature, and parse the **Database** sheet read-only, without locking it to row order. Observed file: **1,882,341 bytes**, SHA-256 **856fc9616e9a91d4638dfdb07ee10e9931b27576c19f2d0d9e494261548d0dce**, 32,004 rows including header. Checked row:

| Field | Expected raw match for this vintage |
|---|---|
| Reporting Period | 2026-09-30 |
| Data item / Category | Insurance revenue / Insurance revenue |
| Subject / Stock or flow | Financial performance / Flow |
| Industry segment | Total direct insurers |
| Other scope dimensions | Blank |
| Value | 19866000000 |

Require one and only one full-scope row. Preserve Sep 2026 observation date and Nov 2026 publication date separately. The control is **AUD, a discrete quarter ended 30 September 2026**, not an annual or YTD value. [APRA's quarterly-publication methodology](https://www.apra.gov.au/consultation-enhancements-apras-quarterly-insurance-publication-suite-consultation-paper) explains that insurer submissions are YTD but APRA publishes discrete quarters for flow items; the workbook Notes state that both AUD transactions and AUD equivalents of foreign-currency transactions are included. Do not difference the published flows again. The same key has 12 quarters, 31 December 2023 through 30 September 2026, in the pinned workbook; September 2023 has no flow for this key. Annual aggregates require four complete applicable quarters, on the same scope and regime; do not assume all underlying insurers share a fiscal year. Jun 2023 legacy and Sep 2023 current series must remain distinguishable. A different file hash means a new vintage: resolve changes and rebaseline deliberately, not fail a valid newer release against an obsolete value or silently overwrite it.

### EIOPA additional sample and combined-ratio locations

Annual solo CSV fetched successfully. Verified Austria, Y2016, Non-Life, item code R0110 (gross direct under premiums written), raw value 8821.352507, extraction 20260723, submissions 38. This is not 38 risks or markets, and the control checks the raw CSV value, **not** an assumed unit. Before a Germany 2025 comparison, check the factsheet unit, solo perimeter, item and cross-border definitions.

The OECD's published combined ratio appears in [2026 report chapter 2 / Figure 2.4](https://www.oecd.org/en/publications/global-insurance-market-trends-2026_c8be6585-en/full-report/component-4.html), with [Figure StatLink](https://stat.link/9nutes) (resolver not downloaded/parsed here) and [Annex B country notes](https://www.oecd.org/en/publications/global-insurance-market-trends-2026_c8be6585-en/full-report/component-11.html). It is based on a qualitative supervisor questionnaire with 39 reporting entries in 2025 and source/country variants, not an established uniform SDMX field. US report displays 92.9%, useful only as a source-specific read-out. The NAIC [market-share report](https://content.naic.org/sites/default/files/research-actuarial-property-casualty-market-share.pdf#page=1) defines its direct loss measure with defence and cost containment in the numerator and direct earned premium in the denominator. Neither it nor paid claims divided by OECD written premium is automatically a compatible combined ratio. Where a source doesn't publish the same-basis numerator, expenses and denominator, show “not comparable”, not zero.

## Normalisation and comparison rules

- **Scope first:** distinguish reporting domicile from insured-risk location, resident insurer from licensed branch, direct from assumed, and gross from ceded/net. Group and solo, line and total, or country and regional aggregates can overlap. Map source classes version by version with explicit many-to-one rollups only where scopes partition. Retain original labels; NLI as a class is not NLIFE as an insurer/business-type code. Non-life may include health, accident or items treated as life/pensions elsewhere. Do not compare statutory P&C to broad non-life without verifying the included portfolio.
- **Measurement and period:** written premium, earned premium, insurance revenue, incurred loss and paid claims are different measures. Preserve accident/underwriting/calendar/development basis, expense allocation and gross/net. Stock, discrete flow, cumulative YTD and annual/FY flows differ. Derive discrete flows from YTD only within a consistent reporting year, perimeter and vintage; require both observations and keep derivation lineage. Preserve source period label, actual end/date fields where known, frequency, and fiscal-vs-calendar flag; missing dates do not become December by default.
- **Currencies, level and growth:** preserve native value, currency and exponent; expand only from source metadata. For cross-country size set an explicitly named valuation basis, not a USD column that silently mixes exchange vintages; use period-average FX for flows or period-end FX for stocks where appropriate. Keep country/time CPI and source vintage explicit. Real local growth is (nominal local value ratio ÷ CPI ratio) − 1; handle zero, missing and noncomparable base without invented values. Avoid applying FX or CPI to the published percent-of-GDP series; preserve units (% versus percentage points) in charts and exports.
- **Revisions and nulls:** preserve provisional/final status, disclosure suppression, low precision, out-of-scope and not reported separately. Capture source explanatory notes rather than guessing from a status value. Distinguish a missing observation from zero. Preserve vintages; retain both as-published and latest views for analysis, and use lag-aware vintages for backtests.
- **Ratios:** calculate only from inputs on the same perimeter and basis, with positive denominator, and tag formula/version. Sum compatible amounts before calculating aggregates: never average incomparable company/country ratios. Historical reporting/merger breaks are explicit flags, not cosmetic joins.

### Auditable observation contract

| Group | Required provenance and scope fields |
|---|---|
| Release and version | Source ID; flow/version/template or worksheet; artifact URL, reference/release/extraction/retrieval dates; raw SHA-256; revision status; item-specific terms; cell/key locator. |
| Business dimensions | Geography and type of geography (reporting, risk, aggregate); undertaking, consolidation, ownership, direct/assumed, gross/net, coverage/perimeter notes; original line code and mapping version. |
| Period and metric | Original reporting period and exact start/end where defined; period/fiscal basis and stock/flow/YTD; accounting regime; measure, basis (e.g. written/earned or paid/incurred), raw value/status, currency, unit, multiplier, precision and normalised value. |
| Derived facts | Formula ID, source row references, conversion-factor source and period, comparability class, quality flag/reason and scope match result. |

### Human judgement and driver checks

Treat every raw published observation and source vintage as immutable. Maintain a separate, reviewable crosswalk override register with a typed scope, basis, taxonomy or break decision; source key and validity window; original and proposed mapping; reason and evidence link; recording date, reviewer/approval role and supersession/version. An override changes the comparison or classification view, not the original observation. Retain as-published, latest-vintage, and explicitly selected mapped views.

For every override or derived series, show before/after perimeter, raw versus aligned observation counts and native-unit sums, with missing rows explicitly identified before doing FX or CPI transforms. Test FX/deflator conversion and units separately. Reconcile revisions as a distinct bridge between vintages. Chart the published series with visible reporting breaks, and the aligned series only where evidence supports it. Separate like-for-like movement from explicitly identifiable scope, FX, inflation and revision effects; any remaining unexplained movement is a residual, not a causal driver. Do not hide outliers or gaps silently.

## First pipeline: acceptance contract, not yet implemented

1. One reproducible official-source run for the **AUS/DEU/USA 2024–25 penetration** selection and the **APRA modern workbook control**. Inputs pin source flow/version, scope, published artifact date, raw hash and coverage. Output a normalized CSV and short Markdown comparison with observed coverage/status. A future wide panel is deliberate expansion, not part of this acceptance.
2. Show three annual paths and a separate Australia APRA control card; annual values use source year labels, APRA reports its real date and distinct metric. Mark the APRA OECD link as **definition mismatch** (currency-denominated insurance revenue versus direct non-life premium/GDP). By “reconcile” here, match the APRA extraction to its exact control row, not APRA dollars to OECD penetration.
3. Run on live public links and against frozen minimal controls. Confirm all six OECD cells, dimensions, metadata and percent display (not divided by 100 twice); APRA scope uniqueness, row amount and period; original source-to-output lineage and checksum for the pinned vintage. Verify deterministic rerun for the same inputs, handling of revised artifacts, and bounded sensible retries; a partial upstream failure yields a labeled partial report, not a fabricated value or success.
4. Negative checks: wrong SDMX dimension ordering/schema, conflicting duplicate keys, locale/decimal/UNIT_MULT issues, suppressed or absent values with flags, inconsistent denominator, scope exclusions, overlapping rollups, YTD versus discrete flows, and a pre/post-2023 seam. Fail closed on unknown economic basis. Never fill a country/line gap with another source or combined ratio.
5. Once validated, add separate German EIOPA S.05.01 and US NAIC benchmark cards; expand OECD coverage by verified vintages, then add class comparators and optional WDI denominators. Track joins that fail by design. This phase does not require uploading regulator workbooks or raw data to the public repository.
