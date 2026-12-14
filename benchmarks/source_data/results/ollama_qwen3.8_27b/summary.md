## Source-Data benchmark — ollama_qwen3.8_27b

- papers: 17, figures with ground truth: 22 (predicted for 22), panels: 69 (66 with ≥1 matched curve)
- curves: 222 ground truth, 223 predicted in those panels, 193 matched
- detection (matched, i.e. found and plausibly read): recall 87%, precision 87%, F1 87%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 119, FP 104, FN 103 → precision 53%, recall 54%, F1 53%, accuracy 37% (correct ÷ ground truth ∪ predicted); 62% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 0; non-cycling series ignored: 259
- misses by cause: figure not predicted 0, panel not predicted 0, dual axis collapsed 0, rejected implausible 16, candidate matched elsewhere 6, no prediction of that kind 7
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above
- reviewed exclusions (`reviewed_panels.json`): 19 workbook column(s) the figure does not draw; 5 predicted curve(s) the figure draws but the workbook omits — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. A generic capacity name (capacity, specific capacity) counts as the charge or discharge capacity it was paired with, unless the units put them on different bases. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Areal capacity | 1 | 8 | 0 | 8 | 1 | 0.0% | 0.0% | 0.0% |
| Capacity | 14 | 13 | 8 | 5 | 6 | 61.5% | 57.1% | 59.3% |
| Capacity retention | 10 | 6 | 5 | 1 | 5 | 83.3% | 50.0% | 62.5% |
| Charge capacity | 2 | 1 | 1 | 0 | 1 | 100.0% | 50.0% | 66.7% |
| Coulombic efficiency | 84 | 84 | 56 | 28 | 28 | 66.7% | 66.7% | 66.7% |
| Discharge capacity | 16 | 19 | 10 | 9 | 6 | 52.6% | 62.5% | 57.1% |
| Specific capacity | 95 | 92 | 39 | 53 | 56 | 42.4% | 41.1% | 41.7% |
| Volumetric capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 222 | 223 | 119 | 104 | 103 | 53.4% | 53.6% | 53.5% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 222 | 223 | 193 | 119 | 53% | 54% | 53% | 37% |
| capacity | 128 | 133 | 114 | 58 | 44% | 45% | 44% | 29% |
| efficiency | 84 | 84 | 73 | 56 | 67% | 67% | 67% | 50% |
| retention | 10 | 6 | 6 | 5 | 83% | 50% | 62% | 45% |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 193 | 3.3% | 62% | 80% | 0.065 | 5.0% | 1.8% | 7.2 | 100% | 69% | 6 |
| capacity | 114 | 4.8% | 52% | 71% | 0.073 | 4.0% | 2.3% | 4.2 | 100% | 74% | 6 |
| efficiency | 73 | 1.4% | 77% | 95% | 0.057 | 8.2% | 1.5% | 10.4 | 100% | 63% | 5 |
| retention | 6 | 1.8% | 83% | 83% | 0.045 | 0.0% | 0.0% | 0.4 | 100% | 67% | 6 |

### Full-curve fidelity

Panel recall 100%. Fixed-grid scores available for 193 matches (35 with reviewed plot limits). 0 unscorable. 12 pairings flagged for review.

| Point budget | Median points used | Median grid coverage | Median grid MAPE |
|---|---:|---:|---:|
| 6 | 6.0 | 100% | 2.7% |
| 24 | 6.0 | 100% | 2.6% |
| all | 6.0 | 100% | 2.6% |

Median absolute errors in reference units. Parentheses give contributing curves.

| Unit | Grid | First | Last | Abrupt transitions | Near zero |
|---|---:|---:|---:|---:|
| mah/g | 4.666 (38) | 3.725 (35) | 1.442 (20) | 11.311 (30) | – (0) |
| % | 1.102 (67) | 5.704 (67) | 1.103 (44) | 2.272 (65) | 12.000 (1) |
| mahg-1 | 9.818 (46) | 19.710 (39) | 2.056 (28) | 32.031 (40) | 14.490 (3) |
| ah | 0.326 (8) | 0.224 (8) | 0.315 (6) | 0.351 (7) | – (0) |
| mahcm-2 | 0.104 (1) | 0.012 (1) | 0.122 (1) | 0.034 (1) | – (0) |
| mah | 0.178 (1) | 0.048 (1) | – (0) | 0.156 (1) | – (0) |



### 10.1038/s41467-026-74094-w  —  9/10 curves matched, 6 correct, 1/1 figures predicted (excluded after review: 2 unplotted workbook column(s), 1 prediction(s) without a workbook column)

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Specific capacity | capacity | PVC | ✓ | 1.9% | 0.058 | 165.8→167.0 | 165.1→165.0 | 0.8 | 95% | 18 |
| 5 | a | Coulombic efficiency | efficiency | PVC | ✓ | 1.5% | 0.056 | 93.8→99.0 | 101.6→99.0 | 8.3 | 92% | 7 |
| 5 | c | Specific capacity | capacity | PVC | ✓ | 0.4% | 0.030 | 159.3→160.0 | 141.5→140.0 | 1.3 | 98% | 7 |
| 5 | c | Coulombic efficiency | efficiency | PVC | ✓ | 0.5% | 0.053 | 98.8→99.0 | 99.4→99.5 | 0.2 | 98% | 6 |
| 5 | e | PVC | efficiency | PVC | ✓ | 1.5% | 0.075 | 95.3→99.0 | 91.6→91.0 | 4.2 | 100% | 5 |
| 5 | e | PVC | capacity | PVC | ✓ | 4.8% | 0.078 | 156.3→122.0 | 106.7→107.0 | 19.4 | 100% | 6 |
| 5 | e | LE | efficiency | LE | ✗ | 8.5% | 0.306 | 93.0→99.0 | 92.7→80.0 | 18.9 | 97% | 5 |
| 5 | e | LE | capacity | LE | ✗ | 5.5% | 0.092 | 164.0→128.0 | 76.6→75.0 | 11.9 | 97% | 5 |
| 5 | f | PVC | capacity | PVC | ✗ | 22.6% | 0.306 | 163.7→158.0 | 93.2→107.0 | 10.8 | 100% | 6 |
| 5 | f | PVC | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | f | – | capacity | LE (not in workbook; excluded) | | | | | | | | |

