# APRA general insurance capital coverage

Use this command to compare reported capital base, prescribed capital amount (PCA) and surplus over PCA for Australian-authorised **non-branch** general insurers. It reconciles each observation to APRA's reported surplus and shows what changed since the immediately preceding calendar quarter when reported. It does not estimate new risk charges or assess whether an insurer meets its actual regulatory requirement.

## Run it

From the repository root in PowerShell with Python 3.12:

```powershell
py -3.12 -m pip install openpyxl==3.1.5
py -3.12 -m general_insurance capital --download --out .\runs\apra-capital
Import-Csv .\runs\apra-capital\capital.csv | Where-Object quarter_end -eq '2026-09-30' | Format-Table
```

The command downloads the specific [APRA quarterly institution-level workbook, released 14 December 2026](https://www.apra.gov.au/system/files/2026-12/Quarterly%20general%20insurance%20institution-level%20statistics%20database%20-%20September%202023%20to%20September%202026_0.xlsx). If downloading separately, point `--workbook` at the original unedited XLSX instead of using `--download`. Both paths verify the same SHA-256; a resaved workbook, a different edition or the industry aggregate publication is rejected. Pick a new output folder each time. Use `--abn` (repeatable) to select insurer legal entities; no name matching or subsidiary-to-group roll-up is applied.

| File | What to check |
| --- | --- |
| `capital.csv` | One quarter-end per ABN. Capital base divided by PCA gives `coverage_x`. Calculated excess is capital base minus PCA. The published excess and signed rounding difference stay visible, with the three original cells on the `Database - general insurers` sheet. |
| `movements.csv` | For consecutive quarters of the same ABN, change in capital base less change in PCA gives change in calculated excess. Both coverage ratios, the reported change in excess and the residual are kept. Missing quarters are not filled or bridged. |
| `scope_exclusions.csv` | Branch insurer-quarters are listed separately. An all-insurer run lists all exclusions; a filtered run limits the detail to selected ABNs and still records the source totals. |
| `manifest.json` | APRA source and specification links, release date and SHA-256, exact fields, output scope, audit counts and any sensitivity assumption. Earlier observations are as published in this edition, not a series of historical release vintages. |

## Verified on original public data

The actual workbook has **702 non-branch observations for 58 insurers across 13 quarter-ends** (September 2023 to September 2026). Capital base less PCA agreed exactly with published excess in **585** cases and was within **A$1,000** in the remaining **117**. The amounts are already rounded to the nearest A$1,000 in APRA's workbook; the tool never changes the reported amounts to force agreement. A wider gap stops the run. **411 branch observations** are excluded because Category C uses a different adjusted Australian net assets measure. This is Level 1 insurer-level reporting, not consolidated group or industry reporting. Figures can include business outside Australia and are unaudited in this quarterly publication.

Example: **AAI Limited (ABN 48005297807), 30 September 2026**: capital base **A$5,977.434m**, PCA **A$3,511.680m**, coverage **1.702158×**, published excess **A$2,465.754m**. Coverage was **1.832782×** in June. The capital base fell by **A$438.523m** and PCA rose by **A$11.015m**, lowering calculated excess by **A$449.538m**. APRA’s published excess fell by **A$449.539m**; the A$1,000 difference is retained.

## Optional: one selected loss sensitivity

```powershell
py -3.12 -m general_insurance capital --download --abn 48005297807 --stress-date 2026-09-30 --stress-loss-aud 250000000 --stress-rationale 'Illustrate an A$250m fall in eligible capital' --out .\runs\apra-aai-sensitivity
Import-Csv .\runs\apra-aai-sensitivity\sensitivity.csv | Format-List
```

This subtracts **A$250m from capital base**, not claims, expenses or accounting equity. PCA is held at **A$3,511.680m**. Coverage moves from **1.702158×** to **1.630967×**, and arithmetic excess over PCA to **A$2,215.754m**. The reported CSVs are unchanged by adding the sensitivity. The assumption is not fitted, has no probability attached, and does not account for tax, reinsurance, risk-charge movement or policyholder actions.

**Interpretation:** [GPS 110](https://www.apra.gov.au/standards/gps-110) distinguishes the Prudential Capital Requirement (PCR) from PCA: PCR can also include a supervisory adjustment. Surplus over PCA is not distributable capital, is not evidence of compliance with PCR or internal targets, and does not speak to liquidity. The capital base and PCA concepts come from the [publication specification](https://www.apra.gov.au/system/files/2026-12/Quarterly%20general%20insurance%20institution-level%20statistics%20-%20specifications%20%281%29.xlsx) (GRS 112.0 Table 1 item 3 and GRS 110.0 Table 1 item 8). The coverage multiple is calculated from those published monetary inputs, not presented as a workbook-reported multiple. Source: Australian Prudential Regulation Authority, [CC BY 3.0 Australia](https://creativecommons.org/licenses/by/3.0/au/). No APRA endorsement. Only code is included here; no source workbook is bundled.
