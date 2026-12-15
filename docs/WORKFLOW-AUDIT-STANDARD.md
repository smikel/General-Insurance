# Python workflow standard: judgement, traceability and driver evidence

This contract applies to pricing, reserving and worldwide industry statistics. Each workflow uses Python for repeatable calculations. It must let an actuary inspect the evidence, enter a judgement, and see exactly what that judgement changed. A better error metric is not sufficient evidence of the right drivers.

## 1. Separate the model indication from the actuarial selection

- Validate and reconcile incoming data before fitting or calculating. Warn or stop on leakage, unit and currency mixes, incompatible cover or valuation definitions, duplicate observations and unexplained changes. Report rejected records, missing fields and reconciled totals without exposing personal rows.
- Save the **unadjusted indication** and its assumptions as an immutable run artifact. A new model version, assumption file or data release creates a new run; never overwrite the original indication or back-edit the source.
- Accept human input in a checked CSV or configuration, with a blank template and an Excel-readable review table. A judgement record includes its target parameter, scope, value and unit, effective date/valuation and available-as-of date, expiry where meaningful, rationale, supporting evidence, and reviewer/approver role and status. Actual private approvals can remain in the insurer's local governance system; no names, secrets or member details belong in public files or exported logs. Reject conflicting scope, incompatible units, duplicate precedence and expired entries; require validation on import, not silent spreadsheet edits.
- Apply accepted judgements as a **separate, deterministic step**. Show a bridge from the unadjusted indication to the selected result, with the dollar, rate or reserve impact and a clear method for any interaction or residual. Reconcile on identical cohorts and units; attribute revisions in source data separately from model changes and judgement. Sum numerators and denominators before calculating portfolio rates. Show out-of-scope values unchanged. Surface overrides without evidence as judgement or scenario, not statistical findings. Leave a reversible no-override run and a reproducible selected run. Leave draft outputs clearly unapproved. A later judgement cannot enter an earlier backtest. Keep proposed and accepted judgements distinct.

Examples: pricing trend, large-loss and scarcity adjustments; reserving development and tail selections or a BF prior; statistics concordance, basis breaks or choice of deflator. Profit loads and retail price decisions are not silent overrides to expected claim cost.

## 2. Test whether an apparent driver holds up

| Check | Required evidence before an apparent driver is relied on |
|---|---|
| Definition and mechanism | Define the outcome, exposure/denominator and evaluation vintage. State the plausible actuarial mechanism, expected direction where known, how the factor was measured, and what else could explain it. Remove future-known and outcome-derived predictors. |
| Held-out performance | Compare against a simple actuarial baseline and an otherwise comparable model **without that driver or driver family** on the same frozen test sets. Tune on training data only. Report effect and incremental error/calibration change with uncertainty, by time, geography/portfolio and material segment when data support it. Use held-out grouping where time is unavailable, and say what it *cannot* test. |
| Reliability and sensitivity | Show direction and magnitude under alternate reasonable features/definitions, weighting, confounding or correlated-input controls, regime changes, and appropriate placebo or permutation tests. Preserve time/group structure when resampling or shuffling. Report sample size, events/exposure, uncertainty and sparse or weakly supported cells. Show whether underwriting, claims handling, cover mix or reporting vintage could account for a change. |
| Interpretation | A coefficient, importance or SHAP value describes a fitted model, not automatically a causal effect. Label results as descriptive, predictive with held-out support, tentative, not supported, judgement-only, or causal only where a credible identification design warrants it. State what would disconfirm the conclusion. Never rename a placeholder or unavailable test as a pass. |

Price benchmarking pairs claims or losses with the correct exposure, calendar and contractual scope. Reserving checks emergence by valuation-date holdouts, paid versus reported, calendar shocks and tail sensitivity. Statistics checks whether a shift survives provenance, scope, composition and revision checks; it need not force a predictive model onto a descriptive measure.

## 3. Minimum audit pack for a repeatable run

1. **Run manifest:** input versions and checksums, schema, filters, valuation date, cutoff, software/config version, split rules and seeds, as relevant. Cite public source versions; keep confidential source records local.
2. **Data and baseline checks:** row/cohort counts and reconciliations, exceptions and missing exposure; transparent benchmark results, held-out predictions or safe aggregates, calibrations and error measures. Record leaderboard comparability separately if relevant.
3. **Driver evidence:** a short table of proposed drivers, hypothesis, evidence, out-of-sample and ablation result, stability/sensitivity, uncertainty, caveats and reliance decision. Include the cases where a promising signal failed.
4. **Judgement bridge:** original indication, applied overrides, their reasons and impacts, unresolved exceptions, approval status and final selected result, side by side. Provide Excel-readable CSVs plus a concise human report; the Python computation and versioned inputs remain the source of truth.

Acceptance: a second actuary can rerun the same example from a clean checkout, reconcile the output from input totals to selected result, see an unsupported driver correctly flagged, and change or remove one judgement without touching model code. Run adversarial checks for late/revised inputs, masked holdouts, conflicting overrides and accidental leakage. Do not claim deployment or validation from synthetic examples alone.