### 10.1038/s41467-026-74573-0  —  14/15 curves matched, 7 correct, 1/1 figures predicted (excluded after review: 12 unplotted workbook column(s))

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Tri-PUDA-x@LATP | capacity | Tri-PUDA-x@LATP | ✓ | 0.1% | 0.001 | 156.1→154.0 | 113.8→114.0 | 1.1 | 100% | 5 |
| 5 | a | Tri-PUDA-x@LATP | efficiency | Tri-PUDA-x@LATP | ✓ | 2.6% | 0.255 | 97.6→100.0 | 99.7→95.0 | 7.1 | 100% | 5 |
| 5 | a | PUDA-50@LATP | capacity | PUDA-50@LATP | ✗ | 784.9% | 0.161 | 150.5→143.0 | 1.9→0.0 | 1.3 | 91% | 5 |
| 5 | a | PUDA-50@LATP | efficiency | PUDA-50@LATP | ✗ | 9.2% | 0.016 | 100.8→100.0 | 68.1→70.0 | 2.4 | 89% | 4 |
| 5 | a | PEO@LATP | capacity | PEO@LATP | ✗ | 38.6% | 0.186 | 149.1→131.0 | 9.3→5.0 | 2.4 | 93% | 4 |
| 5 | a | PEO@LATP | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | efficiency | PEO@LATP (spurious) | | | | | | | | |
| 5 | c | PEO@LATP | capacity | PEO@LATP | ✗ | 33284.4% | 0.190 | 158.5→175.0 | 139.4→35.0 | 67.9 | 84% | 8 |
| 5 | c | PUDA-50@LATP | capacity | PUDA-50@LATP | ✗ | 376.5% | 0.228 | 166.7→175.0 | 150.6→5.0 | 87.5 | 84% | 8 |
| 5 | c | Tri-PUDA-x@LATP | capacity | Tri-PUDA-x@LATP | ✓ | 4.3% | 0.039 | 168.6→175.0 | 152.8→150.0 | 4.9 | 84% | 8 |
| 5 | e | Tri-PUDA-x@LATP | capacity | Tri-PUDA-x@LATP | ✓ | 2.3% | 0.013 | 117.9→105.0 | 84.8→85.0 | 9.1 | 100% | 5 |
| 5 | e | Tri-PUDA-x@LATP | efficiency | Tri-PUDA-x@LATP | ✓ | 2.4% | 0.033 | 95.9→100.0 | 99.5→95.0 | 8.7 | 100% | 5 |
| 5 | e | PUDA-50@LATP | capacity | PUDA-50@LATP | ✗ | 277779.5% | 0.188 | 174.4→100.0 | 0.0→10.0 | 10.0 | 100% | 5 |
| 5 | e | PUDA-50@LATP | efficiency | PUDA-50@LATP | ✗ | 44.2% | 0.261 | 86.0→100.0 | 1805.7→20.0 | 2079.8 | 100% | 5 |
| 5 | f | Charge Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP | ✓ | 1.5% | 0.031 | 162.0→155.0 | 100.2→100.0 | 2.6 | 98% | 5 |
| 5 | f | Coulombic efficiency (%) | efficiency | Tri-PUDA-x@LATP | ✓ | 1.7% | 0.082 | 77.2→100.0 | 95.7→94.0 | 30.1 | 98% | 5 |

### 10.1038/s41467-026-76058-6  —  4/6 curves matched, 4 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | a | Capacity (Ah) | capacity | 13.5 Ah cell, 0.3 C / 0.5 C | ✓ | 2.5% | 0.130 | 12.9→13.5 | 10.6→11.0 | 1.0 | 100% | 11 |
| 4 | a | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 4 | a | – | efficiency | 13.5 Ah cell, 0.3 C / 0.5 C (spurious) | | | | | | | | |
| 4 | b | Capacity (Ah) | capacity | 27 Ah module, 0.3 C / 0.5 C | ✓ | 1.1% | 0.044 | 26.8→27.0 | 21.1→22.0 | 2.5 | 100% | 13 |
| 4 | b | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 4 | b | – | efficiency | 27 Ah module, 0.3 C / 0.5 C (spurious) | | | | | | | | |
| 4 | c | Capacity (Ah) | capacity | 27 Ah module without FPMC | ✓ | 1.4% | 0.135 | 27.0→27.0 | 24.4→25.0 | 2.4 | 100% | 8 |
| 4 | c | CE (%) | efficiency | 27 Ah module without FPMC | ✓ | 3.2% | 0.319 | 97.8→100.0 | 92.6→90.0 | 4.7 | 100% | 8 |

### 10.1038/s41467-026-76060-y  —  3/6 curves matched, 0 correct, 1/1 figures predicted (excluded after review: 4 prediction(s) without a workbook column)

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | h | Capacity (mAh cm-2) | capacity | AMI 12.6 mg cm-2 | ✗ | 6.6% | 0.490 | 1.5→1.5 | 1.7→1.6 | 7.2 | 100% | 4 |
| 6 | h | – | capacity | **missing** (no prediction of that kind) | | | | | | | | |
| 6 | h | – | capacity | AMI 0.3C N/P=0.7 (spurious) | | | | | | | | |
| 6 | i | AMI | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | i | OIP | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | i | – | capacity | AMI (spurious) | | | | | | | | |
| 6 | i | – | capacity | OIP (spurious) | | | | | | | | |
| 6 | i | – | efficiency | AMI (not in workbook; excluded) | | | | | | | | |
| 6 | i | – | efficiency | OIP (not in workbook; excluded) | | | | | | | | |
| 6 | j | AMI | capacity | AMI | ✗ | 6.1% | 0.124 | 187.8→190.0 | 167.9→185.0 | 8.0 | 100% | 5 |
| 6 | j | OIP | capacity | OIP | ✗ | 11.7% | 0.180 | 177.8→180.0 | 100.8→95.0 | 3.9 | 100% | 5 |
| 6 | j | – | efficiency | AMI (not in workbook; excluded) | | | | | | | | |
| 6 | j | – | efficiency | OIP (not in workbook; excluded) | | | | | | | | |

