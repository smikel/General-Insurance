# Public liability: what changes when claims are one reporting year older?

Use this diagnostic before interpreting the fixed-age [public liability cost benchmark](commercial-ncpd-liability.md). It measures how the **same eligible published cells** changed when another reporting year is included. It does not refit or select a model.

## Run on the same two official archives

Use the original masked December 2024 policy and claims ZIPs from [APRA's 3 July 2026 release](https://www.apra.gov.au/news-and-publications/national-claims-and-policies-database-statistics). The public download page currently lists the December 2025 edition as due in early 2027. This command only reads the pinned December 2024 files. No masked rows are reconstructed and no raw data are bundled.

```powershell
py -3.12 -m pip install openpyxl==3.1.5
py -3.12 -m general_insurance.commercial.ncpd_maturity --policy .\data\ncpd-policy.zip --claims .\data\ncpd-claims.zip --out .\runs\ncpd-liability-maturity
Get-Content .\runs\ncpd-liability-maturity\summary.md
```

`maturity-cells.csv` lists both requested transitions for each of the original 89 named test cells. The detailed `maturity.json` records the fixed exposure, paired coverage, suppressed transitions, cumulative amounts and signed paid/case breakdown. The original four-year benchmark totals independently reconcile in the new run.

## Verified real result

| Underwriting cohort and reporting-age change | Paired cells / original | Share of original matched weighted risk | Cumulative visible incurred, before → after | Change on paired cells |
| --- | ---: | ---: | ---: | ---: |
| 2020, age 3 → 4 (2022 → 2023 report years) | 36 / 43 | 91.2% | A$98.858m → A$118.162m | +A$19.304m (+19.53%) |
| 2021, age 3 → 4 (2023 → 2024) | 33 / 46 | 92.5% | A$119.911m → A$150.424m | +A$30.514m (+25.45%) |
| 2020, age 4 → 5 (2023 → 2024) | 22 / 43 | 84.2% | A$115.118m → A$125.739m | +A$10.622m (+9.23%) |
| 2021, age 4 → 5 (2024 → 2025) | 0 / 46 | — | Not in this release | — |

For the 22 matched 2020 fifth-year cells, **A$13.057m of incremental paid claims** was partly offset by **−A$2.435m of implied case-estimate movement**, reconciling to **+A$10.622m incurred**. These are distinct visible movements in the same release. The difference is not inflation or an estimate of ultimate loss. Claims still developed after age four, so do not treat the benchmark's age-four cost as a settled outcome.

## Boundaries

- Both sides require a named incurred row at the exact reporting-year endpoint for `PUB` under `PL`, underwriting cohort, occupation and indemnity-limit band. Missing rows and missing amounts are flagged, not valued at zero. Use the **same cells and original four-year weighted in-force risk denominator** on both sides; the matched sets can differ across transitions.
- Cumulative amounts sum all visible signed movements through the endpoint within that named cell. The included source years are listed; no statement of complete claims coverage is made for unobserved intervening years. A reporting age is reporting year minus underwriting year plus one, not time since an individual's policy inception or a claim's first notice.
- Per [APRA's explanatory notes](https://www.apra.gov.au/national-claims-and-policies-database-ncpd-explanatory-notes), gross incurred is payments plus changes in case estimates, excluding IBNR and IBNER. Paid and implied-case splits are only shown when all payment inputs in the incremental report year are available; otherwise the movement remains unsplit.
- This is **maturity sensitivity in one release**, not a comparison of publication vintages, independent forecast, new holdout, causal finding or a validated pricing model. New underwriting-year tests need a later matched public edition. A genuine rate benchmark still needs policy-level exposure and claims linked at inception and at a known valuation cutoff.

### Why not a new public policy-level model?

The reviewed originals did not supply a qualifying, independent commercial holdout beyond the existing Wisconsin study. [CASdatasets' French commercial fire series](https://dutangc.github.io/CASdatasets/reference/frecomfire.html) has dated losses but no policy/exposure denominator. The [Wasa commercial bus extract](https://dutangc.perso.math.cnrs.fr/RRepository/pub/web/CASdatasets-manual.pdf#page=104) combines renewals and does not supply record-level time or valuation dates. [The Australian SME GLMMNet paper](https://www.cambridge.org/core/journals/astin-bulletin-journal-of-the-iaa/article/machine-learning-with-highcardinality-categorical-features-in-actuarial-applications/C910580D669A903DA6CC00AE6CDCB4DE) publishes code and simulations but calls the actual claims data proprietary. [Imperial-IICI research](https://www.mdpi.com/2227-9091/2/4/393) describes granular syndicate claims and exposure schedules, but the paper does not provide a publicly downloadable dataset with verified terms. They are potentially useful for methods, not substitutes for a licensed dated policy benchmark.

Source data: Australian Prudential Regulation Authority, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). No APRA endorsement.
