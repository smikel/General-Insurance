# Pricing Lab: Jupyter and command line

Use this lab to inspect an insurance pricing extract, prepare rating factors,
fit candidate models and compare their ability to predict weighted losses on
the same validation set. The technical estimate is separate from any explicit
actuarial judgement. It is not a quote, an approved rate, or a causal model.

## Windows and VS Code

1. Open the General Insurance repository **folder** in VS Code. Install the
   Python and Jupyter extensions and use an environment with the project's
   retail Python requirements (Python 3.12 was used for the verification).
2. In the VS Code PowerShell terminal, from the repository:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r .\general_insurance\pricing_lab\requirements-notebook.txt
   ```

3. For a worked input, download the original
   [OpenML motor frequency ARFF](https://openml.org/data/v1/download/20649148/freMTPL2freq.arff)
   into `data/retail/freMTPL2freq.arff`. The lab verifies the original checksum.
   Or use your own CSV; Parquet also works if you install `pyarrow`.
4. Open [pricing_lab.ipynb](../../notebooks/pricing_lab.ipynb), choose the
   `.venv` kernel and edit **only the first configuration cell** for your input,
   columns and candidate settings. Run through validation; only open the test
   after recording the selection. Do not commit data, reports or cell outputs.

## Data definitions

| Goal | Configure | Model target and weights |
| --- | --- | --- |
| Frequency | Recorded count and strictly positive earned exposure | Count / exposure; exposure weights; Poisson deviance |
| Severity | Aggregate loss and count, or claim rows with `severity_basis="claim_row"` and no count column | Positive average loss / claim; claim count weights for aggregates or unit weights on claim rows; Gamma deviance |
| Pure premium | Aggregate loss and strictly positive earned exposure | Loss / exposure; exposure weights; Tweedie deviance at a common, explicitly configured power |

The first two columns in the severity row refer to source fields; the target
for aggregate severity is **aggregate loss divided by claim count**. Zero
claims are ineligible for severity, not silently changed to positive.
Recoveries, cancelled terms, unmatched frequency and severity, currency,
indemnity/expense treatment, claims maturity and on-leveling require an
explicit upstream data decision. No automated remapping of invalid loss or
exposure amounts is performed. Use `unit_exposure=True` only for confirmed
equal unit exposures, not to mask missing exposure. All features must be
explicitly selected and available then, not inferred from every column found.

## What is fitted, and when

- With a date, specify validation and test-start cutoffs in `date_format`.
  If IDs cross cutoffs, the lab drops the earlier rows of those groups, not
  their later rows. Compare renewal and acquisition separately before using
  this retrospective validation as a deployment decision. Without a date,
  use a stable group ID and get a reproducible 60/20/20 hash split, not a
  chronological test. Without a group on dated data, there is no entity
  leakage guard.
- Training EDA shows exposure/claim-weighted centre, quantiles, missingness
  and distribution support. Train-only transformation fits numeric centring
  and imputation, spline knots and category levels. Fixed bands are user
  assumptions; spline curves use constant extrapolation beyond observed
  limits. Narrow unsustained segments are suppressed in calibration output.
- A validation ranking uses the same weighted deviance for every candidate.
  Review overall and segment actual/expected and weights along with that
  ranking. To document a reviewer choice, set a scored candidate as
  `selection_model` and explain why in `selection_reason` before opening
  the test. Only the selected candidate is scored on the final test.
  Validation grouped-feature permutation scores on two halves show
  model reliance and sensitivity, not causal drivers; correlated features
  can substitute for each other. Undated halves are random, not temporal.
  The fitted spline profile averages technical predictions over fixed training
  profiles with one feature varied; it is not a causal or migration estimate.
- The final fit ID hashes the source, cohort split, config and validation
  predictions normalized to the training mean and rounded to eight decimal
  places, avoiding roundoff-only differences. The input is read into local memory, but final rows are not
  passed through feature/target construction or scored until an explicit ID
  is supplied. This is a workflow guard, not access control
  and not permission to tune against repeated test scores. Record the
  signed-off assumptions and use a later holdout for further decisions.

## Models

Use a map of name to options, for example
`models={"constant": {}, "glm": {"alpha": 0.001}}`. The constant is an
exposure/count-weighted benchmark. GLM uses Poisson, Gamma or Tweedie with a
log link according to the objective. To compare model families, use the
following keys in the one config cell. `ebm` is explainable boosting;
`xgboost` is a separate boosted-tree challenger.

| Name | Fit |
| --- | --- |
| `gbm` | Histogram gradient boosted trees |
| `gam` | Penalized additive model with train-only spline basis |
| `nn` | Small weighted neural network with a positive log link |
| `xgboost` | XGBoost |
| `ebm` | Explainable boosting, with no interactions by default |

GBM, GAM and NN are provided by the core requirements. To add XGBoost and EBM:

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\general_insurance\pricing_lab\requirements-adapters.txt
```

Example screening settings, not a production tuning grid:

```python
models = {"constant": {}, "glm": {}, "gbm": {"max_iter": 25},
          "gam": {"n_knots": 4}, "nn": {"max_iter": 45, "hidden_units": 16},
          "xgboost": {"n_estimators": 30}, "ebm": {"max_rounds": 35}}
```

See the [adapter and loss contract](pricing-adapter-contract.md). For
example, NN uses a weighted Poisson quasi-loss to estimate a positive mean,
including when evaluation uses Gamma or Tweedie. The captured fit, weights,
solver warnings and **common** evaluation metric are visible. Unsupported
models/dependencies are explicitly marked as not scored; the lab does not
silently replace them.

