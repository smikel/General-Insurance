# External-line check of the paid-development assumption rule

Run both public CAS lines with the same Python entry point:

```powershell
py -m general_insurance.reserving_assumptions.external --out .\runs\reserving
```

If the download is unavailable, place the unchanged [private passenger auto CSV](https://www.casact.org/sites/default/files/2026-03/ppauto_pos98-07%20%281%29.csv) and [workers’ compensation CSV](https://www.casact.org/sites/default/files/2026-03/wkcomp_pos_98-07.csv) in a folder as `private-auto.csv` and `workers-comp.csv` and pass `--input-dir .\sources`. The tool verifies the SHA-256 of both pinned CAS December 2025 releases. See the [CAS Schedule P description](https://www.casact.org/publications-research/research/research-resources/loss-reserving-data-pulled-naic-schedule-p). Neither raw CSV is redistributed.

## What this actually tests

Use the existing commercial-auto research policy unchanged, not commercial-auto factors. Refit each of its four prespecified candidate patterns within each new line and each of 2004–2007, using only as-of visible cells. Before picking a method, check only already-matured earlier **next-year cash** outcomes against the same support and materiality tests. The published 2008 cash is unavailable to the 2007 choice, and longer-horizon cash never chooses the rule here. Score the 2007 decisions on the common rows for all four methods. The test is held out by line and by valuation time, not statistically independent: types of insurer and economic periods can overlap. Do not pool their amounts or scores. WAPE is absolute forecast error divided by absolute observed cash; signed bias is forecast minus actual over the same denominator. Amounts are in source monetary units (USD, scale not verified).

## Observed final 2007→2008 results

| External CAS line | Decision using prior outcomes only | Common origins / entities | Full history WAPE | Latest 5 | 3-year half-life | Latest 3 |
|---|---|---:|---:|---:|---:|---:|
| Private passenger auto liability/medical | Latest 3 | 636 / 112 | 4.57% | 6.41% | 4.91% | 5.57% |
| Workers’ compensation | Full history | 436 / 81 | 18.13% | 16.70% | 16.18% | 16.50% |

**Do not make this selector the default on this evidence.** Private auto's latest-three rule cleared the historical gate (+1.10 percentage points mean prior WAPE gain) but lost roughly 1.00 point of WAPE to full history in the outer test; aggregate negative bias also increased (−3.03% instead of −0.72%). Workers’ compensation had no candidate at the prespecified 1-point historical hurdle (best +0.98 point, latest three), so it retained the anchor. The half-life ruled best on the outer comparison there, but selecting it retrospectively would use the answer key. Both final matches retained 100% of each anchor’s **scoreable** rows and cash, not 100% of the raw portfolios. Earlier decisions could not reach three matured folds. The run exports missing grid, link and cash support rather than implying full coverage. The final readout does not justify retuning these gates without another untouched validation period.

- `decisions.csv` and `decision_evidence.csv`: eligible earlier cutoffs, threshold inputs and reasons for retaining or changing.
- `next_year_scorecard.csv` and `frozen_outcome_rows.csv`: maturity-level and combined comparable scores, plus the exact paired 2008 readout forecasts/actuals for reconciliation.
- `eligible_cohorts.csv`, `population_exclusions.csv`, `unsupported_links.csv`, `missing_next_year_outcomes.csv`: selected coverage and failure cases. Empty tables mean no such cases, not zeros substituted into models.
- `run_manifest.json`: immutable source checksums, code checksums, thresholds and frozen boundaries.

These files contain paid, incurred and bulk/IBNR values, not reported claim counts or finalisations. They cannot validate PPCI or PPCF. They are possible PCE candidates but that would require accounting and opening-case support checks and matched PCE projections; this run does not establish PCE accuracy. The separate [APRA count pilot](ncpd-count-reserving.md) has different data and units. No Kaggle result or full ultimate was tested.
