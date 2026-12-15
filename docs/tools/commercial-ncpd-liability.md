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

## Where the A$80.42m shortfall sits

The same command now also writes `shortfall_bridge.csv` and
`result.json → retrospective_diagnostics`. This is **post-score attribution on
already inspected data**, not another holdout. Neither the original forecasts
nor the set of scored cells changes. Positive dollar gaps indicate
underprediction (the opposite sign convention to percentage bias above).

The three largest gaps in **both years** were in the A$10m-or-more limit band:
personal and household goods retailing, motor vehicle retailing and services,
and accommodation, cafés and restaurants. Together these six cells contributed
+A$92.53m; the other 83 cells offset A$12.11m. This concentration was found
after looking at the outcomes. Do not remove these groups or fit a surcharge
to them.

| Contribution to actual less credibility prediction (A$m) | 2020 | 2021 | Combined |
|---|---:|---:|---:|
| Selecting historical groups that also have supported test observations | −2.61 | −1.60 | −4.21 |
| Changing the relative weights of these groups | +7.82 | +17.74 | +25.56 |
| Within-group change in paid costs | +11.79 | +13.22 | +25.01 |
| Within-group change in case-estimate movements | +28.55 | +30.75 | +59.30 |
| Insufficient fitting support: actual less pooled | +1.44 | +0.51 | +1.94 |
| No fitting history: actual less pooled | 0.00 | −11.58 | −11.58 |
| Subtract the uplift already included in credibility predictions | −2.61 | −13.00 | −15.60 |
| **Total** | **+44.38** | **+36.04** | **+80.42** |

Totals use unrounded values. The bridge checks each cell, each year and
the combined total against the original predictions and observed gross
incurred. It separates payments from revisions to outstanding claims, **not**
inflation from changing case practice, severity, frequency or mix within
a published group. APRA's [definitions of incurred and
payments](https://www.apra.gov.au/national-claims-and-policies-database-ncpd-explanatory-notes)
exclude IBNR and IBNER from the measure.

### Reproduce the calculation

For each test year, let **S** be the groups observed that year qualifying
for a segment prediction under the unchanged fitting rules. For a test cell
in **S**, use its current weighted exposure **w**, historical pooled rate
**b**, historical rate restricted to **S** (**s**, weighted by historical
exposure), and the raw historical rate of its own group **h**. All three
rates use fitting years only. The set **S** is retrospective; it cannot be used
as an inception feature.

1. Start with the pooled dollar prediction. Add `w × (s − b)` for the
   historical support change and `w × (h − s)` for the mix change. This
   standardises historical costs to the observed test exposures.
2. Add current paid less `w × historical paid per risk`, and the corresponding
   difference for case movement (incurred minus paid). If a payment is
   missing on either side, keep the **full** incurred difference in
   `within_unsplit_aud` rather than treating missing payments as zero.
3. For cells outside **S**, use actual incurred less the pooled prediction
   only. Distinguish a group that failed support thresholds from one
   completely absent in the fit. Finally add pooled less credibility
   prediction to express the shortfall relative to the challenger.

The two views below are **cuts of the same data**, not further contributions.

- **Selection:** `eligible_policy_by_year_and_limit` compares named, eligible
  policy exposures and earned premiums before conditioning on a matching
  claims cell. In 2020 none of 152,908 eligible weighted risks in the
  A$0–5m band matched. In 2021 158,118 of 163,357 matched. Missing claims
  are not zero; the impact of nonpublication on loss costs is unidentified.
  [APRA warns that masking can differ between datasets](https://www.apra.gov.au/news-and-publications/national-claims-and-policies-database-statistics).
- **Count reliability:** `shortfall → paired_all → by_new_report_count_status`
  shows +A$87.78m across 12 cells where the new-report count fails the
  event-year check, +A$6.17m across 47 cells with a positive usable count,
  and −A$13.53m across 30 cells with zero visible new reports. All six largest
  contributors above are in the first bucket. The flag identifies where
  a frequency/severity interpretation is unsafe, not the reason for the gap.

**Decision:** keep the challenger unpromoted. A genuinely new test at this
maturity needs the 2022 underwriting cohort through reporting year 2025,
not in the pinned December 2024 release. Freeze the forecast rule before
examining those outcomes, preserve the input vintage, and check historical
revisions separately. A fresh aggregate cohort still would not validate
individual policy rates.

For an independent observed-age check on these fixed test cells, run the [public liability maturity audit](ncpd-liability-maturity.md). It keeps the original risk exposure and separates additional paid and case movement without fitting a model.
