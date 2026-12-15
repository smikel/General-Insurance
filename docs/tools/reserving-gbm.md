# Paid-development GBM challenger

Run after the rolling CL/BF benchmark has been installed. Use the unchanged local [CAS commercial-auto Schedule P release](https://www.casact.org/publications-research/research/research-resources/loss-reserving-data-pulled-naic-schedule-p) pinned by the baseline. The challenger does not download or re-export source data. Install the repository’s pinned modelling dependencies (the same requirements used by the retail tools).

```powershell
py -m pip install -r .\general_insurance\retail\requirements.txt
py -m general_insurance.reserving_gbm --input .\data\comauto_pos_98-07.csv --out .\runs\reserving
```

## Method and leakage safeguards

- Use the rolling benchmark's visible-only complete triangles at the end of 2004–2007, six immature ages, and two **paid cash** outcomes: remaining paid to age 7, and next year's paid emergence. Age 7 is a finite paid proxy, not ultimate or an estimate of future caseload.
- Train a separate pooled histogram gradient booster for each horizon using only historical anchors whose signed cash outcome has also been observed by the cutoff. Scale each movement by **positive anchor-time** net earned premium, fit absolute error with square-root premium weights, then return predicted cash in original source units. Retain negative labels and leave forecasts signed; there are no floors, clipping or log transforms of cash.
- Features are anchor age, anchor cumulative paid divided by anchor premium, prior age-to-age signed paid movement divided by anchor premium (zero at age 1, identified by age), and log1p anchor premium. No case or incurred values, calendar covariates, identifier features, future premiums, or future information. The estimator has 60 trees, learning rate 0.06, depth 2, up to 4 leaves, minimum 30 rows per leaf, and fixed settings for every fit. No held-out-driven tuning.
- In-portfolio predictions can use a target entity's earlier visible history. The held-entity version excludes all records for the test entity's deterministic hash group during fitting; the test features still include its own paid history at the anchor. CL/BF retain their usual own-history access, so this is an asymmetric transfer stress test, not an external new-entity contest. Overlapping entity and origin observations across cutoffs are never pooled or treated as independent.
- For a scored comparison, require the exact same entity, origin, cutoff, lag and outcome for paid CL, paid BF and both GBM variants. `coverage.csv` counts matched baseline rows and any missing GBM predictions. `train_support.csv` records group holdout, accident years, label cutoffs and negatives. `matched_metrics.csv` reports absolute error, WAPE (denominator sum of absolute actual cash), and signed aggregate bias (forecast minus actual). Fixed-model paired entity-resampling differences in `paired_wape_sensitivity.csv` describe conditional score sensitivity, not an uncertainty interval for unpaid claims. All output is keyed to an immutable run manifest.

## Real-data result with the pinned source

Values are WAPE percentages; paired origin counts were reconciled to rolling CL/BF for all eight fold-target comparisons, with zero missing GBM forecasts on the baseline-paired rows.

| Cutoff | Matched origins | Age-7 CL / BF / GBM / held entity | Next-year paid CL / BF / GBM / held entity |
| --- | ---: | ---: | ---: |
| 2004 | 641 | 24.18 / 28.52 / 22.67 / 25.41 | 25.63 / 33.98 / 25.61 / 26.80 |
| 2005 | 649 | 21.67 / 31.34 / 25.48 / 26.22 | 23.08 / 38.89 / 28.28 / 29.83 |
| 2006 | 644 | 22.09 / 34.64 / 27.35 / 27.74 | 24.65 / 39.48 / 27.19 / 28.57 |
| 2007 | 635 | 22.60 / 28.85 / 25.81 / 28.43 | 22.10 / 30.19 / 25.95 / 27.75 |

The 2004 in-portfolio GBM age-7 point improvement of 1.51 percentage points has a paired block range for GBM minus CL of −5.26 to +2.03 points, and the next-year difference was only −0.02 points (range −4.44 to +4.17). Age-7 2004 training was limited to the 1998 accident year (762 anchors across 127 entities, repeated across development ages); later cutoffs had two, three, and four eligible years. In 2007 the in-portfolio GBM had lower absolute aggregate next-year bias (−2.59% versus CL’s −7.12% of absolute actual) but larger absolute row-level error. Held-entity GBM trailed CL on WAPE in all eight paired comparisons. This is evidence **to retain CL as benchmark and leave GBM as a challenger**, not to choose a production reserve. It is one selected retrospective US portfolio release, not a real-time historical vintage, a full cash-flow model, or a Kaggle result.

The separate [paid-CL residual benchmark](reserving-lagged-paid-gbm.md) tests a different challenger, without using premium, across two repeat panels and a new claims-made medical-malpractice holdout.
