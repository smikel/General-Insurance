# Run the General Insurance workbench

The tools are research previews. Each workflow has a separate input contract and is subject to the [audit standard](../WORKFLOW-AUDIT-STANDARD.md). Run commands from the repository root. A fresh output directory for each run keeps the baseline and any human selections independently reviewable.

## Windows PowerShell

Set up Python 3.12 once:

```powershell
py -3.12 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m general_insurance --help
```

Try one dependency-free run first:

```powershell
New-Item -ItemType Directory -Force -Path .\runs | Out-Null
& $py -m general_insurance commercial --example --out .\runs\commercial-example
```

Install all workflow dependencies, then choose an initial public-data run:

```powershell
& $py -m pip install -r .\requirements.txt
& $py -m general_insurance retail benchmark --download --data-dir .\data\retail --output-dir .\runs\retail-baseline
& $py -m general_insurance reserving --as-of 2007-12-31 --out .\runs\reserving
& $py -m general_insurance statistics --apra --out .\runs\statistics
```

A new PowerShell window needs the `$py` assignment again. On macOS or Linux use `python3.12 -m venv .venv`, then `mkdir -p runs`, `./.venv/bin/python` and slash-separated paths. The existing direct calls (for example `python -m general_insurance.retail`) still work. Each command also accepts `--help`; see the workflow-specific guides for running against local inputs and recorded selections.

| Run | Read these outputs first | Scope limit |
| --- | --- | --- |
| [Pricing Lab notebook and CLI](pricing-lab.md) | Column roles, training EDA, rating-factor transforms, validation metrics and judgement bridge. | Only the selected frozen fit is scored on final outcomes. Non-temporal where no dates are supplied. |
| [Retail motor](retail.md) | Join audit and held-out metrics. Run `frequency-audit` to test driver families with and without severity matching, or `scenario` for reviewed selections. | The loss-cost cohort is selected by claims/severity reconciliation. Grouped validation is neither temporal nor causal. Not a Kaggle score. |
| [Commercial and liability](commercial.md) | Baseline and selected indications, judgement review and reconciliation bridge. | The example checks arithmetic and traceability, not predictive skill. One occurrence layer only. The [Wisconsin property benchmark](commercial-property-benchmark.md) is a separately scoped real-data comparison under observed terms. |
| [Reserving](reserving.md) | Historical as-of baseline; rolling chain ladder, BF and projected case estimates on matched cohorts; exclusions and actual-versus-expected. | Finite age-seven rolling and age-ten baseline projections do not establish true ultimate reserves. [Paid-development GBM](reserving-gbm.md) is a separate challenger, not the recommended baseline. [APRA count-method pilot](ncpd-count-reserving.md) compares PPCI and a reporting-period PPCF proxy. The [assumption selector](reserving-assumptions.md) scores candidate experience windows and may retain the baseline. |
| [Planning](planning.md) | Reported history and underwriting movements, plus optional scenario impacts. | One SEC filing; no member-level data, forecast or capital opinion. |
| [General insurance capital](capital-apra.md) | Reconciled APRA capital base and PCA coverage, quarterly movements and separate loss sensitivity. | Level 1 non-branch insurers only, not PCR, group capital or a compliance assessment. |
| [Worldwide statistics](statistics.md) | Original source hashes, published vs reviewed values, validation and revision bridge. | Initial OECD coverage is not worldwide. APRA discrete-quarter revenue is a separate series. |
| [Insurance CPI](insurance-cpi.md) | Source-traceable monthly indexes, changes and separate ABS contributions. | Three unlike baskets, not directly comparable premiums. |

Reproduce a baseline first, inspect exclusions, then apply one explicitly approved judgement to a new selection. The original indication must remain unchanged. Raw source data and generated results stay outside Git. See the [Kaggle evidence requirements](benchmark-policy.md) before comparing a score. [Porto Seguro CSV checker and local scorer](kaggle-porto.md) have no access to official private test labels.
