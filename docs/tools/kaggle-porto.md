# Porto Seguro: leaderboard acceptance gate

Status: offline tools only. No competition files were downloaded, no entry was submitted, and no score or leaderboard position is claimed.

## What is comparable

This is **Porto Seguro’s Safe Driver Prediction**, not the similarly named Porto Seguro Data Challenge. The [official overview](https://www.kaggle.com/competitions/porto-seguro-safe-driver-prediction) identifies a binary insurance claim target and normalized Gini (higher is better). The competition closed on 29 November 2017; the page displays **Late Submission**. That label is not proof that an unsigned visitor can get a score, or that a late score includes the private partition. The [official final board](https://www.kaggle.com/c/porto-seguro-safe-driver-prediction/leaderboard) says its private scores use approximately 70% of the competition test set.

| Historical private comparison | Published Gini | Use |
| --- | ---: | --- |
| Rank 20 | 0.29153 | Proposed first acceptance target; confirm it before tuning for this goal. |
| Rank 10 | 0.29185 | Stronger historical comparison; not interchangeable with rank 20. |
| Original winner | 0.29698 | Stretch target if “beat Kaggle” means surpass the original winner. |

To say a model beat a benchmark, use a strictly greater published score at comparable displayed precision, official metric and **same private partition**, under the same rules. Preserve the verified Kaggle receipt, scoring partition, competition URL, timestamp, exact prediction SHA-256, code revision and training recipe. Say “exceeded the recorded historical benchmark,” not “won the competition” or “has this returned rank.” If the platform gives only a public score, compare only to a disclosed historical **public** score, on its own terms. If it cannot score the partition, report no comparable result. Local validation never qualifies, even if its number is higher.

## Data and training

Get the files only through the [official competition data page](https://www.kaggle.com/competitions/porto-seguro-safe-driver-prediction/data) under the [rules](https://www.kaggle.com/c/porto-seguro-safe-driver-prediction/rules). Kaggle lists three CSVs, under the competition's license: labelled `train.csv`, unlabelled `test.csv`, and `sample_submission.csv`. The file shape checks reflect the dataset's reported full 892,816 test rows and 57 anonymous features. No data or credentials belong in Git; keep inputs and derived predictions local. This workflow uses competition inputs only, treats `-1` as missing, takes feature suffixes seriously (`_cat`, `_bin`), and excludes row IDs from model features. Do not use inferred, leaked, hand-labelled, or third-party test labels.

Freeze a stratified split of competition **training** rows by ID, a random seed, and a simple baseline before tuning. Use inner training folds for model selection and reserve an untouched outer fold; transformations are fit on the relevant training folds. Archive per-fold Gini, calibration checks, and feature-family ablations, keeping CV and the French Motor model separate from competition scoring. Train the chosen recipe on the permitted training data, export calibrated probabilities with one row per official test ID, validate below, and use the official route only with explicit user approval. A strong discrimination score alone does not validate price adequacy or causal drivers.

## Local commands (PowerShell)

Use any Python 3.10+ from the repo root; this module needs only the standard library. The model workstream may require additional dependencies.

```powershell
python -m general_insurance.kaggle_porto score-local `
  --labels .\data\porto\validation-labels.csv `
  --predictions .\runs\porto\validation-predictions.csv

python -m general_insurance.kaggle_porto check-submission `
  --test .\data\porto\test.csv `
  --sample .\data\porto\sample_submission.csv `
  --submission .\runs\porto\submission.csv
```

Both labelled and predicted CSVs use `id,target`. The score command joins IDs, rejects incomplete/duplicate rows, and computes the binary rank Gini, `2 × ROC AUC − 1`. It gives mixed-class probability ties half credit and reports bounds over possible tie orderings. Kaggle's private evaluator is not callable from this tool; do not assume its handling of tied scores. The validation command checks exact ID sets against **both** the full-sized test file and sample, rejects labels in the test schema, and emits file hashes. It cannot authenticate files supplied by the user and neither computes a test score nor accesses Kaggle. Exit 2 means validation failed. Only a platform score from the correct partition can close the acceptance gate.
