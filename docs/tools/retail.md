# Retail workflow: French motor public pilot

This is a **research benchmark** for technical loss costing, not a rate-making deployment, a causality study, or a Kaggle score. Start from the repository root. Use Python 3.12 in a project environment; dependencies pinned in `general_insurance/retail/requirements.txt`.

A separate [Spanish motor frequency benchmark](spanish-motor-2024.md) trains through 2023 and tests on actual 2024 claims with an exposure-based GLM vs GBM comparison. This French workflow and the Kaggle gate remain separate.

## Run in Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\general_insurance\retail\requirements.txt
.\.venv\Scripts\python.exe -m general_insurance.retail benchmark --download --data-dir .\data\retail --output-dir .\runs\retail-baseline
```

Use `python3.12 -m venv .venv` and `./.venv/bin/python` on macOS/Linux. Omit `--download` to use the exact two original ARFF files already in `--data-dir`: `freMTPL2freq.arff` and `freMTPL2sev.arff`. Parquet is not accepted by this implementation. The source URLs, licenses and checksums are documented in the [retail research](../research/retail-personal-lines-pricing.md); local copies are not repository artifacts. If an existing input fails verification, the tool does not replace it or fit on it. Choose a new output folder for each run. A completed output has `manifest.json`; preserve it alongside its CSVs.

## Inspect the baseline

1. **`join_audit.csv`, `coverage.csv`, `splits.csv`:** See exposure and published loss reconciliations and exclusions. The broad reported count model includes all valid frequency rows. The paired loss cohort excludes positive-recorded policies without matching severity, count mismatches and orphan severity. Its mix is not representative of the full source book. Missing amounts did not become zero except on explicitly zero-reported policies with no severity. Exposures greater than one were retained and counted.
2. **`metrics.csv`, `holdout_comparison.csv`, `calibration.csv`:** Compare portfolio-constant rates with a Poisson frequency and a separate paired Poisson/Gamma model. The Poisson rate is exposure-weighted and positive policy-average severity is claim-count weighted. Frequency × severity produces pure premium; evaluate actual/expected and held-out deviance. The fixed-model paired policy bootstrap does not cover time, geography or model-selection uncertainty.
3. **`drivers.csv`, `driver_slices.csv`:** Check the effect of withholding a family of inputs with the same regularisation and frozen train/development/final split. Positive incremental deviance means adding the family helps. Check development buckets, final regions, percentage gain, and interval before relying on a finding. The illustrative 0.5% improvement threshold is a screen, not a regulatory limit. These are variations in predictive support, not causal effects. No defended exchangeability blocks, usable quote/valuation chronology, or household identifiers exist in the release; placebo and chronological tests are not counted as passed.
4. **`indication_by_region.csv`:** Immutable baseline fitted claim-cost indication on the final paired cohort (before judgement). Amounts are source units, not AUD or a customer premium. Claims development, pricing trend, retention, business loads, uncertainty beyond the indicated scope, and regulatory approval are outside this pilot.

For direct-vs-composed loss-cost validation on one matched holdout, use the [paired pure-premium benchmark](retail-paired-pricing.md).

## Check whether frequency drivers survive severity selection

Run this against an existing completed baseline and the same data directory; **do not rerun the baseline first**. The audit checks the baseline manifest, exact pinned sources and split contract, then reconciles the reconstructed split totals. It writes to a new folder and leaves prior outputs alone.

```powershell
.\.venv\Scripts\python.exe -m general_insurance.retail frequency-audit --baseline-dir .\runs\retail-baseline --data-dir .\data\retail --output-dir .\runs\retail-frequency-audit
```

- **`frequency_drivers.csv`:** Within each cohort, compare a full exposure-weighted Poisson fit against the drop-family fit on exactly the same final policies and exposure. Both fits use that cohort’s training rows and the same frozen hyperparameters. The gain is drop-family minus full mean deviance, and relative gain divides that by drop-family deviance. Bootstrap intervals are fixed-fits, paired final-policy intervals. A positive interval indicates conditional predictive support, not necessarily a material gain or an effect of removing a variable from a production rate.
- **`frequency_selection.csv`:** Counts, positive policy counts, recorded claims and exposure in broad, retained and excluded cohorts by split, driver age, bonus-malus and their joint bands. Each dimension is its own breakdown; mixing marginal and joint rows double-counts. Exposure and positive-policy shares show each cohort's own composition. A blank retention ratio means the denominator is zero.
- **`frequency_region_slices.csv`:** The same final policy comparisons sliced by region as a diagnostic, not a holdout of unseen regions. Small cells can be noisy; no region-level confidence is asserted.

With the pinned OpenML releases and default seed `20261215`, driver age and bonus-malus **as one family** provided the largest count-prediction gain in both fits:

| Dropped family | Broad: gain % and 95% conditional interval for absolute gain | Severity-matched: gain % and 95% conditional interval for absolute gain |
| --- | ---: | ---: |
| Driver age + bonus-malus | 2.21%; 0.01199 to 0.01543 | 3.15%; 0.01333 to 0.01712 |
| Vehicle | 0.67%; 0.00288 to 0.00521 | 0.43%; 0.00132 to 0.00273 |
| Territory | 0.12%; 0.00039 to 0.00112 | 0.35%; 0.00101 to 0.00215 |

The final severity-matched cohort retained 134,142 of 135,966 policies (98.66%), but only 5,062 of 6,886 policies with positive recorded claim counts (73.51%). Retention of positive policies ranged from 85.2% for drivers under 25 to 64.3% for those aged 65+, and was 64.7% for bonus-malus scores at or below 50 versus 92.8% above 100. These are observed selection differences, not severity or rate relativities. Cohorts overlap and change in both training and testing; raw deviances and the difference between cohort gains do not isolate a selection effect. The joint gain cannot identify age apart from bonus-malus, establish causation, make missing losses representative, or validate time/geographic generalisation.

## Overlay actuarial judgement without refitting

Copy `judgement_template.csv` to a local file and fill it in Excel or a text editor. Preserve the header order and save as CSV UTF-8. Use an existing region code from the baseline or `ALL`. A `trend` input is a proportion (e.g. `0.05` for +5%), with no complement. `credibility` is a model weight in `[0,1]`; give a nonnegative complement with the exact unit `source_amount_per_exposure`. Credibility acts after trend. No automatic double application: an `ALL` and region override cannot both be approved for the same parameter. Expired or not-yet-effective approved entries and future evidence fail validation. Give a rationale and supporting evidence; use `pricing_actuary`, `reviewing_actuary` or `portfolio_actuary`, not an individual name, and one of `approved`, `proposed` or `rejected`. Only approved entries take effect; a blank template produces the no-override bridge.

```powershell
.\.venv\Scripts\python.exe -m general_insurance.retail scenario --baseline-dir .\runs\retail-baseline --assumptions .\my-judgement.csv --valuation 2026-12-15 --cutoff 2026-12-15 --output-dir .\runs\retail-scenario
```

Use the scenario dates that match the review. The public claim files do not supply valuation dates; the scenario date is not evidence of fitted historical trend. `judgement_review.csv` records decisions; `judgement_bridge.csv` shows the trend and credibility impact, residual and portfolio-weighted result on the same holdout cohort. Local judgement evidence should not contain personal or insurer-confidential records. The checksums detect accidental changes; they are not signatures or access controls.

Run logic tests with `python -m unittest discover -s tests -p "test_retail*.py"`. The unit cases do not substitute for running the pinned source benchmark.

## Published-model reproduction

The [Noll frequency replication guide](../research/retail-noll-frequency-reproduction.md) uses the historical paper split and scale. It is separate from this workflow’s held-out audit and from Kaggle.

For an independent real chronological count holdout, see [European motor No Card frequency](retail-european-motor-time.md). Its three calendar cohorts are separate from all French results.
