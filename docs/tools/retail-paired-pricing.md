# Matched French motor pure-premium comparison

Compare a calibrated Poisson × Gamma frequency–severity GLM with a constant
control, a direct Tweedie GLM and histogram gradient boosting. An optional
XGBoost candidate also trains with the Tweedie loss. This is a **technical
loss-cost benchmark**, not actual charged premiums, a dated test, or a
competition result. The canonical Noll frequency reproduction is unchanged.

Run from the repository root, with the two existing [pinned OpenML frequency
and severity ARFFs](../research/retail-personal-lines-pricing.md) locally:

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r .\general_insurance\retail\requirements.txt
New-Item -ItemType Directory -Force .\runs | Out-Null
& $py -m general_insurance.retail.paired_pricing --data-dir .\data\retail --out .\runs\retail-paired-pricing.json
```

To reproduce the expanded run, install
`general_insurance/pricing_lab/requirements-adapters.txt`, add
`--include-xgboost`, and give the run another output path. The command uses
local inputs only and will not overwrite an existing file.

1. **Match:** Keep a recorded zero-count policy only when no severity is
   linked. Keep a positive-count policy only when all its recorded claims
   have matching severity rows. Exclude missing positive amounts, count
   discrepancies and orphan severity; do not convert missing positive
   amounts to zero. Leave exposure above one and all matched losses uncapped.
2. **Fit:** Keep the original seed `20261215` and grouped policy split.
   The composed model fits an exposure-weighted Poisson count rate and
   a claim-count-weighted Gamma average positive severity separately.
   Every direct candidate fits loss divided by exposure, weighted by
   exposure. Histogram boosting estimates the positive mean using
   Poisson quasi-loss, not a Tweedie training objective.
3. **Calibrate and choose:** For each fit, calculate one global scale from
   actual divided by predicted *total* losses on development only. Choose
   the smallest exposure-weighted calibrated Tweedie deviance at common
   power 1.5 on that same development cohort. No held-out outcome is used
   to set those scales or choose a candidate.
4. **Compare:** All predeclared models are reported on one matched final
   cohort, unscaled and with the frozen development scales. Positive
   held-out deviance improvement is relative to the calibrated composed
   model. Intervals use 300 paired final-policy resamples and are conditional
   on these fits, with no multiple-comparison, full parameter, time or
   geographic uncertainty adjustment. The absolute exposure-weighted Lorenz
   Gini uses grouped ties and is not a relative-risk Gini or an approval
   metric.

Read `attrition` and `input_reconciliation` before the model metrics. Known
amounts and orphan source dollars reconcile in those sections, but the
unknown loss on excluded policies is not observable; A/E cannot speak for
that population. The region breakdown covers only zones with at least 100
earned years and 20 matched claims; it is not an unseen-region test. No
individual policy keys, rows, predictions, or private assets are exported.

## Verified on the pinned releases

The final paired test retained 134,142 of 135,966 count policies, 70,875.045
earned years and 5,362 matched claims. All 1,824 final exclusions were
positive-count policies with no linked amounts: 1,929 recorded claims with
unknown cost. Known final losses were 11,733,842.48 source monetary units;
the largest policy alone was 12.0% of that total.

| Model | Calibrated development deviance | Calibrated final deviance | Final actual / expected |
| --- | ---: | ---: | ---: |
| Poisson × Gamma GLM | 81.39315 | 81.91554 | 1.06321 |
| Constant | 83.45454 | 86.41451 | 1.06445 |
| Direct Tweedie GLM | 81.75924 | 81.99044 | 1.06450 |
| Histogram GBM, Poisson quasi-loss | 2.84e24 | 3.01e24 | 0.60760 |
| **Direct Tweedie XGBoost** | **79.72379** | **78.35995** | **1.05345** |

The development-selected XGBoost fit improved calibrated test deviance by
4.34% versus the composed GLM, an absolute gain of 3.55559 with fixed-fit
conditional paired interval [0.77520, 8.62862]. It still underpredicted
aggregate matched losses. The direct Tweedie GLM's interval crossed zero.
Development scaling improved XGBoost's test A/E from 1.21353 to 1.05345,
but moved the composed model's A/E further from one (0.98473 to 1.06321).
The histogram GBM run was unstable: the global scale was 2.71e-46, and
global calibration did not repair its implausible spread of predicted rates. That failure remains in the output and was not tuned away.
These results are not evidence of temporal or market-wide superiority.
