# Reproduce the published French motor frequency GLM

This is an isolated retail benchmark, not a rate workflow or a change to its
frozen split or judgement overlays. It recreates the constant and Poisson GLM
frequency baselines from the [French MTPL case study](https://ssrn.com/abstract=3164764).
The [author's 2020 recipe and model scripts](https://github.com/actuarial-data-science/Tutorials/tree/4075cef316b01645fd6b5d15e4558accbd380bf2/1%20-%20French%20Motor%20Third-Party%20Liability%20Claims)
describe sampling and model features; [Table 2 of the follow-on paper](https://www.mdpi.com/2227-9091/8/3/83#table_body_display_risks-08-00083-t002)
records matching published reference scores. This is an independent Python
implementation of the method, not a copy of the supplement.

## Run

Use the retail requirements. Place the unmodified
[CC0 OpenML v1 frequency ARFF](https://openml.org/data/v1/download/20649148/freMTPL2freq.arff)
at the input path. SHA-256:
`a45363e056e2ea56408b38eeb9d4d04d7f6c6982eb7a14ed5e807c7c71807cdd`.
The severity ARFF is not required. The CLI only reads a local file; it never
downloads, moves or publishes it. In PowerShell, from the repository:

```powershell
python -m pip install -r .\general_insurance\retail\requirements.txt
python -m general_insurance.retail.noll_frequency --data-dir .\data\retail
```

JSON includes training and holdout exposure, count distributions and
order-sensitive SHA-256 cohort fingerprints (no input rows or IDs), and a
nonzero exit if the scores do not round to their published three decimals.

| Holdout model | Published | Reproduced |
| --- | ---: | ---: |
| Constant training-frequency model | 33.861 | 33.861492 |
| Unpenalized Poisson GLM | 32.171 | 32.171234 |
| Original paper's boosted trees | 31.468 | Not run |

The score is 100 times mean Poisson deviance of policy counts, divided by
policy rows rather than years of exposure. The GLM fits annualized counts with
exposure weights, equivalent here to fitting policy counts with log-exposure
offset. The historical recipe caps recorded count at four and exposure at one
year, then uses seed 100 and the R 3.5 rounding routine to sample 610,212
training policies, leaving 67,801 held out. The observed holdout frequency is
0.104120872 claims per policy-year. Modern R rejection sampling with the same
seed changes the cohort and is reported as a negative control, not an
alternative paper score. No fitted model, prediction at the policy level, or
exposure data is written.

The regular retail workflow uses a different BLAKE2b train/development/holdout
split, keeps larger recorded exposures, separates broad and reconciled
severity cohorts and scores per unit exposure. Its deviance numbers cannot be
compared directly. This portfolio has no usable time field. Neither this
replication nor the regular French benchmark establishes calendar
generalization, Australian pricing performance, or a leaderboard result.
