# French motor: does a prior-policy calibration transfer to the next year?

The [Spanish 2024 benchmark](spanish-motor-2024.md) underpredicted claims on policies not seen in earlier published cohorts. This is an independent test of a **similar predictive segmentation**, not a re-fit of the already inspected Spanish result. The French endpoint is more conservative: material-damage claim records settled by the end of their own coverage year, not all reported claims or the Spanish endpoint.

## Protocol fixed before running the 2013 score

1. Use only the CASdatasets publisher's original 2016 pricing study coverage and claim data from 2011–2013. Reconcile every published count to exact coverage period, calendar year, policy and vehicle keys. Select observed claim records with settlement year equal to their coverage year, excluding later or unknown settlements from the target (audit totals only). Keep the original supplied earned exposure as an offset; never use exposure, coverage end, future records or settlement timing as rating features. Coverage year is a split key, not a predictor.
2. Define the calibration flag as **same published policy key observed in the immediately previous calendar year**. Stop if either 2012 calibration cohort has fewer than 100 observed in-year settlements or 10% of calibration exposure. Use nothing from the next calendar year, not a claimed new/renewal flag, and not a proxy based on length of cover or issue/expiry dates. The publisher has no labeled new-business/renewal flag and policy keys repeat across multiple vehicle/coverage records.
3. Match the same fixed, additive Poisson GLM in each method (exposure weighted, alpha 0.001, training-only one-hot encoding): policy age band, policy/fleet category, geography, billing frequency, vehicle age, vehicle power, vehicle-count code, deductible band, insured-value band, business type, distribution channel, and coverage start quarter. The last known period-start field helps control time to settle before December; the period end and exposure are not predictive features. Exclude opaque IDs, outcomes, amounts, settlement dates, company-creation flag and constant vehicle category. Unknown categorical meanings are not imputed.
4. Fit the GLM in 2011 and predict 2012 out of time. From those 2012 rows only, compute an overall residual multiplier (actual / expected) and two prior-policy multipliers. Each group gets 100 expected-claim equivalents at the portfolio rate before its observed and expected counts are added (credibility shrinkage); recenter the two group multipliers to the same overall 2012 expected total as the portfolio multiplier. Refit the unchanged GLM through 2012 and forecast 2013 with (a) no multiplier, (b) the frozen portfolio multiplier and (c) the frozen prior-policy multipliers. No recalibration on 2013 claims or mix.
5. On the same real 2013 rows, publish exposure-normalized Poisson deviance, claim totals, each cohort's A/E, and paired policy-cluster bootstrap differences against methods (a) and (b), conditional on fixed fits. Call the prior-policy adjustment promising only if its 2013 deviance is at least 0.5% below both alternatives, the lower conditional 95% bound is positive for both, and it does not worsen the not-previously-seen group's absolute log(A/E) versus portfolio-only. Even a pass is not production approval. One independent retrospective year cannot establish stable cross-market or causal effects.

## Run on Windows

From the repository root:

```powershell
py -3.12 -m pip install -r .\general_insurance\retail\requirements.txt -r .\general_insurance\reserving\requirements-ppci.txt
py -3.12 -m general_insurance.retail.french_motor_prior_policy
```

The command fetches and verifies the original two public RDA objects. If you already saved unmodified copies of `pg16trainpol.rda` and `pg16trainclaim.rda` to one folder, use `--data-dir .\data\french-motor`. It writes aggregates, not identifiers or policy-level predictions, in `runs/retail/french_motor_prior_policy/<receipt>/`.

- **population.csv** reconciles counts, exposure, prior observation, and cutoff. **calibration_2012.csv** shows the actual/expected inputs, shrinkage and frozen multipliers.
- **held_out_2013.csv** and **paired_comparison.csv** show actual versus expected, deviance and conditional paired error intervals. **REPORT.md** summarises the result; **manifest.json** records the code and source hashes, feature list, year windows and scoring rule.

## Observed result

The exact claim join reconciled all **4,568 claims across 87,228 coverage records**. The 2013 fixed holdout has **31,050 records**, **13,864.20 earned exposure-years**, and **1,002 actual in-period settlements**. Of 1,648 published 2013 claims, 613 have a known later settlement year and 33 have the unknown `0` code, so they are not part of the modeled endpoint. Two 2012 exposure fields differ by more than 0.02 years from a simple calendar-day approximation; all methods keep the identical published exposure.

| Frozen 2013 model | Expected settled claims | Poisson deviance | A/E, not seen in 2012 |
|---|---:|---:|---:|
| Unadjusted GLM | 1,011.8 | 0.4564749 | 0.9417 |
| Portfolio-only adjustment | 1,006.1 | 0.4564692 | 0.9470 |
| Prior-policy adjustment | 1,006.5 | 0.4564133 | 0.9675 |

**Do not promote the adjustment.** It moved the 9,291 previously unseen records, with 304 in-period settlements, closer to calibration. But overall deviance improved by only 0.012% over portfolio-only versus the 0.5% minimum; the paired difference's conditional 95% interval crossed zero [−0.0000781, +0.0001855]. Spain had underprediction for IDs not seen before; this study showed overprediction with a different endpoint and a one-year observation window. This is a reason to measure the gap locally, not to transfer a cross-country multiplier. The upcoming-year cohort flag itself is not a new-business measure: in 2013, 1,974 previously seen records are in the source's 0–1 year policy-age band, and 1,646 records not previously seen are in the over-five-year band.

## Source and leaderboard boundary

- The [publisher's pricing-game reference](https://dutangc.github.io/CASdatasets/reference/pricingame.html) documents anonymized French motor material damage, with no bodily injury. It says private motor and includes fleet-related fields but does not establish a commercial-only portfolio. [CASdatasets](https://dutangc.github.io/CASdatasets/) carries GPL (≥2) package terms; the original insurer and several category meanings are unspecified. No original datasets, row keys or raw predictions are redistributed here. The published exercise's separate 2014 dataset has no claim-count label.
- [Official Porto Seguro competition files](https://www.kaggle.com/competitions/porto-seguro-safe-driver-prediction/data) specify the `target` only for training; the [historical private standings](https://www.kaggle.com/c/porto-seguro-safe-driver-prediction/leaderboard) confirm rank 20 at 0.29153 and winner at 0.29698 using roughly 70% of the hidden test set. Existing [leaderboard acceptance rules](benchmark-policy.md) are unchanged. No Kaggle account, submission or hidden outcomes were accessed.
