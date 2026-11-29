# Cycling extraction comparison

Evaluation papers: 10.1038_s41467-026-74094-w, 10.1038_s41467-026-74573-0, 10.1038_s41467-026-76058-6, 10.1038_s41467-026-76060-y, 10.1038_s41467-026-76381-y, 10.1038_s41467-026-76505-4, 10.1038_s41467-026-76535-y, 10.1038_s41467-026-76953-y, 10.1038_s41467-026-77095-x, 10.1038_s41467-026-77604-y, 10.1038_s41467-026-77650-6, 10.1038_s41467-026-77667-x, 10.1038_s41467-026-78041-7, 10.1038_s41467-026-78048-0, 10.1038_s41467-026-78129-0, 10.1038_s41467-026-78701-8, 10.1038_s41467-026-79335-6

| Route | Matched / reference | Panel recall | Exact-property precision | Strict accuracy | Grid MAPE |
|---|---:|---:|---:|---:|---:|
| whole | 192/240 | 98.6% | 46.5% | 33.7% | 3.0% |
| panel | 191/240 | 95.7% | 62.2% | 45.7% | 1.9% |
| calibrated | 191/240 | 95.7% | 61.7% | 45.3% | 1.9% |

Density comparison on 112 reference curves with unambiguous pairings and single-valued data in every route.

| Route | Up to 6 points | Up to 24 points | All available points |
|---|---:|---:|---:|
| whole | 3.16% | 3.16% | 3.16% |
| panel | 2.26% | 2.09% | 2.09% |
| calibrated | 2.40% | 2.09% | 2.08% |

## whole

- papers: 17, figures with ground truth: 23 (predicted for 22), panels: 70 (67 with ≥1 matched curve)
- curves: 240 ground truth, 228 predicted in those panels, 192 matched
- detection (matched, i.e. found and plausibly read): recall 80%, precision 84%, F1 82%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 118, FP 110, FN 122 → precision 52%, recall 49%, F1 50%, accuracy 34% (correct ÷ ground truth ∪ predicted); 61% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 0; non-cycling series ignored: 259
- misses by cause: figure not predicted 1, panel not predicted 0, dual axis collapsed 0, rejected implausible 37, no prediction of that kind 10
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Areal capacity | 1 | 8 | 0 | 8 | 1 | 0.0% | 0.0% | 0.0% |
| Capacity | 14 | 6 | 3 | 3 | 11 | 50.0% | 21.4% | 30.0% |
| Capacity retention | 10 | 6 | 5 | 1 | 5 | 83.3% | 50.0% | 62.5% |
| Charge capacity | 2 | 0 | 0 | 0 | 2 | – | 0.0% | 0.0% |
| Coulombic efficiency | 87 | 88 | 57 | 31 | 30 | 64.8% | 65.5% | 65.1% |
| Discharge capacity | 13 | 39 | 6 | 33 | 7 | 15.4% | 46.2% | 23.1% |
| Specific capacity | 113 | 81 | 35 | 46 | 78 | 43.2% | 31.0% | 36.1% |
| Volumetric capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 240 | 228 | 106 | 122 | 134 | 46.5% | 44.2% | 45.3% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 240 | 228 | 192 | 118 | 52% | 49% | 50% | 34% |
| capacity | 143 | 134 | 112 | 56 | 42% | 39% | 40% | 25% |
| efficiency | 87 | 88 | 74 | 57 | 65% | 66% | 65% | 48% |
| retention | 10 | 6 | 6 | 5 | 83% | 50% | 62% | 45% |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 192 | 3.3% | 62% | 81% | 0.066 | 5.0% | 1.9% | 7.4 | 100% | 46% | 6 |
| capacity | 112 | 4.8% | 52% | 72% | 0.072 | 4.2% | 2.5% | 4.6 | 99% | 46% | 6 |
| efficiency | 74 | 1.5% | 77% | 93% | 0.064 | 8.2% | 1.6% | 10.4 | 100% | 50% | 5 |
| retention | 6 | 1.8% | 83% | 83% | 0.045 | 0.0% | 0.0% | 0.4 | 100% | 0% | 6 |

### Full-curve fidelity

Panel recall 99%. Fixed-grid scores available for 192 matches (20 with reviewed plot limits). 0 unscorable. 56 pairings flagged for review.

| Point budget | Median points used | Median grid coverage | Median grid MAPE |
|---|---:|---:|---:|
| 6 | 6.0 | 100% | 3.1% |
| 24 | 6.0 | 100% | 3.0% |
| all | 6.0 | 100% | 3.0% |

