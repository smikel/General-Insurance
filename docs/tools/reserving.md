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