### 10.1038/s41467-026-76381-y  —  20/20 curves matched, 11 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | c | PDOL-PE/LATP | capacity | PDOL-PE/LATP | ✓ | 2.0% | 0.035 | 201.9→200.0 | 164.5→163.0 | 0.0 | 99% | 6 |
| 5 | c | PDOL-PLMT | capacity | PDOL-PLMT | ✓ | 1.6% | 0.030 | 201.3→200.0 | 182.7→181.0 | 0.3 | 99% | 6 |
| 5 | c | PDOL-PE | capacity | PDOL-PE | ✓ | 4.2% | 0.061 | 194.2→200.0 | 101.9→105.0 | 0.0 | 99% | 6 |
| 5 | d | PDOL-PE/LATP | capacity | PDOL-PE/LATP | ✗ | 15.2% | 0.161 | 194.4→200.0 | 138.7→166.0 | 11.7 | 97% | 6 |
| 5 | d | PDOL-PLMT | capacity | PDOL-PLMT | ✗ | 15.2% | 0.168 | 198.9→200.0 | 149.8→180.0 | 14.6 | 97% | 6 |
| 5 | d | PDOL-PE | capacity | PDOL-PE | ✗ | 20.3% | 0.125 | 187.2→200.0 | 57.2→78.0 | 8.4 | 97% | 6 |
| 5 | e | PDOL-PE/LATP | capacity | PDOL-PE/LATP | ✓ | 2.2% | 0.018 | 202.7→205.0 | 124.5→125.0 | 0.4 | 96% | 6 |
| 5 | e | PDOL-PLMT | capacity | PDOL-PLMT | ✓ | 1.5% | 0.016 | 201.3→205.0 | 170.9→170.0 | 2.0 | 95% | 6 |
| 5 | e | PDOL-PE | capacity | PDOL-PE | ✗ | 8.3% | 0.030 | 208.1→205.0 | 24.1→24.0 | 0.1 | 91% | 5 |
| 5 | g | PDOL-PE | capacity | PDOL-PE | ✗ | 11.3% | 0.127 | 193.2→185.0 | 152.7→165.0 | 10.2 | 93% | 9 |
| 5 | g | PDOL-PLMT | capacity | PDOL-PLMT | ✗ | 8.4% | 0.111 | 192.4→195.0 | 180.8→185.0 | 0.9 | 93% | 9 |
| 5 | g | PDOL-PE/LATP | capacity | PDOL-PE/LATP | ✗ | 8.0% | 0.094 | 180.2→185.0 | 166.5→170.0 | 0.5 | 93% | 9 |
| 6 | c | PDOL-PLMT | retention | PDOL-PLMT | ✓ | 0.6% | 0.041 | 100.0→100.0 | 85.9→85.9 | 0.0 | 100% | 6 |
| 6 | c | PDOL-PE | retention | PDOL-PE | ✗ | 72.5% | 0.188 | 100.0→100.0 | 0.0→12.0 | 12.0 | 100% | 5 |
| 6 | c | PDOL-PLMT | efficiency | PDOL-PLMT | ✓ | 0.1% | 0.005 | 100.0→99.5 | 99.5→99.5 | 0.6 | 100% | 2 |
| 6 | c | PDOL-PE | efficiency | PDOL-PE | ✗ | 9.4% | 0.168 | 92.2→90.0 | 58.8→40.0 | 19.4 | 100% | 4 |
| 6 | d | PDOL-PLMT | retention | PDOL-PLMT | ✓ | 0.1% | 0.004 | 100.0→100.0 | 85.5→85.5 | 0.0 | 100% | 4 |
| 6 | d | PDOL-PE | retention | PDOL-PE | ✓ | 4.0% | 0.050 | 100.0→100.0 | 44.2→44.0 | 0.2 | 100% | 5 |
| 6 | d | PDOL-PLMT | efficiency | PDOL-PLMT | ✓ | 0.5% | 0.049 | 99.1→99.5 | 100.0→99.5 | 0.9 | 100% | 2 |
| 6 | d | PDOL-PE | efficiency | PDOL-PE | ✓ | 0.0% | 0.002 | 98.5→99.5 | 99.5→99.5 | 1.0 | 100% | 2 |

### 10.1038/s41467-026-76505-4  —  14/14 curves matched, 6 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | j | AlC-LPSC | capacity | AlC-LPSC/NCM83 | ✗ | 10.2% | 0.274 | 174.3→248.0 | 161.5→160.0 | 28.1 | 85% | 7 |
| 4 | j | AlC-LPSC | efficiency | AlC-LPSC/NCM83 | ✓ | 1.4% | 0.048 | 81.9→85.0 | 111.2→115.0 | 0.4 | 88% | 8 |
| 4 | j | LPSC | capacity | LPSC/NCM83 | ✗ | 7.8% | 0.213 | 172.3→248.0 | 149.4→145.0 | 28.2 | 85% | 7 |
| 4 | j | LPSC | efficiency | LPSC/NCM83 | ✓ | 1.3% | 0.038 | 85.8→92.0 | 115.3→115.0 | 9.4 | 88% | 8 |
| 5 | a | LPSC | capacity | LPSC | ✗ | 6.2% | 0.082 | 164.0→175.0 | 83.1→82.0 | 3.8 | 99% | 11 |
| 5 | a | AlC-LPSC | capacity | AlC-LPSC | ✓ | 3.4% | 0.050 | 167.1→175.8 | 119.7→119.0 | 3.9 | 99% | 11 |
| 5 | d | LPSC | capacity | LPSC | ✗ | 20.3% | 0.331 | 176.1→120.0 | 102.6→80.0 | 8.4 | 97% | 7 |
| 5 | d | LPSC | efficiency | LPSC | ✗ | 5.8% | 0.080 | 77.7→95.0 | 100.0→97.0 | 26.5 | 97% | 5 |
| 5 | d | AlC-LPSC | capacity | AlC-LPSC | ✗ | 11.6% | 0.198 | 172.1→125.0 | 107.2→110.0 | 25.7 | 100% | 9 |
| 5 | d | AlC-LPSC | efficiency | AlC-LPSC | ✓ | 3.4% | 0.101 | 79.3→98.0 | 100.0→100.0 | 24.1 | 100% | 7 |
| 5 | g | Figure.5g | capacity | AlC-LPSC | ✗ (review pairing) | 12.1% | 0.180 | 165.1→110.0 | 87.6→100.0 | 37.9 | 100% | 5 |
| 5 | g | Figure.5g | efficiency | AlC-LPSC | ✗ (review pairing) | 8.4% | 0.036 | 69.0→98.0 | 100.1→100.0 | 43.0 | 100% | 5 |
| 5 | h | Figure.5h | capacity | AlC-LPSC | ✓ (review pairing) | 5.0% | 0.158 | 176.1→146.0 | 125.6→125.0 | 14.3 | 100% | 5 |
| 5 | h | Figure.5h | efficiency | AlC-LPSC | ✓ (review pairing) | 4.7% | 0.173 | 79.4→98.0 | 100.0→100.0 | 23.9 | 100% | 5 |

