# Retail and personal-lines pricing

**Decision:** Build a reusable technical-pricing workflow, starting with personal motor. Use French third-party motor as the first public actuarial benchmark and Porto Seguro as a separate historical claim-incidence challenge. Neither demonstrates Australian rate adequacy or readiness to deploy.

**Status:** Research and implementation criteria only. No model has been fitted, ranked, or deployed for this project.

## 1. What the framework should price

Model a defined coverage and loss basis first. For annualised earned exposure `e`, claim count `N` and aggregate loss `L` on the same basis:

| Quantity | Observed portfolio measure | Model output |
|---|---|---|
| Claim frequency | `sum(N) / sum(e)` | Expected claims per exposure unit |
| Severity | `sum(L) / sum(N)` | Expected loss per counted claim |
| Pure premium | `sum(L) / sum(e)` | Expected loss per exposure unit, before expense and other loadings |
| Expected aggregate loss | `sum(L)` | Sum of exposure × predicted pure premium |

Frequency × severity gives pure premium when the denominators agree. If severity excludes zero payments, the matching frequency is the **positive payment** count, not every reported claim. If the source provides reported counts and payments but not a reliable mapping of positively paid claims, document the difference and do not pass unsupported records into a Gamma fit.

An insurer implementation should project losses to the intended rating period, separate attritional, large and catastrophe costs where appropriate, and record whether losses are paid, incurred or estimated ultimate, whether they include handling costs, and whether they are gross or net of recoveries/reinsurance. Fix the policy terms, valuation, loss trend, inflation, development and exposure units before comparing cohorts. Reconcile the **technical** indication back to portfolio totals, then apply fixed expenses, proportional expenses, profit/risk provisions, reinsurance and statutory taxes/levies according to an explicit configured basis. Do not double-count costs in both layers. Rate capping, rounding, discounts and other commercial rules belong in a separate, versioned layer with auditable exceptions. A loss estimate is not a customer quote. [CAS Basic Ratemaking](https://www.casact.org/abstract/basic-ratemaking); [ASOP 53](https://www.actuarialstandardsboard.org/asops/estimating-future-costs-prospective-propertycasualty-risk-transfer-risk-retention/).

- **Motor first:** Price a clearly defined liability coverage. A French third-party liability result does not validate Australian comprehensive motor, statutory injury cover or repair-cost levels. Add own damage, theft, bodily injury, or other coverages only with the relevant exposure and loss basis.
- **Home next:** Separate building and contents, common losses and event-driven perils (e.g. water escape vs. cyclone or flood). Use location, property, coverage and deductible as of quote date. Hold out entire events and regions where possible; stress rebuild inflation, sums insured and catastrophe/reinsurance assumptions. The [ACCC 2026 monitoring report, ch. 6 fig. 6.1](https://www.accc.gov.au/system/files/accc-insurance-monitoring-report-june2026.pdf#page=63) illustrates aggregate SA3 premiums for combined home and contents. It is context for geography and affordability, not quote/claim-level training data.
- **Other personal lines:** Reuse the data/validation contracts but configure the risk unit (e.g. insured trip days or earned pet-years), coverage definitions, waiting periods and benefit limits. Do not reuse fitted motor coefficients.

## 2. Models and acceptance tests

| Candidate | Specification | What earns a place |
|---|---|---|
| Portfolio mean | Training claims or losses divided by training exposure; simple credibility-smoothed segments if needed | Mandatory floor; no look-ahead, reproducible totals |
| Frequency and severity GLMs | Log-linked Poisson claim count with `log(exposure)` offset, or a rate formulation with equivalent exposure weighting. Log-linked Gamma on positive severity; weight policy-average severity by positively paid claim count, or fit claim-level positive amounts. Consider negative binomial if residual overdispersion is persistent. | First production-shaped baseline: intelligible relativities, sparse-level treatment, stable calibration and sensible diagnostics |
| Direct Tweedie | Model aggregate loss / exposure with exposure weights; tune the power between 1 and 2 on development folds only | Helps test whether one pure-premium model balances calibration and fit better than two components |
| Transparent challenger | Penalised GLM or GAM with splines, limited interactions and shrinkage / pooling for sparse risks | Improved holdout fit with stable shapes, manageable complexity and documented extrapolation |
| Flexible challenger | Boosted trees with the appropriate actuarial objective and exposure treatment; monotonicity only where justified, plus fold-wise calibration | Promote only on measured and stable holdout gain without materially worse calibration, fairness, or operational controls |

The [CAS GLM monograph (2025 revision)](https://www.casact.org/monograph/cas-monograph-no-5) supports the baseline. [CAS Monograph 16](https://www.casact.org/publications-research/publications/flagship-publications/cas-monographs/monograph-no-16) motivates penalisation, nonlinear effects and careful use of high-cardinality features. [scikit-learn's French motor example](https://scikit-learn.org/stable/auto_examples/linear_model/plot_tweedie_regression_insurance_claims.html) demonstrates the split Poisson/Gamma and direct Tweedie approaches; its tutorial clipping and random split are not a benchmark protocol or performance target for this repository.

**Validation contract**

1. Freeze a chronological holdout wherever risk/quote dates and loss valuation are available. Use rolling-origin development folds, ensure comparable loss maturity, and group related policies, renewals, vehicles or households so duplicates cannot straddle training and test. Measure repeat-customer forecasting separately if operationally useful and only permit legitimately known history. Home additionally needs event and geographic stress tests. The French example lacks usable as-of dates and portfolio group keys beyond policy ID: report a deterministic **policy-group holdout**, not a temporal or household backtest.
2. Split before any fit, imputation, pooling, target encoding, trend selection or calibration. Train transformations within folds; compute historical features as of pricing; exclude final paid losses, post-bind information, future aggregates and identifiers that can memorise the target. Test unseen-category behaviour, timestamps and train/holdout overlap. Tune exclusively in development; score the untouched final holdout once per frozen model version.
3. Report exposure-weighted Poisson deviance for frequency, Gamma deviance on the matching positive severity population, and exposure-weighted Tweedie deviance on a common fixed evaluation power for pure premium. Report total loss actual/expected (A/E), exposure and claim/policy denominators, A/E by predicted risk decile and material segment, and lift/ordering as secondary evidence. Show clustered bootstrap intervals for differences where grouping permits. Include untrimmed actual loss sensitivity and disclose any capping in training/scoring.
4. Before opening the final holdout, record tolerances for overall and material-segment calibration, minimum credible volume and acceptance against baseline. Inspect protected characteristics where permitted, likely proxies, pricing impacts, sparse groups and intersections, and stability under drift. Mark missing evidence rather than inferring fairness; use lawful data, a jurisdiction-specific review and separate monitoring for commercial rules. A model advances only if it improves fit materially without degrading agreed guardrails and can be reproduced with the same source/configuration.
5. Before deployment on an insurer file, reconcile exposure and losses to the source and selected rate level; re-rate a fixed test basket and a representative portfolio through the actual rating engine. Assert discounts, renewals, minimum/maximum premium, rounding, error handling, and versioned rollback. Monitor A/E, rate change distributions, coverage mix, retention and drift after release.

**Demand and retention are separate.** Fit new-business conversion and renewal retention separately from loss cost. They require the set of eligible quotes and outcomes (not only binds), offered and prior/comparable prices, channel, coverage/options, quote time and known competitor context. A price coefficient on historic quotes measures association unless identification is defensible (e.g. approved randomised variations or a credible quasi-experiment with checks for selection and contemporaneous changes). Do not estimate demand from French claims or Kaggle claim labels. Keep retention scores out of technical risk pricing and switch off demand-based actions by default. [WTW's pricing workflow note](https://www.wtwco.com/en-au/insights/2026/01/putting-a-premium-on-insurance-insight-the-direct-path-to-profitability) distinguishes risk and demand; it is a practitioner reference, not independent validation.

## 3. Candidate data and benchmark rules

| Source | Suitable use | Access and limitations |
|---|---|---|
| [OpenML freMTPL2freq 41214](https://www.openml.org/api/v1/json/data/41214) | French motor TPL exposure, policy characteristics and counts; start with a genuine exposure-aware frequency benchmark | Version 1 metadata lists CC0; original ARFF MD5 `f8875568bf0ca622929105197e2db613`. Pin the exact file format and record a local SHA-256; do not use the ARFF checksum for Parquet. |
| [OpenML freMTPL2sev 41215](https://www.openml.org/d/41215) and [CASdatasets](https://github.com/dutangc/CASdatasets) | Candidate claim amounts for a joined severity/pure-premium benchmark; the scikit-learn example confirms the pairing | The severity release has its own [OpenML v1 metadata snapshot](https://gitlab.com/data/d/openml/41215/-/raw/master/dataset/metadata.json) and [CC0 1.0 license file](https://gitlab.com/data/d/openml/41215/-/raw/master/LICENSE). Original ARFF MD5: `24cc74449e3931cb1aad0d43a12e7a6e`. Do not bundle raw inputs. Inspect duplicate IDs, join reconciliation, conflicting count/amount rows, missing amounts, zeros and recoveries before treating unmatched outcomes as zero. |
| [Porto Seguro's Safe Driver Prediction](https://www.kaggle.com/competitions/porto-seguro-safe-driver-prediction) | Anonymised claim-incidence classification; normalized Gini, greater is better | [Historical private board](https://www.kaggle.com/competitions/porto-seguro-safe-driver-prediction/leaderboard): best displayed score **0.29698**. No project score is established by this research; current authorized late-scoring access was not verified. This ranks risk, not price adequacy or even calibrated claim probabilities. |
| [Allstate Claim Prediction Challenge (2011)](https://www.kaggle.com/c/ClaimPredictionChallenge/data) | Secondary vehicle-model benchmark for adjusted claim payments | Organizer describes adjustment for non-vehicle factors and says 2008 scores the leaderboard, 2009 determines the winner. The final score and metric were not verified here; do not use as an absolute actuarial loss-cost or leaderboard gate. |
| [Allstate Claims Severity (2016)](https://www.kaggle.com/competitions/allstate-claims-severity/overview/description) | Conditional loss-size challenge; organizer specifies MAE, lower is better | MAE rewards conditional median rather than expected loss; not a substitute for pure-premium calibration. No comparable verified private score recorded here. |

**Download check (15 December 2026):** OpenML served both original ARFF files and both Parquet assets over HTTPS. Downloaded the full files for verification without saving or redistributing them. Both ARFF MD5 values matched their dataset metadata. Pin the original ARFF by default; if supporting Parquet, attest that representation separately.

| Release | Original ARFF | Bytes | Verified SHA-256 |
|---|---|---:|---|
| 41214 v1 | [Frequency](https://openml.org/data/v1/download/20649148/freMTPL2freq.arff) | 36,288,567 | `a45363e056e2ea56408b38eeb9d4d04d7f6c6982eb7a14ed5e807c7c71807cdd` |
| 41215 v1 | [Severity](https://openml.org/data/v1/download/20649149/freMTPL2sev.arff) | 376,555 | `047632016b87e132247124f449a95d6d0e9f8ba05f2fe0947ef76ab8aaa10e0a` |

**Leaderboard wording:** To claim a model exceeded a historical winner, obtain authorized competition access, use the same hidden split and organizer metric, and archive the official returned score and score direction for the exact submission. For Porto Seguro that means strictly greater than **0.29698** on the same private scoring reference. Establish rights and permitted use by checking each competition's rules before access. If exact scoring is unavailable, publish the result as a **local holdout comparison**, with split, metric and uncertainty, not a Kaggle rank. Never use test labels from other sources, tune against the board, or assume raw competition files or predictions can be republished. An official competition result never substitutes for the actuarial tests above.

## 4. Input and delivery specification

| Input | Minimum contract |
|---|---|
| Exposure | Pseudonymous policy term/risk/coverage IDs; product version, territory and currency; coverage effective and expiry dates, observation date; earned exposure and unit; quote-time feature timestamp; coverage, deductible, sum insured/limit; documented premium basis if supplied |
| Claims | Claim ID, risk and coverage join keys; accident, report and valuation dates; claim count definition; paid, case and recovery amounts or a documented substitute; large-loss/peril/event flags when applicable; loss cost basis |
| Rating rules | Version and effective dates; expenses, loadings, discounts, taxes, rounding, bounds, precedence and approvals; allowed rating feature list per jurisdiction |
| Optional demand | Quote or renewal-offer ID, risk link and time; offered and prior comparable price, channel and coverage; eligible offer/bind outcome and observation window |

For public adapter data, explicitly mark absent fields; do not fabricate dates, valuation or coverage attributes. For private insurer data, compute rows locally and keep raw files, identity mappings and individual outputs out of the repository. Require a manifest with data provenance, release IDs, terms, checksums, units, snapshots, split rules and model/config versions. Keep access optional and user-supplied, not a hidden runtime dependency.

**First implementation after research approval:** One command on a clean checkout should validate inputs, fit the portfolio floor and exposure-aware Poisson GLM, and produce a reproducible scorecard and aggregate calibration table on real versioned frequency data. Add Gamma/Tweedie once the separately licensed severity release passes the join and loss-basis checks. Add one challenger only after the baseline runs end-to-end. Key acceptance checks: known arithmetic at the policy and portfolio levels; split isolation and determinism; exact reconciliations; valid unseen categories; weight-equivalence and error tests; positive predictions; no silent loss cap or zero fill; fixed risk baskets proving rating-layer parity. Build a separate competition runner only when the rules and scoring permit it. Margin, claims inflation and renewal impact sit in follow-on insurer deployments, not in the French benchmark.

## 5. Professional and regulatory anchors

- [ASOP 23 (data quality), 25 (credibility), 53 (prospective costs) and 56 (modeling)](https://www.actuarialstandardsboard.org/standards-of-practice/) provide U.S. practice references for source fitness, sparse experience, prospective costing, validation and documentation. Check applicability locally. [IFoA SP8 resources](https://actuaries.org.uk/qualify/curriculum/general-insurance/resources-for-sp8) frame UK general insurance pricing methods.
- The [Actuaries Institute's Australian pricing risk management paper, Part 2](https://www.actuaries.asn.au/research-analysis/recent-failures-in-general-insurance-underwriting-and-pricing-in-australia-considerations-to-improve-pricing-risk-management-part-two) and [ASIC REP 765](https://www.asic.gov.au/regulatory-resources/find-a-document/reports/rep-765-when-the-price-is-not-right-making-good-on-insurance-pricing-promises) support pricing-promise tests across modelling, implementation and monitoring. [ASIC's release](https://www.asic.gov.au/about-asic/news-centre/find-a-media-release/2023-releases/23-169mr-general-insurers-to-repay-consumers-815-million-for-broken-pricing-promises/) reported over **5.6 million** consumers overcharged **A$815 million**; those are figures from that 2023 release, not a current estimate.
- [UK FCA ICOBS 6B.2](https://handbook.fca.org.uk/handbook/icobs6b/icobs6bs2) contains equivalent-new-business-price renewal requirements for in-scope home and motor products. [EIOPA's differential pricing supervisory statement publication](https://www.eiopa.europa.eu/eiopa-supervisory-statement-takes-aim-unfair-price-walking-practices-2023-03-16_en) sets EEA supervisory expectations about unfair price walking. Neither should be copied as a worldwide rule; deployment needs jurisdiction-specific legal and compliance review.
- [WTW's November 2026 governance note](https://www.wtwco.com/en-au/insights/2026/11/ai-regulation-in-insurance-keep-pricing-agile) offers a practitioner's design perspective on model traceability. Use it for process ideas, not a cross-market legal conclusion or evidence of model performance.

## 6. Verified join diagnostics and first runnable acceptance

These are read-only counts and sums over the two checksum-verified OpenML v1 ARFF files, before cleaning or train/holdout splitting. Claim amounts are in source monetary units, not Australian dollars, trended prices or independently confirmed paid/ultimate losses. No record-level data was retained.

| Raw input or match status | Observed |
|---|---:|
| Frequency rows / unique policy IDs | 678,013 / 678,013 |
| Exposure total / rows above one year | 358,499.445463 / 1,224 |
| Recorded claim count / count rows with negative or noninteger values | 36,102 / 0 |
| Severity rows / distinct policy IDs | 26,639 / 24,950 |
| Severity rows with zero or negative amount | 0 |
| Matched policy IDs / claim amount sum | 24,944 / 59,909,216.50 |
| Orphan severity rows (6 distinct policy IDs) / claim amount sum | 195 / 788,714.18 |
| Total severity amount | 60,697,930.68 |
| Positive-frequency policies with no amount row | 9,116 |
| Matched policies with severity row count different from reported claim count | 1 |
| Zero-reported policies with no severity row | 643,953 |

The pin-specific row totals above are observed; published dataset descriptions may use a different count. Reconciliation is not representation: only 24,943 of the 34,060 positive-frequency policies match both ID and count (73.2% by positive-frequency policy count). The proposed paired-cohort accounting therefore contains 668,896 of 678,013 policy rows, including the zero-reported group. Also report coverage by recorded claim count, exposure and risk-band mix when the tool runs: the high overall inclusion rate masks substantial loss-side selection. Exclude orphans from modeled policy rows but report their sum. Treat the 9,116 positive/no-amount rows and the count mismatch as excluded from the paired **loss** cohort, not as zero-loss observations; do not override the recorded count for the separate frequency benchmark. On the paired cohort, align incidence/count and severity on the same eligible policy records and retain the sample-selection limitation next to every pure-premium output. A default >1 exposure cap or unexplained removal is not justified by this audit. [CASdatasets notes](https://dutangc.github.io/CASdatasets/reference/freMTPL.html) also identify fixed claim amounts under the French IRSA–IDA convention for some records. Do not infer future losses or missing-claim outcomes.

### Runnable acceptance after the research gate

- Provide a Python CLI with offline paths and optional verified downloads, source checksums, schema and ledger reconciliation, and deterministic policy-ID grouping into development and untouched evaluation. No policy ID as risk predictor or default workbook output. Label public holdout results as non-temporal and no test of repeat-customer or forecast performance.
- Deliver a portfolio-rate baseline and a Poisson count GLM with exposure, positive Gamma severity with matching count weights, and paired-cohort aggregate predicted loss. A Tweedie/other challenger is optional after the baseline runs. Compare models on the identical evaluation cohorts, targets and weights; a separate broad frequency benchmark does not share the paired pure-premium denominator.
- Export Excel-readable model metrics, source/join audit and coverage breakdowns, observed/expected calibration, development fold sign and effect differences, uncertainty and driver evidence. Refit controlled ablations on identical development folds; compare paired held-out errors and show practical as well as statistical uncertainty. Use blocked placebo checks only when a defensible exchangeability assumption is available and record why any check was skipped. Avoid presenting feature importance or observed association as causal.
- Separate immutable baseline IDs and artifacts from versioned reviewed scenarios. Each accepted trend/credibility adjustment requires rationale, source, approval role/status, effective period, data as-of date, units, and scope; reject future evidence and ambiguous or conflicting scope. Show baseline, trend, credibility weight/complement, any residual, final estimate and reconciliation on the same cohort. With no usable dated source fields, a public-run overlay is a labeled sensitivity and not an inferred trend.
