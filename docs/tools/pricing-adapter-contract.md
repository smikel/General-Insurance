# Pricing lab model adapters

Set the model in the existing lab configuration; all adapters fit on exactly the training matrix and accept the same train-time weight vector. They do not make their own split or consume validation/test labels. Use one common out-of-sample comparison score with identical eligible rows for every fitted candidate. A model score is predictive evidence, not causal driver evidence, a risk selection decision, or a Kaggle score.

Install the core project requirements first. XGBoost and EBM are opt-in:

```powershell
& $py -m pip install -r .\general_insurance\pricing_lab\requirements-adapters.txt
```

| Model key | Frequency training loss | Positive severity training loss | Pure premium training loss |
| --- | --- | --- | --- |
| `gam` | Poisson | Gamma | Tweedie with the common power |
| `gbm` | Poisson | Gamma | Poisson quasi-loss, not the common Tweedie score |
| `xgboost` | count:poisson on annualized rates with sample weights | reg:gamma | reg:tweedie with the common power |
| `ebm` | Poisson deviance | Gamma deviance | Tweedie deviance with the common power |
| `nn` | Log-link Poisson quasi-loss | Same Poisson quasi-loss | Same Poisson quasi-loss |

Loss names describe training, not evaluation. Score frequency on weighted Poisson deviance, positive severity on weighted Gamma deviance, and pure premium on weighted Tweedie deviance with one agreed power. Frequency is claim count divided by earned exposure; pure premium is loss divided by earned exposure; both weight by exposure. Severity is observed positive loss per eligible claim and weights by claim count (one for one-row-per-claim data). Do not reweight or multiply by exposure twice. The NN normalizes the training target by its weighted mean before fitting and reverses that scale at prediction; this changes regularization/optimization and does not turn the training loss into Gamma or Tweedie. Per-policy dollar predictions must be obtained downstream by applying the exposure to rate predictions once.

The fixed additive GAM uses training-only exposure/claim-count weighted quantile knots, cubic spline bases and ridge coefficients. Encoded features with too few distinct values remain linear; explicit basis configuration in the common feature stage can change what GAM receives. This is not a fitted spline smoothness penalty. The EBM starts with univariate effects unless interactions are enabled. The GBM uses histogram trees. XGBoost/EBM/GBM explicitly densify the encoded matrix so zero stays zero, with a 512 MiB input conversion cap. GAM and NN can work with sparse input. No zero/negative prediction is quietly clipped.

Start with constant and GLM controls. Before seeing test scores, fix the split, approved quote-time predictors, objective, weight/target units and candidate tuning budget. Tune and select on validation only. Use the final test once for the selected frozen candidate. Compare candidate controls on common validation in this lab. Report overall calibration, actual/expected across credible segments and periods, stability and paired uncertainty. A below-threshold or overlap-poor subgroup should be labelled thin, not treated as no drift. If positive severity comes from a reconciled subset, do not compare its cohort to the broad frequency universe; compare each fitted candidate and its baseline on the same rows. An undated grouped France test is not temporal validation.

Model wrappers expose a JSON-ready `training_contract` with effective input settings, training loss, scoring power, weight/target semantics, normalization, fitted library version and budget warnings. NN may hit its fixed iteration budget; a warning is evidence, not a tuned rerun. GAM rejects a non-converged solver. Prefer pre-declared train/validation budget grids and a common elapsed-time/resource report over declaring one library the practical winner by a tiny metric gap.
