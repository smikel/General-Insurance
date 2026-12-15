# General Insurance: actuarial research and tools

Build an open, reproducible collection of tools for general insurance actuarial work: **pricing**, **reserving**, and **worldwide industry statistics**. The goal is reusable frameworks that can be configured for different insurers, lines and markets without rewriting the core methods.

## Workstreams

| Workstream | Research first | Initial tool after review |
|---|---|---|
| Retail and personal-lines pricing | Exposure and claim-cost definitions, frequency/severity and pure premium, GLMs versus credible challengers, credibility, temporal validation, calibration, and retail conversion/retention where demand data exist. | Configurable exposure-to-technical-premium pipeline with transparent actuarial baselines, challengers and policy-period validation. Keep claims pricing and customer response separate. |
| Commercial and liability pricing | Sparse portfolios, credibility and partial pooling, large-loss and tail treatment, trend, limits and deductibles, loss development, experience/exposure rating and long-tail uncertainty. | Configurable experience and exposure rating with traceable adjustments and sensitivity analysis for limits, deductibles, trend and tail assumptions. |
| Reserving | Paid/incurred triangles, exposure and data-quality controls, chain ladder, Bornhuetter–Ferguson and alternatives, tail factors, calendar effects, stochastic uncertainty and backtesting. | Triangle validation and a reproducible comparison of reserving methods, diagnostics, ultimate estimates and uncertainty. |
| Worldwide industry statistics | Start with publicly documented national and international sources; compare scope, reporting basis, currency, inflation, consolidation, vintage and availability by line. | A source register and repeatable extraction into a normalised country × period × line × metric dataset, preserving original units and observations alongside derived comparisons. |

## Proposed first release

Build for an actuary reviewing and testing methods locally, not for automated quotes, filed rates, or booked reserves. **First candidate: retail motor technical pricing.** Validate a public exposure and claims extract, estimate expected claim cost per vehicle-year with a transparent baseline, compare one challenger if the data support it, and export an auditable results table. Technical claims cost is separate from expenses, profit loads, demand, and the final charged premium. No implementation starts until the research is reviewed.

Default delivery: **one local Python command**, a versioned configuration, CSV inputs and outputs, and an Excel-readable results pack. Prove the workflow before building a web app or Excel add-in. Use Australia for the first operating example, keep jurisdiction assumptions configurable, and retain worldwide scope for industry statistics. Non-Australian public data can validate a method, not establish Australian rates.

## Decisions to confirm

| Decision | Proposed default |
|---|---|
| First working tool | Retail motor technical pricing. Prioritise reserving instead if estimating unpaid claims at a valuation date is the more immediate need. |
| Primary interface | Local Python with Excel-readable results, rather than making Excel or a web interface the calculation engine. |
| Kaggle target | Set a strong named result on the same competition, metric and board as the comparison target before fitting. Aim for the best comparable result as a stretch. Report when official scoring is unavailable; a historical score or local validation is not a new leaderboard position. Confirm if beating the best verified submission is a hard requirement. |

Do not use a leaderboard to replace a technical pricing baseline, independently tested calibration, or validation on later data. If a public data set has no suitable dates, label that run a grouped holdout; do not claim out-of-time performance from it. For a first reserving release, estimate unpaid claims (including IBNR where supported), with diagnostics and uncertainty at an explicit valuation date, not an automatically carried reserve. Choose an explicit code licence before promising reuse rights; continue to keep restricted data out of this public repository.

## Later workstreams: planning, budgeting and capital

Use public annual/half-year reports to validate a [reconcilable insurer planning and capital framework](docs/research/planning-budgeting-capital.md). Public mode stops at disclosed detail; deeper policy/coverage → claims → ledger drill-down requires compatible company data and runs locally. This is lower priority than the first four workstreams.

## Human judgement and evidence

All workflows follow the [Python workflow audit standard](docs/WORKFLOW-AUDIT-STANDARD.md): preserve the unadjusted indication; record and reconcile human selections; and test apparent drivers on independent data before relying on them. Keep predictive and causal findings separate. Produce a reproducible, Excel-readable audit pack, not only a model score.

## Research before implementation

1. Review original actuarial papers, professional standards and regulator guidance, and relevant consultancy reports. Do not treat consultant exhibits as reusable data unless licensed and documented.
2. Save source-backed Markdown in `docs/research/`. Record publication, date, scope, stable link and page/figure; summarise methods, assumptions, limitations, viable data, and what should be implemented or deferred. Distinguish verified findings from recommendations.
3. For each workstream, conclude with a short implementation brief, a minimum input schema, candidate public datasets, and acceptance tests. Start tool development after the workstream review is checked. No synthetic-only result counts as field validation.
4. Keep code, tests and documentation versioned. Use configuration for insurer-specific definitions; publish only public or properly licensed source links, synthetic fixtures, and permitted aggregate results. Do not commit insurer/customer datasets, Kaggle credentials, competition test data, or private research notes.

## Benchmarks and definition of success

- **Pricing:** For a suitable Kaggle competition, name the benchmark, metric, split and leaderboard snapshot before testing. Compare on identical rules and evaluation data, report the public/private board separately when available, and target beating the named leaderboard benchmark as well as a simple actuarial baseline. Use legitimate competition submissions only. If there is no comparable leaderboard, say so and report a reproducible out-of-time benchmark instead.
- **Actuarial validity is an additional gate.** Prevent target leakage and repeated tuning to the public holdout. Check exposure weighting, calibration, segment stability, uncertainty and practical failure modes. A better leaderboard score does not by itself establish a viable rate plan.
- **Reserving:** Use published triangles and valuation-date backtests where a meaningful Kaggle equivalent is unavailable. Compare withheld future development, ultimate or reserve error, bias and interval coverage against benchmark methods. Preserve vintage and valuation basis.
- **Industry statistics:** Test source reconciliations and units, cite the exact release date and version, mark gaps and definition changes, and never present unlike reported quantities as directly comparable.

**First milestone:** documented research and a prioritised, testable brief in each workstream. **Next milestone:** a runnable first tool per workstream with reproducible real-data evidence and instructions. Research is underway; no tool or leaderboard result is claimed here.
