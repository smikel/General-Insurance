# Australian public liability: compare historical cost indications

This uses the **December 2024 masked APRA National Claims and Policies Database**
rather than Wisconsin property. Download the **Policy Reports Masked December
2024** and **Claims Reports Masked December 2024** archives from [APRA’s
publication page](https://www.apra.gov.au/news-and-publications/national-claims-and-policies-database-statistics).
The tool pins both original downloads and loads one workbook from each. Inputs
and outputs stay local. Source: APRA, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/);
APRA does not endorse this analysis.

From the repository, after installing its requirements:

```powershell
python -m general_insurance.commercial.ncpd_liability --policy .\data\ncpd-policy.zip --claims .\data\ncpd-claims.zip --out .\runs\ncpd-liability
```

Use `test_cells.csv` to compare earned premium, cost and fitted indications per
weighted risk by industry group and the limit band. `fit_support.csv` explains
the differences from the pooled rate and where the tool uses the pooled rate
instead. `result.json` gives matched/unmatched counts, denominators, hashes and
paired scores. For named segments, the workflow refuses to fill a missing claim
record with zero or a missing claim count with zero.

## Basis, cohorts and judgment

- Scope is publicly named **PUB / PL** only: public liability underwritten by
  reporting Australian general insurers. It excludes other public/product
  liability, PI, Lloyd’s and separate facility reports. This does not validate
  individual liability pricing, PI or the
  [occurrence-layer engine](commercial.md).
- Match by policy underwriting year, product/line, named occupation/industry
  and named limit band, not report year alone. Policy geography is risk
  location, claim geography can be settlement jurisdiction; actual claim
  deductible also need not equal the policy’s representative deductible. We
  do not make those joins. See the [APRA explanatory notes](https://www.apra.gov.au/national-claims-and-policies-database-ncpd-explanatory-notes).
- Use reported periods UW +0 to +3 for each cohort. Require four reported
  periods on the **policy** side, numeric observed costs/premium/weighted
  risks, minimum 100 weighted risks and positive GEP. Visible claims can
  have fewer than four reporting-period rows; no row is imputed. An entire
  missing claim cell is not matched. Anonymous or unknown dimensions and
  suppressed amounts are excluded without allocating differences. A
  named match is still **visible reported data**, never a completeness
  assertion. Scope-compatible unresolved rows are a maximum diagnostic
  within the reporting windows, not a measure of omissions in specific cells.
- Denominator: sum of APRA’s period-weighted in-force risks, not number of
  policies or independently verified earned risk-years. Cumulative gross
  incurred is payments plus case-estimate changes, including signed changes,
  not ground-up cost, an ultimate estimate or a profitability calculation.
  Cost / earned premium is an observed ratio at the same vintage. Reported
  count and incurred per reported claim are shown only when claim count is
  available and positive entries agree with their event year. These are
  as-valued ratios, not final frequency or severity.
- Fixed before scoring: 2009–13 cohorts train, 2020–21 cohorts compare,
  avoiding reporting periods 2017–19. Baseline is pooled incurred per
  weighted risk. Challenger uses the same fit records but blends each named
  segment rate with the pooled level, using a 5,000-weighted-risk prior
  equivalent; a group needs three fit years, at least 1,000 weighted risks
  and nonnegative cumulative fit incurred. Test forecasts use observed
  exposure only as scale, not losses to fit. Score uses the same rows for
  both models: summed absolute **cell-dollar** errors ÷ summed weighted
  risks; also inspect signed overall bias. This is a retrospective temporal
  split within a single released vintage: late adjustments may already be
  included in older cells.
- Underwriting changes, masking, claim inflation, case development and mix
  can move the benchmark. Do not infer a causal limit/occupation effect or
  price recommendation. Judgment remains essential. For a genuine
  policy-level historical pricing check, the missing dependency is linked
  underwriting/exposure and claim transactions, known-at-inception features
  and an as-of maturity target (not the public disclosure or access to
  unmasked aggregates alone).

## Verified real run

| Underwriting cohort | Matched cells | Share of known eligible named weighted risks | Actual incurred | Pooled error / risk | Credibility error / risk | Credibility bias |
|---|---:|---:|---:|---:|---:|---:|
| 2020 | 43 | 77.9% | A$119.70m | A$132.79 | A$117.16 | −37.08% |
| 2021 | 46 | 98.3% | A$154.35m | A$137.28 | A$105.28 | −23.35% |
| Same 89 cells | 89 | not a market share | A$274.05m | A$135.45 | A$110.13 | −29.35% |

The challenger’s 18.7% lower absolute error per risk is not enough to recommend
it: it still indicates A$193.63m against A$274.05m recorded incurred (pooled
A$178.03m, −35.04%). In the publication windows the audit logged 8,696
potentially scope-compatible claim rows with unresolved underwriting year;
none was assigned to a particular cohort. Report denominator shares describe
only known named positively exposed policy cells, not total market coverage.
