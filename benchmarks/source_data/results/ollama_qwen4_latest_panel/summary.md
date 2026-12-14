## Source-Data benchmark — ollama_qwen4_latest_panel

- papers: 17, figures with ground truth: 22 (predicted for 22), panels: 69 (67 with ≥1 matched curve)
- curves: 222 ground truth, 220 predicted in those panels, 208 matched
- detection (matched, i.e. found and plausibly read): recall 94%, precision 95%, F1 94%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 150, FP 70, FN 72 → precision 68%, recall 68%, F1 68%, accuracy 51% (correct ÷ ground truth ∪ predicted); 72% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 1; non-cycling series ignored: 75
- misses by cause: figure not predicted 0, panel not predicted 8, dual axis collapsed 0, rejected implausible 3, candidate matched elsewhere 1, no prediction of that kind 2
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above
- reviewed exclusions (`reviewed_panels.json`): 19 workbook column(s) the figure does not draw; 6 predicted curve(s) the figure draws but the workbook omits — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. A generic capacity name (capacity, specific capacity) counts as the charge or discharge capacity it was paired with, unless the units put them on different bases. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Areal capacity | 1 | 5 | 1 | 4 | 0 | 20.0% | 100.0% | 33.3% |
| Capacity | 14 | 13 | 7 | 6 | 7 | 53.8% | 50.0% | 51.9% |
| Capacity retention | 10 | 8 | 8 | 0 | 2 | 100.0% | 80.0% | 88.9% |
| Charge capacity | 2 | 1 | 1 | 0 | 1 | 100.0% | 50.0% | 66.7% |
| Coulombic efficiency | 84 | 79 | 59 | 20 | 25 | 74.7% | 70.2% | 72.4% |
| Discharge capacity | 16 | 17 | 16 | 1 | 0 | 94.1% | 100.0% | 97.0% |
| Specific capacity | 95 | 97 | 57 | 40 | 38 | 58.8% | 60.0% | 59.4% |
| Volumetric capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 222 | 220 | 149 | 71 | 73 | 67.7% | 67.1% | 67.4% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 222 | 220 | 208 | 150 | 68% | 68% | 68% | 51% |
| capacity | 128 | 133 | 124 | 83 | 62% | 65% | 64% | 47% |
| efficiency | 84 | 79 | 76 | 59 | 75% | 70% | 72% | 57% |
| retention | 10 | 8 | 8 | 8 | 100% | 80% | 89% | 80% |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 208 | 2.4% | 73% | 90% | 0.055 | 2.4% | 1.0% | 2.9 | 100% | 67% | 8 |
| capacity | 124 | 2.6% | 68% | 87% | 0.041 | 2.2% | 1.2% | 2.2 | 100% | 73% | 9 |
| efficiency | 76 | 1.8% | 78% | 93% | 0.097 | 3.1% | 0.5% | 5.5 | 100% | 62% | 6 |
| retention | 8 | 2.8% | 100% | 100% | 0.113 | 2.8% | 0.5% | 1.6 | 96% | 25% | 17 |

### Full-curve fidelity

Panel recall 97%. Fixed-grid scores available for 206 matches (48 with reviewed plot limits). 2 unscorable. 19 pairings flagged for review.

| Point budget | Median points used | Median grid coverage | Median grid MAPE |
|---|---:|---:|---:|
| 6 | 6.0 | 100% | 1.8% |
| 24 | 8.0 | 100% | 1.7% |
| all | 8.0 | 100% | 1.7% |

Median absolute errors in reference units. Parentheses give contributing curves.

| Unit | Grid | First | Last | Abrupt transitions | Near zero |
|---|---:|---:|---:|---:|
| mah/g | 2.738 (38) | 2.962 (32) | 1.400 (22) | 4.496 (30) | 4.754 (1) |
| % | 1.247 (72) | 2.832 (53) | 0.549 (51) | 2.505 (70) | – (0) |
| mahg-1 | 3.276 (54) | 2.923 (43) | 1.624 (46) | 13.070 (41) | 3.129 (3) |
| ah | 0.262 (7) | 0.398 (7) | 0.241 (6) | 0.359 (6) | – (0) |
| mahcm-2 | 0.071 (1) | – (0) | 0.062 (1) | – (0) | – (0) |
| mah | 6.549 (3) | 22.480 (3) | 2.435 (2) | 12.519 (3) | – (0) |



### 10.1038/s41467-026-74094-w  —  10/10 curves matched, 7 correct, 1/1 figures predicted (excluded after review: 2 unplotted workbook column(s), 2 prediction(s) without a workbook column)

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Specific capacity | capacity | Specific capacity | ✓ | 1.7% | 0.054 | 165.8→167.0 | 164.8→172.0 | 3.6 | 98% | 26 |
| 5 | a | Coulombic efficiency | efficiency | Coulombic efficiency | ✓ | 1.5% | 0.056 | 93.8→99.0 | 99.0→99.0 | 5.6 | 97% | 8 |
| 5 | c | Specific capacity | capacity | PVC | ✓ | 2.8% | 0.212 | 159.3→155.0 | 141.5→141.5 | 2.5 | 98% | 3 |
| 5 | c | Coulombic efficiency | efficiency | PVC | ✓ | 0.4% | 0.039 | 98.8→99.5 | 99.4→99.5 | 0.7 | 98% | 2 |
| 5 | e | PVC | efficiency | PVC | ✓ | 1.5% | 0.077 | 95.3→96.0 | 91.6→93.0 | 0.7 | 100% | 5 |
| 5 | e | PVC | capacity | PVC | ✓ | 1.3% | 0.017 | 156.3→121.0 | 106.7→109.0 | 21.8 | 100% | 9 |
| 5 | e | LE | efficiency | LE | ✗ | 6.1% | 0.228 | 93.0→97.0 | 93.4→96.0 | 1.5 | 100% | 8 |
| 5 | e | LE | capacity | LE | ✓ | 2.6% | 0.031 | 164.0→128.0 | 76.2→76.0 | 12.9 | 100% | 11 |
| 5 | f | PVC | efficiency | PVC | ✗ | 6.2% | 0.344 | 95.7→99.5 | 89.5→99.0 | 5.9 | 100% | 3 |
| 5 | f | PVC | capacity | PVC | ✗ | 7.0% | 0.137 | 163.7→110.0 | 93.2→97.0 | 31.3 | 100% | 6 |
| 5 | f | – | capacity | LE (not in workbook; excluded) | | | | | | | | |
| 5 | f | – | efficiency | LE (not in workbook; excluded) | | | | | | | | |