Median absolute errors in reference units. Parentheses give contributing curves.

| Unit | Grid | First | Last | Abrupt transitions | Near zero |
|---|---:|---:|---:|---:|
| mah/g | 4.856 (38) | 3.725 (35) | 1.248 (19) | 11.311 (30) | – (0) |
| % | 1.119 (68) | 5.489 (68) | 0.998 (43) | 2.272 (65) | 12.000 (1) |
| mahg-1 | 9.962 (44) | 20.500 (37) | 3.492 (23) | 31.535 (41) | 14.490 (3) |
| ah | 0.326 (8) | 0.224 (8) | 0.315 (6) | 0.351 (7) | – (0) |
| mahcm-2 | 0.104 (1) | 0.012 (1) | 0.122 (1) | 0.034 (1) | – (0) |
| mah | 0.178 (1) | 0.048 (1) | – (0) | 0.156 (1) | – (0) |

## panel

- papers: 17, figures with ground truth: 23 (predicted for 21), panels: 70 (66 with ≥1 matched curve)
- curves: 240 ground truth, 222 predicted in those panels, 191 matched
- detection (matched, i.e. found and plausibly read): recall 80%, precision 86%, F1 83%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 145, FP 77, FN 95 → precision 65%, recall 60%, F1 63%, accuracy 46% (correct ÷ ground truth ∪ predicted); 76% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 0; non-cycling series ignored: 37
- misses by cause: figure not predicted 5, panel not predicted 4, dual axis collapsed 0, rejected implausible 31, no prediction of that kind 9
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Areal capacity | 1 | 7 | 1 | 6 | 0 | 14.3% | 100.0% | 25.0% |
| Capacity | 14 | 16 | 8 | 8 | 6 | 50.0% | 57.1% | 53.3% |
| Capacity retention | 10 | 10 | 7 | 3 | 3 | 70.0% | 70.0% | 70.0% |
| Charge capacity | 2 | 0 | 0 | 0 | 2 | – | 0.0% | 0.0% |
| Coulombic efficiency | 87 | 81 | 54 | 27 | 33 | 66.7% | 62.1% | 64.3% |
| Discharge capacity | 13 | 13 | 4 | 9 | 9 | 30.8% | 30.8% | 30.8% |
| Specific capacity | 113 | 95 | 64 | 31 | 49 | 67.4% | 56.6% | 61.5% |
| Volumetric capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 240 | 222 | 138 | 84 | 102 | 62.2% | 57.5% | 59.7% |

- Note: We removed 'Areal capacity', 'Charge capacity', and 
Volumetric capacity' from the analysis in the manuscript as they are 

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 240 | 222 | 191 | 145 | 65% | 60% | 63% | 46% |
| capacity | 143 | 131 | 113 | 84 | 64% | 59% | 61% | 44% |
| efficiency | 87 | 81 | 68 | 54 | 67% | 62% | 64% | 47% |
| retention | 10 | 10 | 10 | 7 | 70% | 70% | 70% | 54% |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 191 | 2.0% | 77% | 91% | 0.040 | 2.2% | 1.0% | 2.9 | 100% | 42% | 7 |
| capacity | 113 | 2.7% | 76% | 91% | 0.033 | 2.1% | 1.3% | 2.6 | 100% | 42% | 8 |
| efficiency | 68 | 1.1% | 81% | 91% | 0.072 | 4.0% | 0.8% | 8.1 | 100% | 47% | 6 |
| retention | 10 | 2.8% | 70% | 90% | 0.100 | 0.0% | 0.3% | 0.1 | 100% | 0% | 6 |

### Full-curve fidelity

Panel recall 96%. Fixed-grid scores available for 190 matches (30 with reviewed plot limits). 1 unscorable. 63 pairings flagged for review.

| Point budget | Median points used | Median grid coverage | Median grid MAPE |
|---|---:|---:|---:|
| 6 | 6.0 | 100% | 2.1% |
| 24 | 7.0 | 100% | 1.9% |
| all | 7.0 | 100% | 1.9% |

Median absolute errors in reference units. Parentheses give contributing curves.

