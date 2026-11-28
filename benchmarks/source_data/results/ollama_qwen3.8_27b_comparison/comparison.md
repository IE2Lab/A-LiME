# Cycling extraction comparison

Evaluation papers: 10.1038_s41467-026-76953-y, 10.1038_s41467-026-77667-x

| Route | Matched / reference | Panel recall | Exact-property precision | Strict accuracy | Grid MAPE |
|---|---:|---:|---:|---:|---:|
| whole | 13/20 | 100.0% | 14.3% | 13.9% | 2.8% |
| panel | 12/20 | 87.5% | 62.5% | 38.5% | 0.6% |
| calibrated | 12/20 | 87.5% | 68.8% | 44.0% | 0.5% |

Density comparison on 6 reference curves with unambiguous pairings and single-valued data in every route.

| Route | Up to 6 points | Up to 24 points | All available points |
|---|---:|---:|---:|
| whole | 8.38% | 8.38% | 8.38% |
| panel | 2.07% | 1.71% | 1.71% |
| calibrated | 2.07% | 1.53% | 1.53% |

## whole

- papers: 2, figures with ground truth: 3 (predicted for 3), panels: 8 (6 with ≥1 matched curve)
- curves: 20 ground truth, 21 predicted in those panels, 13 matched
- detection (matched, i.e. found and plausibly read): recall 65%, precision 62%, F1 63%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 5, FP 16, FN 15 → precision 24%, recall 25%, F1 24%, accuracy 14% (correct ÷ ground truth ∪ predicted); 38% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 0; non-cycling series ignored: 29
- misses by cause: figure not predicted 0, panel not predicted 0, dual axis collapsed 0, rejected implausible 3, no prediction of that kind 4
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Areal capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Capacity | 3 | 0 | 0 | 0 | 3 | – | 0.0% | 0.0% |
| Capacity retention | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Charge capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Coulombic efficiency | 7 | 9 | 3 | 6 | 4 | 33.3% | 42.9% | 37.5% |
| Discharge capacity | 1 | 7 | 0 | 7 | 1 | 0.0% | 0.0% | 0.0% |
| Specific capacity | 9 | 5 | 0 | 5 | 9 | 0.0% | 0.0% | 0.0% |
| Volumetric capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 20 | 21 | 3 | 18 | 17 | 14.3% | 15.0% | 14.6% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 20 | 21 | 13 | 5 | 24% | 25% | 24% | 14% |
| capacity | 13 | 12 | 8 | 2 | 17% | 15% | 16% | 9% |
| efficiency | 7 | 9 | 5 | 3 | 33% | 43% | 38% | 23% |
| retention | 0 | 0 | 0 | 0 | – | – | – | – |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 13 | 6.3% | 46% | 69% | 0.053 | 11.9% | 0.2% | 15.4 | 100% | 85% | 3 |
| capacity | 8 | 10.1% | 38% | 50% | 0.079 | 10.1% | 0.5% | 14.2 | 100% | 88% | 4 |
| efficiency | 5 | 0.2% | 60% | 100% | 0.016 | 15.2% | 0.1% | 15.4 | 100% | 80% | 3 |
| retention | 0 | – | – | – | – | – | – | – | – | – | – |

### Full-curve fidelity

Panel recall 100%. Fixed-grid scores available for 13 matches (13 with reviewed plot limits). 0 unscorable. 0 pairings flagged for review.

| Point budget | Median points used | Median grid coverage | Median grid MAPE |
|---|---:|---:|---:|
| 6 | 3.0 | 100% | 2.8% |
| 24 | 3.0 | 100% | 2.8% |
| all | 3.0 | 100% | 2.8% |

Median absolute errors in reference units. Parentheses give contributing curves.

| Unit | Grid | First | Last | Abrupt transitions | Near zero |
|---|---:|---:|---:|---:|
| mahg-1 | 44.534 (8) | 124.823 (6) | 2.650 (6) | 74.826 (8) | – (0) |
| % | 0.330 (5) | 12.970 (5) | 0.140 (5) | 2.905 (5) | – (0) |

## panel