### 10.1038/s41467-026-76535-y  —  2/6 curves matched, 2 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | c | CCCV cell2 | retention | CC-CV charging | ✓ (review pairing) | 0.3% | 0.015 | 100.0→100.0 | 80.5→80.0 | 0.5 | 100% | 7 |
| 4 | c | Smart cell2 | retention | Smart charging | ✓ (review pairing) | 3.0% | 0.108 | 100.0→102.0 | 80.0→80.0 | 1.6 | 100% | 10 |
| 4 | c | CCCV cell1 | retention | **missing** (candidate matched elsewhere) | | | | | | | | |
| 4 | c | CCCV cell3 | retention | **missing** (candidate matched elsewhere) | | | | | | | | |
| 4 | c | Smart cell1 | retention | **missing** (candidate matched elsewhere) | | | | | | | | |
| 4 | c | Smart cell3 | retention | **missing** (candidate matched elsewhere) | | | | | | | | |

### 10.1038/s41467-026-76953-y  —  10/10 curves matched, 4 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | d | S/LSPS0.45 | capacity | S/LSPS0.45 | ✗ | 13.8% | 0.153 | 1358.9→1420.0 | 1080.5→1272.0 | 10.1 | 52% | 6 |
| 4 | d | S/LPSC | capacity | S/LPSC | ✗ | 19.8% | 0.162 | 1279.1→1320.0 | 713.6→300.0 | 33.1 | 52% | 6 |
| 4 | e | S/LSPS0.45 | capacity | S/LSPS0.45 | ✓ | 2.5% | 0.035 | 1097.0→1180.0 | 958.6→958.0 | 6.2 | 100% | 5 |
| 4 | e | S/LSPS0.45 | efficiency | S/LSPS0.45 | ✓ | 0.6% | 0.062 | 96.7→99.5 | 99.9→99.9 | 3.0 | 100% | 5 |
| 4 | e | S/LPSC | capacity | S/LPSC | ✗ | 8.0% | 0.073 | 842.5→700.0 | 399.4→400.0 | 9.7 | 100% | 6 |
| 4 | e | – | efficiency | S/LPSC (spurious) | | | | | | | | |
| 4 | f | S/LSPS0.45 | capacity | S/LSPS0.45 | ✓ | 4.9% | 0.051 | 907.8→800.0 | 804.5→800.0 | 11.4 | 100% | 4 |
| 4 | f | S/LSPS0.45 | efficiency | S/LSPS0.45 | ✓ | 2.9% | 0.234 | 89.2→99.5 | 99.9→99.9 | 11.6 | 100% | 4 |
| 4 | f | S/LPSC | capacity | S/LPSC | ✗ | 19.4% | 0.082 | 402.9→200.0 | 101.1→100.0 | 24.9 | 100% | 3 |
| 4 | f | – | efficiency | S/LPSC (spurious) | | | | | | | | |
| 5 | l | Specific Capacity (mAh g-1) | capacity | Discharge capacity | ✗ | 5.3% | 0.134 | 1018.0→1260.0 | 1139.2→1150.0 | 20.6 | 100% | 5 |
| 5 | l | CE% | efficiency | Coulombic efficiency | ✗ | 6.3% | 0.191 | 137.7→98.0 | 99.7→99.0 | 28.6 | 100% | 5 |