### 10.1038/s41467-026-74573-0  —  15/15 curves matched, 7 correct, 1/1 figures predicted (excluded after review: 12 unplotted workbook column(s))

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Tri-PUDA-x@LATP | capacity | Tri-PUDA-x@LATP | ✓ | 0.2% | 0.001 | 156.1→155.0 | 113.8→113.8 | 0.5 | 100% | 5 |
| 5 | a | Tri-PUDA-x@LATP | efficiency | Tri-PUDA-x@LATP | ✓ | 0.3% | 0.026 | 97.6→100.0 | 99.7→100.0 | 2.1 | 100% | 3 |
| 5 | a | PUDA-50@LATP | capacity | PUDA-50@LATP | ✗ | 539.5% | 0.123 | 150.5→160.0 | 1.8→5.0 | 2.0 | 93% | 7 |
| 5 | a | PUDA-50@LATP | efficiency | PUDA-50@LATP | ✗ | 17.7% | 0.038 | 100.8→100.0 | 162.1→100.0 | 60.8 | 93% | 5 |
| 5 | a | PEO@LATP | capacity | PEO@LATP | ✗ | 437.3% | 0.211 | 149.1→150.0 | 4.4→5.0 | 0.4 | 100% | 7 |
| 5 | a | PEO@LATP | efficiency | PEO@LATP | ✗ | 8.0% | 0.092 | 99.5→100.0 | 75.6→40.0 | 35.9 | 14% | 4 |
| 5 | c | PEO@LATP | capacity | PEO@LATP | ✗ | 875.4% | 0.092 | 161.1→160.0 | 133.6→134.0 | 0.8 | 100% | 14 |
| 5 | c | PUDA-50@LATP | capacity | PUDA-50@LATP | ✗ | 10.1% | 0.021 | 169.0→168.0 | 147.8→149.0 | 1.2 | 100% | 14 |
| 5 | c | Tri-PUDA-x@LATP | capacity | Tri-PUDA-x@LATP | ✓ | 2.3% | 0.019 | 170.3→172.0 | 150.0→155.0 | 2.0 | 100% | 12 |
| 5 | e | Tri-PUDA-x@LATP | capacity | Tri-PUDA-x@LATP | ✓ | 1.2% | 0.007 | 105.7→110.0 | 84.8→85.0 | 2.9 | 99% | 15 |
| 5 | e | Tri-PUDA-x@LATP | efficiency | Tri-PUDA-x@LATP | ✓ | 4.5% | 0.061 | 100.1→100.0 | 99.5→100.0 | 0.7 | 99% | 18 |
| 5 | e | PUDA-50@LATP | capacity | PUDA-50@LATP | ✗ | 1080251.6% | 0.152 | 87.1→108.0 | 0.0→90.0 | 83.3 | 98% | 18 |
| 5 | e | PUDA-50@LATP | efficiency | PUDA-50@LATP | ✗ | 24.6% | 0.051 | 95.7→105.0 | 1099.4→21.0 | 1128.4 | 96% | 19 |
| 5 | f | Charge Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP | ✓ | 1.9% | 0.043 | 162.0→155.0 | 100.2→100.0 | 2.6 | 98% | 15 |
| 5 | f | Coulombic efficiency (%) | efficiency | Tri-PUDA-x@LATP | ✓ | 2.7% | 0.112 | 77.2→80.0 | 95.7→97.0 | 2.8 | 98% | 8 |

### 10.1038/s41467-026-76058-6  —  6/6 curves matched, 6 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | a | Capacity (Ah) | capacity | Capacity (Ah) | ✓ | 2.7% | 0.130 | 12.9→12.9 | 10.6→11.2 | 4.3 | 100% | 11 |
| 4 | a | CE (%) | efficiency | CE (%) | ✓ | 1.6% | 0.159 | 97.4→99.5 | 101.1→99.5 | 3.8 | 100% | 11 |
| 4 | b | Capacity (Ah) | capacity | Capacity (Ah) | ✓ | 1.0% | 0.043 | 26.8→27.0 | 21.1→21.5 | 0.6 | 100% | 25 |
| 4 | b | CE (%) | efficiency | CE (%) | ✓ | 0.5% | 0.045 | 100.1→100.0 | 98.4→100.0 | 1.7 | 100% | 25 |
| 4 | c | Capacity (Ah) | capacity | Capacity (Ah) | ✓ | 0.5% | 0.045 | 27.0→27.0 | 24.4→24.3 | 0.1 | 100% | 6 |
| 4 | c | CE (%) | efficiency | CE (%) | ✓ (review pairing) | 1.2% | 0.111 | 97.8→99.5 | 92.6→99.0 | 4.8 | 100% | 9 |
| 4 | c | – | efficiency | Capacity (Ah) (spurious) | | | | | | | | |

### 10.1038/s41467-026-76060-y  —  6/6 curves matched, 5 correct, 1/1 figures predicted (excluded after review: 4 prediction(s) without a workbook column)

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | h | Capacity (mAh cm-2) | capacity | AMI 12.6 mg cm−2 | ✓ | 4.2% | 0.304 | 1.6→1.5 | 1.7→1.7 | 2.0 | 97% | 7 |
| 6 | h | Capacity (mAh g-1) | capacity | AMI 0.3C N/P=0.7 | ✓ | 3.4% | 0.337 | 153.1→138.0 | 147.0→146.0 | 9.7 | 99% | 6 |
| 6 | i | AMI | capacity | AMI | ✓ | 1.2% | 0.025 | 152.4→156.0 | 137.5→135.0 | 3.7 | 100% | 7 |
| 6 | i | OIP | capacity | OIP | ✓ | 4.3% | 0.074 | 150.6→155.0 | 85.6→85.0 | 2.0 | 95% | 9 |
| 6 | i | – | efficiency | AMI (not in workbook; excluded) | | | | | | | | |
| 6 | i | – | efficiency | OIP (not in workbook; excluded) | | | | | | | | |
| 6 | j | AMI | capacity | AMI | ✓ | 1.3% | 0.026 | 187.8→184.0 | 167.9→166.0 | 0.8 | 100% | 4 |
| 6 | j | OIP | capacity | OIP | ✗ | 5.9% | 0.100 | 177.8→176.0 | 100.8→90.0 | 5.5 | 100% | 10 |
| 6 | j | – | efficiency | AMI (not in workbook; excluded) | | | | | | | | |
| 6 | j | – | efficiency | OIP (not in workbook; excluded) | | | | | | | | |

