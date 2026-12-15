# Reserving benchmark: prospective calendar cash adjustment

This is a fair comparison of four forecasts for the next observed payment diagonal: nominal paid chain ladder (CL), nominal payments per reported claim (PPCI), and the same two methods after the **same** calendar cash adjustment. The simpler nominal versions remain unchanged. This is not Double Chain Ladder, an ultimate reserve, a Kaggle score, or a demonstration of causal inflation.

## Protocol fixed before scoring

- Australian motor bodily injury: keep the existing Taylor nominal model, matched opening ages 1–6, rolling valuations 1986–1993 and final test 1994 → actual 1995 cash. Independent motor portfolio: DCL release's 19 annual underwriting/development periods, rolling valuation periods 9–17 and final test 18 → actual period 19. Do not convert the latter's relative positions to dates or attach CPI.
- For each valuation, use only the original incremental paid and new reported-count cells through that calendar diagonal. For each earlier year-to-year link and common age **2–6**, calculate the change in log(incremental paid ÷ cumulative notifications to that age) between adjacent origins. For the yearly link, take the median of the eligible changes, with at least three age pairs. A pair needs positive paid cash and notification counts in both periods. This affects the proxy only: retain zero/signed paid correctly in model fitting, and retain all valid outcome rows for score.
- Reconstruct a historical level index anchored at one on the valuation diagonal. Treat unsupported initial calendar links as flat; fail rather than bridge an unsupported later link. Multiply each observed *incremental payment* by the level in valuation money divided by its payment-calendar level. Fit both unchanged models on the revalued cash using unchanged reported counts. PPCI uses the same finite age-7 estimated notification exposure only to fit and project cash, never as a scored outcome. To re-express each next-year forecast in nominal target cash, apply the same compound factor: the exponential of the median of the three most recent yearly log links at valuation. Require all three, no fitted trends from later years. No externally reported period CPI, author claims index, hypothetical CPI, or actual future deflator enters either model.
- Report signed total error, absolute matched cash, WAPE and cash totals for all four forecasts on the same real target rows. WAPE is sum of absolute origin errors divided by sum of absolute origin payments, including signed net payments. Report the share of all eligible cash and of cash from all current origins; ages 7+, new future origins and ultimate amounts are not assessed. Score-only omission of the single largest absolute actual origin is the same for all four models and is not a refit. Frozen final folds are separately advertised and not used to pick the proxy, year window, shrinkage or cohort. Do not promote a method from two small historical panels.
- This *cash-intensity adjustment* is an auditable detrending proxy, **not** the true causal settlement-year claims inflation rate. Changes in insurer mix, settlement and reporting speed, policy exposure, calendar price effects and origin-year cost levels can all influence it. The design reduces development-age mix but cannot distinguish calendar, origin and maturity effects. Paid CL uses reported counts only in estimating the proxy, not in its paid age links. The published triangles are single retrospective vintages, not a record of what each insurer actually knew at each historical date.

## Run on Windows

From the repository root:

```powershell
py -3.12 -m pip install -r .\general_insurance\reserving\requirements-ppci.txt
py -3.12 -m general_insurance.reserving.calendar_detrend --dataset taylor
py -3.12 -m general_insurance.reserving.calendar_detrend --dataset dcl
```

Use `--input .\data\austri1autoBI7895.rda` (Taylor) or `--input .\data\DCL_0.1.2.tar.gz` (DCL) to run from an unchanged local copy instead. Both sources are hash pinned. Nothing is extracted into the repository. Outputs are immutable under `runs/reserving/calendar_detrend_<dataset>/<receipt>/`:

- **REPORT.md:** rolling results and frozen-period forecasts, benchmark cash, signs of errors and score-only sensitivity.
- **calendar_pairs.csv / calendar_index.csv:** each accepted/rejected age pair, index anchor, startup-flat flags and dates used in the prospective assumption.
- **forecasts.csv / holdout.csv:** forecast outputs separately from actuals. Historical normalization and prospective factor shifts reconcile independently to the nominal-to-adjusted forecast change.
- **factors.csv / paid_per_notification.csv:** cash basis and support for both sets of development factors and rates; the count model is unchanged.
- **metrics.csv / coverage.csv / run_manifest.json:** scored origin population, denominator, monetary error and provenance. The rolling figures share origins across folds and cannot be treated as independent trials.

## Observed benchmarks

| Source and frozen period | Actual nominal cash¹ | Nominal CL → adjusted CL WAPE | Nominal PPCI → adjusted PPCI WAPE | Signed cash error, adjusted CL / PPCI¹ |
|---|---:|---:|---:|---:|
| Taylor, 1994 → 1995 | 51,891 | 27.84% → 22.62% | 41.77% → 22.78% | −7,968 / −5,186 |
| DCL motor data, relative period 18 → 19 | 39,168,188 | 30.23% → 12.77% | 27.84% → 26.43% | +5,001,365 / −7,357,451 |

¹ The sources' cash amounts retain their original units; the currency/scaling metadata is not verified. Do not compare or pool reported cash between datasets.

All four methods scored on exactly six origins in each fold. Final coverage was 83.65% and 98.82% of absolute cash from all existing origins, respectively, and 100% of each fixed-age cohort. The Taylor final nominal results were already known from the earlier PPCI benchmark, but the adjusted protocol was frozen before its evaluation. The separately published motor portfolio provides a new, distinct held-out payment diagonal. In earlier folds the adjustment improved CL in 4/8 and 4/9, and PPCI in 3/8 and 7/9, respectively. Earlier pooled descriptive WAPE: Taylor CL 27.96% → 27.43%, PPCI 25.53% → 25.90%; DCL CL 20.76% → 19.56%, PPCI 22.90% → 22.11%. **No default is changed.** Results motivate a further cohort check, not a general inflation setting or default switch.

## Sources and rights

- [Taylor motor cohort source catalogue](https://dutangc.github.io/CASdatasets/reference/austriLob.html): 171 actual incremental paid/notified cells across 1978–1995, with 15,113 reports and 552,175 original monetary units. The bundled claims inflation index was **not** used: its historical availability at the cutoff is not established, and no equivalent dated index exists in the independent portfolio.
- The original authors' [CRAN DCL 0.1.2 release](https://cran.r-project.org/package=DCL) is distributed under GPL-2; original [paid](https://search.r-project.org/CRAN/refmans/DCL/html/XtriangleBDCL.html) and [reported-claim](https://search.r-project.org/CRAN/refmans/DCL/html/NtriangleBDCL.html) matrices are 19×19, with 190 observed finite increments, 171 structural NAs, and 94,467 reports across the triangle. The source's 16 zero and one negative payment increments were retained as paid observations. CRAN and the [source paper](https://openaccess.city.ac.uk/id/eprint/4629/) report real motor data, but origin years are relative and no actual currency, country or rate index is assumed. This addition does not redistribute any source archives, matrices or R code.
- Historical payment-calendar adjustment and prospective re-inflation follow the general distinction in the original [IFoA working-party paper on historical claims inflation](https://www.cambridge.org/core/journals/british-actuarial-journal/article/claims-inflation-estimation-a-practical-guide-for-historical-data/FD189952962287FFAD03299B55DCD84C). Our paid-intensity proxy is not that paper's fitted inflation model. A genuine inflation comparison should use separately aligned, release-vintage external indices, include reporting/settlement and mix checks, and first fix the prospective assumption without looking at outcomes.