### 10.1038/s41467-026-77095-x  —  29/34 curves matched, 18 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | BE | capacity | BE | ✓ | 4.4% | 0.041 | 300.0→220.0 | 125.4→120.0 | 12.8 | 99% | 6 |
| 5 | a | BE | efficiency | BE | ✗ | 5.9% | 0.102 | 88.0→99.0 | 99.2→90.0 | 21.9 | 99% | 6 |
| 5 | a | TFFE | capacity | TFFE | ✗ | 45.3% | 0.470 | 300.0→310.0 | 155.9→155.0 | 2.0 | 100% | 6 |
| 5 | a | TFFE | efficiency | TFFE | ✓ | 0.1% | 0.012 | 93.3→99.0 | 99.9→99.8 | 6.3 | 100% | 6 |
| 5 | a | FFE | capacity | FFE | ✗ | 7.5% | 0.072 | 300.0→230.0 | 153.3→135.0 | 7.6 | 99% | 6 |
| 5 | a | FFE | efficiency | FFE | ✓ | 3.1% | 0.065 | 84.8→99.0 | 96.8→94.0 | 19.2 | 99% | 6 |
| 5 | a | TFE | capacity | TFE | ✓ | 3.5% | 0.033 | 300.0→240.0 | 136.7→140.0 | 12.8 | 100% | 6 |
| 5 | a | TFE | efficiency | TFE | ✓ | 3.1% | 0.306 | 93.8→99.0 | 99.3→93.0 | 11.9 | 100% | 6 |
| 5 | e | BE | capacity | BE+1000 ppm H2O | ✗ | 5.7% | 0.083 | 300.0→230.0 | 181.2→175.0 | 15.7 | 100% | 6 |
| 5 | e | BE | efficiency | BE+1000 ppm H2O | ✓ | 3.4% | 0.113 | 90.2→99.0 | 97.2→90.0 | 16.9 | 100% | 6 |
| 5 | e | TFFE | efficiency | TFFE+1000 ppm H2O | ✓ | 0.1% | 0.006 | 78.8→99.0 | 99.7→99.8 | 25.7 | 100% | 6 |
| 5 | e | TFFE | capacity | **missing** (candidate matched elsewhere) | | | | | | | | |
| 5 | e | – | capacity | TFFE+1000 ppm H2O (spurious) | | | | | | | | |
| 5 | f | BE | capacity | BE | ✓ | 2.9% | 0.063 | 200.0→180.0 | 123.2→120.0 | 5.1 | 100% | 7 |
| 5 | f | TFFE | efficiency | TFFE | ✓ | 0.2% | 0.023 | 89.6→99.0 | 99.7→99.8 | 10.4 | 100% | 6 |
| 5 | f | BE | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | TFFE | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | – | capacity | TFFE (spurious) | | | | | | | | |
| 5 | f | – | efficiency | BE (spurious) | | | | | | | | |
| 5 | g | BE | capacity | BE | ✗ | 12.9% | 0.106 | 200.0→110.0 | 66.7→70.0 | 30.3 | 100% | 7 |
| 5 | g | BE | efficiency | BE | ✗ | 9.3% | 0.457 | 80.4→99.0 | 100.1→84.0 | 39.7 | 100% | 7 |
| 5 | g | TFFE | capacity | TFFE | ✗ | 21.4% | 0.246 | 200.0→210.0 | 164.2→160.0 | 5.9 | 90% | 6 |
| 5 | g | TFFE | efficiency | TFFE | ✓ | 0.2% | 0.011 | 79.8→99.0 | 99.5→99.8 | 23.9 | 90% | 6 |
| 5 | h | BE | capacity | BE | ✓ | 4.1% | 0.110 | 200.0→200.0 | 139.4→140.0 | 0.3 | 100% | 6 |
| 5 | h | TFFE | capacity | TFFE | ✗ | 14.8% | 0.445 | 200.0→230.0 | 162.6→160.0 | 11.7 | 97% | 6 |
| 5 | h | TFFE | efficiency | TFFE | ✓ | 0.3% | 0.021 | 109.0→99.0 | 99.3→99.8 | 9.7 | 97% | 6 |
| 5 | h | BE | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | h | – | efficiency | BE (spurious) | | | | | | | | |
| 6 | b | BE | capacity | BE | ✓ | 4.0% | 0.093 | 10.4→10.2 | 6.5→6.5 | 1.2 | 100% | 6 |
| 6 | b | BE | efficiency | BE | ✓ | 1.4% | 0.114 | 97.3→98.0 | 98.0→90.0 | 8.9 | 100% | 6 |
| 6 | b | TFFE | capacity | TFFE | ✗ | 6.4% | 0.147 | 10.4→10.2 | 8.0→8.2 | 3.2 | 94% | 6 |
| 6 | b | TFFE | efficiency | TFFE | ✓ | 0.8% | 0.081 | 97.1→98.0 | 99.1→98.0 | 2.0 | 94% | 6 |
| 6 | c | BE | capacity | BE | ✗ | 5.0% | 0.084 | 9.9→10.3 | 6.3→6.5 | 0.2 | 100% | 5 |
| 6 | c | TFFE | capacity | TFFE | ✓ | 4.1% | 0.087 | 10.9→10.4 | 8.0→8.0 | 3.3 | 100% | 6 |
| 6 | c | TFFE | efficiency | TFFE | ✓ | 0.6% | 0.057 | 97.6→98.0 | 99.5→98.0 | 1.9 | 100% | 6 |
| 6 | c | BE | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 6 | c | – | efficiency | BE (spurious) | | | | | | | | |
| 6 | d | TFFE | capacity | TFFE | ✓ | 4.1% | 0.143 | 4.5→4.5 | 3.8→3.9 | 2.2 | 98% | 6 |
| 6 | d | TFFE | efficiency | TFFE | ✗ | 6.6% | 0.207 | 97.5→95.0 | 96.9→98.0 | 3.8 | 98% | 6 |

### 10.1038/s41467-026-77604-y  —  5/5 curves matched, 5 correct, 1/1 figures predicted (excluded after review: 5 unplotted workbook column(s))

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | g | NHEA@CeOx | capacity | NHEA@CeOx | ✓ | 0.0% | 0.001 | 1000.0→1000.0 | 1000.1→1000.0 | 0.0 | 99% | 3 |
| 4 | g | Pt | capacity | Pt | ✓ | 0.0% | 0.000 | 1000.0→1000.0 | 1000.0→1000.0 | 0.0 | 100% | 3 |
| 4 | g | NHEA | capacity | NHEA | ✓ | 0.0% | 0.000 | 1000.0→1000.0 | 1000.0→1000.0 | 0.0 | 98% | 3 |
| 4 | i | Specific capacity | capacity | NHEA@CeOx | ✓ | 0.0% | 0.000 | 600.0→600.0 | 600.0→600.0 | 0.0 | 100% | 3 |
| 4 | j | Specific capacity | capacity | NHEA@CeOx | ✓ | 0.0% | 0.000 | 600.0→600.0 | 600.0→600.0 | 0.0 | 100% | 3 |

