# First runnable General Insurance tools

This is a research preview, not a production rate, booked reserve, actuarial opinion or regulatory capital calculation. The four workflows use the [shared audit standard](../WORKFLOW-AUDIT-STANDARD.md). Run from the repository root, and keep input data and result packs out of Git.

## Windows PowerShell

Use Python 3.12 for the combined workflows. Create the environment once:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\general_insurance\retail\requirements.txt openpyxl==3.1.5
$py = '.\.venv\Scripts\python.exe'
```

Then run just the workflow you want with a fresh output folder:

```powershell
& $py -m general_insurance.retail benchmark --download --data-dir .\data\retail --output-dir .\runs\retail-baseline
& $py -m general_insurance.commercial --example --out .\runs\commercial-example
& $py -m general_insurance.reserving --as-of 2007-12-31 --out .\runs\reserving
& $py -m general_insurance.statistics --apra --out .\runs\statistics
```

On macOS or Linux, use `python3.12 -m venv .venv` and `./.venv/bin/python`. Live public datasets are referenced, not redistributed. See the individual guides for local source files, reruns and judgement examples.

| Workflow | Start reading | What this benchmark does not establish |
|---|---|---|
| [Retail motor](retail.md) | Join audit, held-out metrics and driver evidence, then the separate `scenario` command for reviewed trend/credibility. | The loss-cost cohort is selected by reconciliation of claims and severity. Policy-grouped validation is neither true time validation nor causality. No Kaggle score. |
| [Commercial and liability](commercial.md) | Separate exposure and experience indications; compare the resulting audit packs with and without an approved selection. | Only a simple, single occurrence layer. The included example checks arithmetic and traceability, not market calibration or predictive skill. |
| [Reserving](reserving.md) | Immutable historical as-of baseline; matched paid methods, excluded origins, actual-versus-expected, and separate ELR/tail selection. | Schedule P is retrospective, coverage-gated and finite at lag 10. It is not a prospective valuation, general proof of model superiority or true ultimate. |
| [Worldwide statistics](statistics.md) | Original source hashes, published vs reviewed scope, checks, and revision bridge. | Three countries and two years are the initial OECD slice, not comprehensive world coverage. APRA discrete-quarter revenue is a separately reported series, not a substitute. |

As a practical first review: reproduce a baseline, inspect exclusions and unsupported drivers, then apply one explicitly approved judgement to a new selection. The baseline must not change. Outputs describe their dates, controls and limits; no workbook formula or manual spreadsheet change should be needed to replicate a run.