| Unit | Grid | First | Last | Abrupt transitions | Near zero |
|---|---:|---:|---:|---:|
| mah/g | 3.406 (38) | 5.190 (35) | 1.881 (22) | 6.807 (30) | 1.754 (1) |
| % | 1.278 (68) | 4.462 (56) | 1.020 (45) | 3.053 (65) | 15.000 (1) |
| mahg-1 | 4.649 (46) | 7.208 (35) | 1.469 (32) | 18.773 (38) | 4.369 (3) |
| ah | 0.230 (6) | 0.517 (4) | 0.116 (6) | 0.289 (5) | – (0) |
| mahcm-2 | 0.037 (1) | 0.011 (1) | 0.022 (1) | 0.033 (1) | – (0) |
| mah | 2.646 (3) | 7.450 (3) | 7.565 (2) | 10.012 (3) | – (0) |

## calibrated

- papers: 17, figures with ground truth: 23 (predicted for 21), panels: 70 (66 with ≥1 matched curve)
- curves: 240 ground truth, 222 predicted in those panels, 191 matched
- detection (matched, i.e. found and plausibly read): recall 80%, precision 86%, F1 83%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 144, FP 78, FN 96 → precision 65%, recall 60%, F1 62%, accuracy 45% (correct ÷ ground truth ∪ predicted); 75% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 0; non-cycling series ignored: 37
- misses by cause: figure not predicted 5, panel not predicted 4, dual axis collapsed 0, rejected implausible 31, no prediction of that kind 9
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Areal capacity | 1 | 7 | 1 | 6 | 0 | 14.3% | 100.0% | 25.0% |
| Capacity | 14 | 16 | 8 | 8 | 6 | 50.0% | 57.1% | 53.3% |
| Capacity retention | 10 | 10 | 7 | 3 | 3 | 70.0% | 70.0% | 70.0% |
| Charge capacity | 2 | 0 | 0 | 0 | 2 | – | 0.0% | 0.0% |
| Coulombic efficiency | 87 | 81 | 55 | 26 | 32 | 67.9% | 63.2% | 65.5% |
| Discharge capacity | 13 | 13 | 4 | 9 | 9 | 30.8% | 30.8% | 30.8% |
| Specific capacity | 113 | 95 | 62 | 33 | 51 | 65.3% | 54.9% | 59.6% |
| Volumetric capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 240 | 222 | 137 | 85 | 103 | 61.7% | 57.1% | 59.3% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 240 | 222 | 191 | 144 | 65% | 60% | 62% | 45% |
| capacity | 143 | 131 | 113 | 82 | 63% | 57% | 60% | 43% |
| efficiency | 87 | 81 | 68 | 55 | 68% | 63% | 65% | 49% |
| retention | 10 | 10 | 10 | 7 | 70% | 70% | 70% | 54% |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 191 | 2.0% | 77% | 91% | 0.040 | 2.9% | 1.0% | 3.3 | 100% | 42% | 8 |
| capacity | 113 | 2.7% | 74% | 90% | 0.032 | 2.9% | 1.2% | 2.9 | 100% | 42% | 9 |
| efficiency | 68 | 1.0% | 82% | 91% | 0.058 | 4.2% | 0.8% | 7.5 | 100% | 47% | 6 |
| retention | 10 | 2.8% | 70% | 90% | 0.100 | 0.0% | 0.3% | 0.1 | 100% | 0% | 6 |

### Full-curve fidelity

Panel recall 96%. Fixed-grid scores available for 189 matches (29 with reviewed plot limits). 2 unscorable. 63 pairings flagged for review.

| Point budget | Median points used | Median grid coverage | Median grid MAPE |
|---|---:|---:|---:|
| 6 | 6.0 | 99% | 2.2% |
| 24 | 8.0 | 99% | 1.9% |
| all | 8.0 | 99% | 1.9% |

Median absolute errors in reference units. Parentheses give contributing curves.

| Unit | Grid | First | Last | Abrupt transitions | Near zero |
|---|---:|---:|---:|---:|
| mah/g | 2.501 (38) | 6.810 (30) | 1.206 (16) | 5.995 (29) | 1.754 (1) |
| % | 1.278 (68) | 4.570 (55) | 1.065 (42) | 2.920 (65) | 15.000 (1) |
| mahg-1 | 4.998 (45) | 9.995 (34) | 1.273 (29) | 20.772 (38) | 4.369 (3) |
| ah | 0.229 (6) | 0.398 (5) | 0.316 (6) | 0.289 (5) | – (0) |
| mahcm-2 | 0.037 (1) | 0.011 (1) | 0.022 (1) | 0.033 (1) | – (0) |
| mah | 2.646 (3) | 7.450 (3) | 7.565 (2) | 10.012 (3) | – (0) |