### 10.1038/s41467-026-76381-y  —  16/20 curves matched, 14 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | c | PDOL-PE/LATP | capacity | PDOL-PE/LATP | ✓ | 3.5% | 0.064 | 201.9→196.0 | 164.5→163.0 | 1.7 | 99% | 13 |
| 5 | c | PDOL-PLMT | capacity | PDOL-PLMT | ✓ | 1.0% | 0.018 | 201.3→203.0 | 182.7→185.0 | 0.4 | 99% | 12 |
| 5 | c | PDOL-PE | capacity | PDOL-PE | ✓ | 1.9% | 0.025 | 194.2→193.0 | 101.9→105.0 | 1.9 | 99% | 22 |
| 5 | d | PDOL-PE/LATP | capacity | PDOL-PE/LATP | ✓ | 1.7% | 0.020 | 172.1→166.0 | 138.7→138.0 | 2.6 | 96% | 12 |
| 5 | d | PDOL-PLMT | capacity | PDOL-PLMT | ✓ | 1.7% | 0.019 | 198.9→197.0 | 149.8→155.0 | 3.3 | 97% | 14 |
| 5 | d | PDOL-PE | capacity | PDOL-PE | ✗ | 9.0% | 0.065 | 187.4→156.0 | 57.2→60.0 | 7.9 | 97% | 12 |
| 5 | e | PDOL-PE/LATP | capacity | PDOL-PE/LATP | ✓ | 1.8% | 0.015 | 202.7→204.0 | 124.5→126.0 | 0.4 | 96% | 19 |
| 5 | e | PDOL-PLMT | capacity | PDOL-PLMT | ✓ | 0.9% | 0.009 | 201.3→204.0 | 170.9→172.0 | 0.6 | 95% | 16 |
| 5 | e | PDOL-PE | capacity | PDOL-PE | ✗ | 7.0% | 0.026 | 208.1→204.0 | 24.4→28.0 | 2.0 | 98% | 18 |
| 5 | g | PDOL-PE | capacity | PDOL-PE | ✓ | 2.3% | 0.028 | 193.2→191.0 | 144.2→150.0 | 3.9 | 100% | 30 |
| 5 | g | PDOL-PLMT | capacity | PDOL-PLMT | ✓ | 2.0% | 0.033 | 192.4→194.0 | 180.3→170.0 | 6.1 | 100% | 30 |
| 5 | g | PDOL-PE/LATP | capacity | PDOL-PE/LATP | ✓ | 2.4% | 0.031 | 180.2→184.0 | 162.1→160.0 | 3.0 | 100% | 30 |
| 6 | c | PDOL-PLMT | retention | **missing** (panel not predicted) | | | | | | | | |
| 6 | c | PDOL-PE | retention | **missing** (panel not predicted) | | | | | | | | |
| 6 | c | PDOL-PLMT | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 6 | c | PDOL-PE | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 6 | d | PDOL-PLMT | retention | PDOL-PLMT | ✓ | 1.1% | 0.064 | 100.0→100.0 | 85.5→85.5 | 0.0 | 100% | 10 |
| 6 | d | PDOL-PE | retention | PDOL-PE | ✓ | 1.9% | 0.024 | 100.0→100.0 | 44.2→44.2 | 0.0 | 100% | 11 |
| 6 | d | PDOL-PLMT | efficiency | PDOL-PLMT | ✓ | 0.3% | 0.028 | 99.1→99.9 | 100.0→99.8 | 1.0 | 100% | 4 |
| 6 | d | PDOL-PE | efficiency | PDOL-PE | ✓ | 0.4% | 0.044 | 98.5→99.6 | 99.5→99.5 | 1.1 | 100% | 4 |

### 10.1038/s41467-026-76505-4  —  14/14 curves matched, 10 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | j | AlC-LPSC | capacity | AlC-LPSC/NCM83 | ✓ | 0.6% | 0.015 | 174.9→175.0 | 160.8→161.0 | 0.1 | 97% | 34 |
| 4 | j | AlC-LPSC | efficiency | AlC-LPSC/NCM83 | ✓ | 1.9% | 0.064 | 81.9→82.0 | 111.2→110.0 | 1.6 | 88% | 31 |
| 4 | j | LPSC | capacity | LPSC/NCM83 | ✓ | 0.6% | 0.014 | 173.0→173.0 | 146.7→148.0 | 0.8 | 97% | 34 |
| 4 | j | LPSC | efficiency | LPSC/NCM83 | ✓ | 1.7% | 0.058 | 85.8→85.0 | 115.3→114.0 | 0.3 | 88% | 31 |
| 5 | a | LPSC | capacity | LPSC | ✗ | 15.9% | 0.264 | 176.4→170.0 | 83.1→82.0 | 1.1 | 100% | 10 |
| 5 | a | AlC-LPSC | capacity | AlC-LPSC | ✗ | 16.0% | 0.277 | 175.8→175.8 | 119.7→120.0 | 0.2 | 100% | 9 |
| 5 | d | LPSC | capacity | LPSC | ✗ | 9.1% | 0.137 | 169.4→125.0 | 102.6→85.0 | 7.4 | 97% | 6 |
| 5 | d | LPSC | efficiency | LPSC | ✓ | 0.9% | 0.014 | 99.3→100.5 | 96.1→92.5 | 4.7 | 97% | 7 |
| 5 | d | AlC-LPSC | capacity | AlC-LPSC | ✗ | 6.9% | 0.110 | 168.6→125.0 | 107.2→107.0 | 22.0 | 100% | 7 |
| 5 | d | AlC-LPSC | efficiency | AlC-LPSC | ✓ | 0.7% | 0.028 | 100.0→100.5 | 100.0→100.4 | 0.1 | 99% | 12 |
| 5 | g | Figure.5g | capacity | AIC-LPSC | ✓ (review pairing) | 2.5% | 0.029 | 165.1→90.0 | 87.6→90.0 | 46.9 | 100% | 10 |
| 5 | g | Figure.5g | efficiency | AIC-LPSC | ✓ (review pairing) | 3.0% | 0.017 | 69.0→65.0 | 100.1→100.0 | 8.8 | 100% | 11 |
| 5 | h | Figure.5h | capacity | AlC-LPSC | ✓ (review pairing) | 2.0% | 0.066 | 176.1→146.5 | 125.6→125.5 | 14.3 | 100% | 11 |
| 5 | h | Figure.5h | efficiency | AlC-LPSC | ✓ (review pairing) | 4.1% | 0.188 | 99.2→74.0 | 100.0→100.5 | 35.0 | 100% | 14 |

