# Commercial liability: one occurrence layer

This Python pilot returns two separate technical indications on the same contract: one from a prospective exposure profile and an explicit severity assumption, the other from reported ground-up case valuations reweighted to that profile. It produces an Excel-readable audit pack, not a quote or a rate filing. Read the [commercial pricing research](../research/commercial-liability-pricing.md) and [shared audit standard](../WORKFLOW-AUDIT-STANDARD.md) for the design and evidence gates.

## Run

From the repository root, Python 3.10+; no extra packages. In PowerShell use **py -3** in place of **python** if needed.

~~~text
python -m general_insurance.commercial --example --out commercial-example
python -m general_insurance.commercial --write-example commercial-input.json
python -m general_insurance.commercial --input commercial-input.json --out commercial-unadjusted
python -m general_insurance.commercial --input commercial-input.json --judgements commercial-judgements.csv --out commercial-selected
python -m unittest discover -s tests -p "test_commercial*.py"
~~~

Use **--stdout** instead of **--out** for summary JSON and no files. Supply a new output directory each run (parent directory must exist). The tool refuses to replace existing files or directories. The manifest is written last and has SHA-256 hashes of all accompanying files. A folder without the manifest is incomplete. Store local input versions separately: the pack deliberately does not copy individual occurrences or include their keys.

## Expected synthetic result

| Approach | Expected loss | Technical premium |
|---|---:|---:|
| Exposure rating | 1,250,000 | 1,687,500 |
| Experience rating | 1,000,000 | 1,375,000 |

The currency is AUD for convenience; this is not Australian claims data. For 1m excess of 1m, nothing attaches with a 1m primary limit. At the prospective 2m primary limit, 250 risk-years × 0.04 occurrences per risk-year × 125,000 expected layer severity = 1,250,000. The severity mean is 0.15 × 500,000 + 0.05 × 1,000,000.

The CLI uses **two separate reported 1.6m ground-up incurred occurrences**, rather than the historical summary in the research note. Case amounts are valued as of December 2025; each develops at 1.25 to 2m and contributes 1m in the historical layer. With no extra trend or reporting adjustment in this example, 2m × (250 prospective / 500 historical risk-years in that same stratum) = 1m. The premium adds 100,000 fixed expenses then divides by 0.8; profit is zero in the example. No credibility blend is selected by default.

## Supply data for one scoped run

- **Contract:** per-occurrence ground-up indemnity only, 100% share, zero underlying deductible, no annual aggregate, no expense erosion or reinsurance recovery. Positive layer width, nonnegative attachment, one stated currency and comparable risk-year exposure. The primary limit is the ground-up maximum used to cap each occurrence before applying the excess layer. Other terms are rejected, not approximated.
- **Exposure:** each primary-limit row is one distinct band at an exact nominal limit; it blends no other risk dimensions. Input historical and prospective earned risk-years for each respective cover period, reflecting the same portfolio definition. First select a comparable book; if industry, geography, exposure mix or wording shifted, these exact limit-based strata alone do not control for the difference.
- **Valuation:** deliver a complete census of the **reported** occurrences at the single specified valuation, one row per occurrence. Aggregate any constituent claims to that level first. Use gross ground-up case incurred (paid plus case outstanding, before the primary limit), not censored payouts, recoveries or an accounting net series. An occurrence must have a supported historical limit, fall in the cohort and be reported by the valuation. Include the date its valuation row was available, no later than the cutoff. Exposures, source rights, censoring basis and past availability are input attestations; the tool cannot certify a data owner's eligibility or completeness. Keep source references and the run scope free of names, internal paths and sensitive identifiers.
- **Assumptions:** enter an explicit prospective occurrence rate per risk-year and discrete prospective ground-up severity distribution. The tool does not fit them. Enter separate historical case-severity development, prospective ground-up severity trend and historical reporting completeness. Case development and severity trend occur **before** primary limit/target layering; the fraction reported scales occurrence count only. Do not use a factor that already includes unreported events as the case-development factor. Reporting completeness assumes future-reported claims have the same adjusted layer severity within stratum; differing maturity/sizes require a richer model. The historical trend factor is a cohort-to-target factor, not an automatically applied annual trend series.
- **Unsupported exposure:** positive prospective exposure at an attaching limit with no historical risk-years suppresses the **entire** experience indication. Exposure rating can still run. Historical rows with valid exposure and zero reported occurrences are shown separately; a zero observed result is not proof of zero expected loss. The tool provides no claims-made conversion, risk-class pooling, accumulation model, tail estimation or validated insurer pricing assumptions.

## Select and review judgement

Copy **judgement_template.csv** from the first run. Leave it blank for no selection. Use generic approver roles and keep actual approvals in your local governance system. The tool checks the recorded role and status; it does not authenticate approval. For each row include target parameter, exact input scope, numeric value, unit, effective and available dates, optional expiry, rationale, evidence, approver role and status. Values are not taken from edits to an output sheet.

| Parameter | Unit | What an approved value changes |
|---|---|---|
| frequency | occurrences_per_risk_year | Prospective exposure indication only |
| severity_trend | factor | Historical ground-up case severities before layering, experience indication only |
| credibility_weight | fraction | Weight on the experience indication; remainder on exposure. Positive weight requires an available experience indication. |

Status is **draft** (visible but not applied) or **approved**. Allowed approver roles are **pricing_actuary**, **chief_actuary**, and **pricing_committee**; a draft may use a blank role. Reject duplicates, conflicting scopes, unavailable/expired decisions, wrong units and nonfinite values. The mechanical CSV “approved” status does not make the result a production approval.

Start with **indications.csv** and **judgement_bridge.csv**. Bridge adjustments occur in a fixed order: frequency, severity trend, then credibility. Parameter changes show the dollar change to each standalone output. The blend's change compares the blend with the selected exposure baseline, not a fabricated prior blend. Check **raw_strata.csv** and **selected_strata.csv** for reported-to-prospective case reconciliations and unmodified strata; **judgement_review.csv** records submitted decisions; **driver_evidence.csv** states what is not independently supported. Excel can open each CSV; the Python outputs and versioned local inputs remain the source of truth.

## What is not validated

The synthetic worked example and contract tests check arithmetic, not insurer experience or predictive quality. The CAS limits-drift example in the research note uses a separately specified premium-weighted allocation; this tool reweights exact primary-limit strata by earned risk-years and does not claim to reproduce the published example. Public masked APRA aggregates cannot supply the matched, uncapped per-occurrence data needed for this test. Before operational reliance, validate local contractual terms, case development, frequency and severity on a permissioned, date-frozen matched portfolio and holdout; show a baseline, ablations, calibration and uncertainty. Do not publish restricted datasets or private review files.

For a separate real-data benchmark see [APRA public liability: historical
costs and shortfall attribution](commercial-ncpd-liability.md). This compares
published underwriting cohorts, not the occurrence-layer engine above.
