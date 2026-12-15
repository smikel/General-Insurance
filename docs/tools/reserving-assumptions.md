# Recommend annual paid-development assumptions

Run a small, auditable selector rather than picking whichever historical window produces the smallest reserve:

```powershell
py -m general_insurance.reserving_assumptions --out .\runs\reserving
```

Optional offline input: `--input .\comauto_pos_98-07.csv` using the unchanged [official pinned CAS file](https://www.casact.org/sites/default/files/2026-03/comauto_pos_98-07.csv). No third-party packages. The existing reserving baseline and separate judgement runs are unchanged. This output is a research recommendation; it does not apply an override.

## What it does

1. At each annual decision date, use only visible accident/development cells of the pinned net US commercial-auto triangle. For each age, benchmark a weighted closing paid / weighted opening paid link ratio. Eligible links have positive opening paid and a positive resulting pooled factor; actual reductions in paid are retained, and a factor below one is not clipped. An age requires at least three eligible closing-calendar dates. Record excluded denominators, dates, effective number of volume weights, weighted numerator and denominator.
2. Compare four **fixed** assumption rules for the whole line: full history; latest five or latest three eligible closing diagonals; or an exponential calendar-year half-life of three. The last three/five are a cap on eligible dates, not a fabricated fixed size at sparse ages. For exponential weighting a date three years older receives half the time weight, in addition to natural opening-volume weighting.
3. Pick, if justified, a single rule using **next-year paid cash**. A prior pseudo-valuation qualifies only if issued earlier and its cash outcome has matured by the current decision. With common origin/entity/target rows require at least three supported earlier dates, at least 30 matched entities and at least 90% of the full-history forecast cohort by both rows and absolute actual cash. Require average WAPE improvement at least one percentage point, a strict majority of earlier-year wins, and no past-fold absolute signed bias ratio deterioration greater than two percentage points. These are disclosed first-pass controls, not published actuarial constants. Treat alternatives within 0.25 WAPE points as near ties and prefer the simpler/longer-window order. Defaults retain full history when evidence is insufficient or immaterial, and leave unsupported individual lags unestimated.
4. Score all candidates after selection on the same held-out cash outcomes. Provide maturity buckets ages 1–2, 3–4 and 5–6 with paid WAPE and signed bias. Age-7 future paid cash is secondary, never used to choose, and omitted where required ages or cash outcomes lack support. Repeated entities and overlapping years are not independent replications. This is a retrospective published panel, not a claim of true historical information availability, uncertainty calibration, actual ultimate or a Kaggle result.

Check `recommendation.csv`, `selection_evidence.csv`, `matched_scorecard.csv` and `recommended_factors.csv`. Candidate numerators, denominators, windows and rejected links remain in `candidate_factors.csv`. The output is immutable; analysts can reproduce a selected rule and still use the existing governed baseline/selection workflow for approved overrides.

## Real benchmark result

The first three dates defaulted because 0, 1 or 2 past eligible benchmark dates had matured. At the 2007 decision the next-year evidence had three past dates, but the best average gain was only **0.43 percentage points**, versus the prespecified one-point materiality gate; no rule recommendation was issued and full history remained the anchor. The same 658 2007→2008 paid outcomes across 122 entities give:

| Candidate | 2004–2006 mean inner WAPE gain vs full history | 2007→08 matched WAPE | 2007→08 signed bias / absolute actual |
|---|---:|---:|---:|
| Full history | 0 | 22.83% | −7.18% |
| Latest five | +0.25 pp | 22.29% | −4.64% |
| Half-life three | +0.43 pp | 22.11% | −5.03% |
| Latest three | −0.28 pp | 22.94% | −2.51% |

The half-life rule was better in all three *inner* cutoffs, but too small to switch under the declared decision rule. The later comparison is not an input to the selector. The seed panel had already been used for other reserving experiments, so validate the policy on an independent period/line before relying on it. Earliest cutoffs lacked enough age-6→7 history, even though earlier next-year ages were scoreable.

## Research and separately reproducible benchmarks

- [Mack, 1993](https://www.casact.org/sites/default/files/database/astin_vol23no2_213.pdf) motivates the volume-weighted age-to-age anchor and its assumptions; [Friedland, 2010](https://www.casact.org/sites/default/files/database/studynotes_friedland_estimating.pdf) provides practitioner factor-selection and worked calculation examples. These are replication checks, not rankings against an unseen portfolio.
- [Nomura and Matsumori, 2024](https://doi.org/10.1007/s42081-024-00257-y), §5, compares accident- and calendar-year dynamic factors on 1988–97 US private-passenger and commercial auto, GRCODE 1767. Both exact earlier CAS data files were downloaded and checked: [private auto](https://www.casact.org/sites/default/files/2021-04/ppauto_pos.csv), SHA `d8d06ffbeaba7e6ce896a70417ef58fbc9840b71caffcbe488fb58fa59536ec9`; [commercial auto](https://www.casact.org/sites/default/files/2021-04/comauto_pos.csv), SHA `568a16c666d82e1871658e31ba0280257b846a313c050c6f7eaaaf2d3c009e0b`. Each has the named 100-cell paid triangle; paper Tables 4–7 give published inputs, Tables 8–13 example outputs (1997 mask, age-10 finite maturity, dynamic factors at ages 1–6). Use to reproduce their exercise before attempting an external comparison, not as a universal result. The 1998–2007 selectors run on a different cohort/vintage. The [updated private-auto alternative](https://www.casact.org/sites/default/files/2026-03/ppauto_pos98-07%20%281%29.csv), SHA `6e838f1e44c67218133ef1c8e28ca2b34b9f21ba4ee94de408c412638f798d96`, was also downloaded; its 143 entities are a useful candidate independent line, but account for same-company and same-calendar overlap before calling validation independent.
- [Gisler and Wüthrich, 2008](https://doi.org/10.2143/AST.38.2.2033354), Appendix A and §8, publish six confidentiality-scaled contractors-all-risks business-unit cumulative trapezoids and selected credibility factors. Use the published numbers as a deterministic verification fixture for future shrinkage (not as held-out evidence). Use pre-cutoff same-basis comparable peers, leave the target unit out of the prior, fit or predeclare credibility strength, and expose the separate own/peer weights. Do not release new shrinkage results based on this pilot alone.
- [Taylor and Xu, 2017](https://doi.org/10.66573/001c.127635), Appendix A, publishes selected payment, report-count and derived closure training triangles. The source count database was supplied privately, and count training tables do not contain post-1997 truth. Their paid test outcomes use the historical CAS workers-comp lower triangle. [The official earlier WC CSV](https://www.casact.org/sites/default/files/2021-04/wkcomp_pos.csv), SHA `4c2e23e3dd0edb2a1f3b3434252fa7f19c7bf62c862575c9b0bb87c3ff8606f2`, was inspected: only four of the published nine codes match that file (671, 1538, 1767 and 38733), and the first three AY1988 paid increments for 1767 reconcile to their Appendix A.1.5. To claim reproduction, reconcile the full inputs, use their stated model, cut date and error definition, and do not fill unavailable benchmark portfolios. [The APRA count pilot](ncpd-count-reserving.md) uses a separate source and reporting-period proxy, not the same benchmark.
- [Meyers and Shi](https://www.casact.org/sites/default/files/database/forum_11sumforum_meyers-shi.pdf) motivates forecast-holdout calibration checks with the original public CAS lower triangles. [Taylor and McGuire, 2009](https://doi.org/10.66573/001c.142039) motivates later dynamic parameter updating; their example is private insurer data and listed supplements are figures, so it does not substitute for a public holdout. [Creedon et al., 2025](https://doi.org/10.1017/S1357321725100275) explains inflation diagnosis. Reconcile a persistent movement across calendar diagonals, accident cohorts, and ages with operational experience (claims handling, reporting changes, inflation) before changing rules. Calendar = accident year + age − 1, so all three unrestricted trends cannot be identified separately by triangle data. Where possible use dated external inputs, restrained models and fixed perturbation scenarios. The selector does not retrospectively remove outliers, fit calendar effects or assert a causal driver.

These data files are research inputs, not redistributed in the repo. Forecast skill and any selection gate are tested using matching methods, dates, exposure and actual cash; do not convert research study outcomes into leaderboard claims or unreviewed production assumptions.

## Review and select individual development links

The separate CLI below is for an actuary to review the research recommendation, replace specific age-to-age links and measure the effect. It does not change the assumption selector, CL/BF/PCE scorecards, or the legacy ELR/tail workflow.

```powershell
py -m general_insurance.reserving_assumptions.selection --input .\comauto_pos_98-07.csv --out .\runs\reserving
```

Omit `--input` to download the pinned source. `--cutoff` accepts 2004–2007 (default 2007). Open `REPORT.md`, `factor_review.csv` and `research_evidence.csv` in the printed run folder. The factor file gives the calculated estimate, closing periods included, weighted numerator and denominator, and why any unsupported link was excluded. The tool uses the exact research rule at the cutoff as its source indication (full history when its improvement checks do not warrant switching).

1. Copy `link_judgement_template.csv` outside the immutable run. Preserve its header, then add one line per factor choice. Use an exact numeric `entity` (GRCODE) or `*` to apply the same level to every eligible entity at that opening age. `opening_age=2` means age 2→3. Use a level such as `1.34`, **not** `34` or `34%`. A positive factor below one can imply signed cash decreases and is not clipped.
2. Paste the exact `factor_set_sha256` from that run's `factor_review.csv` or manifest. Supply a non-personal decision ID, reason, evidence reference, reviewer role and dates. The effective date must equal the selected valuation year end. The evidence date must be on or before the decision date, which must be on or before that cutoff. Accepted entries need an evidence reference; expired, overlapping, stale-fingerprint and unsupported scopes fail. Use a reviewer role such as `actuary` or `reviewer` rather than a name.
3. An entry marked `proposed` is saved but has no effect. `accepted` records a local role-based attestation; it is not an authenticated identity, proof that the historical approval took place, or regulatory sign-off. Keep the review records local.

```powershell
py -m general_insurance.reserving_assumptions.selection --input .\comauto_pos_98-07.csv --out .\runs\reserving --judgements .\review-local.csv
```

Each run is immutable and reconciles on identical eligible origin rows. `origin_bridge.csv` shows opening paid, original and selected projected paid balances, cash through the applicable horizon and the difference. For multiple chosen links, `link_impact.csv` attributes effects in ascending age order; an interaction belongs to the later step. The portfolio bridge adds each target separately; next year's cash is part of age-7 future cash and must not be added to it. No fresh fit, unsupported-origin promotion, future scoring, BF prior, post-age-7 tail, discounting or implied production reserve. Rerun without the judgement file to recover the unchanged indication; rerun with an edited copy to produce a new immutable pack.

**Reproduced example on the pinned CAS commercial-auto file.** This is a retrospective sensitivity, not a historical approval. For GRCODE 1767 at 2007-12-31, select 1.34 instead of 1.3012778512 for age 2→3 and 1.17 instead of 1.1468999858 for age 3→4; a proposed age 4→5 change remains unapplied. The 659 matched next-year origin rows (2 affected) moved from 863,659.87 to 872,407.56, an unrounded impact of +8,747.70 when displayed to cents. The 648 matched age-7 origin rows (3 affected) moved from 1,994,905.11 to 2,021,088.85, an impact of +26,183.74. Figures are in source monetary units (USD, input scale not verified). The example measures the sensitivity of a published triangle, not whether the human selection is more accurate. Amounts are calculated before display rounding.

To independently check the real-source selection, set `GI_RESERVING_REAL_CSV` to the unchanged CSV and run `py -m unittest discover -s tests -p "test_reserving_factor_selection.py"`.

For a separate two-line external replication, see [the reserved holdout check](reserving-external.md). Its negative readout shows where the frozen rule did not transfer.