- papers: 2, figures with ground truth: 3 (predicted for 3), panels: 8 (6 with ≥1 matched curve)
- curves: 20 ground truth, 16 predicted in those panels, 12 matched
- detection (matched, i.e. found and plausibly read): recall 60%, precision 75%, F1 67%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 10, FP 6, FN 10 → precision 62%, recall 50%, F1 56%, accuracy 38% (correct ÷ ground truth ∪ predicted); 83% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 0; non-cycling series ignored: 6
- misses by cause: figure not predicted 0, panel not predicted 2, dual axis collapsed 0, rejected implausible 0, no prediction of that kind 6
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Areal capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Capacity | 3 | 0 | 0 | 0 | 3 | – | 0.0% | 0.0% |
| Capacity retention | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Charge capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Coulombic efficiency | 7 | 5 | 4 | 1 | 3 | 80.0% | 57.1% | 66.7% |
| Discharge capacity | 1 | 1 | 0 | 1 | 1 | 0.0% | 0.0% | 0.0% |
| Specific capacity | 9 | 10 | 6 | 4 | 3 | 60.0% | 66.7% | 63.2% |
| Volumetric capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 20 | 16 | 10 | 6 | 10 | 62.5% | 50.0% | 55.6% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 20 | 16 | 12 | 10 | 62% | 50% | 56% | 38% |
| capacity | 13 | 11 | 7 | 6 | 55% | 46% | 50% | 33% |
| efficiency | 7 | 5 | 5 | 4 | 80% | 57% | 67% | 50% |
| retention | 0 | 0 | 0 | 0 | – | – | – | – |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 12 | 1.3% | 83% | 100% | 0.051 | 4.2% | 0.4% | 7.2 | 100% | 50% | 6 |
| capacity | 7 | 0.7% | 86% | 100% | 0.009 | 1.5% | 0.4% | 8.4 | 100% | 86% | 8 |
| efficiency | 5 | 1.7% | 80% | 100% | 0.086 | 6.0% | 0.4% | 6.0 | 100% | 0% | 5 |
| retention | 0 | – | – | – | – | – | – | – | – | – | – |

### Full-curve fidelity

Panel recall 88%. Fixed-grid scores available for 12 matches (12 with reviewed plot limits). 0 unscorable. 2 pairings flagged for review.

| Point budget | Median points used | Median grid coverage | Median grid MAPE |
|---|---:|---:|---:|
| 6 | 5.5 | 100% | 1.3% |
| 24 | 5.5 | 100% | 0.6% |
| all | 5.5 | 100% | 0.6% |

Median absolute errors in reference units. Parentheses give contributing curves.

| Unit | Grid | First | Last | Abrupt transitions | Near zero |
|---|---:|---:|---:|---:|
| mahg-1 | 6.343 (7) | 2.900 (7) | 0.750 (7) | 17.838 (7) | – (0) |
| % | 0.359 (5) | 7.950 (4) | 0.440 (5) | 2.038 (5) | – (0) |

## calibrated

- papers: 2, figures with ground truth: 3 (predicted for 3), panels: 8 (6 with ≥1 matched curve)
- curves: 20 ground truth, 16 predicted in those panels, 12 matched
- detection (matched, i.e. found and plausibly read): recall 60%, precision 75%, F1 67%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 11, FP 5, FN 9 → precision 69%, recall 55%, F1 61%, accuracy 44% (correct ÷ ground truth ∪ predicted); 92% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 0; non-cycling series ignored: 6
- misses by cause: figure not predicted 0, panel not predicted 2, dual axis collapsed 0, rejected implausible 0, no prediction of that kind 6
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Areal capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Capacity | 3 | 0 | 0 | 0 | 3 | – | 0.0% | 0.0% |
| Capacity retention | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Charge capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Coulombic efficiency | 7 | 5 | 5 | 0 | 2 | 100.0% | 71.4% | 83.3% |
| Discharge capacity | 1 | 1 | 0 | 1 | 1 | 0.0% | 0.0% | 0.0% |
| Specific capacity | 9 | 10 | 6 | 4 | 3 | 60.0% | 66.7% | 63.2% |
| Volumetric capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 20 | 16 | 11 | 5 | 9 | 68.8% | 55.0% | 61.1% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 20 | 16 | 12 | 11 | 69% | 55% | 61% | 44% |
| capacity | 13 | 11 | 7 | 6 | 55% | 46% | 50% | 33% |
| efficiency | 7 | 5 | 5 | 5 | 100% | 71% | 83% | 71% |
| retention | 0 | 0 | 0 | 0 | – | – | – | – |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 12 | 0.6% | 92% | 100% | 0.030 | 4.3% | 0.3% | 7.0 | 100% | 50% | 7 |
| capacity | 7 | 0.7% | 86% | 100% | 0.009 | 1.5% | 0.4% | 8.4 | 100% | 86% | 8 |
| efficiency | 5 | 0.5% | 100% | 100% | 0.046 | 6.2% | 0.2% | 6.3 | 100% | 0% | 5 |
| retention | 0 | – | – | – | – | – | – | – | – | – | – |

### Full-curve fidelity

Panel recall 88%. Fixed-grid scores available for 12 matches (12 with reviewed plot limits). 0 unscorable. 2 pairings flagged for review.

| Point budget | Median points used | Median grid coverage | Median grid MAPE |
|---|---:|---:|---:|
| 6 | 6.0 | 100% | 1.2% |
| 24 | 7.0 | 100% | 0.5% |
| all | 7.0 | 100% | 0.5% |

Median absolute errors in reference units. Parentheses give contributing curves.

| Unit | Grid | First | Last | Abrupt transitions | Near zero |
|---|---:|---:|---:|---:|
| mahg-1 | 6.343 (7) | 2.900 (7) | 0.750 (7) | 17.838 (7) | – (0) |
| % | 0.171 (5) | 5.830 (3) | 0.240 (4) | 2.038 (5) | – (0) |