### 10.1038/s41467-026-77650-6  —  20/20 curves matched, 15 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | d | PLPA | capacity | PLPA | ✓ | 4.4% | 0.022 | 195.9→130.0 | 81.2→85.0 | 23.9 | 100% | 5 |
| 6 | d | PLPA | efficiency | PLPA | ✓ | 0.4% | 0.014 | 74.3→98.0 | 99.7→99.0 | 33.2 | 100% | 5 |
| 6 | d | PVPL | capacity | PVPL | ✗ | 19.3% | 0.082 | 196.4→130.0 | 21.5→25.0 | 8.3 | 100% | 5 |
| 6 | d | PVPL | efficiency | PVPL | ✓ | 0.7% | 0.043 | 96.0→98.0 | 100.0→99.0 | 3.2 | 100% | 4 |
| 6 | e | 3.2 mAh cm-2 | capacity | 3.2 mAh cm-2 at 0.1C/0.33C | ✓ | 2.4% | 0.044 | 195.4→160.0 | 123.4→125.0 | 14.9 | 94% | 5 |
| 6 | e | 3.2 mAh cm-2 | efficiency | 3.2 mAh cm-2 at 0.1C/0.33C | ✓ | 0.1% | 0.009 | 85.7→99.0 | 99.7→99.5 | 15.9 | 94% | 5 |
| 6 | e | 1.8 mAh cm-2 | capacity | 1.8 mAh cm-2 at 0.5C | ✓ | 2.2% | 0.044 | 178.2→160.0 | 145.7→150.0 | 12.0 | 94% | 5 |
| 6 | e | 1.8 mAh cm-2 | efficiency | 1.8 mAh cm-2 at 0.5C | ✓ | 0.2% | 0.009 | 83.7→99.0 | 99.4→99.5 | 18.3 | 94% | 5 |
| 6 | f | PLPA | capacity | PLPA | ✓ | 3.0% | 0.010 | 203.5→110.0 | 81.1→85.0 | 37.4 | 92% | 6 |
| 6 | f | PLPA | efficiency | PLPA | ✓ | 0.4% | 0.015 | 78.7→99.0 | 99.9→99.5 | 26.4 | 92% | 5 |
| 6 | f | PVPL | capacity | PVPL | ✗ | 19.6% | 0.018 | 213.2→110.0 | 4.9→5.0 | 2.2 | 100% | 5 |
| 6 | f | PVPL | efficiency | PVPL | ✓ | 0.4% | 0.018 | 84.0→99.0 | 99.0→99.5 | 17.3 | 100% | 5 |
| 6 | h | PVPL | capacity | PVPL | ✓ | 1.3% | 0.016 | 201.8→180.0 | 103.3→100.0 | 4.4 | 100% | 6 |
| 6 | h | PVPL | efficiency | PVPL | ✗ | 14.0% | 0.134 | 77.6→99.0 | 47.7→80.0 | 19.3 | 100% | 6 |
| 6 | h | PLPA | capacity | PLPA | ✗ | 16.8% | 0.266 | 211.2→225.0 | 151.6→150.0 | 5.1 | 100% | 6 |
| 6 | h | PLPA | efficiency | PLPA | ✓ | 1.1% | 0.052 | 78.6→99.0 | 97.4→99.5 | 23.4 | 100% | 6 |
| 6 | i | PVPL | capacity | PVPL | ✗ | 6.1% | 0.073 | 108.3→110.0 | 80.9→70.0 | 11.1 | 96% | 6 |
| 6 | i | PVPL | efficiency | PVPL | ✓ | 1.2% | 0.041 | 72.1→99.0 | 98.1→99.5 | 35.6 | 96% | 6 |
| 6 | i | PLPA | capacity | PLPA | ✓ | 1.9% | 0.033 | 142.9→140.0 | 133.3→140.0 | 6.7 | 100% | 6 |
| 6 | i | PLPA | efficiency | PLPA | ✓ | 0.9% | 0.089 | 99.7→99.0 | 96.3→99.5 | 4.0 | 100% | 6 |

### 10.1038/s41467-026-77667-x  —  4/10 curves matched, 3 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | TTE | efficiency | TTE | ✓ | 0.7% | 0.047 | 85.0→98.0 | 98.9→98.0 | 16.3 | 100% | 4 |
| 5 | a | TFME | efficiency | TFME | ✓ | 0.3% | 0.024 | 85.9→99.0 | 99.6→99.9 | 15.0 | 100% | 5 |
| 5 | a | TTE | capacity | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | a | TFME | capacity | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | a | – | capacity | TTE (spurious) | | | | | | | | |
| 5 | a | – | capacity | TFME (spurious) | | | | | | | | |
| 5 | c | TFME | capacity | TFME | ✗ | 17.4% | 0.357 | 207.2→190.0 | 209.6→155.0 | 19.6 | 100% | 6 |
| 5 | c | TTE | capacity | **missing** (candidate matched elsewhere) | | | | | | | | |
| 5 | c | – | efficiency | TFME (spurious) | | | | | | | | |
| 5 | d | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | d | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | d | – | capacity | TTE (spurious) | | | | | | | | |
| 5 | d | – | capacity | TFME (spurious) | | | | | | | | |
| 5 | e | Coulombic efficiency (%) | efficiency | Li||NCM811 | ✓ | 0.2% | 0.019 | 93.9→99.0 | 99.6→99.5 | 5.6 | 100% | 5 |
| 5 | e | – | capacity | **missing** (no prediction of that kind) | | | | | | | | |

