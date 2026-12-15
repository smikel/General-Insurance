# Test PPCI on historical Australian motor injury payments

Run a one-year, fixed-calendar comparison between paid chain ladder and payments per claim incurred (PPCI). PPCI estimates the number of notifications an accident year will reach by age 7, then uses paid cash per estimated notification at the next development age. **The result scores observed cash in the next year, not estimated ultimate losses or counts.**

## Run in PowerShell

From the repository checkout:

```powershell
py -3.12 -m pip install -r .\general_insurance\reserving\requirements-ppci.txt
py -3.12 -m general_insurance.reserving.ppci_taylor
```

The second command downloads the [pinned original CASdatasets RDA](https://raw.githubusercontent.com/dutangc/CASdatasets/a609b07b3a72acde087e2aba54544f5ad30fbb79/data/austri1autoBI7895.rda). No R installation is needed. For an offline run, download that exact file to `data/austri1autoBI7895.rda` and use:

```powershell
py -3.12 -m general_insurance.reserving.ppci_taylor --input .\data\austri1autoBI7895.rda
```

The immutable result is printed under `runs/reserving/taylor_motor_ppci/<digest>/`. Start with `REPORT.md`, then `coverage.csv`, `factors.csv`, `paid_per_notification.csv`, and the separate valuation-only `forecasts.csv` and scored `holdout.csv`. No original RDA or generated outputs are committed.

## Coverage and valuation protocol

- [Original book](https://doi.org/10.1007/978-1-4615-4583-5) and [maintainer source notes](https://dutangc.github.io/CASdatasets/reference/austriLob.html): Australian non-life motor bodily injury portfolio, accident years 1978–1995. The pinned RDA has 171 matched observed cells of incremental paid cash (`paid`) and incremental new notifications (`nb`): 15,113 notifications and 552,175 cash in the published source units. The catalogue's examples do not establish both currency and scale consistently; do not label the paid values dollars, thousands or millions. Three zero paid cells and 50 zero notification cells are retained. This source does not include closure counts in the selected measures.
- Fit only rows whose calendar year, accident year + age − 1, is at or before the cutoff. Eight fixed checks use cutoffs 1986–93; the final fit uses only through 1994, with **1995** as the fixed cash test. Origins aged 1–6 at each cutoff are tested on the same observed following-year cash; older ages do not enter the primary score. Restricting to those ages preserves the age-7 convention from the separate [APRA PPCI pilot](ncpd-count-reserving.md). No model ranking or parameter selection on the final outcome.
- Paid CL reuses the pooled age-to-age factors from the APRA count benchmark, with at least three eligible origins. PPCI fits notification development with the same positive-opening and visibility rules. At each payment age its paid rate has a pooled observed incremental cash numerator and fitted **finite age-7 notification** denominator. The run does not read incurred amounts, inflation, exposure, projected source data or latest full-run valuations as a feature for an earlier fold. This is a nominal research variant of PPCI; see [method and inflation considerations](https://doi.org/10.1017/S1357321726100518).
- The score-only cash-error bridge uses the forecast cumulative notifications at the end of the *next year* and an implied paid rate per such notification. Replacing that count with the **observed** next-year cumulative count isolates the notification-volume contribution; the difference between those dollars and actual paid cash is the residual. No age-7 estimate is a scored actual. The residual can include timing, inflation, severity and mix; it is not a causal estimate or an average claim size.
- This is a retrospective calendar mask on one historic published triangle, not a recovery of as-filed dates, a prospective validation, a reserve recommendation, or a Kaggle result.

## Verified result

PPCI beat paid CL on six of the eight earlier cash checks, but lost on the fixed test:

| 1995 cash, six matched origins | Actual | Paid CL | PPCI |
|---|---:|---:|---:|
| Cash in original source units | 51,891 | 37,882 | 30,215 |
| WAPE | – | 27.84% | 41.77% |

This covers all six in-scope ages and 83.65% of observed cash on all prior accident years. Excluding AY1992, the largest actual origin, without refitting still favoured CL (**19.48% vs 35.28%** WAPE). The signed PPCI error of −21,675.7 source units splits into +467.8 from cumulative notification volume and −22,143.5 residual on cash per notification. Actual *new* notifications were 235 and the model's next-year new-notification WAPE was 45.6%; this count error had comparatively little effect when translated into cumulative notification exposure. Retain paid CL as the comparison baseline for this portfolio, not as a universal method preference.

The real-data guard checks source totals, freezes forecasts against future-count and cash substitutions, and interprets both models on exactly the same 1995 outcomes:

```powershell
$env:GI_TAYLOR_REAL_RDA = (Resolve-Path .\data\austri1autoBI7895.rda).Path
py -3.12 -m unittest discover -s tests -p "test_reserving_ppci_taylor.py"
```
