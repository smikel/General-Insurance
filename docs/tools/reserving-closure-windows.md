# Review count and cash-per-closure assumptions separately

## Frozen comparison protocol

This research workflow adapts the one-period [PPCF cash calculation](reserving.md) to signed net closure movements, not the paper's operational-time GLM or bootstrap. The target is next-calendar-year incremental paid cash for accident years already open at the valuation. It is not an ultimate, production rule or a reproduction of published rankings.

- **Source and population.** Use the original [Taylor & Xu Appendix A](https://doi.org/10.66573/001c.127635) (actual 1988–97 US workers’ compensation training observations) and the original [CAS/Meyers–Shi WC CSV](https://www.casact.org/sites/default/files/2021-04/wkcomp_pos.csv). The CAS extract must have the pinned bytes and each of the 55 visible paid increments must equal Appendix A.1, by code, accident year and age. Eligible codes are the publicly documented same-file overlap 671, 1538, 1767 and 38733; a mismatch stops the run. No reported counts, finalisations or paid endpoints are inferred for the other five portfolios. Each public paper count is a signed development-period flow; finalisations are derived from the change in reported less unclosed, and may include corrections/reopenings. Paid net losses include allocated adjustment expenses; their ratio to net finalisations is cash intensity, not claim severity at closure.
- **Valuations.** Fit at end-1994, 1995 and 1996, each using only the historical cells then visible. Use the 1995, 1996 and 1997 diagonals for rule selection. Hold end-1997 predictions fixed before joining 1998 cash. Report matched ages 1–4 opening / ages 2–5 payment, plus coverage of all observed paired 1998 cash at other available ages. Age 4→5 has three possible fitting observations by the first valuation. No model selects ages, insurers, outcome years or source cells from the 1998 scores. 1998 actual counts are not public in the appendix and are never filled from forecasts.
- **Assumptions.** Paid chain ladder is the full-history volume-weighted paid-to-paid link. PPCF predicts opening cumulative finalisations × (closing/opening closure link − 1), then multiplies by fitted net paid per net finalisation for the payment age. Count-link and cash-intensity windows are independently full history or the latest three *calendar* years (as-at year and prior two). Fit separate curves by insurer; require ≥3 positive starting balances for links and ≥3 positive closure cells and positive aggregate closure volume for a cash rate. Signed cash, negative or zero closure flows and aggregate links below one are retained; no imputed counts, clipping or row substitutions. An unsupported assumption remains unestimated.
- **Selection.** For the closure window score predicted net finalisations versus actual net finalisations, using absolute movements as denominator. For the cash-intensity window multiply each fitted rate by *observed* net closures only in the three inner scoring folds, isolating the conditional cash error from the count forecast. This conditional score is not a deployable forecast and never sees the 1998 cash. Recent replaces full for each component only if its mean matched WAPE improves by at least 1 percentage point, it wins at least 2 of 3 folds, and every fold matches at least 90% of eligible rows and relevant absolute outcomes (closures or cash). Failed support or ties keep full. Earlier evidence can choose the window, not the most favourable final test.
- **Final test.** Compare paid CL, fixed full/full PPCF and the selected PPCF on identical real cash outcomes, scoring aggregate signed bias / absolute cash and WAPE overall and at each opening age. A distinct recency candidate is supported on this benchmark only if 1998 WAPE is ≥1 point lower than *both* controls, with ≥90% matching by rows and absolute in-scope cash and no >2-point deterioration in absolute portfolio bias against either. Score without each insurer as a sensitivity, not a second fit. With four selected research portfolios, neither a pass nor failure generalises. Figures are nominal US dollars in thousands.

## Run the benchmark

From the repository root, no additional dependencies are required:

```powershell
py -3.12 -m general_insurance.reserving.ppcf_windows
```

If publisher downloads are unavailable, save the [unchanged HTML page](https://variancejournal.org/article/127635-an-empirical-investigation-of-the-value-of-claim-closure-count-information-to-loss-reserving) and [original CAS CSV](https://www.casact.org/sites/default/files/2021-04/wkcomp_pos.csv). Do not re-save the CSV in Excel or substitute the newer 1998–2007 CAS file.

```powershell
py -3.12 -m general_insurance.reserving.ppcf_windows --paper-html .\data\paper.html --cas-csv .\data\wkcomp_pos.csv
```

Open `runs/reserving/wc-ppcf-windows/REPORT.md`. The audit pack includes the exact source overlap; dated link and rate numerators/denominators; earlier origin-matched selection evidence; a fingerprinted, immutable cash forecast; and the held-out cash, scores by age, and leave-one-portfolio-out sensitivity. The forecast bridge attributes the selected-minus-fixed cash first to the closure window at fixed intensity, then to the intensity window at selected closure volume. The 1998 count bridge against actual closures cannot be calculated. This is not a fresh historical filing replay or projection of reserves beyond the test year. Data files remain local.

## Observed benchmark

The public article and CAS file agreed on all **220** overlapping paid cells. Three historical tests gave the recent count window only **0.10 percentage points** mean WAPE gain (2/3 wins), so full-history counts remained. Recent cash intensity improved the conditional cash score by **4.23 points** on average (3/3 wins), so the three-year window was chosen before opening 1998.

The held-out 1998 cash was **US$114.040m** across all 16 in-scope matched observations (75.07% of these four portfolios’ cash at all observable ages).

| Method | Forecast cash (US$m) | Signed bias | WAPE |
|---|---:|---:|---:|
| Paid chain ladder | 122.248 | +7.20% | 11.38% |
| Fixed full/full PPCF | 134.294 | +17.76% | 21.40% |
| Selected full/recent PPCF | 127.365 | +11.68% | 12.62% |

Opening age 1 improved from 13.05% CL WAPE to 3.40% selected PPCF; ages 2 and 3 favoured CL. The selected windows substantially improved fixed PPCF, but failed the whole-portfolio comparison against CL. Do not promote, retune or adopt an age-specific mix from that test. Appendix A does not reveal whether 1998 cash differences arose from finalisation operations, changes in net coverage, or cash amounts per claim.

Omitting the largest portfolio by held-out cash (78% of this cohort), without refitting, gives 10.22% CL, 13.29% fixed PPCF and 17.18% selected PPCF WAPE. The apparent improvement over fixed PPCF is sensitive to portfolio mix.