### 10.1038/s41467-026-78041-7  —  27/31 curves matched, 15 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | HNT-SPE | capacity | HNT-SPE | ✓ | 2.4% | 0.041 | 159.1→160.0 | 156.8→160.0 | 1.4 | 91% | 11 |
| 5 | a | CNT-SPE | capacity | CNT-SPE | ✓ | 2.1% | 0.040 | 167.4→163.0 | 163.2→163.0 | 2.5 | 91% | 11 |
| 5 | a | PNT-SPE | capacity | PNT-SPE | ✓ | 1.1% | 0.022 | 167.7→165.0 | 166.7→165.0 | 0.6 | 91% | 11 |
| 5 | c | PNT-SPE | capacity | PNT-SPE | ✗ | 26.8% | 0.305 | 153.7→150.0 | 126.9→75.0 | 32.6 | 100% | 3 |
| 5 | c | PNT-SPE | efficiency | PNT-SPE | ✓ | 0.0% | 0.003 | 91.7→100.0 | 100.0→100.0 | 9.0 | 100% | 3 |
| 5 | c | CNT-SPE | capacity | CNT-SPE | ✗ | 6.8% | 0.070 | 142.4→150.0 | 111.2→120.0 | 1.9 | 100% | 3 |
| 5 | c | CNT-SPE | efficiency | CNT-SPE | ✓ | 0.5% | 0.050 | 91.3→100.0 | 99.9→99.0 | 10.5 | 100% | 3 |
| 5 | c | PV-SPE | capacity | PV-SPE | ✗ | 6.4% | 0.039 | 122.7→120.0 | 39.9→40.0 | 0.8 | 100% | 3 |
| 5 | c | PV-SPE | efficiency | PV-SPE | ✓ | 4.8% | 0.481 | 91.8→100.0 | 99.9→93.0 | 15.8 | 100% | 3 |
| 5 | c | HNT-SPE | capacity | HNT-SPE | ✗ | 20.0% | 0.131 | 146.7→150.0 | 68.0→90.0 | 13.7 | 100% | 3 |
| 5 | c | HNT-SPE | efficiency | HNT-SPE | ✓ | 1.4% | 0.135 | 91.4→100.0 | 99.9→98.0 | 11.3 | 100% | 3 |
| 5 | d | Specific capacity | capacity | PNT-SPE | ✗ | 7.0% | 0.110 | 171.5→103.0 | 105.8→103.0 | 38.3 | 100% | 3 |
| 5 | d | Coulombic efficiency | efficiency | PNT-SPE | ✓ | 0.0% | 0.001 | 87.1→100.0 | 97.3→92.0 | 19.7 | 100% | 3 |
| 5 | f | PNT-SPE | capacity | PNT-SPE | ✓ | 4.2% | 0.035 | 106.8→100.0 | 80.4→77.0 | 1.8 | 99% | 3 |
| 5 | f | PNT-SPE | efficiency | PNT-SPE | ✗ | 6.0% | 0.012 | 98.4→100.0 | 100.0→92.0 | 9.6 | 99% | 3 |
| 5 | f | PV-SPE | capacity | PV-SPE | ✗ | 55581.8% | 0.467 | 0.3→80.0 | 0.1→40.0 | 10.7 | 99% | 3 |
| 5 | f | PV-SPE | efficiency | PV-SPE | ✗ | 6.0% | 0.077 | 89.0→100.0 | 97.3→88.0 | 21.3 | 99% | 3 |
| 5 | f | CNT-SPE | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | CNT-SPE | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | HNT-SPE | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | HNT-SPE | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | – | capacity | CNT-SPE (spurious) | | | | | | | | |
| 5 | f | – | efficiency | CNT-SPE (spurious) | | | | | | | | |
| 5 | f | – | capacity | HNT-SPE (spurious) | | | | | | | | |
| 5 | f | – | efficiency | HNT-SPE (spurious) | | | | | | | | |
| 5 | h | NCM811 | capacity | LCO coin cell, 4.5 V, 100 mA·g⁻¹ | ✗ (review pairing) | 50.3% | 0.428 | 207.9→260.0 | 164.6→260.0 | 20.9 | 97% | 3 |
| 5 | h | NCM811 | efficiency | NCM811 coin cell, 4.4 V, 90 mA·g⁻¹ | ✓ | 1.4% | 0.015 | 96.3→100.0 | 99.9→98.0 | 5.8 | 97% | 3 |
| 5 | h | LCO | capacity | NCM811 coin cell, 4.4 V, 90 mA·g⁻¹ | ✗ (review pairing) | 13.0% | 0.101 | 208.7→200.0 | 149.8→170.0 | 13.2 | 96% | 3 |
| 5 | h | LCO | efficiency | LCO coin cell, 4.5 V, 100 mA·g⁻¹ | ✓ | 0.1% | 0.000 | 92.5→100.0 | 99.9→100.0 | 8.0 | 96% | 3 |
| 5 | i | capacity | capacity | PNT-SPE | ✓ | 3.0% | 0.142 | 2.9→2.5 | 2.4→2.5 | 15.8 | 99% | 3 |
| 5 | i | Coulombic efficiency | efficiency | PNT-SPE | ✓ | 1.2% | 0.118 | 96.2→100.0 | 99.9→97.9 | 5.9 | 99% | 3 |
| 5 | j | 28℃ | capacity | 28 °C 193/580 mA | ✓ | 0.4% | 0.004 | 2.0→2.0 | 1.9→1.9 | 2.2 | 97% | 3 |
| 5 | j | 28℃ | efficiency | 28 °C 193/580 mA | ✓ | 2.8% | 0.028 | 93.0→100.0 | 99.8→95.2 | 12.2 | 97% | 3 |
| 5 | j | -20℃ | capacity | -20 °C 185 mA | ✗ | 5.4% | 0.032 | 2.0→1.1 | 1.1→1.0 | 35.4 | 97% | 3 |
| 5 | j | -20℃ | efficiency | -20 °C 185 mA | ✗ | 6.3% | 0.086 | 72.1→100.0 | 99.9→91.6 | 46.9 | 97% | 3 |