For another estimator, import `register_estimator` before fitting. Register
a new name, the objectives it supports and a callable
`fit(objective, X_train_csr, y_train, sample_weight, params)` returning an
object with `predict(X_csr)`. Predictions must be finite, strictly positive
annual rates or average severity on the original scale. This contract does
not justify unweighted fitting or a mismatched distribution. Validate the
extension through the same train/validation/final sequence independently.

## Compare a driver before sign-off

Under **Compare a driver** in the notebook, set `DRIVER = 'DrivAge'` or
another configured feature and rerun that cell, **without refitting**. The
default is the first configured segment, otherwise the first categorical or
numeric feature. For the same evidence in CLI JSON, read `driver_review`:

```powershell
python -m general_insurance.pricing_lab --config .\notebooks\pricing_lab.example.json --driver DrivAge --out .\age-review.json
```

- **Observed mix:** compare actual rates with every scored model on exactly
  the same validation records. A/E above 1 means underprediction. The
  signed total miss is in claims for frequency, or loss units otherwise.
- **Fixed mix:** compare each model against its own prediction in the largest
  supported, non-missing segment by validation weight (1×). Vary only this
  feature on the same seeded uniform sample of up to 2,048 validation rows;
  keep exposure or claim weights. Use each band's observed, training-weighted
  median or its category, including a missing level if supported. A point is
  not an average over all values inside its band. Correlated factors can
  produce unrealistic combinations. **Association, not causation.**
- **Support:** require at least five rows and `min_segment_weight` in training
  and validation. The same limits apply separately to each validation half
  for split A/E, otherwise it is blank. The permutation check uses the same
  halves: earlier/later dates, or random whole groups without dates.
- **Review first:** for the selected candidate, flag the largest absolute
  total miss among bands with both halves above 1 or both below 1. No flag
  means no qualifying band, **not** proof of calibration. This triage rule
  is not a significance test. Inspect related drivers, exposure quality
  and changes in mix before recording judgement. It cannot change predictions,
  selection or the frozen test.

**Example:** on the pinned 678,013-row French input, add
`"gbm": {"max_iter": 25}` to the starter models alongside constant and GLM.
The 135,786 validation policies gave a GBM portfolio A/E of 1.00001, yet
under-25s recorded **487 claims versus 396.56 expected** (GLM: 440.28).
The GBM missed in both random halves (A/E 1.262 and 1.195). The raw rate
was 2.09× ages 35–49; varying just the age band on a common mix gave
0.977× for the GBM. Investigate why other factors absorb that difference;
do not read either ratio as the right premium. The CLI and notebook matched
with the 135,966-row test sealed. This is not out-of-time evidence.

## Recorded actuarial judgement

Copy an exact segment label from validation, and enter explicit evidence
and rationale; use references instead of personal names. A reviewed scenario
cannot overwrite predictions, alter candidate selection or touch final results.

```python
ADJUSTMENTS = [{
    "feature": "DrivAge", "segment": "[25, 35)", "multiplier": 1.04,
    "reference": "UW-2026-07", "reason": "Reviewed complement from a compatible book"
}]
```

The notebook shows technical versus adjusted totals and diagnostics on
validation only. For CLI, save the same array in a local JSON file and use
`--judgement`.

## One configuration for command-line use

Copy [the starter JSON](../../notebooks/pricing_lab.example.json) in its
folder and edit it. Source paths in JSON are relative to that file. Use
`.venv\Scripts\python.exe` instead of `python` if your terminal does not
automatically use the kernel environment.

```powershell
New-Item -ItemType Directory -Force .\runs | Out-Null
python -m general_insurance.pricing_lab --config .\notebooks\pricing_lab.example.json --out .\runs\pricing-validation.json
python -m general_insurance.pricing_lab --config .\notebooks\pricing_lab.example.json --holdout "<reviewed freeze_id>" --out .\runs\pricing-final.json
```

With no `--out`, the CLI prints JSON; existing files are not overwritten.
Aggregate reports include source and split hashes, training profiles,
candidate scores, segment support, judgement (if supplied), and final evidence
only when requested. No row-level scores or policy IDs are written. Only
select non-sensitive, relevant segment features for any shared output.

The French example has **no evaluation date**. Its holdout is not the Noll
replication cohort, newer market evidence, or a Kaggle score. The separate
[paper reproduction](../research/retail-noll-frequency-reproduction.md) remains
available and unchanged.

## Verified example results

The notebook and CLI agreed on the same freeze ID, candidate validation
scores and selected-only holdout after executing on a reproducible
25,000-policy uniform sample of the original OpenML ARFF (NumPy RNG seed
20261215; sample without replacement, retaining source order).
The split had 14,993 training, 4,922 validation and 5,085 holdout policies.
With the screening settings above, common validation Poisson deviance was
0.649001 constant, 0.628805 GLM, 0.625250 GAM, 0.611295 GBM, 0.617862
XGBoost, 0.630603 EBM and 0.628487 NN. The selected GBM's frozen holdout had
248 observed claims versus 278.95 expected (actual/expected 0.8891) and
weighted deviance 0.567805. This illustrates why validation model order does
not guarantee portfolio-level calibration on another cohort. No model,
outcome definitions or settings were changed after the holdout was opened.
The full original input was separately run through the default constant–GLM
notebook; its selected GLM scored 0.608614 with 1.01224 actual/expected on
135,966 held-out policies. Both are retrospective, undated benchmarks, not
calendar or leaderboard validation.
