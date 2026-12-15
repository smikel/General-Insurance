# Can earlier paid-cash calibration fix aggregate bias?

A residual GBM improved row-level WAPE on the prior malpractice exercise but still materially underpredicted total cash. Do **not** fit that error away on the same final diagonal. This check uses the CAS December 2025 **other liability, occurrence** line, not previously scored in this repository; the calendar and some insurers may overlap the earlier lines.

## Protocol fixed before opening the 2008 outcomes

- Use the existing anchored [paid chain ladder and current-paid residual GBM](reserving-lagged-paid-gbm.md), the same eligibility/ages 1–6 and signed next-calendar cash. Do not add case estimates, premium, reserves, the recent-link feature or any automatic clipping. The archived early valuation folds are chronological masks, not verified as-filed reconstructions.
- Select the existing compact/shallow GBM recipe using current-paid performance on the 2004→05, 2005→06 and 2006→07 checks only. Build each model's three annual actual-net-paid / predicted-net-paid ratios on exactly the same earlier matched origins, require a positive numerator/denominator and at least 90% absolute-cash support in each. Freeze the **median** of the three ratios per method. No malpractice outcomes, target-period mix adjustment, or 2008 values enter the factors.
- Apply each frozen factor to every forecast of that model on the identical 2007→08 holdout. A positive factor preserves zeros and the signs of forecasts and recoveries; the observed labels are never altered. Compare four versions (raw and calibrated for each model). A local screen requires at least 2 percentage points less absolute aggregate signed bias, no more than 0.5 points worse WAPE, and at least 90% matched absolute cash. Bias and WAPE both use the sum of absolute actual paid as denominator. Resample fixed paired forecasts by insurer for conditional sensitivity, and remove the largest actual-cash insurer only after scoring as a concentration check. Calculate age-band metrics with the same fixed factors; no re-fit by subgroup.

## Windows run

```powershell
py -3.12 -m pip install -r .\general_insurance\retail\requirements.txt
py -3.12 -m general_insurance.reserving.paid_aggregate_calibration
```

Switch to an unmodified local download with `--input .\data\othliab_pos_98-07.csv`. Open **REPORT.md** plus **factor_history.csv** for the dated actual/expected bridge, **bias_bridge.csv** for paired uncertainty, and **fixed_holdout.csv** for age and concentration diagnostics. **run_manifest.json** records hashes and model/valuation settings. Only aggregate outputs are stored in the immutable run; no raw records or identifiers are redistributed.

## Real result: held-out 2008 other-liability paid cash

The study matched **1,253 of 1,277** observed origins (220 insurer groups, **98.64%** of absolute eligible paid cash). Matched net paid was **928,857**, with an absolute-cash denominator of **954,775**, in native source units. The prior-year ratio ranges were 0.921–1.103 for CL and 0.982–1.210 for GBM. The respective frozen median factors were **1.00414** and **1.06381**.

| Same 2008 cohort | Net forecast | Signed aggregate bias | WAPE |
|---|---:|---:|---:|
| Chain ladder | 934,090.8 | +0.55% | 43.45% |
| Calibrated chain ladder | 937,959.7 | +0.95% | 43.56% |
| Current-paid GBM | 889,034.0 | −4.17% | 39.95% |
| Calibrated current-paid GBM | 945,766.3 | +1.77% | 41.32% |

**Do not auto-apply the calibration.** It reduced the GBM's absolute aggregate bias by **2.40 points** but added **1.37 points** to WAPE, above the predeclared 0.5-point ceiling. Conditional insurer-cluster ranges were −6.37 to +5.91 points for the absolute-bias gain and +0.26 to +2.16 points for the WAPE cost; this does not show stable improvement on both scales. When the largest insurer is omitted without recalibration, GBM bias still improves from −8.08% to −2.50%, while WAPE worsens from 53.99% to 55.05%. CL's portfolio correction worsened both full-cohort measures. All 26 negative actual increments were retained and each method's forecast sign counts were unchanged. No method or portfolio factor was picked from the malpractice 2008 result.

The [CAS public Schedule P research files](https://www.casact.org/publications-research/research/research-resources/loss-reserving-data-pulled-naic-schedule-p) were accessed as compiled for CAS by S&P Global Market Intelligence. The source is selected and retrospective; its historical lower-triangle records do not establish that all underlying files were available at each historical pseudo-cutoff. [ASOP 20](https://www.actuarialstandardsboard.org/asops/asop-no-20-analysis-of-property-casualty-cash-flows-including-discounting/) motivates monitoring both direction and materiality of cash-flow bias; this experiment is not a statutory estimate or a reproduction of that practice standard.