### 10.1038/s41467-026-78048-0  —  11/12 curves matched, 6 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Capacity (mAh/g) | capacity | PTS-PVHL | ✓ | 4.4% | 0.052 | 67.1→60.0 | 159.9→165.0 | 36.7 | 100% | 30 |
| 5 | a | Coulombic efficiency (%) | efficiency | PTS-PVHL | ✓ | 2.2% | 0.222 | 100.8→95.0 | 97.8→99.0 | 7.1 | 100% | 7 |
| 5 | b | PTS-PVHL | capacity | PTS-PVHL | ✗ | 7.2% | 0.058 | 258.7→150.0 | 101.2→100.0 | 27.5 | 100% | 10 |
| 5 | b | PTS-PVHL | efficiency | PTS-PVHL | ✓ | 2.1% | 0.086 | 89.7→95.0 | 101.0→99.0 | 8.4 | 100% | 6 |
| 5 | b | PVHL | capacity | PVHL | ✗ | 29.3% | 0.053 | 180.4→80.0 | 2.4→0.0 | 1.3 | 89% | 9 |
| 5 | b | PVHL | efficiency | PVHL | ✓ | 4.2% | 0.026 | 89.5→90.0 | 101.3→97.0 | 5.4 | 89% | 5 |
| 5 | c | PTS-PVHL | capacity | PTS-PVHL | ✗ | 5.4% | 0.189 | 145.9→120.0 | 127.5→135.0 | 25.1 | 100% | 9 |
| 5 | c | PTS-PVHL | efficiency | PTS-PVHL | ✗ | 16.5% | 0.189 | 52.7→95.0 | 99.7→99.0 | 85.0 | 100% | 5 |
| 5 | c | PVHL | efficiency | PVHL | ✗ | 28.8% | 0.214 | 99.7→90.0 | 52.2→97.0 | 55.5 | 91% | 4 |
| 5 | c | PVHL | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | capacity | PVHL (spurious) | | | | | | | | |
| 5 | d | Capacity (mAh/g) | capacity | PTS-PVHL | ✓ | 3.2% | 0.085 | 194.9→190.0 | 134.7→135.0 | 2.0 | 100% | 7 |
| 5 | d | Coulombic efficiency (%) | efficiency | PTS-PVHL | ✓ | 4.2% | 0.311 | 87.8→95.0 | 96.1→99.0 | 5.3 | 100% | 4 |

### 10.1038/s41467-026-78129-0  —  12/12 curves matched, 9 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | a | Bare SPE | capacity | Bare SPE | ✓ | 0.9% | 0.010 | 154.5→155.0 | 160.3→161.0 | 0.1 | 100% | 25 |
| 6 | a | Layered SPE | capacity | Layered SPE | ✓ | 1.6% | 0.026 | 169.4→170.0 | 166.4→168.0 | 0.6 | 100% | 25 |
| 6 | b | Bare SPE | capacity | Li|Bare SPE|LFP | ✗ | 19.5% | 0.173 | 111.8→112.0 | 56.1→60.0 | 3.4 | 100% | 10 |
| 6 | b | Bare SPE | efficiency | Li|Bare SPE|LFP | ✓ | 1.8% | 0.175 | 94.0→95.0 | 99.7→98.0 | 2.9 | 100% | 10 |
| 6 | b | Layered SPE | capacity | Li|Layered SPE|LFP | ✓ | 3.2% | 0.045 | 136.7→135.0 | 112.6→110.0 | 0.9 | 100% | 11 |
| 6 | b | Layered SPE | efficiency | Li|Layered SPE|LFP | ✓ | 0.9% | 0.089 | 99.5→98.0 | 97.2→99.0 | 3.3 | 100% | 6 |
| 6 | d | Bare SPE | capacity | Li|Bare SPE|LFP | ✗ | 8.6% | 0.121 | 86.8→85.0 | 114.7→118.0 | 6.7 | 100% | 15 |
| 6 | d | Bare SPE | efficiency | Li|Bare SPE|LFP | ✗ | 5.2% | 0.138 | 89.7→100.0 | 99.4→101.0 | 9.8 | 100% | 8 |
| 6 | d | Layered SPE | capacity | Li|Layered SPE|LFP | ✓ | 3.4% | 0.062 | 159.4→160.0 | 134.7→138.0 | 1.8 | 100% | 9 |
| 6 | d | Layered SPE | efficiency | Li|Layered SPE|LFP | ✓ | 0.4% | 0.041 | 99.6→100.0 | 99.5→100.0 | 0.1 | 100% | 5 |
| 6 | e | Discharge capacity (mAh) | capacity | Li|Layered SPE|LFP pouch cell | ✓ | 3.3% | 0.190 | 6.3→6.3 | 5.4→5.4 | 1.2 | 99% | 11 |
| 6 | e | Coulombic efficiency (%) | efficiency | Li|Layered SPE|LFP pouch cell | ✓ | 0.1% | 0.006 | 99.0→99.0 | 99.0→99.0 | 0.0 | 99% | 6 |

### 10.1038/s41467-026-78701-8  —  5/7 curves matched, 5 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 3 | b | EF51 | capacity | EF51 | ✓ | 0.7% | 0.036 | 215.0→213.0 | 176.4→175.0 | 0.1 | 100% | 6 |
| 3 | b | SEF541 | capacity | SEF541 | ✓ | 0.7% | 0.040 | 215.1→216.0 | 194.8→195.0 | 0.3 | 100% | 6 |
| 3 | b | – | capacity | SEF541 (spurious) | | | | | | | | |
| 3 | b | – | capacity | EF51 (spurious) | | | | | | | | |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | c | – | capacity | SEF541 (spurious) | | | | | | | | |
| 5 | c | – | capacity | SEF541 (spurious) | | | | | | | | |
| 5 | e | BE | capacity | BE | ✓ | 1.1% | 0.042 | 202.6→200.0 | 156.6→155.0 | 0.2 | 100% | 6 |
| 5 | e | EF51 | capacity | EF51 | ✓ | 0.5% | 0.019 | 204.5→205.0 | 180.9→182.0 | 0.3 | 100% | 6 |
| 5 | e | SEF541 | capacity | SEF541 | ✓ | 1.2% | 0.047 | 204.0→205.0 | 187.5→190.0 | 0.8 | 100% | 6 |
| 5 | e | – | capacity | BE (spurious) | | | | | | | | |
| 5 | e | – | capacity | EF51 (spurious) | | | | | | | | |
| 5 | e | – | capacity | SEF541 (spurious) | | | | | | | | |

### 10.1038/s41467-026-79335-6  —  4/4 curves matched, 3 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | – | NiCo2-N/rGO | capacity | NiCo2-N/rGO | ✗ (review pairing) | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 56% | 3 |
| 5 | – | Co-N/rGO | capacity | Co-N/rGO | ✓ (review pairing) | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 100% | 3 |
| 5 | – | NiCo2-N/rGO | capacity | NiCo2-N/rGO | ✓ (review pairing) | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 96% | 3 |
| 5 | – | Co-N/rGO | capacity | Co-N/rGO | ✓ (review pairing) | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 100% | 3 |