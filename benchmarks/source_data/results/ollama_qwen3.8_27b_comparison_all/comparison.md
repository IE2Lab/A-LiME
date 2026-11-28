# Cycling extraction comparison

Evaluation papers: 10.1038_s41467-026-74094-w, 10.1038_s41467-026-74573-0, 10.1038_s41467-026-76058-6, 10.1038_s41467-026-76060-y, 10.1038_s41467-026-76381-y, 10.1038_s41467-026-76505-4, 10.1038_s41467-026-76535-y, 10.1038_s41467-026-76953-y, 10.1038_s41467-026-77095-x, 10.1038_s41467-026-77604-y, 10.1038_s41467-026-77650-6, 10.1038_s41467-026-77667-x, 10.1038_s41467-026-78041-7, 10.1038_s41467-026-78048-0, 10.1038_s41467-026-78129-0, 10.1038_s41467-026-78701-8, 10.1038_s41467-026-79335-6

| Route | Matched / reference | Panel recall | Exact-property precision | Strict accuracy | Grid MAPE |
|---|---:|---:|---:|---:|---:|
| whole | 161/240 | 87.1% | 36.4% | 25.6% | 2.9% |
| panel | 167/240 | 92.9% | 50.0% | 35.1% | 1.9% |
| calibrated | 167/240 | 92.9% | 50.5% | 35.5% | 1.9% |

Density comparison on 82 reference curves with unambiguous pairings and single-valued data in every route.

| Route | Up to 6 points | Up to 24 points | All available points |
|---|---:|---:|---:|
| whole | 2.66% | 2.63% | 2.63% |
| panel | 2.43% | 2.32% | 2.32% |
| calibrated | 2.44% | 2.41% | 2.32% |

## whole

- papers: 17, figures with ground truth: 23 (predicted for 22), panels: 70 (58 with ≥1 matched curve)
- curves: 240 ground truth, 206 predicted in those panels, 161 matched
- detection (matched, i.e. found and plausibly read): recall 67%, precision 78%, F1 72%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 91, FP 115, FN 149 → precision 44%, recall 38%, F1 41%, accuracy 26% (correct ÷ ground truth ∪ predicted); 57% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 0; non-cycling series ignored: 227
- misses by cause: figure not predicted 1, panel not predicted 28, dual axis collapsed 0, rejected implausible 41, no prediction of that kind 9
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Areal capacity | 1 | 8 | 0 | 8 | 1 | 0.0% | 0.0% | 0.0% |
| Capacity | 14 | 0 | 0 | 0 | 14 | – | 0.0% | 0.0% |
| Capacity retention | 10 | 6 | 5 | 1 | 5 | 83.3% | 50.0% | 62.5% |
| Charge capacity | 2 | 0 | 0 | 0 | 2 | – | 0.0% | 0.0% |
| Coulombic efficiency | 87 | 79 | 41 | 38 | 46 | 51.9% | 47.1% | 49.4% |
| Discharge capacity | 13 | 50 | 6 | 44 | 7 | 12.0% | 46.2% | 19.0% |
| Specific capacity | 113 | 63 | 23 | 40 | 90 | 36.5% | 20.4% | 26.1% |
| Volumetric capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 240 | 206 | 75 | 131 | 165 | 36.4% | 31.2% | 33.6% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 240 | 206 | 161 | 91 | 44% | 38% | 41% | 26% |
| capacity | 143 | 121 | 96 | 45 | 37% | 31% | 34% | 21% |
| efficiency | 87 | 79 | 59 | 41 | 52% | 47% | 49% | 33% |
| retention | 10 | 6 | 6 | 5 | 83% | 50% | 62% | 45% |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 161 | 4.1% | 60% | 80% | 0.064 | 4.7% | 1.9% | 5.8 | 100% | 39% | 6 |
| capacity | 96 | 5.0% | 50% | 72% | 0.065 | 3.6% | 2.6% | 3.7 | 99% | 39% | 6 |
| efficiency | 59 | 1.6% | 73% | 92% | 0.070 | 6.1% | 0.9% | 9.0 | 100% | 42% | 4 |
| retention | 6 | 1.6% | 83% | 83% | 0.057 | 2.5% | 0.1% | 1.4 | 100% | 0% | 9 |

### Full-curve fidelity

Panel recall 87%. Fixed-grid scores available for 161 matches (21 with reviewed plot limits). 0 unscorable. 49 pairings flagged for review.

