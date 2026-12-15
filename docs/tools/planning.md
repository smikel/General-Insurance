# Reconcile underwriting results and stress a line

This local Python 3.12 command reads one original SEC filing. It reconciles the three years ended 31 December 2023, 2024 and 2025, then compares flat FY2026 amounts against explicit annual growth assumptions. It does **not** fit a forecast or infer policy counts, prices, frequency, severity, reserve adequacy or capital.

## One public source

Download the [original Form 10-K file](https://www.sec.gov/Archives/edgar/data/1042046/000104204626000010/afg-20251231.htm) using **Save link as**, not the interactive viewer or a rendered page. Save as `data/afg-20251231.htm`. See the [filing index](https://www.sec.gov/Archives/edgar/data/1042046/000104204626000010/0001042046-26-000010-index.htm) and [SEC reuse terms](https://www.sec.gov/about/webmaster-frequently-asked-questions). No network requests, spreadsheet software or extra packages required to run.

```powershell
py -3.12 -m general_insurance planning --filing .\data\afg-20251231.htm --out .\runs\plan-flat
Copy-Item .\runs\plan-flat\assumptions-template.csv .\runs\stress.csv
Add-Content .\runs\stress.csv 'casualty,claims_lae,5,2026-12-31,2026-02-25,2026-12-31,scenario,actuarial,Stress aggregate incurred losses,Illustration not an estimate'
py -3.12 -m general_insurance planning --filing .\data\afg-20251231.htm --assumptions .\runs\stress.csv --out .\runs\plan-stress
Import-Csv .\runs\plan-stress\bridge.csv | Where-Object line -eq pc_total | Format-Table
```

Use a fresh output directory each time. `history.csv` stays identical: the FY2025 P&C underwriting result was **US$629m**. Compared with FY2024, the US$9m increase comprised +10 earned premium, +67 lower losses and −68 higher expenses. The example raises **only** specialty casualty losses including adjustment costs by 5%. That reduces the flat result by US$107.55m to **US$521.45m**, a sensitivity, not guidance or a forecast.

## Basis and audit

- American Financial Group, US GAAP segment disclosure, Note C, accession 0001042046-26-000010 filed 25 February 2026. P&C segment only, USD millions, not Australian insurance service revenue, consolidated profit or gross written premium. Earlier periods reflect this filing's recast internal reinsurance allocation, not information available in those years. Do not treat them as vintage backtests.
- `history.csv`: F-15 net earned premium less incurred losses including loss adjustment expenses (LAE) less commissions and other underwriting expenses. Test against both the disclosed F-15 underwriting result and F-14 earnings breakdown. Fact IDs follow that order; Other lines has losses and both results only. Leave unreported premium, expenses and margin blank. Require exact agreement at published precision across three specialty businesses plus Other lines and the P&C total for every year. Exclude investment income, realised gains, corporate costs and tax.
- `bridge.csv`: signed impacts on profit, not changes in costs. Add premium change, subtract claims and expense changes. Independent changes in aggregate amounts have no interaction. No unexplained difference is accepted. Margins use summed result / summed earned premium and are blank on zero denominator. `pc_total` is a control, not another business line.
- `manifest.json` preserves source, filing and tool hashes, concept map and judgement details. The input hash is pinned after excluding only an optional trailing empty external script from SEC delivery. Any other change requires source review. `judgements.csv` shows each rate, starting and ending amount and its signed impact. Do not put personal information in inputs or logs.

## Judgement rules

Use the template header unchanged. Select `property_transport`, `casualty` or `financial`, and any of `premium`, `claims_lae` or `expenses`; `other_lines` supports only `claims_lae`. One row per pair, no total-level override. Use percentage growth of the FY2025 **amount** (5 means +5%, not five loss-ratio points), between −100 and 9999.9999; omitted amounts carry forward unchanged. Set year_end to 2026-12-31, include a reviewer role, rationale, evidence/reference and ISO availability and expiry dates covering the `--as-of` date (default filing date; cannot predate the filing or exceed 2026-12-31). Use one status per run, `scenario` or `approved`; externally approved selections must be recorded locally and cannot be authenticated by this tool.
