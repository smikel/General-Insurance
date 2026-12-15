# Run the reserving research benchmark

This is a deterministic, one-vintage, finite-horizon unpaid-claims research tool. It produces an actuarial review pack, not a deployable reserve opinion or a regulatory valuation. Python 3.10+; no external Python packages.

## Run on Windows PowerShell

From the repository root:

```powershell
py -m general_insurance.reserving --as-of 2007-12-31 --out .\runs\reserving
```

The tool downloads the pinned [Commercial Auto December 2025 CSV](https://www.casact.org/sites/default/files/2026-03/comauto_pos_98-07.csv) when no local input is specified. If the source times out, download the unmodified CSV manually, then run:

```powershell
py -m general_insurance.reserving --input .\comauto_pos_98-07.csv --as-of 2007-12-31 --out .\runs\reserving
```

The expected SHA-256 is `5012bd4c9048e300669e2f4fc915850449099e159481b4c3349b574f6f00afe1`. Do not open and resave the input with Excel. The research data were accessed from the [CAS Schedule P research page](https://www.casact.org/publications-research/research/research-resources/loss-reserving-data-pulled-naic-schedule-p) as compiled for CAS by S&P Global Market Intelligence. The source is not redistributed. No entity names are used in reports. The underlying currency is USD; no monetary scaling conversion is applied.

## Review the outputs

- `baselines/<run id>/`: manifest, original indications, factor pair counts/numerators/denominators, current diagonal reconciliation, peer priors, excluded entities/model-origin rows, held-out results, matched metrics and driver evidence. The same run verifies existing files; altered files are rejected rather than silently overwritten. The new source or code identity would create a new baseline run (the initial tool accepts only the pinned release).
- The training mask is calendar years up to and including 2007. The 2008 onward lower triangle is scored separately. Only complete origin-development grids enter this retrospective benchmark, using row geometry and not future values; this selects survivors and is **not** an as-reported, real-time population. Zero and negative movements are kept, counted and never replaced by invented exposures. The conservative V1 factor selection declines projections that rely on a nonpositive denominator or age-to-age factor below one, and may therefore exclude viable favorable case development. Read cohort counts with results.
- Paid and reported chain ladder are distinct; paid and reported BF use leave-one-entity-out peer-only AY1998 age-10 claims divided by positive net earned premium, as visible in 2007; do not treat this proxy as a production prior. Future net earned premium is not available to the fitted model. Finite age-10 estimated claims less as-of paid is an unpaid-claims proxy. Next-year paid cash is different from next-year reported emergence or one-year claims development result. A benchmark against reported age-10 rather than cash is labelled separately; a common actual cash target is also explicitly identified. No outcome beyond age 10 is observed.
- This benchmark's matched paid-method cohorts are not identical to those matched across every method. In a validation using the pinned real source, on the matched paid-method cohorts (865 origins, 110 entities), paid CL had age-10 WAPE of about **22.1%** versus **26.5%** for paid BF; on next-year payments the respective values were **22.3%** and **28.7%**. These are **single-cutoff, retrospective, indicative** results, not evidence that a method wins in all lines or eras. They are matched weighted absolute errors with denominator `sum(abs(actual))`; bias and row counts are shown separately. 137 of 157 entity grids were complete. No comparable Kaggle leaderboard was used.

## Apply or remove a judgement

Open a **copy** of the generated `judgement_template.csv` in Excel and save it as UTF-8 CSV outside the baseline. Leave the baseline template untouched. One example layout:

```csv
parameter,entity,origin,model,value,unit,effective_date,available_as_of,expires,rationale,evidence,reviewer_role,status
elr,*,2007,paid_bf,0.80,ratio,2007-12-31,2007-10-01,,Example BF scenario,Local study reference,actuary,proposed
tail,*,2007,paid_cl,1.05,factor,2007-12-31,2007-10-01,,Example tail sensitivity,,reviewer,proposed
```

An entity is a numeric GRCODE or `*`; origin can also be `*`. This is a single line of business. ELR applies to BF models only; tail applies to either chain ladder or BF and means beyond the finite age-10 benchmark. All assignments require a valid as-of and effective date, documented rationale and allowed reviewer role. Actual governance records stay local. `proposed` never modifies a result; change to `accepted` only if you intend to apply the scenario. Unsupported, conflicting, empty-scope, late and expired rows are rejected instead of applied quietly. Evidence may be blank; all interventions are labelled judgement only.

```powershell
py -m general_insurance.reserving --input .\comauto_pos_98-07.csv --as-of 2007-12-31 --out .\runs\reserving --judgements .\review-local.csv
```

A separate `selections/<selection id>/` contains the Excel-readable audit, per-origin impact and totals by model. ELR is attributed first; the tail dollar impact includes the interaction. Each model is an alternative and should not be added to another model's total. Selection doesn't re-score the held-out benchmark or overwrite the original baseline. Omit `--judgements` to return to the unchanged baseline.

## Tests

```powershell
py -m unittest discover -s tests -p "test_reserving*.py"
$env:GI_RESERVING_REAL_CSV = (Resolve-Path .\comauto_pos_98-07.csv).Path
py -m unittest discover -s tests -p "test_reserving*.py"
```

Stochastic prediction/intervals, more lines and vintages, origin/diagonal/calendar regime diagnostics, discounting, true tail validation, gross and ceded hierarchies, aggregate one-year development result and production-grade reconciliation are not implemented in V1. See the [research note](../research/reserving.md) for next method choices.

## Repeat the benchmark across four calendar cutoffs

```powershell
py -m general_insurance.reserving --rolling --out .\runs\reserving
```

This separate benchmark starts in 2004 and rolls through 2007 on the same pinned US commercial-auto extract. All four folds use the same **age-7** paid or reported proxy and score next-year emergence among origins younger than age 7; early folds cannot train age-10 factors. Only cells at or before each cutoff can affect eligibility, development factors and peer priors. BF uses all age-7 peer origins visible at the cutoff, excludes the target entity, and requires at least two other groups. Later observations are used solely to score forecasts; absent outcomes are flagged separately. The public source itself is a retrospectively selected dataset, not a reconstruction of the populations or data vintages an analyst could actually have accessed then.

The immutable `rolling/<run id>/` pack separates as-of and target exclusions, selected factors, peer priors and predictions. `matched_metrics.csv` compares alternative methods only on the same entity/origin/target rows **within each cutoff**. `paired_wape_sensitivity.csv` resamples whole entities on those paired rows, with fits fixed; intervals describe conditional score sensitivity within a fold, not reserve uncertainty or an across-fold confidence interval. Positive BF-minus-CL means CL had lower WAPE. Duplicate entities or origins across cutoffs are not independent and are not pooled. Use the original single-cutoff command for the separately governed judgement overlay.

On the pinned extract the paid CL/BF results were:

| Cutoff | Paired origins | Age-7 WAPE CL / BF | Next-year paid WAPE CL / BF |
|---|---:|---:|---:|
| 2004 | 641 | 24.2% / 28.5% | 25.6% / 34.0% |
| 2005 | 649 | 21.7% / 31.3% | 23.1% / 38.9% |
| 2006 | 644 | 22.1% / 34.6% | 24.7% / 39.5% |
| 2007 | 635 | 22.6% / 28.8% | 22.1% / 30.2% |

The next-year paid differences remained positive across the sampled entity-block sensitivity bands; the age-7 bands included zero in three of four folds. This is evidence for retaining paid CL as a useful reference in **this** benchmark, not a general preference, a production reserve judgement or a Kaggle leaderboard result.

### Projected case estimates (PCE), qualified research comparison

The same rolling command also benchmarks nominal PCE payments where the input supports an opening case proxy. The [CAS field definitions](https://www.casact.org/publications-research/research/research-resources/loss-reserving-data-pulled-naic-schedule-p) describe cumulative paid and incurred as including allocated expense, and bulk as bulk plus IBNR on net losses and defense and cost containment expense. The [NAIC Schedule P explanation](https://content.naic.org/sites/default/files/national_meeting/13_Minutes-CASTF_4.pdf#page=18) confirms that Parts 2–4 are net of reinsurance on the same loss and DCC basis; the unpaid balance in Part 2 includes case plus bulk and IBNR. For a same-entity, same-origin, same-valuation cell of this pinned extract the inferred case outstanding is therefore **Part 2 incurred − Part 3 cumulative paid − Part 4 bulk/IBNR**. This is an aggregate accounting residual, not independent case data. Do not apply the identity to files with different coverage, expenses, reserve components or valuation dates.

Use the stock-flow convention in the [Australian appointed actuary example, Appendix A](https://www.qbe.com/media/qbe/apac/australia/files/realcover/20200207-independent-actuarial-report--ey.pdf#page=84). For origin/development transitions, divide both payment and payment-plus-closing-case by opening case. For each lag, pool these numerators across eligible visible peers and divide by summed opening case (leave the target entity out, at least two peers). Project next payment as opening case × payment ratio, and closing case as opening case × (case development ratio − payment ratio). This reconciles projected payment plus closing case to opening case × case development ratio. [Another practitioner reference, Appendix B](https://doi.org/10.1017/S1357321726100518) shows a different fitted CED expression but multiplies opening case in the recurrence; this benchmark uses the consistent opening-case denominator from the appointed actuary example. The method projects nominal paid cash to age 7, not true ultimate or total liability; no additional IBNR, inflation, discount or actuarial selections were added.

PCE discloses signed case proxy cells without clipping. Factor selection excludes pairs with missing bulk, nonpositive opening case or negative closing case; negative signed payment movements still enter usable pairs. An unsupported projected starting case or lag is a model exclusion. The 2007 eligible as-of cohort contained 102 negative and 2,701 zero case cells out of 7,535, so the comparison's overlap is not the whole portfolio. `pce_case_diagnostics.csv`, `pce_factor_diagnostics.csv` and `pce_forecasts.csv` show the resulting support and projections. Compare PCE to paid CL only on the pinned overlap; a three-method CL/BF/PCE common cohort is also produced.

| Cutoff | Paired origins | Age-7 WAPE CL / PCE | Next-year paid WAPE CL / PCE |
|---|---:|---:|---:|
| 2004 | 488 | 24.1% / 32.4% | 25.5% / 35.1% |
| 2005 | 511 | 21.6% / 33.1% | 22.9% / 34.1% |
| 2006 | 519 | 22.0% / 33.3% | 24.5% / 32.2% |
| 2007 | 510 | 22.3% / 36.5% | 21.8% / 35.2% |

PCE had higher point-estimate WAPE on these folds, with next-year paired bands including zero on three of four cutoffs. This is a benchmark result on selected US commercial-auto rows, not a general conclusion about Australian case-based reserving.

A separate [next-year PCE review](reserving-pce-next-year.md) uses private passenger auto and workers’ compensation, scores ages 1–9, and checks the case proxy against a paid CL control fitted on the same peer transitions. It leaves this commercial-auto benchmark unchanged.

### Next data eligibility and sequence

1. **PPCI:** requires a reliable reported/incurred-count development triangle joined to contemporaneous incremental paid cash with aligned origin, valuation, line, expense/reinsurance basis and currency. Fit count development separately; include true nil-cost claims according to the selected population, distinguish reopened or duplicate records, and audit suppressed, unavailable and structurally zero cells. Do not divide by settled counts or infer counts from paid dollars.
2. **PPCF:** requires the same paid/count contract plus finalisation increments on a consistently defined distinct closure basis, with explicit no-payment and reopen policies. Future finalisation pattern and cost per finalisation must both be learned before each tested cutoff. [APRA NCPD](https://www.apra.gov.au/national-claims-and-policies-database) is a candidate, not validated against this contract; published separate margins are not joinable cells. CAS's pinned flat extract has neither kind of count.
3. **GBM:** run a challenger on the same signed paid targets and common rows, using only as-of observed information, pooled triangles and pre-cutoff tuning (including label calendar). Compare against paid CL/BF and eligible PCE on identical outcomes; test feature groups and temporal stability before describing meaningful drivers. No leaderboard claim without an actual comparable competition.

The separate [historical ACT CTP PPCF test](reserving-ppcf-taylor.md) compares actually published annual finalisations and paid cash against the same paid CL factor engine. Its latest held-out cash favoured CL; the tool shows the count and cash-per-finalisation forecast errors separately.

The independent [Australian motor PPCI benchmark](reserving-ppci-taylor.md) compares actual notifications and paid cash across nine fixed annual tests, with a separate 1995 holdout and an auditable count-vs-cash forecast-error bridge. The [calendar-adjustment benchmark](reserving-calendar-detrend.md) then compares the same fixed cash-intensity adjustment for both methods on two separately published motor portfolios, including matched nominal forecasts.

The [historical workers’ compensation closure-window benchmark](reserving-closure-windows.md) selects count development and cash intensity independently on three earlier diagonals, then compares selected and fixed PPCF against paid CL on original 1998 cash. It covers four portfolios whose published counts and payments reconcile, not the entire line.