| Point budget | Median points used | Median grid coverage | Median grid MAPE |
|---|---:|---:|---:|
| 6 | 6.0 | 99% | 2.9% |
| 24 | 6.0 | 99% | 2.9% |
| all | 6.0 | 99% | 2.9% |

Median absolute errors in reference units. Parentheses give contributing curves.

| Unit | Grid | First | Last | Abrupt transitions | Near zero |
|---|---:|---:|---:|---:|
| mah/g | 5.942 (38) | 3.055 (37) | 0.700 (15) | 12.751 (30) | – (0) |
| % | 1.380 (54) | 5.273 (51) | 0.498 (31) | 3.500 (51) | 15.000 (1) |
| mahg-1 | 9.745 (34) | 22.955 (32) | 1.569 (16) | 32.687 (30) | 10.509 (2) |
| ah | 0.305 (7) | 0.428 (7) | 0.506 (6) | 0.350 (6) | – (0) |
| mahcm-2 | 0.082 (1) | 0.010 (1) | 0.122 (1) | 0.031 (1) | – (0) |
| mah | 0.131 (1) | 0.053 (1) | – (0) | 0.111 (1) | – (0) |

## panel

- papers: 17, figures with ground truth: 23 (predicted for 21), panels: 70 (63 with ≥1 matched curve)
- curves: 240 ground truth, 218 predicted in those panels, 167 matched
- detection (matched, i.e. found and plausibly read): recall 70%, precision 77%, F1 73%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 119, FP 99, FN 121 → precision 55%, recall 50%, F1 52%, accuracy 35% (correct ÷ ground truth ∪ predicted); 71% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 1; non-cycling series ignored: 48
- misses by cause: figure not predicted 5, panel not predicted 10, dual axis collapsed 0, rejected implausible 43, no prediction of that kind 15
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Areal capacity | 1 | 7 | 0 | 7 | 1 | 0.0% | 0.0% | 0.0% |
| Capacity | 14 | 11 | 9 | 2 | 5 | 81.8% | 64.3% | 72.0% |
| Capacity retention | 10 | 14 | 5 | 9 | 5 | 35.7% | 50.0% | 41.7% |
| Charge capacity | 2 | 0 | 0 | 0 | 2 | – | 0.0% | 0.0% |
| Coulombic efficiency | 87 | 81 | 48 | 33 | 39 | 59.3% | 55.2% | 57.1% |
| Discharge capacity | 13 | 22 | 4 | 18 | 9 | 18.2% | 30.8% | 22.9% |
| Specific capacity | 113 | 83 | 43 | 40 | 70 | 51.8% | 38.1% | 43.9% |
| Volumetric capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 240 | 218 | 109 | 109 | 131 | 50.0% | 45.4% | 47.6% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 240 | 218 | 167 | 119 | 55% | 50% | 52% | 35% |
| capacity | 143 | 123 | 99 | 66 | 54% | 46% | 50% | 33% |
| efficiency | 87 | 81 | 60 | 48 | 59% | 55% | 57% | 40% |
| retention | 10 | 14 | 8 | 5 | 36% | 50% | 42% | 26% |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 167 | 2.0% | 73% | 84% | 0.040 | 3.2% | 1.2% | 4.2 | 100% | 43% | 6 |
| capacity | 99 | 2.7% | 69% | 81% | 0.038 | 2.5% | 1.5% | 2.4 | 100% | 46% | 7 |
| efficiency | 60 | 1.0% | 82% | 88% | 0.061 | 5.8% | 0.8% | 8.4 | 100% | 43% | 5 |
| retention | 8 | 2.3% | 62% | 88% | 0.104 | 0.0% | 0.3% | 0.6 | 99% | 0% | 4 |

### Full-curve fidelity

Panel recall 93%. Fixed-grid scores available for 167 matches (27 with reviewed plot limits). 0 unscorable. 54 pairings flagged for review.

| Point budget | Median points used | Median grid coverage | Median grid MAPE |
|---|---:|---:|---:|
| 6 | 6.0 | 100% | 1.9% |
| 24 | 6.0 | 100% | 1.9% |
| all | 6.0 | 100% | 1.9% |

Median absolute errors in reference units. Parentheses give contributing curves.

