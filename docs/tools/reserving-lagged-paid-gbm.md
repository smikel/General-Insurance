# Paid CL with a GBM residual: does recent cash history help?

This is a one-calendar paid-cash test of a different challenger from the [existing premium-scaled commercial-auto GBM](reserving-gbm.md). It estimates neither an ultimate nor a total reserve.

## Locked protocol before the final scores

1. Use the CAS December 2025 Schedule P release for private passenger auto, workers’ compensation and claims-made medical malpractice. These are net paid losses and allocated expenses, in native source monetary units. The earlier private-auto and compensation 2007→08 diagonals are repeats, even though this is a different model. The malpractice holdout is a different line not previously scored in this repository, not necessarily a different insurer population. CAS's sampling is retrospective and the early calendar masks are not verified as-filed reproductions. CAS publishes the original 2007 upper triangle and later extracts for the lower triangle. Use only dated paid amounts; no archive-derived incurred, case estimates, bulk, premiums or posted reserves enter the code.
2. For an origin with opening age 1–6, compare the paid change on its actual next calendar diagonal. Use a volume-weighted entity paid CL age link when at least three eligible paired origins support it; otherwise use the same link excluding that entity across at least five peer entities. Positive opening denominators only on link fitting; signed cash is retained, and a positive link below one is permitted. Opening paid zero may score if a link exists; negative opening paid excludes that record for all models. Determine forecasts from the visible rectangle, not completeness of future rows.
3. Each historical feature vector is created at its own anchor calendar; its residual label is the actual next paid change minus its own as-at CL forecast, used only when that next diagonal is already visible at the fitting cutoff. Model residual divided by `max(opening paid, 100 source units)` with square-root scale weights for absolute-error GBM. Build the current-paid variant using age, log(1 + opening paid), signed paid movement since previous age divided by the scale, and the anchor CL link. The nested ablation adds only the same entity's most recent possible same-age payment link on the adjacent older origin, both cells through the anchor date, divided by its own scale. Leave unavailable history missing. Forecasts are CL plus the model's signed residual; no cash floors or clipping.
4. Use 2004→05, 2005→06, 2006→07 as earlier checks. Per line, choose between two fixed small tree shapes by pooled absolute paid error on the current-paid challenger only; use the chosen shape for both GBMs. This gives the cash-history ablation no separate tuning advantage. Neither 2008 cash nor any later cell enters features, training or selection. Test **2007→2008** once for each line, the last valuation which has all six opening ages in the original accident-year range.
5. Match all variants on identical actual cash. Report total and signed error, WAPE (sum absolute errors divided by sum absolute paid cash), match counts, absolute cash coverage, age splits, positive vs zero opening cash, and score-only removal of the entity with greatest absolute actual cash. Paired conditional intervals resample entities (not accident-year cells) with the fitted forecasts frozen. A challenger needs at least 0.5 WAPE percentage points of improvement over CL, a positive lower interval bound, and wins in at least two of the three earlier checks before further validation; for an additional-history claim, require a positive bound over the current-only variant and wins in two earlier checks. No method is auto-adopted.

## Run on Windows

```powershell
py -3.12 -m pip install -r .\general_insurance\retail\requirements.txt
py -3.12 -m general_insurance.reserving.lagged_paid_gbm --line medical-malpractice
py -3.12 -m general_insurance.reserving.lagged_paid_gbm --line private-auto
py -3.12 -m general_insurance.reserving.lagged_paid_gbm --line workers-comp
```

Use `--input .\data\medmal_pos_98-07.csv` (or the matching file for the selected line) with the unchanged local CSV. The default gets the pinned official file, no account required. Read `REPORT.md`, `tuning_grid.csv`, `coverage.csv`, `scores.csv`, `training_support.csv`, `final_paired.csv` and `run_manifest.json` from the immutable run folder. Outputs are aggregate; no insurer names, source rows or identifiers are redistributed.

## Real result, held-out calendar 2008

| Line | Status | Matched origins | Matched share of absolute cash | Paid CL WAPE | Current-paid GBM WAPE | Recent-paid GBM WAPE |
|---|---|---:|---:|---:|---:|---:|
| Medical malpractice, claims made | New project holdout | 195 | 93.34% | 44.49% | 40.49% | 40.62% |
| Private passenger auto | Repeat diagonal | 756 | 100.00%¹ | 4.70% | 6.55% | 6.40% |
| Workers’ compensation | Repeat diagonal | 695 | 100.00% | 18.38% | 17.50% | 17.04% |

¹ Private-auto cash coverage before rounding was 99.997%; four of 760 observed opening rows lacked model support. In the malpractice cohort, one opening with negative paid was excluded for all methods and carried 30,776 absolute paid cash. This matters to the scope of the comparison.

- **New malpractice holdout:** the current-paid residual GBM cleared the research gate, improving WAPE by **4.01 points** vs CL (conditional paired 95% interval **+1.54 to +4.78 points**, two of three earlier wins). Ages 3–4 had the largest clear gain in the descriptive breakdown, 20.28% → 12.48%. Omitting the largest cash entity after scoring still improved WAPE from 47.67% to 44.25%. However, it projected **306,372** versus **420,930** actual net paid in source units, underpredicting by **114,558**. This is a next-step challenger, not a reserve recommendation.
- **Does the extra same-age link help?** Not on the separate malpractice holdout (40.49% → 40.62%, crossing zero in the paired interval). It helped on the repeated workers’ compensation test (17.50% → 17.04%, conditional paired benefit +0.103 to +0.850 points; added history won all three earlier checks). That is a line-specific clue requiring a new independent workers' compensation period. It does not establish that a specific claims process or economic driver caused the results.
- **Private auto:** both challengers lost on the full repeat cohort. Omitting the one largest entity after scoring reverses the direction (9.58% CL vs 8.73% current and 8.72% recent), which argues for explicit concentration diagnostics rather than replacing CL everywhere.

[Source: CAS public Schedule P research files compiled for CAS by S&P Global Market Intelligence](https://www.casact.org/publications-research/research/research-resources/loss-reserving-data-pulled-naic-schedule-p). The [source method notes](https://www.casact.org/publications-research/research/research-resources/loss-reserving-data-pulled-naic-schedule-p) describe original 2007 upper-triangle data and later development outcomes; earlier pseudo-valuations are not verified filings or an unaffected universe of insurers. As method context, [this original paper on gradient boosting for reserving](https://doi.org/10.3390/risks7030079) explores granular claim-level data; this aggregate residual benchmark is not a reproduction of that paper.

The [independent aggregate-calibration check](reserving-paid-calibration.md) tests a frozen dollar-bias adjustment on other-liability occurrence instead of fitting a correction to this malpractice holdout.
