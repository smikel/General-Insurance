# Insurance price indexes: US motor, US contents and broad Australian insurance

Use the three official indexes to see whether price pressure increased or eased **within each published basket**. Align the date and rebase each index to 100 in its own September 2025 observation. This does not make the products, geographies or premium amounts comparable.

| Original, not seasonally adjusted series | What it measures | Pinned reference period and release |
| --- | --- | --- |
| BLS CPI-U `CUUR0000SETE` | US city average, private-passenger [motor cover](https://www.bls.gov/cpi/factsheets/motor-vehicle-insurance.htm). Physical damage, liability and other in-scope cover, not commercial vehicles. | November 2026, [10 December 2026](https://www.bls.gov/news.release/archives/cpi_12102026.htm) |
| BLS CPI-U `CUUR0000SEHD` | US city average, [tenants' and household contents](https://www.bls.gov/cpi/factsheets/tenants-household-insurance.htm), priced using renters' policies. It excludes insurance on buildings and homeowners' liability. | Same BLS release |
| ABS CPI `A130392635T` | [Insurance expenditure class](https://www.abs.gov.au/statistics/detailed-methodology-information/information-papers/introducing-consumer-price-indexes-new-monthly-time-series), weighted eight capital cities: buildings, contents, compulsory third-party and comprehensive motor. Neither the wider financial-services group nor health insurance. | October 2026, [25 November 2026, Table 3](https://www.abs.gov.au/statistics/economy/price-indexes-and-inflation/consumer-price-index-australia/oct-2026#data-downloads) |

## Run and replay

From the repository root, in PowerShell (Python 3.12):

```powershell
py -3.12 -m pip install openpyxl==3.1.5
py -3.12 -m general_insurance insurance_cpi --download --out .\runs\insurance-cpi
Get-Content .\runs\insurance-cpi\summary.md
```

Use each run's original files for a completely offline, byte-for-byte replay:

```powershell
py -3.12 -m general_insurance insurance_cpi --input-dir .\runs\insurance-cpi\inputs --out .\runs\insurance-cpi-replay
```

Pick a fresh output directory each time. The optional `--base-month YYYY-MM` only accepts months where all three series have an observed index. It does not fill missing values. The archived ABS files are byte-pinned, and BLS observations and footnotes in the chosen window are pinned independently of JSON formatting or API timing metadata. Later BLS observations are outside this reviewed release scope. If the original observations change, the command refuses to silently use them. The archive demonstrates reproducibility, not past-vintage availability.

- **`insurance-indexes.csv`** is chart-ready, long format. It includes the unaltered index and source location, independently rebased index, exact 1- and 12-calendar-month denominators, raw percentage changes and missing-data reasons. Values are computed from published index precision and displayed to four decimal places, not taken from a seasonally adjusted change series.
- **`abs-headline-contributions.csv`** contains original ABS Tables 4 and 5 values in **percentage points of all-groups CPI**, separate from the insurance index growth rates. The annual `A130392641L` and monthly `A130392640K` rows refer to the same broad insurance expenditure class. A published zero remains zero, not a missing value.
- **`manifest.json`** records source addresses, dates, scope, relevant rights, raw SHA-256 and the BLS canonical observation hashes. The five original files are retained locally in `inputs/`. Do not commit those generated run files.

## What the original sources show

October 2026 is the latest common observed month in this review. With each September 2025 index set to 100, US motor was **95.9711**, US contents **103.1536** and the broad ABS insurance index **105.7700**. The broad ABS class rose **5.1287%** from October 2025, which rounds to ABS's published **5.1%**. It contributed **+0.0690 percentage points** to annual all-groups CPI and **+0.0045 percentage points** to monthly all-groups CPI. These contribution values are not independently calculated by multiplying rounded price changes by a basket weight.

Both U.S. October 2026 annual rates are **unavailable**, because October 2025 was unavailable; BLS motor's November 2026 annual rate is also unavailable because its November 2025 observation was not published. The [BLS shutdown methods note](https://www.bls.gov/cpi/additional-resources/2025-federal-government-shutdown-impact-cpi-faq.htm) explains why. Its seasonal-factor approximations are not substitute unadjusted observations. November 2026 BLS motor was **858.676** (published index, **+0.4773%** vs October, unadjusted); the BLS contents index was **175.681** (**+3.1198%** year-on-year). No Australian November 2026 observation is assumed from the October workbook.

These are **price-index movements**, not average quotes, price levels, purchasing power, gross written premium growth, claims costs or evidence of a cause. Take account of each publisher's product scope, sampling and weights; ABS introduced a different premium data source with the complete monthly index. Source: [U.S. Bureau of Labor Statistics, public domain](https://www.bls.gov/opub/copyright-information.htm); [Australian Bureau of Statistics, CC BY 4.0, Commonwealth of Australia](https://www.abs.gov.au/website-privacy-copyright-and-disclaimer). Only publisher aggregates are used, not underlying vendor quote data.