### 10.1038/s41467-026-76535-y  —  6/6 curves matched, 6 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | c | CCCV cell1 | retention | CC-CV charging #1 | ✓ (review pairing) | 2.9% | 0.132 | 94.3→100.0 | 83.3→80.0 | 8.3 | 86% | 9 |
| 4 | c | CCCV cell2 | retention | CC-CV charging #2 | ✓ (review pairing) | 2.8% | 0.130 | 96.4→100.0 | 80.5→80.0 | 3.5 | 93% | 16 |
| 4 | c | CCCV cell3 | retention | CC-CV charging #3 | ✓ (review pairing) | 3.8% | 0.171 | 91.3→100.0 | 80.3→80.0 | 7.9 | 95% | 22 |
| 4 | c | Smart cell1 | retention | Smart charging #1 | ✓ (review pairing) | 2.8% | 0.098 | 103.7→100.0 | 80.6→80.0 | 2.3 | 97% | 18 |
| 4 | c | Smart cell2 | retention | Smart charging #3 | ✓ (review pairing) | 1.6% | 0.055 | 98.8→100.0 | 80.0→80.0 | 1.0 | 99% | 18 |
| 4 | c | Smart cell3 | retention | Smart charging #2 | ✓ (review pairing) | 3.6% | 0.128 | 102.1→100.0 | 81.5→80.0 | 0.1 | 90% | 18 |

### 10.1038/s41467-026-76953-y  —  10/10 curves matched, 7 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | d | S/LSPS0.45 | capacity | S/LSPS0.45 | ✓ | 1.8% | 0.018 | 1148.6→1150.0 | 1272.1→1270.0 | 0.3 | 100% | 30 |
| 4 | d | S/LPSC | capacity | S/LPSC | ✓ | 3.3% | 0.018 | 914.4→900.0 | 1044.9→1030.0 | 0.2 | 100% | 30 |
| 4 | e | S/LSPS0.45 | capacity | S/LSPS0.45 | ✓ | 1.7% | 0.023 | 1032.5→1000.0 | 958.6→958.0 | 3.0 | 100% | 10 |
| 4 | e | S/LSPS0.45 | efficiency | Coulombic efficiency | ✓ (review pairing) | 0.1% | 0.015 | 100.0→99.6 | 99.9→99.9 | 0.3 | 99% | 8 |
| 4 | e | S/LPSC | capacity | S/LPSC | ✗ | 5.8% | 0.044 | 616.2→620.0 | 399.4→399.0 | 0.5 | 98% | 11 |
| 4 | f | S/LSPS0.45 | capacity | S/LPS0.45 | ✓ (review pairing) | 0.1% | 0.001 | 907.8→908.0 | 804.5→804.0 | 0.1 | 100% | 3 |
| 4 | f | S/LSPS0.45 | efficiency | Coulombic efficiency | ✓ (review pairing) | 0.1% | 0.006 | 89.2→100.0 | 99.9→100.0 | 12.0 | 100% | 3 |
| 4 | f | S/LPSC | capacity | S/LPSC | ✗ | 8.2% | 0.020 | 402.9→780.0 | 101.1→100.0 | 12.3 | 100% | 4 |
| 5 | l | Specific Capacity (mAh g-1) | capacity | Discharge capacity | ✓ | 3.3% | 0.086 | 1018.0→1258.0 | 1139.2→1140.0 | 21.3 | 100% | 8 |
| 5 | l | CE% | efficiency | Coulombic efficiency | ✗ | 7.1% | 0.219 | 137.7→99.3 | 99.7→99.4 | 27.7 | 100% | 4 |

