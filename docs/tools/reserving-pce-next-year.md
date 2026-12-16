# When does PCE improve next-year cash forecasts?

The existing commercial-auto rolling R&D run needs all supported links to
age 7 and only scores younger origins. This **separate** diagnostic retains
every age-1 through age-9 origin with support for just its **next** link.
It tests two additional lines without changing old models or scores.

## Run it

From the repository root (Windows PowerShell, standard Python only):

```powershell
py -m general_insurance.reserving.pce_next_year --out .\runs\reserving
```

It downloads the pinned [private passenger auto](https://www.casact.org/sites/default/files/2026-03/ppauto_pos98-07%20%281%29.csv)
and [workers’ compensation](https://www.casact.org/sites/default/files/2026-03/wkcomp_pos_98-07.csv)
CSV files directly. If the source is slow or unavailable, save the unchanged
files to a folder as `private-auto.csv` and `workers-comp.csv`, then run:

```powershell
py -m general_insurance.reserving.pce_next_year --input-dir .\sources --out .\runs\reserving
```

Use `--line private-auto` or `--line workers-comp` to run one. Both file
hashes are the same as the [paid assumption transfer check](reserving-external.md).
Open **REPORT.md** in the printed, immutable run folder.

## What the comparison holds fixed

- For each 31 December valuation (2004–2007), require complete visible
  geometry, then fit only on that line and visible cells. No post-cutoff
  values or missing outcome cells affect the fit. Score the signed change
  in cumulative paid on the following calendar diagonal, never fill
  an absent outcome with zero. Fixed age bands are 1, 2–3, 4–6 and 7–9.
  A late age in an early fold may be unsupported, not missing data.
- **Own paid CL:** own volume-weighted cumulative paid ratio for the
  current link only. The existing factor floor (at least 1) and nonnegative
  current paid rule are unchanged. **Peer PCE:** the existing stock-flow
  approach, excluding the target entity and requiring at least two
  eligible peer groups. Forecast paid and closing case proxy separately
  from the opening case proxy.
- **Peer paid CL control:** use the same peer transitions and historical
  payment increments as PCE, but divide by historical opening paid instead
  of historical opening case, and forecast from current paid. This helps
  distinguish method from peer pooling and different training samples.
  **PCE or local CL:** fixed scenario on the CL-scoreable cohort, using PCE
  where supported and CL otherwise. It is neither an optimised blend nor a
  recommendation.
- The principal head-to-head result uses identical outcomes in each line,
  valuation and age band. WAPE is summed absolute error divided by summed
  absolute actual. Bias is forecast less actual over the same denominator.
  Read both metrics with the coverage; do not pool the four folds.

The [CAS Schedule P description](https://www.casact.org/publications-research/research/research-resources/loss-reserving-data-pulled-naic-schedule-p)
identifies the December 2025 release, compiled for CAS by S&P Global Market
Intelligence. [NAIC’s Schedule P accounting explanation](https://content.naic.org/sites/default/files/national_meeting/13_Minutes-CASTF_4.pdf#page=18)
aligns net losses and defense/cost-containment expense across Parts 2–4.
Subtract paid and bulk/IBNR from incurred in a same-valuation cell to obtain
a **case proxy**, not claim-level outstanding. Under the stock-flow
convention in [Appendix A of the appointed actuary report](https://www.qbe.com/media/qbe/apac/australia/files/realcover/20200207-independent-actuarial-report--ey.pdf#page=84),
project cash and closing stock using summed transitions divided by summed
opening case. Missing or nonpositive opening proxy and negative closing
case are excluded from calibration; signed payments are not clipped.
The public files cannot separate the future payments on already reported
claims from payments on newly reported claims. This is net next-year paid
loss and DCC only, with no IBNR add-on, discounting, count triangulation or
ultimate liability. Monetary amounts remain in source units (USD currency,
scale not verified).

## Findings from the pinned inputs

**31 December 2007 forecasts scored on 2008 cash**. None of these outcomes
entered the recipe or a selection decision.

| Line / starting maturity | Matched origins | Own paid CL WAPE | PCE WAPE | Peer paid CL WAPE |
|---|---:|---:|---:|---:|
| Private passenger auto, all | 715 | 4.86% | 32.43% | 14.65% |
| Workers’ compensation, all | 583 | 18.47% | 34.09% | 25.29% |
| Private passenger auto, ages 7–9 | 151 | 23.04% | 52.11% | 35.51% |
| Workers’ compensation, ages 7–9 | 182 | 39.52% | 44.49% | 60.64% |

The all-ages PCE point estimates were worse than both controls in **each
line and on each of the four cutoffs**. In the final assessment the PCE/own
CL overlap represented 715/962 and 583/743 CL-scoreable origins respectively
but over 99.9% of their absolute paid cash. The fallback scenario also lost
on all CL-scoreable origins. That is evidence to retain CL as the reference
on these samples, not evidence that PCE fails generally or on another line.
The 2007 to 2008 CL/PCE signed bias was −0.96%/−17.57% in private auto
and −0.29%/+6.46% in workers’ compensation. At ages 7–9 in workers’
compensation, PCE beat the peer-only paid control but not own CL. That
points to a question for later research when own credible history is
absent, not a rule to adopt from this outcome.

These are retrospective areas of one CAS release. Original population
selection and later filings can affect which entities and restated amounts
are available. Entities or economic periods can overlap across lines; this
does not test deployment on current filings or Australian portfolios and
offers no Kaggle or independent case adequacy conclusion.

## Review and reproduce

- `as_of_forecasts.csv` has valuations, inputs, forecasts and separate
  exclusion reasons with **no outcomes**. `assessment_rows.csv` adds the
  later observation, or explicitly marks it missing.
- `local_cl_links.csv`, `peer_links.csv` and `as_of_population.csv` record
  support; `coverage.csv` shows actual cash overlap and origins by maturity.
  In `scorecard.csv`, use `pce_cl_overlap` for a two-model comparison;
  use `pce_and_both_cl_overlap` for the peer-cl control; do not compare
  across those subsets as if their rows were necessarily identical.
- `run_manifest.json` records the published source links, hashes, code
  checksums and fixed forecast/assessment dates. No data is committed.

Real-data acceptance with the two locally downloaded files:

```powershell
$env:GI_RESERVING_EXTERNAL_DIR = (Resolve-Path .\sources).Path
py -m unittest discover -s tests -p "test_reserving_pce_next_year.py"
```
