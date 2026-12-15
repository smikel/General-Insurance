# General Insurance: actuarial research and tools

A Python workbench for building and reviewing general insurance indications. Use the runs to test and audit methods, not to file rates, book reserves or make regulatory decisions.

## Start here

Requires Python 3.12. From a checkout of this branch in PowerShell:

```powershell
py -3.12 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m general_insurance --help
New-Item -ItemType Directory -Force -Path .\runs | Out-Null
& $py -m general_insurance commercial --example --out .\runs\commercial-example
```

The commercial example runs without installing anything; its inputs are synthetic. To run every workflow, install the pinned [requirements](requirements.txt) with `& $py -m pip install -r .\requirements.txt`. See [run instructions and output files](docs/tools/README.md) for Windows, Linux and macOS. Keep downloads under `data/` and new results under `runs/`, not in Git.

## What you can run

| Tool | What it produces | Evidence so far | Design and research |
| --- | --- | --- | --- |
| [Retail motor](docs/tools/retail.md) | Exposure and claims reconciliation, an auditable technical loss-cost benchmark, holdout checks and a separate judgement scenario. | Public French motor data, grouped holdout. No Kaggle score. | [Personal-lines pricing](docs/research/retail-personal-lines-pricing.md) |
| [Commercial and liability](docs/tools/commercial.md) | Experience and exposure indications for one occurrence layer, with a judgement bridge. | Synthetic example for workflow and arithmetic, not real portfolio calibration. | [Commercial pricing](docs/research/commercial-liability-pricing.md) |
| [Reserving](docs/tools/reserving.md) | Chain ladder and Bornhuetter–Ferguson comparison on masked triangles, plus separate selections. | Historical public US commercial-auto runoff; not a live reserve. | [Reserving methods](docs/research/reserving.md) |
| [Planning](docs/tools/planning.md) | Reconcile a public P&C underwriting result and test line-specific human scenarios. | AFG US FY2023–25, as recast. No forecasting, capital or policy-level validation. | [Planning and capital scope](docs/research/planning-budgeting-capital.md) |
| [General insurance capital](docs/tools/capital-apra.md) | Reported capital base, PCA coverage and movements, with an optional separate sensitivity. | APRA Level 1 non-branch insurers, September 2023 to September 2026; not a regulatory model. | [Planning and capital scope](docs/research/planning-budgeting-capital.md) |
| [Industry statistics](docs/tools/statistics.md) | Source-traceable OECD and APRA extracts with compatible scope and unit checks. | Real public extracts; initial country and metric coverage only. | [Industry sources and comparability](docs/research/industry-statistics.md) |

Jurisdiction and product assumptions belong in configuration or versioned input, not the shared engine. Non-Australian data can validate a method, not establish Australian rates. Keep technical claims costs separate from expenses, profit, demand and the final charged premium.

## How we judge success

1. **Actuarial gate.** Each tool must beat or reconcile to a relevant baseline on comparable data while exposing drift, uncertainty and failure modes. The [audit standard](docs/WORKFLOW-AUDIT-STANDARD.md) requires an immutable baseline, a separate approved human selection and evidence for apparent drivers. A leaderboard score does not waive these gates.
2. **Competition gate.** Where a matching Kaggle competition exists, the goal is to beat a named, verified private-board benchmark under identical rules. The first target is Porto Seguro's Safe Driver Prediction: **strictly greater than 0.29698 normalized Gini** on the same official private split. **Not scored.** If official scoring is unavailable, report a local result as local. See the [benchmark and release policy](docs/tools/benchmark-policy.md).
3. **No invented substitute.** Use valuation-date runoff tests for reserving and source reconciliation for industry statistics where a meaningful Kaggle comparison does not exist. Do not relabel a synthetic demonstration as field evidence.

## Repository map

- `general_insurance/`: workflow engines and command-line entry points.
- `tests/`: reproducible behaviour and audit checks.
- `docs/tools/`: inputs, commands and outputs. `docs/research/`: methods, original sources and scope.
- `data/`, `runs/` and local credentials: ignored; do not commit raw competition or insurer/customer records. Do not promise public reuse rights without checking applicable licences and competition terms.