### 10.1038/s41467-026-77095-x  —  34/34 curves matched, 19 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | BE | capacity | BE | ✗ | 6.9% | 0.070 | 231.8→215.0 | 124.2→125.0 | 4.6 | 98% | 8 |
| 5 | a | BE | efficiency | BE | ✗ | 10.7% | 0.188 | 99.5→96.6 | 98.7→90.5 | 5.6 | 98% | 6 |
| 5 | a | TFFE | capacity | TFFE | ✓ | 1.6% | 0.015 | 242.3→245.0 | 155.9→152.0 | 2.3 | 99% | 11 |
| 5 | a | TFFE | efficiency | TFFE | ✓ | 1.5% | 0.151 | 99.7→96.6 | 99.9→99.8 | 3.1 | 99% | 5 |
| 5 | a | FFE | capacity | FFE | ✗ | 5.5% | 0.060 | 231.5→215.0 | 150.9→146.0 | 2.7 | 98% | 7 |
| 5 | a | FFE | efficiency | FFE | ✗ | 11.3% | 0.242 | 99.1→94.3 | 95.3→88.0 | 2.8 | 98% | 6 |
| 5 | a | TFE | capacity | TFE | ✓ | 4.0% | 0.037 | 238.1→245.0 | 136.9→136.0 | 2.0 | 98% | 7 |
| 5 | a | TFE | efficiency | TFE | ✓ | 1.6% | 0.157 | 99.7→96.6 | 99.4→99.0 | 2.8 | 98% | 4 |
| 5 | e | BE | capacity | BE+1000 ppm H2O | ✗ | 6.7% | 0.132 | 300.0→300.0 | 181.2→180.0 | 0.4 | 100% | 11 |
| 5 | e | BE | efficiency | BE+1000 ppm H2O | ✗ | 9.4% | 0.297 | 99.7→95.7 | 97.2→78.6 | 15.4 | 72% | 15 |
| 5 | e | TFFE | capacity | TFFE+1000 ppm H2O | ✗ | 5.9% | 0.110 | 304.8→230.0 | 164.5→165.0 | 17.8 | 100% | 8 |
| 5 | e | TFFE | efficiency | TFFE+1000 ppm H2O | ✓ | 0.9% | 0.038 | 78.8→78.1 | 99.6→99.0 | 0.3 | 98% | 8 |
| 5 | f | BE | capacity | BE | ✓ | 2.7% | 0.063 | 200.0→180.0 | 123.2→122.0 | 6.2 | 100% | 8 |
| 5 | f | BE | efficiency | BE | ✓ | 2.0% | 0.149 | 88.0→96.5 | 99.9→99.8 | 10.1 | 100% | 8 |
| 5 | f | TFFE | capacity | TFFE | ✓ | 2.4% | 0.059 | 200.0→180.0 | 149.5→148.0 | 7.5 | 100% | 7 |
| 5 | f | TFFE | efficiency | TFFE | ✓ | 1.9% | 0.168 | 89.6→99.4 | 99.7→99.9 | 10.8 | 100% | 6 |
| 5 | g | BE | capacity | BE | ✗ | 7.9% | 0.088 | 200.0→160.0 | 66.7→65.0 | 7.3 | 100% | 6 |
| 5 | g | BE | efficiency | BE | ✗ | 5.8% | 0.260 | 80.4→87.0 | 100.1→96.5 | 13.6 | 100% | 5 |
| 5 | g | TFFE | capacity | TFFE | ✗ | 8.6% | 0.117 | 200.0→160.0 | 161.5→157.0 | 17.4 | 96% | 3 |
| 5 | g | TFFE | efficiency | TFFE | ✗ | 5.0% | 0.217 | 79.8→88.0 | 100.4→96.5 | 16.1 | 96% | 5 |
| 5 | h | BE | capacity | BE | ✓ | 1.1% | 0.029 | 200.0→200.0 | 139.4→143.0 | 1.8 | 100% | 12 |
| 5 | h | BE | efficiency | BE | ✓ | 4.0% | 0.390 | 93.0→99.6 | 95.7→92.0 | 10.5 | 100% | 9 |
| 5 | h | TFFE | capacity | TFFE | ✓ | 1.0% | 0.030 | 200.0→200.0 | 161.5→161.0 | 0.2 | 100% | 11 |
| 5 | h | TFFE | efficiency | TFFE | ✓ | 2.0% | 0.160 | 109.0→99.8 | 100.0→99.9 | 8.3 | 100% | 6 |
| 6 | b | BE | capacity | BE | ✗ | 5.1% | 0.115 | 10.4→10.0 | 6.5→6.5 | 2.4 | 100% | 10 |
| 6 | b | BE | efficiency | BE | ✓ | 1.7% | 0.141 | 97.3→99.0 | 97.7→95.0 | 4.5 | 96% | 5 |
| 6 | b | TFFE | capacity | TFFE | ✗ | 5.7% | 0.133 | 10.4→9.3 | 8.0→7.2 | 0.2 | 94% | 9 |
| 6 | b | TFFE | efficiency | TFFE | ✓ | 0.8% | 0.082 | 97.1→99.0 | 99.1→99.0 | 2.0 | 94% | 5 |
| 6 | c | BE | capacity | BE | ✗ | 11.3% | 0.207 | 9.9→10.5 | 6.3→6.0 | 6.2 | 100% | 15 |
| 6 | c | BE | efficiency | BE | ✓ | 2.4% | 0.223 | 98.2→99.5 | 100.3→99.5 | 2.2 | 100% | 3 |
| 6 | c | TFFE | capacity | TFFE | ✓ | 1.4% | 0.030 | 10.9→10.5 | 8.0→8.2 | 4.5 | 100% | 10 |
| 6 | c | TFFE | efficiency | TFFE | ✓ | 1.1% | 0.111 | 97.6→98.8 | 99.5→98.5 | 2.3 | 100% | 4 |
| 6 | d | TFFE | capacity | TFFE | ✗ | 10.9% | 0.407 | 4.5→0.6 | 3.8→3.6 | 515.6 | 98% | 14 |
| 6 | d | TFFE | efficiency | TFFE | ✓ | 4.2% | 0.138 | 97.5→95.0 | 96.9→97.0 | 2.8 | 98% | 22 |

### 10.1038/s41467-026-77604-y  —  5/5 curves matched, 5 correct, 1/1 figures predicted (excluded after review: 5 unplotted workbook column(s))

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | g | NHEA@CeOx | capacity | NHEA@CeOx | ✓ | 0.0% | 0.000 | 1000.0→1000.0 | 1000.1→1000.0 | 0.0 | 99% | 5 |
| 4 | g | Pt | capacity | Pt | ✓ | 0.0% | 0.000 | 1000.0→1000.0 | 1000.0→1000.0 | 0.0 | 100% | 6 |
| 4 | g | NHEA | capacity | NHEA | ✓ | 0.0% | 0.000 | 1000.0→1000.0 | 1000.0→1000.0 | 0.0 | 100% | 5 |
| 4 | i | Specific capacity | capacity | Specific capacity | ✓ | 0.0% | 0.000 | 600.0→600.0 | 600.0→600.0 | 0.0 | 100% | 6 |
| 4 | j | Specific capacity | capacity | Specific capacity | ✓ | 0.0% | 0.000 | 600.0→600.0 | 600.0→600.0 | 0.0 | 100% | 7 |

