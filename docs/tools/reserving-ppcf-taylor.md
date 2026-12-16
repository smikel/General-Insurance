# Test PPCF on real ACT motor bodily injury claims

This independent rolling benchmark compares **paid chain ladder** against **payments per claim finalised (PPCF)**. It uses original Australian CTP claims finalisations, not APRA's reporting-period proxy and not simulated counts. Both predict only the following year's cash on accident years present at valuation.

## Run in PowerShell

From the checkout, install the PDF reader once, then run one command:

```powershell
py -3.12 -m pip install -r .\general_insurance\reserving\requirements-ppcf.txt
py -3.12 -m general_insurance.reserving.ppcf_taylor
```

It downloads the [original public article PDF, page 16](https://www.cambridge.org/core/services/aop-cambridge-core/content/view/840261FD2682FF1B8B55F4ADC9A18A09/S0515036100007030a.pdf/speed-of-finalization-of-claims-and-claims-runoff-analysis.pdf#page=16). If the publisher download fails, save the original PDF as `data/taylor-1981-ctp.pdf`, without printing or re-saving it, and run:

```powershell
py -3.12 -m general_insurance.reserving.ppcf_taylor --input .\data\taylor-1981-ctp.pdf
```

Open the reported folder in `runs/reserving/act_ctp_ppcf/<digest>/`. `REPORT.md` is the short result; `coverage.csv` shows match counts and coverage; `forecasts.csv` and `factor_audit.csv` contain the valuation-only predictions and fitting denominators; `cash_per_closure.csv` gives the observed age-specific ratios; `holdout.csv` shows actuals and the exact error bridge. The data and code SHA-256 are in the immutable manifest. The PDF and raw tables are not redistributed.

## Original data and design

- [Taylor (1981), *Speed of Finalization of Claims and Claims Runoff Analysis*, §6 and Appendix A2–A3](https://doi.org/10.1017/S0515036100007030): one ACT compulsory third-party motor bodily injury insurer. AY1969–1979; public matched cells contain 4,989 finalisations and AUD 26,391,609 of signed nominal payments across 63 cells. This is the published slice, not the complete lifetime of the book.
- Source development years are 0–8; files use ages 1–9. Calendar year = accident year + age − 1. The two oldest accident years stop at age 9 in publication; missing ages are not zeros. The sole OCR correction (AY1979 lag zero finalisations) is visually verified against the pinned scan.
- Fit five consecutive valuations, 1974–1978, using only the as-of annual diagonals. The score holds out paid cash in 1975–1979 separately. There is no leak from the paper's estimated ultimate claim counts, claims inflation index, or published future projections: those tables are not read. The input is one retrospective extract, not historical snapshots that prove the originally available figures.
- Paid CL uses the same volume-weighted positive-opening factor code as the [existing NCPD benchmark](ncpd-count-reserving.md). PPCF applies that link estimator to cumulative finalisations, then multiplies **incremental predicted closures** by matching-age pooled incremental dollars paid per observed finalisation. At least three eligible origins per link and age ratio; unsupported rows are explicit. This is a nominal variant; the paper also discusses inflation and changes in the relationship between closure speed and payments. No inflation, discounting, tail, reported-count (PPCI), or actual ultimate is added.
- No ranking from unmatched cases: both methods use the same actual amounts on the same origins within each valuation. The age mix changes; `ages_1_to_3` shows a constant-maturity sensitivity. Do not pool overlapping origin cohorts.

## Verified historical result

| Valuation | Common origins | Observed cash included | Paid CL WAPE | PPCF WAPE |
|---|---:|---:|---:|---:|
| 1974 | 3 | 74.4% | 32.66% | 59.95% |
| 1975 | 4 | 86.0% | 19.50% | 44.76% |
| 1976 | 5 | 93.9% | 30.31% | 53.91% |
| 1977 | 6 | 98.1% | 29.80% | 44.80% |
| 1978 | 7 | 98.5% | 23.26% | 49.63% |

Final holdout: **AUD 3.929m actual**, versus **AUD 4.249m CL** and **AUD 2.000m PPCF**. The signed PPCF cash underforecast of AUD 1.929m reconciles to **+AUD 6,474 net closure-count effect** and **−AUD 1.936m residual from dollar payments per fitted closure**. The volume component can cancel across origins; the final closure-count WAPE was 24.56%. The residual can reflect timing, mix, partial payments and inflation; it does not establish a cause. Paid CL wins under this specification and sample, not universally. This is not a reserve recommendation, model promotion or Kaggle score.

For a separate PPCI benchmark, the original [Australian motor-body injury book dataset by way of its CASdatasets record](https://dutangc.github.io/CASdatasets/reference/austriLob.html) has observed incremental cash and notified counts for AY1978–1995, but does not supply closures. Conversely, ACT CTP A2–A3 has observed finalisations but not historical reported counts; do not substitute one count basis for the other.