| Unit | Grid | First | Last | Abrupt transitions | Near zero |
|---|---:|---:|---:|---:|
| mah/g | 2.799 (30) | 3.462 (26) | 1.248 (19) | 7.809 (23) | 1.754 (1) |
| % | 1.090 (58) | 4.063 (52) | 1.085 (36) | 3.180 (55) | 12.000 (1) |
| mahg-1 | 4.554 (44) | 11.866 (36) | 3.141 (26) | 22.652 (39) | 0.631 (3) |
| ah | 0.314 (6) | 0.209 (5) | 0.095 (5) | 0.567 (5) | – (0) |
| mahcm-2 | 0.104 (1) | 0.012 (1) | 0.122 (1) | 0.036 (1) | – (0) |
| mah | 2.266 (3) | 13.450 (3) | 4.935 (2) | 10.216 (3) | – (0) |

## calibrated

- papers: 17, figures with ground truth: 23 (predicted for 21), panels: 70 (63 with ≥1 matched curve)
- curves: 240 ground truth, 218 predicted in those panels, 167 matched
- detection (matched, i.e. found and plausibly read): recall 70%, precision 77%, F1 73%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 120, FP 98, FN 120 → precision 55%, recall 50%, F1 52%, accuracy 36% (correct ÷ ground truth ∪ predicted); 72% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 1; non-cycling series ignored: 48
- misses by cause: figure not predicted 5, panel not predicted 10, dual axis collapsed 0, rejected implausible 43, no prediction of that kind 15
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Areal capacity | 1 | 7 | 0 | 7 | 1 | 0.0% | 0.0% | 0.0% |
| Capacity | 14 | 11 | 8 | 3 | 6 | 72.7% | 57.1% | 64.0% |
| Capacity retention | 10 | 14 | 5 | 9 | 5 | 35.7% | 50.0% | 41.7% |
| Charge capacity | 2 | 0 | 0 | 0 | 2 | – | 0.0% | 0.0% |
| Coulombic efficiency | 87 | 81 | 49 | 32 | 38 | 60.5% | 56.3% | 58.3% |
| Discharge capacity | 13 | 22 | 4 | 18 | 9 | 18.2% | 30.8% | 22.9% |
| Specific capacity | 113 | 83 | 44 | 39 | 69 | 53.0% | 38.9% | 44.9% |
| Volumetric capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 240 | 218 | 110 | 108 | 130 | 50.5% | 45.8% | 48.0% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 240 | 218 | 167 | 120 | 55% | 50% | 52% | 36% |
| capacity | 143 | 123 | 99 | 66 | 54% | 46% | 50% | 33% |
| efficiency | 87 | 81 | 60 | 49 | 60% | 56% | 58% | 41% |
| retention | 10 | 14 | 8 | 5 | 36% | 50% | 42% | 26% |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 167 | 2.0% | 74% | 83% | 0.040 | 3.2% | 1.2% | 4.2 | 100% | 44% | 7 |
| capacity | 99 | 3.0% | 69% | 79% | 0.038 | 3.0% | 1.6% | 2.9 | 100% | 47% | 8 |
| efficiency | 60 | 1.0% | 83% | 90% | 0.051 | 5.8% | 0.7% | 8.2 | 100% | 43% | 6 |
| retention | 8 | 2.3% | 62% | 88% | 0.104 | 0.0% | 0.3% | 0.6 | 99% | 0% | 4 |

### Full-curve fidelity

Panel recall 93%. Fixed-grid scores available for 164 matches (25 with reviewed plot limits). 3 unscorable. 54 pairings flagged for review.

| Point budget | Median points used | Median grid coverage | Median grid MAPE |
|---|---:|---:|---:|
| 6 | 6.0 | 99% | 2.0% |
| 24 | 7.0 | 99% | 1.9% |
| all | 7.0 | 99% | 1.9% |

Median absolute errors in reference units. Parentheses give contributing curves.

| Unit | Grid | First | Last | Abrupt transitions | Near zero |
|---|---:|---:|---:|---:|
| mah/g | 2.492 (30) | 3.200 (23) | 1.280 (18) | 6.985 (22) | 1.754 (1) |
| % | 1.090 (58) | 3.130 (51) | 1.330 (34) | 2.443 (55) | 12.000 (1) |
| mahg-1 | 5.345 (43) | 14.400 (35) | 4.125 (24) | 22.992 (38) | 0.631 (3) |
| ah | 0.241 (5) | 0.256 (4) | 1.079 (4) | 0.521 (4) | – (0) |
| mahcm-2 | 0.104 (1) | 0.012 (1) | 0.122 (1) | 0.036 (1) | – (0) |
| mah | 2.266 (3) | 13.450 (3) | 4.935 (2) | 10.216 (3) | – (0) |