### 10.1038/s41467-026-77650-6  —  19/20 curves matched, 11 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | d | PLPA | capacity | PLPA | ✗ | 5.5% | 0.036 | 195.9→130.0 | 81.2→78.0 | 18.6 | 100% | 27 |
| 6 | d | PLPA | efficiency | PLPA | ✓ | 3.6% | 0.102 | 74.3→99.0 | 99.7→99.9 | 33.3 | 100% | 11 |
| 6 | d | PVPL | capacity | PVPL | ✗ | 15.1% | 0.076 | 196.4→120.0 | 21.5→20.0 | 5.7 | 100% | 16 |
| 6 | d | PVPL | efficiency | PVPL | ✓ | 0.8% | 0.051 | 96.0→99.0 | 100.0→99.9 | 3.3 | 100% | 7 |
| 6 | e | 3.2 mAh cm-2 | capacity | 3.2 mAh cm−2 at 0.1C/0.33C | ✗ | 8.1% | 0.203 | 195.4→155.0 | 122.7→122.0 | 15.9 | 100% | 3 |
| 6 | e | 3.2 mAh cm-2 | efficiency | 3.2 mAh cm−2 at 0.1C/0.33C | ✓ | 1.7% | 0.114 | 85.7→84.0 | 99.8→98.0 | 0.1 | 100% | 6 |
| 6 | e | 1.8 mAh cm-2 | capacity | 1.8 mAh cm−2 at 0.5C | ✓ | 3.0% | 0.069 | 178.2→165.0 | 145.1→143.0 | 5.2 | 100% | 3 |
| 6 | e | 1.8 mAh cm-2 | efficiency | **missing** (candidate matched elsewhere) | | | | | | | | |
| 6 | f | PLPA | capacity | PLPA | ✗ | 10.7% | 0.068 | 203.5→110.0 | 81.0→85.0 | 37.4 | 100% | 9 |
| 6 | f | PLPA | efficiency | PLPA | ✗ | 6.6% | 0.209 | 78.7→99.0 | 99.8→99.5 | 26.3 | 100% | 4 |
| 6 | f | PVPL | capacity | PVPL | ✗ | 19.6% | 0.130 | 213.2→65.0 | 4.9→5.0 | 5.4 | 100% | 7 |
| 6 | f | PVPL | efficiency | PVPL | ✗ | 9.0% | 0.373 | 84.0→99.0 | 99.0→99.5 | 17.3 | 100% | 3 |
| 6 | h | PVPL | capacity | PVPL | ✗ | 9.8% | 0.113 | 201.8→185.0 | 103.3→140.0 | 24.5 | 100% | 7 |
| 6 | h | PVPL | efficiency | PVPL | ✓ | 3.9% | 0.070 | 77.6→77.5 | 47.7→77.5 | 38.5 | 100% | 14 |
| 6 | h | PLPA | capacity | PLPA | ✓ | 2.0% | 0.031 | 211.2→160.0 | 151.6→150.0 | 22.0 | 100% | 9 |
| 6 | h | PLPA | efficiency | PLPA | ✓ | 1.1% | 0.050 | 78.6→99.5 | 97.4→99.2 | 24.2 | 100% | 7 |
| 6 | i | PVPL | capacity | PVPL | ✓ | 2.2% | 0.028 | 108.3→108.0 | 65.9→73.0 | 6.7 | 100% | 13 |
| 6 | i | PVPL | efficiency | PVPL | ✓ | 4.9% | 0.135 | 72.1→97.6 | 100.7→95.3 | 42.0 | 86% | 10 |
| 6 | i | PLPA | capacity | PLPA | ✓ | 1.2% | 0.021 | 142.9→141.0 | 133.3→133.0 | 1.0 | 100% | 16 |
| 6 | i | PLPA | efficiency | PLPA | ✓ | 0.6% | 0.058 | 99.7→99.3 | 96.3→96.0 | 0.1 | 100% | 16 |

### 10.1038/s41467-026-77667-x  —  9/10 curves matched, 7 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | TTE | capacity | TTE | ✗ | 6.0% | 0.132 | 222.4→190.0 | 139.0→143.0 | 12.8 | 100% | 4 |
| 5 | a | TTE | efficiency | TTE | ✗ | 5.6% | 0.336 | 85.0→97.0 | 98.9→97.0 | 16.3 | 100% | 3 |
| 5 | a | TFME | capacity | TFME | ✓ | 3.0% | 0.069 | 227.5→205.0 | 140.9→140.0 | 6.4 | 100% | 6 |
| 5 | a | TFME | efficiency | TFME | ✓ | 4.3% | 0.261 | 85.9→98.6 | 99.6→98.6 | 15.9 | 100% | 4 |
| 5 | c | TFME | capacity | TFME | ✓ | 1.3% | 0.025 | 207.2→206.0 | 209.6→207.0 | 0.7 | 100% | 30 |
| 5 | c | TTE | capacity | TTE | ✓ | 0.9% | 0.017 | 199.8→195.0 | 205.8→201.0 | 0.1 | 100% | 30 |
| 5 | d | Specific capacity (mAh g-1) | capacity | capacity | ✓ | 3.5% | 0.175 | 187.3→190.0 | 152.2→160.5 | 3.2 | 100% | 6 |
| 5 | d | Coulombic efficiency (%) | efficiency | Coulombic efficiency | ✓ | 4.4% | 0.163 | 84.0→99.1 | 99.9→99.9 | 18.1 | 100% | 6 |
| 5 | e | Coulombic efficiency (%) | efficiency | Coulombic efficiency | ✓ | 1.2% | 0.113 | 93.9→98.6 | 99.6→99.6 | 5.1 | 100% | 9 |
| 5 | e | – | capacity | **missing** (no prediction of that kind) | | | | | | | | |

