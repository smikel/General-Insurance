# Australian NCPD count-based reserving pilot

Run a historical paid cash benchmark for **one named, published cohort** of pure public liability: Victoria, reported limit AUD 10 million or more. This is not a whole-state portfolio, a claim-level reopening model, a reserving opinion or a Kaggle benchmark.

```powershell
py -m pip install "openpyxl>=3.1,<3.2"
py -m general_insurance.ncpd_count_reserving --out .\runs\reserving
```

For an offline run, add `--input .\claims.zip` using the unchanged [official masked APRA claims ZIP](https://www.apra.gov.au/system/files/2026-07/Claims%20Reports%20Masked%20December%202024.zip). The download is about 28 MiB, SHA-256 `cc5c197d5d2f2e51e0e8bdf5b3bd0449398ded18d27f352a36d6b30e826aba55`. No credentials, external submissions or raw data files are required in the repository. Input is the single state/limit workbook `Claim_by_state_LOI_Masked.xlsx` from the 3 July 2026 release covering reporting periods through December 2024. Do not add the other overlapping workbook cross-sections. Source: [APRA NCPD explanatory notes](https://www.apra.gov.au/national-claims-and-policies-database-ncpd-explanatory-notes), CC BY 4.0. APRA does not endorse this pilot.

## Data gate and limits

- Rows must have the four exact published dimensions `PUB / PL / VIC / (c) 10m or more`, numeric gross paid, and nonnegative whole reported and finalised counts. Accepted ages are **Reporting Year − Accident Year + 1**. All 105 expected published accident-year/age cells (2010–24, through age 10) must exist. Blank, masked, suppressed or unavailable measures in those exact rows stop the run; no missing-cell imputation.
- 1,407 exact rows yield 31,365 published new reports, 28,287 published finalisations, and AUD 575,919,866 of signed nominal gross payments. This audit is on the accepted triangle, not a claim about complete state totals. Another 190 potentially compatible rows have unassignable scope or scope/accident year; none is redistributed. The selected cells contain two negative cash observations and nine cells with nonzero cash but zero finalisations.
- Official measures are defined within published reporting-period buckets. Event labels are **not** a substitute: 894 newly reported and 288 finalised counts sit on rows with a different, numeric earlier event year, and 430 newly reported and 3,271 finalised counts have nonnumeric event-year labels. Those counts are retained in their published reporting year and flagged. We do not infer unique closures, unmask event timing, assume claims cannot reopen, or force an event-year triangle. Since jurisdiction can be assigned at closure and prior years revised, the chronological masking is **retrospective within the December 2024 snapshot**, not proof of what could have been known at the frozen valuation dates.
- All three methods use gross signed nominal paid cash on this published basis. There is no inflation adjustment, discounting, IBNR allocation after the finite endpoint, claim-level linkage, or true age-10/ultimate target. Incurral in the PPCI name refers to the estimated number of claims developed from newly reported counts, not APRA's dollar incurred field.

## Model and acceptance

In each 2019–2023 cutoff, fit only on reporting years no later than the cutoff; do not generate features from any later observation, even if the actual is in the current source. Use a fixed age-7 finite endpoint to give the earlier folds maturity support. Each factor or severity calculation uses at least three observed eligible accident years.

- **Paid chain ladder:** volume-weighted cumulative paid development. Retain signed payments; exclude nonpositive openings from link ratio denominators and flag unsupported links. A positive link ratio below one may project negative next-period cash rather than flooring signed recoveries.
- **PPCI pilot:** develop the reported-count triangle to predict finite age-7 claims from each origin's visible count. For each development age, divide pooled signed incremental paid by the sum of those finite reported estimates for the corresponding visible origins; predict each later annual payment by multiplying the applicable rate by that origin's finite count estimate.
- **PPCF period proxy:** use published incremental finalisations in the same reporting-year cells. Fit an age-specific cash per finalisation on pooled exposures and a payout-time pattern from the pooled finalisations per estimated report. Estimate the number remaining from finite reported count times the mature visible closure-to-report ratio, less that origin's observed finalisations. Allocate a **positive** remainder over later ages using the trained closure pattern, then times the trained cash per closure. Flag unsupported or nonpositive forecasts rather than silently inventing closures. Include zero-closure cell cash in the pooled signed numerator without adding fake closures; a zero lag-level closure denominator blocks that severity estimate. The actual closure anchor is necessary here: directly multiplying the unanchored pooled closure rate by the same pooled cash per closure algebraically cancels the finalisation count and reproduces PPCI. These are nominal research variants; see [Australian practice methods and inflation caveats](https://doi.org/10.1017/S1357321726100518).

Score separately on next-year paid cash and cumulative future cash **up to** age 7. The report shows all-three common rows as well as separately matched challengers. WAPE is sum of absolute errors divided by sum of absolute actual paid amounts. Later cutoffs may have few complete endpoint targets. Review signed bias, coverage and the score-only leave-largest-actual-origin-out sensitivity. Don't combine overlapping folds or treat the sensitivity as a confidence interval.

## Verified real result

Next-year paid cash WAPE on six, identical origin rows per cutoff:

| Cutoff | Paid CL | PPCI | PPCF period proxy |
|---|---:|---:|---:|
| 2019 | 78.8% | 57.8% | 104.9% |
| 2020 | 51.9% | 49.0% | 56.3% |
| 2021 | 36.6% | 27.2% | 62.4% |
| 2022 | 25.1% | 38.2% | 54.0% |
| 2023 | 22.6% | 30.8% | 63.7% |

PPCI beat paid CL in the first three cutoffs but not the latest two; omitting each fold's largest absolute actual origin did not change those directions. The published-flow PPCF proxy did not beat CL on next-year cash in this cohort. The age-7 endpoint had only one to five common origins per fold, so do not use it to select a winner. This is one historical, high-limit, retrospectively revised published slice. The results do not rank individual insurers or demonstrate that the count methods are always worse or better.

Open the immutable `ncpd_count_reserving/<digest>/` pack: start with `source_summary.json`, `run_manifest.json` and `metrics.csv`, then check exclusions and review the forecasts, rates and period-flow discrepancies. The supervised source contract keeps any later user-supplied count triangle separate from this specific benchmark.

```powershell
$env:GI_NCPD_REAL_ZIP = (Resolve-Path .\claims.zip).Path
py -m unittest discover -s tests -p "test_ncpd_count_reserving.py"
```
