# Wisconsin property: one paired 2011 check

The earlier [textbook check](commercial-property-benchmark.md) is unchanged. This
is a separate comparison using the original authors' two companion files for
[Frees, Lee and Yang (2016)](https://doi.org/10.3390/risks4010004). The models
and metric below are our own; this is not a reproduction of the paper's copula
estimates, plots, or assessment.

1. Download [data.RData](https://drive.google.com/file/d/1NiKookB452_-hpqYkyGddU6eA_iyOUlc/view?usp=sharing)
   and [dataout.RData](https://drive.google.com/file/d/17jBqXm_SXnW1NVeA2teprThygSE7ud0L/view?usp=sharing)
   from the [study author's source page](https://sites.google.com/a/wisc.edu/jed-frees/#h.lf91xe62gizk).
   Do not add the inputs or outputs to Git.
2. Use the repository's Python environment:

   ```powershell
   python -m pip install pyreadr==0.5.4
   python -m general_insurance.commercial.property_2011 --train .\data\data.RData --holdout .\data\dataout.RData --out .\runs\property-2011
   ```

The CLI pins and verifies both files. Failure to match them stops the run rather
than switching to the shorter textbook extract.

## Freeze before scoring 2011

- Train both models on exactly the authors' 2006–10 policy-years with positive
  buildings-and-contents cover. Score on the corresponding eligible 2011 records;
  no tuning or further fitting once scored. The model is fitted before the
  code opens the test file; standalone train/test paths require the exact pins.
- Predict annual nominal `ClaimBC` dollars (published buildings-and-contents
  claims, potentially including riders), with no assumed ground-up/net,
  catastrophe, or development conversion. Coverage is an insured-value proxy,
  not earned years or a verified occurrence limit. Confirmed author source
  reconciliation: positive coverage and `ClaimBC = FreqBC × yAvgBC`. Although
  the [dictionary](https://drive.google.com/file/d/1rHeHBnK-ZtGXh4FjuNkeMWL0R80kGc5g/view?usp=drive_link)
  calls the field logged, raw `CoverageBC × 1,000,000` matched the textbook USD
  field in 5,623 of 5,639 shared development policy-years (relative tolerance
  1e-7); the author paper reports its mean in millions. We use the original
  file's values directly and do not silently blend distinct releases.
- Control: historical loss dollars / summed insured value. Challenger: one cell
  per entity type × original deductible band (under $1,000; $1,000–4,999;
  $5,000+); inverse the recorded log deductible and restore whole dollars
  before grouping. Shrink toward the portfolio using an a priori constant
  equivalent to $1bn of insured value, and normalize fitted rates back to
  the training loss total. Unseen cells fall back to the portfolio rate.
  Do not use policy ID, premium, loss-derived ratings, future trends or test
  mix to estimate relativities. IDs only support duplicate checks and report
  the previously-observed vs first-observed cohort; not actual new business.
- Primary: same-row, insured-value-weighted Tweedie deviance on loss USD per
  $1m cover, power 1.5. Also require lower absolute aggregate bias to mark
  that the comparison is favorable on both 2011 measures. Report aggregate
  predicted, actual and A/E, without and with the largest policy-year (exclusion
  is a sensitivity, never the headline). Segment metrics require 20 rows and
  five positive claims rows, also in training for entity/deductible cells.
  Thin cells remain in portfolio scores.
- One retrospective year cannot establish prospective improvement. The file
  does not give test-time loss maturities or permit causal deductible rating,
  liability transfer, policy-by-policy premium-setting, or Kaggle claims.

`result.json` gives the paired results and source hashes; the three CSVs
cover eligibility, calibration groups and training factors. No policy rows
or IDs are exported.

## Verified run

On the first run of the frozen comparison, 1,095 of 1,098 2011 records had
positive buildings-and-contents coverage ($46.50bn). Actual loss was $22.33m.

| Same 2011 period | Predicted loss | Forecast bias | Weighted deviance |
|---|---:|---:|---:|
| Pooled historical rate | $21.52m | −3.63% | 78.250 |
| Credibility challenger | $21.66m | −2.96% | 75.413 |

That is 3.63% lower deviance. The challenger also remained closer in absolute
aggregate bias after omission of the biggest policy-year, accounting for 12.33%
of total loss. On this sensitivity the bias changed signs: +4.26% for pooled
and +1.46% for the challenger. The mixed experience between the earlier
textbook holdout and this one argues for another genuinely new context, not
retuning 2011 or treating this tool as underwriting guidance.