### 10.1038/s41467-026-78041-7  —  26/31 curves matched, 21 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | HNT-SPE | capacity | HNT-SPE | ✓ | 2.1% | 0.037 | 159.2→160.0 | 156.3→158.0 | 0.5 | 93% | 11 |
| 5 | a | CNT-SPE | capacity | CNT-SPE | ✓ | 4.4% | 0.086 | 167.4→166.0 | 162.6→162.0 | 0.5 | 93% | 11 |
| 5 | a | PNT-SPE | capacity | PNT-SPE | ✓ | 2.8% | 0.056 | 168.1→168.0 | 166.3→169.0 | 1.7 | 93% | 11 |
| 5 | c | PNT-SPE | capacity | PNT-SPE | ✓ | 1.3% | 0.016 | 153.7→150.0 | 126.9→125.0 | 0.7 | 100% | 6 |
| 5 | c | PNT-SPE | efficiency | PNT-SPE | ✓ | 0.2% | 0.017 | 91.7→99.5 | 100.0→99.8 | 8.7 | 100% | 2 |
| 5 | c | CNT-SPE | capacity | CNT-SPE | ✓ | 4.4% | 0.049 | 142.4→150.0 | 111.2→110.0 | 4.7 | 100% | 6 |
| 5 | c | CNT-SPE | efficiency | CNT-SPE | ✓ | 0.1% | 0.012 | 91.3→99.5 | 99.9→99.8 | 9.2 | 100% | 2 |
| 5 | c | PV-SPE | capacity | PV-SPE | ✗ | 9.2% | 0.054 | 122.7→122.0 | 39.9→40.0 | 0.3 | 100% | 6 |
| 5 | c | PV-SPE | efficiency | PV-SPE | ✓ | 0.1% | 0.010 | 91.8→99.5 | 99.9→99.8 | 8.5 | 100% | 2 |
| 5 | c | HNT-SPE | capacity | HNT-SPE | ✗ | 5.2% | 0.049 | 146.7→150.0 | 68.0→65.0 | 3.0 | 100% | 6 |
| 5 | c | HNT-SPE | efficiency | HNT-SPE | ✓ | 0.1% | 0.011 | 91.4→99.5 | 99.9→99.8 | 9.0 | 100% | 2 |
| 5 | d | Specific capacity | capacity | PNT-SPE | ✓ | 1.9% | 0.030 | 171.5→115.0 | 105.8→103.0 | 27.9 | 100% | 8 |
| 5 | d | Coulombic efficiency | efficiency | PNT-SPE | ✓ | 2.4% | 0.103 | 87.1→99.6 | 97.3→97.6 | 13.7 | 100% | 9 |
| 5 | f | PNT-SPE | capacity | PNT-SPE | ✓ | 2.8% | 0.023 | 106.8→105.0 | 80.4→85.0 | 5.7 | 99% | 3 |
| 5 | f | PNT-SPE | efficiency | PNT-SPE | ✓ | 0.8% | 0.002 | 98.4→99.5 | 100.0→99.5 | 1.6 | 99% | 2 |
| 5 | f | CNT-SPE | capacity | CNT-SPE | ✓ | 3.9% | 0.029 | 81.2→78.0 | 77.1→74.0 | 0.1 | 98% | 2 |
| 5 | f | CNT-SPE | efficiency | CNT-SPE | ✓ | 0.7% | 0.005 | 100.2→99.5 | 116.4→99.5 | 16.2 | 100% | 2 |
| 5 | f | HNT-SPE | capacity | HNT-SPE | ✗ | 14.0% | 0.014 | 10.5→12.0 | 10.3→10.0 | 14.9 | 100% | 2 |
| 5 | f | PV-SPE | capacity | PV-SPE | ✗ | 1166.2% | 0.017 | 0.3→2.0 | 0.1→2.0 | 60.7 | 99% | 2 |
| 5 | f | PV-SPE | efficiency | PV-SPE | ✓ | 2.5% | 0.032 | 90.5→92.0 | 97.3→94.0 | 5.4 | 83% | 2 |
| 5 | f | HNT-SPE | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | – | efficiency | HNT-SPE (spurious) | | | | | | | | |
| 5 | h | NCM811 | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | h | NCM811 | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | h | LCO | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | h | LCO | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | i | capacity | capacity | PNT-SPE | ✓ | 1.6% | 0.079 | 2.4→2.4 | 2.4→2.4 | 1.9 | 98% | 11 |
| 5 | i | Coulombic efficiency | efficiency | PNT-SPE | ✓ | 0.4% | 0.041 | 99.2→99.6 | 99.9→99.7 | 0.5 | 98% | 11 |
| 5 | j | 28℃ | capacity | 28 °C 193/580 mA | ✓ | 1.6% | 0.017 | 2.2→2.1 | 1.9→1.9 | 2.9 | 96% | 5 |
| 5 | j | 28℃ | efficiency | 28 °C 193/580 mA | ✓ | 0.1% | 0.001 | 99.8→99.6 | 99.8→99.8 | 0.2 | 96% | 5 |
| 5 | j | -20℃ | capacity | -20 °C 185 mA | ✗ | 8.3% | 0.055 | 1.4→1.2 | 1.1→1.1 | 10.5 | 99% | 5 |
| 5 | j | -20℃ | efficiency | -20 °C 185 mA | ✓ | 0.3% | 0.004 | 100.0→99.5 | 27.2→99.7 | 73.0 | 99% | 4 |

