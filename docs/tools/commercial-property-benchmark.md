# Historical commercial property: Wisconsin Buildings and Contents

This is a **benchmark for recorded property losses at historical contract terms**, separate from the commercial liability occurrence-layer tool. It does not construct casualty layers, model ground-up claim severity or support a new Australian rate.

## Run locally

Python 3.12; no additional dependencies. From the repository root in PowerShell:

```powershell
New-Item -ItemType Directory -Force -Path .\data | Out-Null
$url = 'https://raw.githubusercontent.com/OpenActTextDev/LDA_Ed2/4675ee4390f5b9f27ec8e5522b0f3553f2f2eee7/Data/WiscPropFund.csv'
Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile .\data\WiscPropFund.csv
py -3.12 -m general_insurance.commercial.property_benchmark --input .\data\WiscPropFund.csv --out .\runs\property-2010
```

Use a new output directory for any rerun. The CLI rejects nonmatching input SHA-256, duplicate policy-years, invalid dates, nonpositive insured value, and inconsistent zero counts/losses. It accepts the [textbook appendix's](https://openacttexts.github.io/LDAVer2/DataResources.html) exact 247,981-byte CSV only: SHA-256 `36b1e151728c25bd2467582f08e51d64fd5c83533e879c81edb2602b2c594b75`. Do not commit source records or audit runs; the data are supplied by the textbook authors for reproducing examples.

## What is being estimated

- **Target:** published annual insurer-side building-and-contents loss (`BCClaim`) on recorded historical policy terms, in nominal USD. No synthetic uplift, deductible subtraction or ground-up reconstruction. `BCcov` is insured value used as a scale; it is not elapsed earned exposure or a verified occurrence limit.
- **Fit (2006–08):** pooled aggregate loss divided by aggregate insured value; a fixed recency comparator gives the three years weights 1, 2, and 4. Both rate models use the same positive insured-value policy-years. No identifier, premium, holdout outcome, new-business label or present-day mix enters prediction.
- **Choose (2009):** minimum absolute aggregate percentage bias; ties keep the pooled model. Do not refit after choosing.
- **Evaluate (2010):** apply the frozen rates to that year's insured values and compare both with actual reported loss. Outputs are retrospective; source totals were profiled for quality, so this is not a blinded or prospective replication. Do not use 2010 to retune. This is not the separate 2011 holdout in [the multivariate study](https://doi.org/10.3390/risks4010004) or [the deductible study](https://www.soa.org/globalassets/assets/files/research/projects/research-2016-gi-deductible-ratemaking.pdf). The latter explicitly models observed claims under deductibles, which this benchmark does not attempt.

## Verified result

| Year and use | Actual reported loss | Pooled prediction and signed bias | Recency prediction and signed bias |
| --- | ---: | ---: | ---: |
| 2009 choice | $11.046m | $18.681m / +69.12% | $16.227m / +46.90% |
| 2010 holdout | $36.659m | $19.057m / −48.01% | $16.553m / −54.85% |

Bias = (predicted − actual) / actual. **The 2009 choice did not repeat in 2010. Neither model is adequate for selection or rate use on this evidence.** The largest policy-year alone accounts for about 35% of the 2010 reported loss; that is exposure to tail volatility, not a basis to delete it.

## Review the evidence

- `year_inventory.csv`: 5,639 positive-insured-value policy-years with original counts and loss, including the untrimmed largest-loss share.
- `period_comparison.csv`: aggregate signed bias, actual/expected (A/E) and realised loss per $1m insured value.
- `calibration.csv`: exact recorded deductibles, unchanged exact deductible among consecutive observations, previous-year deductible comparison, and prior-observed versus first-observed identifiers. Prior-observed is a renewal proxy, while first-observed is not confirmed new business. Equal recorded deductibles do not prove all contract terms match. These are diagnostic cohorts only and do not affect model choice. The thresholds (at least 20 policy-years and 5 positive-loss policy-years per segment; also in development for exact deductible) suppress unstable ratios and predictions, not the underlying contributions to annual totals. Thin cell counts and exposure are still visible. No policy identifiers are exported.
- `manifest.json`: source hash, method, weights, frozen year assignments and output hashes.

Fed into a later tool, a current book needs its own exposure, terms, maturity and frequency/severity history plus a separately verified trend and large-loss assumption. This sample is property, not a substitute for Australian casualty, and no causal, calibration or Kaggle success is implied.

For a separate author-dataset comparison with a new test year, see the [paired 2011 benchmark](commercial-property-2011.md).
