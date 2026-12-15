# Spanish motor liability: a dated 2024 holdout

This benchmark tests reported third-party property-damage claim **counts** against earned liability exposure. It is not first-party property damage, claim severity, pure premium, causal analysis, a general rate recommendation, or a Kaggle result.

## Frozen comparison protocol

1. Use the authors' [CC BY 4.0 release v1](https://doi.org/10.17632/sw4jmdb2sm.1) with independently verified CSV hash. Census all 2022–2024 policy-year rows; require unique policy IDs *within* each year and nonnegative integer target counts. Keep all positive finite earned liability exposure, including zero-claim rows; audit zero exposure and any claims that cannot be rated on it. Use publisher `liability_property_claims` and `liability_exposure`; do not substitute total claims or total exposure.
2. Train on 2022 and evaluate the frozen candidates on 2023. Refit the same recipes using 2022–2023 and score **once** on 2024. Repeating policies are intentional in a renewal portfolio; no identifier is fitted. Separately measure business type `NB`/portfolio and whether the policy appeared in a prior *published* year (not necessarily new to insurance). Never use the 2024 cohort to choose features, parameters or calibrate the forecast.
3. A training-book mean is a floor. Compare a ridge-regularized Poisson log-link GLM (alpha 0.001) with the existing histogram Poisson GBM adapter (120 rounds, 0.06 rate, at most 15 leaves, minimum 350 rows per leaf, L2 1, seed 2024; no early stopping). Both get the same predeclared bands, common training-only one-hot feature matrix, annualized counts and exposure weights (equivalent to a Poisson exposure offset up to a term independent of predictions). Categorical features with fewer than 100 training rows, or unseen at score time, have no separate learned level; retain a distinct missing label when supported. No external Kaggle files and no paid-incurred columns, rates, premiums, coverage duration, policy status, raw policy ID, same-year claims, business origin, or bonus-score fed back as features. Bonus score is called historical but the exact timestamp relative to the scored year is not certified.
4. Compare exposure-normalised Poisson deviance, total observed vs expected claims and matched policy-level uncertainty. For each model, refit after dropping the driver, vehicle, policy or environment feature family; compare both calendar evaluations with no score-driven changes. Audit actual/expected claims by business type, prior observation, driver-age band, and policy type; flag cohorts only when at least 2% of evaluation exposure and 100 observed claims. These are predictive associations; settlement, usage, underwriting, omitted variables, geography and mix can explain them. A candidate is not recommended even for further testing unless both years improve deviance, the conditional 2024 paired interval excludes zero, and its aggregate count error is within 5%; none of these would warrant automatic production promotion.

## Run from the repository root

```powershell
py -3.12 -m pip install -r .\general_insurance\retail\requirements.txt
py -3.12 -m general_insurance.retail.spanish_motor_time
```

The single run downloads about 25 MB from the publisher's standard `Download All` route and digest-checks the original 94.7 MB CSV. On a slow connection use [the publisher's dataset page](https://data.mendeley.com/datasets/sw4jmdb2sm/1) to download once, then run `py -3.12 -m general_insurance.retail.spanish_motor_time --input .\data\mendeley.zip` or point to the unchanged extracted CSV. No account required. Output is a receipt-folder in `runs/retail/spanish_motor_time/` with aggregate results and no policy IDs or row predictions.

- **population.csv:** original cohort reconciliation, including positive exposure, zero exposure/claims, and overlap; **feature_support.csv:** train-only pooled levels and held-out novelty.
- **scores.csv / paired_comparison.csv:** primary error and actual-to-expected volumes on exactly the same rows, with a paired policy bootstrap conditional on the fitted models. No between-market or between-year coverage guarantee.
- **driver_ablation.csv / calibration.csv:** family omission, temporal direction/stability and material segment reliability; a negative omission penalty can occur even for apparently reasonable inputs.
- **REPORT.md / manifest.json:** readable findings and the reproducibility receipt, including code, source and exact output hashes.

The [data article](https://doi.org/10.1016/j.dib.2026.112883) and accompanying variable dictionary supply the meaning and attribution. The exact release contains 185,678 distinct policy identifiers **across** 354,140 policy-years, not 185,000 rows per calendar year. The year-by-year census is 67,172, 118,835 and 168,133; after excluding 49 zero-exposure/no-claim rows, it retains 354,091 rows. The 2024 cohort has 105,307 IDs already seen in the published history and 62,778 not previously seen. The latter is not necessarily insurer-reported new business.

## Why this is not a leaderboard score

The [Porto Seguro gate](kaggle-porto.md) remains unchanged: [official data](https://www.kaggle.com/competitions/porto-seguro-safe-driver-prediction/data) provides unlabelled evaluation data, and only evidence from the matching official private partition can establish the historical threshold. The [French Actuary Institute contest](https://www.kaggle.com/c/data-science-french-actuary-institute/data) is invitation-only and its official third-year claim targets are unavailable; the separately released [actuarial reference package](https://dutangc.github.io/CASdatasets/reference/pricingame.html) likewise has no claim labels in the 36,311-row 2011 pricing file. The [Allstate motor challenge](https://www.kaggle.com/c/ClaimPredictionChallenge/data) has genuine 2008/2009 score partitions but requires sign-in and agreement; its adjusted claim-payment target also differs from a recorded claim count. This benchmark used none of those competitions' inputs, labels or submissions. An authorized platform score (or an independently published, identical official test partition) is still needed to meet the separate leaderboard objective.

## Observed result

| Test year and fit cutoff | Actual claims | Portfolio mean deviance | Poisson GLM deviance | Poisson GBM deviance | GLM / GBM expected claims |
|---|---:|---:|---:|---:|---:|
| 2023, fit through 2022 | 10,727 | 0.6288764 | **0.6237232** | 0.6242013 | 10,978.5 / 10,976.3 |
| 2024, fit through 2023 | 16,394 | 0.6115154 | **0.6068051** | 0.6068728 | 16,206.8 / 16,192.8 |

**Retain the GLM.** On the same 168,085 2024 policy-years and 126,014.4 earned liability years, the challenger did not improve deviance: `GLM − GBM = −0.0000677`, with paired conditional 95% interval `[−0.0003926, +0.0002801]`. This rejects promoting the specific challenger, not all boosted models.

- **Most useful out-of-period factors:** vehicle and coverage/payment feature families improved both recipes in both years. Dropping vehicle features raised GLM deviance by 0.001006 in 2023 and 0.001917 in 2024; dropping policy factors raised it by 0.002104 and 0.001195. The driver-age/licence-duration family had intervals crossing zero in all four tests. Treat this as conditional incremental information, not evidence that those drivers have no actual effect.
- **Material calibration gap:** 2024 GLM A/E was 1.061 (4,092 claims) for IDs not previously seen versus 0.996 (12,302 claims) for previously seen IDs. Both have meaningful exposure and GBM is essentially unchanged. This prior-ID split is not the same as the publisher's NB/portfolio business-origin flags; the latter are explicit separate diagnostics.
- This is a historical **single-insurer** result for one loss frequency. Rate adequacy still requires a verifiable severity distribution and incurred maturity, local underwriting and statutory review, policy mix and earned exposure controls, and later portfolio evidence. Although the data specify a policy-year, priority inputs are treated as rating-time proxies, not certified original quote-time records.

The separate [French prior-policy test](french-motor-prior-policy.md) checks whether calibrating a similar availability flag on strictly earlier settlements improves a new portfolio. It does not re-use the Spanish 2024 outcomes to fit a correction.