### 10.1038/s41467-026-78048-0  —  10/12 curves matched, 4 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Capacity (mAh/g) | capacity | PTS-PVHL 60 °C | ✗ (review pairing) | 0.5% | 0.008 | 152.9→151.0 | 152.7→153.0 | 1.4 | 14% | 5 |
| 5 | a | Coulombic efficiency (%) | efficiency | PTS-PVHL | ✓ | 3.7% | 0.361 | 100.8→95.0 | 97.8→94.5 | 2.4 | 100% | 30 |
| 5 | a | – | capacity | PTS-PVHL −25 °C (spurious) | | | | | | | | |
| 5 | a | – | capacity | PTS-PVHL −10 °C (spurious) | | | | | | | | |
| 5 | a | – | capacity | PTS-PVHL 100 °C (spurious) | | | | | | | | |
| 5 | a | – | capacity | PTS-PVHL 120 °C (spurious) | | | | | | | | |
| 5 | b | PTS-PVHL | capacity | PTS-PVHL | ✗ | 11.6% | 0.074 | 258.7→158.0 | 101.2→130.0 | 43.1 | 100% | 10 |
| 5 | b | PTS-PVHL | efficiency | PTS-PVHL | ✓ | 3.8% | 0.154 | 89.7→96.0 | 101.0→96.0 | 12.6 | 100% | 6 |
| 5 | b | PVHL | capacity | PVHL | ✗ | 101.2% | 0.071 | 180.4→75.0 | 1.7→-3.0 | 4.9 | 100% | 10 |
| 5 | b | PVHL | efficiency | PVHL | ✓ | 5.0% | 0.030 | 89.5→95.0 | 101.4→95.0 | 13.3 | 100% | 6 |
| 5 | c | PTS-PVHL | capacity | PTS-PVHL | ✗ | 5.5% | 0.191 | 145.9→120.0 | 127.5→120.0 | 12.6 | 100% | 6 |
| 5 | c | PTS-PVHL | efficiency | PTS-PVHL | ✗ | 29.6% | 0.335 | 52.7→99.0 | 99.7→99.0 | 89.2 | 100% | 3 |
| 5 | c | PVHL | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | PVHL | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | capacity | PVHL (spurious) | | | | | | | | |
| 5 | c | – | efficiency | PVHL (spurious) | | | | | | | | |
| 5 | d | Capacity (mAh/g) | capacity | PTS-PVHL | ✓ | 1.5% | 0.043 | 194.9→190.5 | 134.7→134.7 | 1.6 | 100% | 4 |
| 5 | d | Coulombic efficiency (%) | efficiency | PTS-PVHL | ✗ | 5.9% | 0.416 | 87.8→98.0 | 96.1→96.0 | 11.6 | 100% | 2 |

### 10.1038/s41467-026-78129-0  —  12/12 curves matched, 11 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | a | Bare SPE | capacity | Bare SPE | ✓ | 0.3% | 0.004 | 154.5→155.0 | 160.3→160.0 | 0.6 | 100% | 25 |
| 6 | a | Layered SPE | capacity | Layered SPE | ✓ | 0.4% | 0.006 | 169.4→170.0 | 166.4→166.0 | 0.6 | 100% | 25 |
| 6 | b | Bare SPE | capacity | Li|Bare SPE|LFP | ✓ | 2.7% | 0.027 | 106.7→112.0 | 56.8→56.0 | 3.2 | 96% | 10 |
| 6 | b | Bare SPE | efficiency | Li|Bare SPE|LFP | ✓ | 1.4% | 0.135 | 99.4→99.0 | 99.6→97.4 | 1.8 | 96% | 5 |
| 6 | b | Layered SPE | capacity | Li|Layered SPE|LFP | ✓ | 4.0% | 0.056 | 136.7→140.0 | 112.6→116.0 | 0.4 | 100% | 11 |
| 6 | b | Layered SPE | efficiency | Li|Layered SPE|LFP | ✓ | 0.5% | 0.048 | 99.5→99.5 | 97.2→97.7 | 0.5 | 100% | 6 |
| 6 | d | Bare SPE | capacity | Li|Bare SPE|LFP | ✓ | 4.4% | 0.061 | 86.8→90.0 | 114.7→115.0 | 4.4 | 100% | 18 |
| 6 | d | Bare SPE | efficiency | Li|Bare SPE|LFP | ✗ | 5.2% | 0.139 | 98.9→79.5 | 99.4→99.5 | 24.7 | 97% | 10 |
| 6 | d | Layered SPE | capacity | Li|Layered SPE|LFP | ✓ | 2.5% | 0.050 | 159.4→160.0 | 134.7→135.0 | 0.1 | 100% | 16 |
| 6 | d | Layered SPE | efficiency | Li|Layered SPE|LFP | ✓ | 0.4% | 0.040 | 99.6→100.0 | 99.5→100.0 | 0.1 | 100% | 5 |
| 6 | e | Discharge capacity (mAh) | capacity | Li|Layered SPE|LFP pouch cell | ✓ | 1.7% | 0.097 | 6.3→6.3 | 5.4→5.4 | 1.2 | 99% | 9 |
| 6 | e | Coulombic efficiency (%) | efficiency | Li|Layered SPE|LFP pouch cell | ✓ | 0.3% | 0.027 | 99.0→98.7 | 99.0→98.8 | 0.1 | 99% | 5 |

### 10.1038/s41467-026-78701-8  —  6/7 curves matched, 6 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 3 | b | EF51 | capacity | EF51 | ✓ | 0.4% | 0.021 | 215.0→213.3 | 176.4→175.2 | 0.1 | 100% | 6 |
| 3 | b | SEF541 | capacity | SEF541 | ✓ | 0.2% | 0.010 | 215.1→215.4 | 194.8→195.1 | 0.0 | 100% | 6 |
| 5 | c | Charge capacity (mAh g−1) | capacity | SEF541 | ✓ | 1.8% | 0.180 | 333.8→340.0 | 334.1→340.0 | 0.1 | 100% | 2 |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | c | – | capacity | SEF541 (spurious) | | | | | | | | |
| 5 | e | BE | capacity | BE | ✓ | 0.9% | 0.033 | 202.6→200.0 | 156.6→155.0 | 0.2 | 100% | 6 |
| 5 | e | EF51 | capacity | EF51 | ✓ | 1.0% | 0.039 | 204.5→207.0 | 180.9→183.0 | 0.0 | 100% | 6 |
| 5 | e | SEF541 | capacity | SEF541 | ✓ | 1.3% | 0.053 | 204.0→207.0 | 187.5→190.0 | 0.1 | 100% | 6 |
| 5 | e | – | capacity | BE (spurious) | | | | | | | | |
| 5 | e | – | capacity | EF51 (spurious) | | | | | | | | |
| 5 | e | – | capacity | SEF541 (spurious) | | | | | | | | |

### 10.1038/s41467-026-79335-6  —  4/4 curves matched, 4 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | – | NiCo2-N/rGO | capacity | NiCo2-N/rGO | ✓ (review pairing) | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 100% | 3 |
| 5 | – | Co-N/rGO | capacity | Co-N/rGO | ✓ (review pairing) | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 100% | 3 |
| 5 | – | NiCo2-N/rGO | capacity | NiCo2-N/rGO | ✓ (review pairing) | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 96% | 6 |
| 5 | – | Co-N/rGO | capacity | Co-N/rGO | ✓ (review pairing) | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 100% | 5 |