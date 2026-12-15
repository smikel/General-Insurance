# Benchmark and leaderboard policy

## First competition target: Porto Seguro

| Item | Gate |
| --- | --- |
| Competition | [Porto Seguro's Safe Driver Prediction](https://www.kaggle.com/competitions/porto-seguro-safe-driver-prediction), anonymised motor claim-incidence ranking. |
| Historical reference | First milestone: exceed rank 20 (**0.29153**). End goal: beat the original winning result (**0.29698**), [private leaderboard](https://www.kaggle.com/competitions/porto-seguro-safe-driver-prediction/leaderboard), as recorded in the [retail research notes](../research/retail-personal-lines-pricing.md) on 15 December 2026. Confirm the reference when recording any new attempt. |
| Metric and comparison | [Official normalized Gini](https://www.kaggle.com/competitions/porto-seguro-safe-driver-prediction/overview/evaluation); higher is better. The reported official private score must be strictly greater than the relevant threshold. The end goal requires strictly greater than 0.29698. A tie at published precision is not a verified win. |
| Allowed evidence | Follow the [competition rules](https://www.kaggle.com/competitions/porto-seguro-safe-driver-prediction/rules) and terms before access, use released competition training features and labels and the original hidden evaluation split. Use no external feature or label source unless explicitly permitted and documented. Never obtain hidden labels or tune to the final board. |
| Current status | No official project score; authorized private scoring access for the historical competition has not been established. This does not mark the competition won or lost. |

Before training, freeze the versioned split, primary metric, baseline and success criteria. Save dataset and exact prediction hashes, model configuration, code revision, local validation results and training audit. For a leaderboard claim, retain authorized evidence of the official score, board (public or private), evaluation date and that exact submission. Make no submission or account action solely because this document names a target. Never publish competition test files, predictions or credentials without permission; link to evidence that is permitted to be shared.

A local holdout, cross-validation score, published result from somebody else, or a public board rank cannot replace the exact private-board comparison. Do not call a French motor Poisson/Gamma deviance win a Kaggle win. If official retrospective scoring is unavailable, retain this as an unscored historical target and pre-register a suitable scoreable competition before claiming progress against a leaderboard.

The [dated Spanish motor test](spanish-motor-2024.md) is a no-account alternative for checking technical pricing evidence on genuinely later actual claims. It does not qualify for this leaderboard gate.

## Separate actuarial acceptance

- **Retail:** test exposure weighting, benchmark loss cost, calibration, stability, uncertainty and leakage checks. Ranking quality is not premium adequacy or proof of causation.
- **Commercial:** test exposure and experience reconciliation, movement through contractual terms and sensitivity to tails. No synthetic-only run establishes portfolio calibration.
- **Reserving:** compare withheld runoff and bias on the same evaluation origin and development cutoff; no Kaggle claim without a genuinely comparable competition.
- **Statistics:** reconcile original units, source vintage, published totals and scope. Accuracy and comparability, not ranking, are the goal.
