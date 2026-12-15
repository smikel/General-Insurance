# European motor: chronological claim frequency

The [CASdatasets euMTPL release](https://dutangc.github.io/CASdatasets/reference/euMTPL.html)
documents three historical calendar-year cohorts of European third-party
motor liability observations and earned exposure as a fraction of a year.
Use this benchmark for one narrower target: published `num_nc` counts
(No Card). It is independent of the undated French freMTPL2 benchmark.
Do not assume the results apply to Personal Motor exclusively (the vehicle
use includes several coded categories), to other claim types or to a
current national portfolio.

## Run with the original data

Download [the pinned original RDA](https://raw.githubusercontent.com/dutangc/CASdatasets/a609b07b3a72acde087e2aba54544f5ad30fbb79/data/euMTPL.rda)
locally. CASdatasets is distributed under [GPL >=2](https://dutangc.github.io/CASdatasets/);
this repository copies neither the released data nor its supplementary code.
The tool accepts the exact 17,829,164-byte file with SHA-256
`cf3594f20c0c108fce8efba167f468697a9233372286b29eb81aa43aa724d195`.
Input is read locally via the Python RDA reader.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r .\general_insurance\retail\requirements-european-motor.txt
New-Item -ItemType Directory -Force .\runs | Out-Null
& $py -m general_insurance.retail.european_motor_time --input .\data\euMTPL.rda --out .\runs\eu-motor-time.json
```

## What the test does and does not establish

- Use source calendar order **7 → 8 → 9**, with the earliest for training,
  middle for selection/calibration, and latest for testing. These are actual
  source period labels, not generated dates; calendar-year names are not
  inferred from the labels. The source's separate pre-existing split
  labels are not used (each occurs in every year).
- All released policy IDs are unique. The data lack household, driver,
  renewal and valuation links needed to test for overlaps across individual
  drivers or to guarantee that the training labels reflect information
  known on a historical prediction date. This is a genuine chronological,
  retrospective holdout, not an audited as-of/maturity backtest.
- Report the train mean, Poisson GLM and histogram Poisson GBM on the same
  rows, using an exposure-weighted count-rate objective. Fit text/category
  encodings in training only. The same trained models are scored as
  fitted and after individual global multiplicative scales learned only
  from the middle year. Select the lowest calibrated middle-year deviance;
  final outcomes do not change the model or scales.
- The score is exposure-weighted mean Poisson deviance;
  actual/expected is a ratio of **counts**, not a mean of individual
  ratios. Bootstrap intervals condition on these particular fits and
  on the final book, not on other future years or fitting uncertainty.
  Credible age summaries are descriptive predictive checks, not causal
  factors. Geographic and protected-attribute effects are not fitted.
- The published loss amounts include negative records and the release
  does not provide maturity vintage. All eligible count records are
  retained, including 124 policies with negative published NC costs.
  No frequency is inferred from claim dollars; no severity or combined
  pure-premium claim is made and no charged price, Kaggle or temporal
  deployment performance is asserted.

## Verified results

| Original calendar label | Role | Policies | Earned policy-years | Observed NC claims | Claims per 100 policy-years |
| --- | --- | ---: | ---: | ---: | ---: |
| 7 | Fit | 788,932 | 485,857.347 | 15,313 | 3.152 |
| 8 | Develop | 789,367 | 495,907.237 | 11,683 | 2.356 |
| 9 | Final | 794,898 | 505,257.039 | 10,015 | 1.982 |

All comparisons below used **exactly the same final cohort**.

| Model | Calibrated middle-year deviance | Calibrated final deviance | Final expected claims | Final actual / expected |
| --- | ---: | ---: | ---: | ---: |
| Constant | 0.19944752 | 0.17524487 | 11,903.27 | 0.84137 |
| Poisson GLM | 0.19877430 | 0.17454866 | 11,933.76 | 0.83922 |
| Histogram Poisson GBM | 0.19866541 | 0.17448336 | 11,962.29 | 0.83721 |

GBM won on development but lowered final deviance only 0.037% compared
with the GLM. The paired conditional 95% interval for absolute improvement
was −0.00003892 to +0.00018045; it crosses zero. There is no clear reason
to prefer GBM here. Development scaling reduced GBM's test predicted total
from 16,077 to 11,962, but 10,015 claims were observed, so it did not fix
portfolio drift. The benchmark cannot tell whether the observed decline
reflects risk, portfolio mix, source claims maturation, or some combination.
