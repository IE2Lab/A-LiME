## Source-Data benchmark — ollama_qwen3.8_27b

- papers: 17, figures with ground truth: 23 (predicted for 23), panels: 49 (40 with ≥1 matched curve)
- curves: 258 ground truth, 264 predicted in those panels, 179 matched
- detection (matched, i.e. found and plausibly read): recall 69%, precision 68%, F1 69%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 86, FP 178, FN 172 → precision 33%, recall 33%, F1 33%, accuracy 20% (correct ÷ ground truth ∪ predicted); 48% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: 0; non-cycling series ignored: 134
- misses by cause: figure not predicted 0, panel not predicted 32, dual axis collapsed 0, rejected implausible 41, no prediction of that kind 6
- not benchmarkable (no figure image on disk): 0 figure(s), 0 curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Capacity retention | 14 | 11 | 4 | 7 | 10 | 36.4% | 28.6% | 32.0% |
| Charge capacity | 10 | 0 | 0 | 0 | 10 | – | 0.0% | 0.0% |
| Coulombic efficiency | 79 | 82 | 36 | 46 | 43 | 43.9% | 45.6% | 44.7% |
| Discharge capacity | 20 | 66 | 6 | 60 | 14 | 9.1% | 30.0% | 14.0% |
| Specific capacity | 135 | 105 | 23 | 82 | 112 | 21.9% | 17.0% | 19.2% |
| Micro-average | 258 | 264 | 69 | 195 | 189 | 26.1% | 26.7% | 26.4% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 258 | 264 | 179 | 86 | 33% | 33% | 33% | 20% |
| capacity | 165 | 171 | 115 | 46 | 27% | 28% | 27% | 16% |
| efficiency | 79 | 82 | 57 | 36 | 44% | 46% | 45% | 29% |
| retention | 14 | 11 | 7 | 4 | 36% | 29% | 32% | 19% |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 179 | 4.5% | 55% | 70% | 0.041 | 5.3% | 3.0% | 6.7 | 100% | 0% | 6 |
| capacity | 115 | 6.4% | 44% | 60% | 0.041 | 4.2% | 4.1% | 4.7 | 100% | 0% | 6 |
| efficiency | 57 | 0.9% | 75% | 91% | 0.031 | 8.9% | 0.9% | 11.7 | 100% | 0% | 4 |
| retention | 7 | 1.6% | 57% | 57% | 0.105 | 5.0% | 0.5% | 4.5 | 100% | 0% | 9 |



### 10.1038/s41467-026-74094-w  —  15/15 curves matched, 5 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | – | Specific capacity | capacity | PVC-24h capacity | ✓ | 1.3% | 0.004 | 167.4→167.0 | 165.1→165.0 | 0.2 | 92% | 13 |
| 5 | – | Coulombic efficiency | efficiency | LE CE 5C | ✓ | 4.0% | 0.144 | 93.8→90.0 | 99.1→30.0 | 72.4 | 100% | 5 |
| 5 | – | Specific capacity | capacity | 0.2C | ✗ | 69.2% | 0.022 | 0.3→3.5 | 18.4→2.5 | 6430.2 | 100% | 7 |
| 5 | – | Specific capacity | capacity | PVC-24h capacity 1C | ✓ | 1.6% | 0.006 | 159.3→155.0 | 141.5→141.0 | 2.2 | 98% | 11 |
| 5 | – | Coulombic efficiency | efficiency | PVC-24h CE | ✗ | 4.5% | 0.453 | 99.7→98.0 | 99.9→97.0 | 1.3 | 6% | 13 |
| 5 | – | Specific capacity | capacity | 5C | ✗ | 77.4% | 0.040 | 0.0→3.5 | 31.4→2.5 | – | 13% | 6 |
| 5 | – | cycle1 | efficiency | PVC-24h CE 1C | ✗ | 1.6% | 0.082 | 95.3→95.0 | 96.8→99.0 | 2.6 | 25% | 11 |
| 5 | – | cycle1 | capacity | PVC capacity 10C | ✗ | 12.2% | 0.036 | 164.1→155.0 | 116.5→107.0 | 2.0 | 100% | 11 |
| 5 | – | cycle1 | capacity | PVC capacity 5C | ✓ | 3.0% | 0.010 | 156.3→125.0 | 106.7→107.0 | 17.3 | 100% | 9 |
| 5 | – | cycle1 | capacity | 10C | ✗ | 89.8% | 0.108 | 0.0→3.5 | 18.9→2.5 | – | 58% | 6 |
| 5 | – | LE% | efficiency | PVC CE 10C | ✓ | 2.2% | 0.082 | 93.0→90.0 | 92.9→83.0 | 7.7 | 100% | 11 |
| 5 | – | LE% | capacity | LE capacity 10C | ✗ | 20.1% | 0.059 | 176.4→120.0 | 81.7→35.0 | 17.1 | 100% | 8 |
| 5 | – | cycle1 | efficiency | PVC CE 5C | ✗ | 1.1% | 0.061 | 95.7→95.0 | 94.0→94.0 | 0.7 | 70% | 9 |
| 5 | – | cycle1 | capacity | LE capacity 5C | ✗ | 13.7% | 0.040 | 163.7→125.0 | 101.4→78.0 | 0.5 | 35% | 5 |
| 5 | – | cycle1 | capacity | 1C | ✗ | 92.7% | 0.143 | 0.0→3.5 | 107.1→2.5 | – | 100% | 7 |
| 5 | – | – | capacity | 1st cycle (spurious) | | | | | | | | |
| 5 | – | – | capacity | 1000th cycle (spurious) | | | | | | | | |
| 5 | – | – | efficiency | LE CE 10C (spurious) | | | | | | | | |

### 10.1038/s41467-026-74573-0  —  14/27 curves matched, 3 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Specific Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP | ✓ | 0.9% | 0.008 | 156.1→155.0 | 113.8→114.0 | 0.6 | 93% | 5 |
| 5 | a | Specific Capacity (mAh g-1) | capacity | PUDA-50@LATP | ✗ | 37.4% | 0.031 | 150.5→155.0 | 1.8→0.0 | 1.2 | 93% | 4 |
| 5 | a | Coulombic efficiency (%) | efficiency | PEO@LATP | ✗ | 15.8% | 0.028 | 99.7→83.9 | 99.7→83.9 | 0.0 | 0% | 1 |
| 5 | a | Specific Capacity (mAh g-1) | capacity | PEO@LATP | ✗ | 53.8% | 0.059 | 149.1→155.0 | 9.3→0.0 | 6.3 | 93% | 3 |
| 5 | a | Coulombic efficiency (%) | efficiency | PUDA-50@LATP | ✗ | 9.3% | 0.139 | 99.4→90.2 | 75.6→65.3 | 3.6 | 29% | 2 |
| 5 | a | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | efficiency | Tri-PUDA-x@LATP (spurious) | | | | | | | | |
| 5 | c | Specific Capacity (mAh g-1) | capacity | PEO@LATP | ✗ | 21.3% | 0.033 | 161.1→170.0 | 0.0→0.0 | 0.0 | 50% | 6 |
| 5 | c | Specific Capacity (mAh g-1) | capacity | PUDA-50@LATP | ✗ | 7.0% | 0.024 | 169.0→170.0 | 4.0→5.0 | 0.6 | 50% | 6 |
| 5 | c | Specific Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP | ✗ | 4.6% | 0.038 | 170.3→170.0 | 118.5→115.0 | 1.9 | 50% | 6 |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | e | Specific Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP | ✓ | 1.7% | 0.009 | 117.9→110.0 | 84.8→85.0 | 5.4 | 94% | 5 |
| 5 | e | Coulombic efficiency (%) | efficiency | Tri-PUDA-x@LATP | ✗ | 13.2% | 0.178 | 95.9→95.0 | 99.5→80.0 | 19.5 | 94% | 5 |
| 5 | e | Specific Capacity (mAh g-1) | capacity | PUDA-50@LATP | ✗ | 19577.3% | 0.035 | 150.0→110.0 | 0.0→0.0 | 0.0 | 100% | 5 |
| 5 | e | Coulombic efficiency (%) | efficiency | PUDA-50@LATP | ✗ | 48.8% | 0.342 | 86.0→90.0 | 1805.7→20.0 | 2077.6 | 100% | 4 |
| 5 | e | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | e | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | Discharge Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP | ✗ | 7.8% | 0.084 | 209.9→155.0 | 104.7→115.0 | 24.3 | 98% | 7 |
| 5 | f | Coulombic efficiency (%) | efficiency | Tri-PUDA-x@LATP | ✓ | 0.9% | 0.044 | 77.2→95.0 | 95.7→95.0 | 24.1 | 98% | 7 |
| 5 | f | – | capacity | **missing** (rejected implausible) | | | | | | | | |

### 10.1038/s41467-026-76058-6  —  3/3 curves matched, 3 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | a | Capacity (Ah) | capacity | 13.5 Ah cell capacity | ✓ | 4.9% | 0.245 | 12.9→13.5 | 10.6→11.0 | 1.0 | 100% | 6 |
| 4 | a | – | efficiency | 13.5 Ah cell CE (spurious) | | | | | | | | |
| 4 | b | Capacity (Ah) | capacity | 27 Ah module capacity | ✓ | 1.5% | 0.067 | 26.8→27.0 | 21.1→22.0 | 2.5 | 100% | 6 |
| 4 | b | – | efficiency | 27 Ah module CE (spurious) | | | | | | | | |
| 4 | c | Capacity (Ah) | capacity | 27 Ah module no-FPMC capacity | ✓ | 1.5% | 0.144 | 27.0→27.5 | 24.4→25.0 | 0.8 | 100% | 5 |
| 4 | c | – | efficiency | 27 Ah module no-FPMC CE (spurious) | | | | | | | | |

### 10.1038/s41467-026-76060-y  —  4/6 curves matched, 2 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | – | Capacity (mAh g-1) | capacity | AMI | ✗ | 14.8% | 0.123 | 147.6→180.0 | 147.0→174.0 | 2.9 | 100% | 6 |
| 6 | – | Capacity (mAh g-1) | capacity | OIP | ✓ | 2.9% | 0.016 | 151.8→150.0 | 85.6→82.0 | 1.7 | 100% | 5 |
| 6 | – | Capacity (mAh g-1) | capacity | AMI | ✓ | 3.4% | 0.032 | 187.8→190.0 | 167.9→178.0 | 4.3 | 94% | 6 |
| 6 | – | Capacity (mAh g-1) | capacity | OIP | ✗ | 9.0% | 0.066 | 177.8→190.0 | 100.8→100.0 | 4.0 | 100% | 6 |
| 6 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | – | – | efficiency | AMI (spurious) | | | | | | | | |
| 6 | – | – | efficiency | OIP (spurious) | | | | | | | | |
| 6 | – | – | retention | AMI (spurious) | | | | | | | | |
| 6 | – | – | retention | OIP (spurious) | | | | | | | | |
| 6 | – | – | efficiency | AMI (spurious) | | | | | | | | |
| 6 | – | – | efficiency | OIP (spurious) | | | | | | | | |
| 6 | – | – | efficiency | AMI (spurious) | | | | | | | | |
| 6 | – | – | efficiency | OIP (spurious) | | | | | | | | |
| 6 | – | – | retention | AMI (spurious) | | | | | | | | |

### 10.1038/s41467-026-76381-y  —  17/21 curves matched, 8 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | – | mA·h/g | capacity | PDOL-PLMT | ✗ | 2.6% | 0.023 | 201.9→205.0 | 172.6→174.0 | 0.6 | 74% | 6 |
| 5 | – | mA·h/g | capacity | PDOL-PLMT | ✓ | 0.8% | 0.008 | 201.3→200.0 | 182.7→181.0 | 0.3 | 99% | 6 |
| 5 | – | mA·h/g | capacity | PDOL-PE | ✓ | 2.9% | 0.021 | 194.2→200.0 | 101.9→105.0 | 0.0 | 99% | 6 |
| 5 | – | mA·h/g | capacity | PDOL-PE/LATP | ✗ | 5.6% | 0.039 | 194.4→195.0 | 138.7→162.0 | 11.7 | 97% | 6 |
| 5 | – | mA·h/g | capacity | PDOL-PLMT | ✓ | 4.7% | 0.036 | 198.9→195.0 | 149.8→175.0 | 14.4 | 97% | 6 |
| 5 | – | mA·h/g | capacity | PDOL-PE | ✗ | 14.3% | 0.055 | 187.2→195.0 | 57.2→78.0 | 9.4 | 97% | 6 |
| 5 | – | mA·h/g | capacity | PDOL-PE/LATP | ✓ | 4.2% | 0.032 | 202.7→205.0 | 124.5→126.0 | 0.1 | 96% | 6 |
| 5 | – | mA·h/g | capacity | PDOL-PE/LATP | ✓ | 1.2% | 0.011 | 201.3→200.0 | 165.0→163.0 | 0.5 | 100% | 6 |
| 5 | – | mA·h/g | capacity | PDOL-PE | ✗ | 20.5% | 0.046 | 208.1→205.0 | 24.1→24.0 | 0.1 | 96% | 5 |
| 5 | – | mA·h/g | capacity | PDOL-PE | ✗ | 6.3% | 0.038 | 193.2→185.0 | 152.7→160.0 | 7.5 | 93% | 7 |
| 5 | – | mA·h/g | capacity | PDOL-PLMT | ✗ | 5.1% | 0.034 | 192.4→195.0 | 180.8→185.0 | 0.9 | 93% | 7 |
| 5 | – | mA·h/g | capacity | PDOL-PE/LATP | ✓ | 4.4% | 0.026 | 180.2→185.0 | 166.5→170.0 | 0.5 | 93% | 7 |
| 5 | – | mA·h/g | retention | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | – | mA·h/g | retention | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | – | mA·h/g | retention | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | – | mA·h/g | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | – | Capacity retention | retention | PDOL-PLMT | ✓ | 1.6% | 0.105 | 100.0→100.0 | 85.9→85.9 | 0.0 | 100% | 9 |
| 6 | – | Capacity retention | retention | PDOL-PE | ✗ | 44.5% | 0.127 | 100.0→95.0 | 0.0→15.0 | 15.8 | 100% | 10 |
| 6 | – | Capacity retention | retention | PDOL-PLMT | ✓ | 0.3% | 0.018 | 100.0→95.0 | 85.5→85.5 | 4.5 | 100% | 7 |
| 6 | – | Capacity retention | retention | Temperature | ✗ | 27.2% | 0.370 | 100.0→60.2 | 73.0→101.3 | 95.3 | 10% | 7 |
| 6 | – | Capacity retention | retention | PDOL-PE | ✗ | 66.5% | 0.332 | 100.0→95.0 | 32.9→44.2 | 13.7 | 100% | 8 |
| 6 | – | – | efficiency | PDOL-PLMT (spurious) | | | | | | | | |
| 6 | – | – | efficiency | PDOL-PE (spurious) | | | | | | | | |
| 6 | – | – | efficiency | PDOL-PLMT (spurious) | | | | | | | | |
| 6 | – | – | efficiency | PDOL-PE (spurious) | | | | | | | | |
| 6 | – | – | retention | Current rate (spurious) | | | | | | | | |

### 10.1038/s41467-026-76505-4  —  15/15 curves matched, 2 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | – | Discharge capacity(mAh g-1) | capacity | AlC-LPSC/NCM83 | ✗ | 6.4% | 0.152 | 174.9→205.0 | 161.1→155.0 | 16.5 | 91% | 32 |
| 4 | – | Coulombic efficiency(%) | efficiency | LPSC/NCM83 | ✗ | 5.6% | 0.187 | 81.9→95.0 | 99.7→115.0 | 0.6 | 91% | 32 |
| 4 | – | Discharge capacity(mAh g-1) | capacity | LPSC/NCM83 | ✗ | 6.4% | 0.139 | 173.0→210.0 | 148.0→135.0 | 21.3 | 91% | 32 |
| 4 | – | Coulombic efficiency(%) | efficiency | AlC-LPSC/NCM83 | ✗ | 5.4% | 0.179 | 85.8→95.0 | 99.5→118.0 | 8.1 | 91% | 32 |
| 5 | – | Specific Capacity (mAh/g) | capacity | LPSC | ✗ | 12.6% | 0.096 | 165.1→125.0 | 107.8→90.0 | 6.7 | 8% | 4 |
| 5 | – | Coulombic efficiency (%) | efficiency | LPSC | ✗ | 7.3% | 0.031 | 69.0→99.0 | 99.9→100.0 | 43.8 | 67% | 6 |
| 5 | – | Specific Capacity (mAh/g) | capacity | AlC-LPSC | ✓ | 4.5% | 0.041 | 176.1→146.0 | 125.6→125.0 | 14.3 | 100% | 6 |
| 5 | – | Coulombic efficiency (%) | efficiency | AlC-LPSC | ✓ | 4.1% | 0.152 | 79.4→99.0 | 100.0→100.0 | 25.0 | 100% | 6 |
| 5 | – | Specific Capacity (mAh/g) | capacity | LPSC | ✗ | 15.5% | 0.134 | 176.4→175.0 | 83.1→82.0 | 0.3 | 100% | 11 |
| 5 | – | Specific Capacity (mAh/g) | capacity | AlC-LPSC | ✗ | 14.9% | 0.136 | 175.8→175.0 | 119.7→120.0 | 0.5 | 100% | 11 |
| 5 | – | Specific Capacity (mAh/g) | capacity | AlC-LPSC | ✗ | 110.8% | 0.467 | 0.0→110.0 | 66.4→97.0 | – | 100% | 6 |
| 5 | – | Specific Capacity (mAh/g) | capacity | LPSC | ✗ | 19.3% | 0.192 | 176.1→210.0 | 85.9→210.0 | 51.2 | 100% | 6 |
| 5 | – | Coulombic efficiency (%) | efficiency | LPSC | ✗ | 7.2% | 0.096 | 77.7→98.0 | 100.0→99.0 | 27.6 | 97% | 4 |
| 5 | – | Specific Capacity (mAh/g) | capacity | AlC-LPSC | ✗ | 6.3% | 0.059 | 172.1→125.0 | 107.2→107.0 | 23.3 | 100% | 5 |
| 5 | – | Coulombic efficiency (%) | efficiency | AlC-LPSC | ✗ | 5.0% | 0.151 | 79.3→99.0 | 100.0→100.0 | 25.1 | 100% | 5 |
| 5 | – | – | capacity | LPSC (spurious) | | | | | | | | |
| 5 | – | – | efficiency | LPSC (spurious) | | | | | | | | |
| 5 | – | – | efficiency | AlC-LPSC (spurious) | | | | | | | | |

### 10.1038/s41467-026-76535-y  —  2/6 curves matched, 2 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | c | Capacity Retention(%)-CCCV cell1 | retention | CC-CV charging | ✓ | 1.3% | 0.057 | 100.0→100.0 | 80.6→80.0 | 0.6 | 100% | 11 |
| 4 | c | Capacity Retention(%)-Smart cell3 | retention | Smart charging | ✓ | 1.5% | 0.057 | 100.0→100.0 | 80.3→80.0 | 0.3 | 99% | 9 |
| 4 | c | – | retention | **missing** (rejected implausible) | | | | | | | | |
| 4 | c | – | retention | **missing** (rejected implausible) | | | | | | | | |
| 4 | c | – | retention | **missing** (rejected implausible) | | | | | | | | |
| 4 | c | – | retention | **missing** (rejected implausible) | | | | | | | | |

### 10.1038/s41467-026-76953-y  —  9/9 curves matched, 4 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | d | Specific Capacity (mAh g-1) | capacity | S/LSPS0.45 | ✗ | 12.2% | 0.104 | 1358.9→1423.0 | 869.7→1272.0 | 25.4 | 69% | 6 |
| 4 | d | Specific Capacity (mAh g-1) | capacity | S/LPSC | ✗ | 3.7% | 0.036 | 1279.1→1320.0 | 298.8→300.0 | 0.6 | 69% | 6 |
| 4 | e | Specific Capacity (mAh g-1) | capacity | S/LSPS0.45 | ✓ | 0.3% | 0.004 | 1097.0→1180.0 | 958.6→958.0 | 6.2 | 100% | 3 |
| 4 | e | Coulombic Efficiency (%) | efficiency | S/LSPS0.45 | ✓ | 0.2% | 0.016 | 96.7→99.5 | 99.9→99.8 | 3.1 | 100% | 3 |
| 4 | e | Specific Capacity (mAh g-1) | capacity | S/LPSC | ✗ | 16.5% | 0.123 | 842.5→700.0 | 399.4→400.0 | 9.7 | 100% | 3 |
| 4 | e | – | efficiency | S/LPSC (spurious) | | | | | | | | |
| 4 | f | Specific Capacity (mAh g-1) | capacity | S/LSPS0.45 | ✓ | 2.0% | 0.020 | 907.8→800.0 | 804.5→800.0 | 11.4 | 100% | 4 |
| 4 | f | Coulombic Efficiency (%) | efficiency | S/LSPS0.45 | ✓ | 0.1% | 0.012 | 89.2→99.5 | 99.9→99.8 | 11.7 | 100% | 3 |
| 4 | f | Specific Capacity (mAh g-1) | capacity | S/LPSC | ✗ | 33.9% | 0.053 | 402.9→250.0 | 101.1→150.0 | 34.9 | 100% | 3 |
| 4 | f | – | efficiency | S/LPSC (spurious) | | | | | | | | |
| 5 | l | Specific Capacity (mAh g-1) | capacity | Discharge capacity | ✗ | 8.0% | 0.201 | 1018.0→1260.0 | 1139.2→1140.0 | 21.4 | 100% | 3 |
| 5 | l | – | efficiency | Coulombic efficiency (spurious) | | | | | | | | |

### 10.1038/s41467-026-77095-x  —  15/34 curves matched, 12 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Specific capacity (mAh g-1) | capacity | BE | ✓ | 3.6% | 0.038 | 300.0→230.0 | 124.2→120.0 | 10.8 | 100% | 8 |
| 5 | a | Coulombic efficiency (%) | efficiency | BE | ✓ | 0.1% | 0.002 | 88.0→99.0 | 99.2→99.0 | 12.8 | 99% | 4 |
| 5 | a | Specific capacity (mAh g-1) | capacity | TFFE | ✗ | 40.8% | 0.434 | 300.0→310.0 | 155.9→150.0 | 3.6 | 100% | 7 |
| 5 | a | Coulombic efficiency (%) | efficiency | TFFE | ✓ | 0.1% | 0.008 | 93.3→99.5 | 99.9→99.8 | 6.8 | 100% | 7 |
| 5 | a | Specific capacity (mAh g-1) | capacity | TFE | ✗ | 8.8% | 0.092 | 300.0→310.0 | 150.9→135.0 | 6.8 | 100% | 7 |
| 5 | a | Coulombic efficiency (%) | efficiency | TFE | ✓ | 0.8% | 0.017 | 84.8→99.0 | 96.8→99.0 | 14.1 | 99% | 4 |
| 5 | a | Specific capacity (mAh g-1) | capacity | FFE | ✓ | 4.4% | 0.044 | 300.0→230.0 | 146.0→140.0 | 12.2 | 89% | 6 |
| 5 | a | Coulombic efficiency (%) | efficiency | FFE | ✓ | 0.2% | 0.019 | 93.8→99.0 | 99.4→99.0 | 6.0 | 89% | 4 |
| 5 | e | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | e | – | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | e | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | e | – | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | f | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | f | – | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | f | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | f | – | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | g | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | g | – | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | g | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | g | – | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | h | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | h | – | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | h | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | h | – | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 6 | b | Capacity (Ah) | capacity | BE | ✗ | 15.0% | 0.351 | 10.4→10.0 | 6.5→4.5 | 17.6 | 100% | 13 |
| 6 | b | Capacity (Ah) | capacity | TFFE | ✓ | 1.4% | 0.032 | 10.4→10.0 | 8.0→8.0 | 2.8 | 94% | 11 |
| 6 | b | Coulombic efficiency (%) | efficiency | TFFE | ✓ | 1.6% | 0.162 | 97.1→100.0 | 99.1→96.0 | 6.0 | 94% | 11 |
| 6 | b | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 6 | b | – | efficiency | BE (spurious) | | | | | | | | |
| 6 | c | Capacity (Ah) | capacity | BE | ✓ | 4.5% | 0.068 | 9.9→10.0 | 6.3→6.0 | 3.3 | 100% | 5 |
| 6 | c | Coulombic efficiency (%) | efficiency | TFFE | ✓ | 0.3% | 0.029 | 98.2→100.0 | 100.3→96.0 | 6.2 | 100% | 10 |
| 6 | c | Capacity (Ah) | capacity | TFFE | ✓ | 4.8% | 0.098 | 10.9→10.0 | 8.0→8.0 | 6.4 | 100% | 10 |
| 6 | c | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 6 | c | – | efficiency | BE (spurious) | | | | | | | | |
| 6 | d | Coulombic efficiency (%) | efficiency | TFFE | ✓ | 2.4% | 0.090 | 97.5→100.0 | 96.9→96.0 | 3.3 | 98% | 7 |
| 6 | d | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | d | – | capacity | TFFE (spurious) | | | | | | | | |

### 10.1038/s41467-026-77604-y  —  1/20 curves matched, 0 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | g | Specific capacity | capacity | NHEA | ✗ | 0.0% | 0.000 | 1000.0→1000.0 | 1000.0→1000.0 | 0.0 | 37% | 5 |
| 4 | g | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | i | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | i | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | i | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | i | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | j | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | j | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | j | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | j | – | capacity | **missing** (panel not predicted) | | | | | | | | |

### 10.1038/s41467-026-77650-6  —  10/20 curves matched, 5 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | d | Specific capacity (mAh g-1) | capacity | PLPA | ✓ | 4.8% | 0.025 | 195.9→130.0 | 81.2→85.0 | 23.9 | 100% | 8 |
| 6 | d | Coulombic efficiency (%) | efficiency | PVPL | ✗ | 0.3% | 0.012 | 74.3→95.0 | 98.8→99.5 | 28.2 | 50% | 6 |
| 6 | d | Specific capacity (mAh g-1) | capacity | PVPL | ✗ | 11.2% | 0.031 | 196.4→130.0 | 21.5→23.0 | 6.7 | 100% | 7 |
| 6 | d | Coulombic efficiency (%) | efficiency | PLPA | ✓ | 0.4% | 0.027 | 96.0→95.0 | 100.0→99.5 | 0.5 | 100% | 7 |
| 6 | e | Specific capacity (mAh g-1) | capacity | 1.8 mAh cm⁻² at 0.5C | ✗ | 14.2% | 0.253 | 195.4→160.0 | 123.4→152.0 | 31.8 | 94% | 6 |
| 6 | e | Coulombic efficiency (%) | efficiency | 1.8 mAh cm⁻² at 0.5C | ✓ | 0.2% | 0.012 | 85.7→95.0 | 99.7→99.5 | 11.7 | 94% | 6 |
| 6 | e | Coulombic efficiency (%) | efficiency | 3.2 mAh cm⁻² at 0.1C/0.33C | ✓ | 0.3% | 0.016 | 83.7→95.0 | 99.4→99.5 | 14.0 | 94% | 6 |
| 6 | e | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | e | – | capacity | 3.2 mAh cm⁻² at 0.1C/0.33C (spurious) | | | | | | | | |
| 6 | f | Specific capacity (mAh g-1) | capacity | PLPA | ✗ | 15.5% | 0.047 | 203.5→110.0 | 81.0→80.0 | 32.9 | 100% | 10 |
| 6 | f | Specific capacity (mAh g-1) | capacity | PVPL | ✗ | 16.7% | 0.022 | 213.2→110.0 | 7.5→8.0 | 3.8 | 87% | 6 |
| 6 | f | Coulombic efficiency (%) | efficiency | PLPA | ✓ | 0.2% | 0.010 | 84.0→95.0 | 99.0→99.5 | 13.1 | 100% | 5 |
| 6 | f | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 6 | h | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 6 | h | – | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 6 | h | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 6 | h | – | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 6 | i | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 6 | i | – | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 6 | i | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 6 | i | – | efficiency | **missing** (panel not predicted) | | | | | | | | |

### 10.1038/s41467-026-77667-x  —  7/10 curves matched, 4 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Capacity (mAh) | capacity | TTE | ✗ | 18.0% | 0.370 | 222.4→180.0 | 139.0→110.0 | 1.4 | 100% | 8 |
| 5 | a | Coulombic efficiency (%) | efficiency | TTE | ✗ | 6.3% | 0.430 | 85.0→98.0 | 98.9→85.0 | 29.5 | 100% | 6 |
| 5 | a | Capacity (mAh) | capacity | TFME | ✗ | 12.7% | 0.261 | 227.5→180.0 | 140.9→122.0 | 5.9 | 100% | 8 |
| 5 | a | Coulombic efficiency (%) | efficiency | TFME | ✓ | 0.2% | 0.013 | 85.9→99.0 | 99.6→99.5 | 15.4 | 100% | 5 |
| 5 | c | Coulombic efficiency (%) | efficiency | TFME | ✓ | 0.0% | 0.001 | 84.0→99.5 | 99.9→99.9 | 18.5 | 100% | 5 |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | capacity | TFME (spurious) | | | | | | | | |
| 5 | d | Specific capacity (mAh g-1) | capacity | TFME | ✓ | 1.1% | 0.022 | 207.2→205.0 | 209.6→208.0 | 0.3 | 100% | 13 |
| 5 | d | Specific capacity (mAh g-1) | capacity | TTE | ✓ | 3.2% | 0.043 | 199.8→200.0 | 205.8→205.0 | 0.5 | 100% | 13 |
| 5 | e | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | e | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | e | – | capacity | Specific energy (spurious) | | | | | | | | |
| 5 | e | – | capacity | Capacity (spurious) | | | | | | | | |
| 5 | e | – | efficiency | Coulombic efficiency (spurious) | | | | | | | | |

### 10.1038/s41467-026-78041-7  —  32/32 curves matched, 19 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | – | Specific capacity | capacity | HNT-SPE | ✗ | 8.2% | 0.045 | 171.5→150.0 | 114.6→100.0 | 0.2 | 20% | 3 |
| 5 | – | Coulombic efficiency | efficiency | PNT-SPE | ✓ | 0.0% | 0.001 | 87.1→100.0 | 97.3→100.0 | 11.7 | 100% | 3 |
| 5 | – | Specific capacity | capacity | NCM811 coin cell | ✓ | 0.8% | 0.007 | 207.9→196.0 | 164.6→165.0 | 5.0 | 97% | 3 |
| 5 | – | Coulombic efficiency | efficiency | HNT-SPE | ✓ | 0.9% | 0.010 | 96.3→100.0 | 11.4→98.0 | 86.2 | 100% | 3 |
| 5 | – | Specific capacity | capacity | LCO coin cell | ✓ | 0.2% | 0.002 | 208.7→175.0 | 149.8→150.0 | 13.9 | 96% | 3 |
| 5 | – | Coulombic efficiency | efficiency | HNT-SPE | ✓ | 1.9% | 0.001 | 92.5→100.0 | 99.9→96.0 | 12.0 | 100% | 3 |
| 5 | – | capacity | capacity | PNT-SPE | ✓ | 1.9% | 0.000 | 2.9→2.5 | 2.4→2.5 | 13.8 | 99% | 3 |
| 5 | – | Coulombic efficiency | efficiency | NCM811 coin cell | ✓ | 0.1% | 0.013 | 96.2→100.0 | 99.8→99.0 | 4.8 | 100% | 3 |
| 5 | – | Specific capacity | capacity | HNT-SPE | ✗ | 8.8% | 0.055 | 159.1→158.0 | 155.9→155.0 | 0.1 | 98% | 10 |
| 5 | – | Specific capacity | capacity | CNT-SPE | ✗ | 10.9% | 0.073 | 167.4→160.0 | 162.2→158.0 | 1.9 | 98% | 10 |
| 5 | – | Specific capacity | capacity | PNT-SPE | ✗ | 7.0% | 0.048 | 167.7→165.0 | 165.7→165.0 | 1.2 | 98% | 10 |
| 5 | – | Specific capacity | capacity | 0.1 C | ✗ | 50.7% | 0.018 | 0.0→3.5 | 7.5→4.2 | – | 100% | 4 |
| 5 | – | Specific capacity | capacity | PNT-SPE | ✓ | 1.7% | 0.011 | 153.7→150.0 | 126.9→125.0 | 0.7 | 100% | 3 |
| 5 | – | Coulombic efficiency | efficiency | PNT-SPE | ✓ | 0.0% | 0.003 | 91.7→100.0 | 100.0→100.0 | 9.0 | 100% | 3 |
| 5 | – | Specific capacity | capacity | CNT-SPE | ✓ | 2.6% | 0.014 | 142.4→150.0 | 111.2→115.0 | 1.4 | 100% | 3 |
| 5 | – | Coulombic efficiency | efficiency | CNT-SPE | ✓ | 0.1% | 0.008 | 91.3→100.0 | 99.9→100.0 | 9.5 | 90% | 3 |
| 5 | – | Specific capacity | capacity | PV-SPE | ✗ | 23.5% | 0.102 | 122.7→100.0 | 80.7→60.0 | 5.7 | 40% | 3 |
| 5 | – | Coulombic efficiency | efficiency | PNT-SPE | ✗ | 0.5% | 0.049 | 91.8→100.0 | 99.8→99.0 | 9.7 | 25% | 3 |
| 5 | – | Specific capacity | capacity | PNT-SPE | ✗ | 8.9% | 0.033 | 146.7→110.0 | 73.5→85.0 | 27.2 | 90% | 3 |
| 5 | – | Coulombic efficiency | efficiency | LCO coin cell | ✗ | 0.5% | 0.050 | 91.4→100.0 | 99.9→99.0 | 10.3 | 50% | 3 |
| 5 | – | Specific capacity | capacity | PV-SPE | ✓ | 4.1% | 0.019 | 106.8→150.0 | 55.0→50.0 | 18.1 | 100% | 3 |
| 5 | – | Coulombic efficiency | efficiency | CNT-SPE | ✓ | 1.0% | 0.002 | 98.4→100.0 | 0.0→98.0 | 98.0 | 100% | 3 |
| 5 | – | Specific capacity | capacity | PNT-SPE | ✗ | 30.7% | 0.119 | 81.2→110.0 | 81.1→103.0 | 6.3 | 100% | 3 |
| 5 | – | Coulombic efficiency | efficiency | 28 °C 193/580 mA | ✓ | 3.3% | 0.024 | 100.2→100.0 | 116.4→99.0 | 17.2 | 100% | 3 |
| 5 | – | Specific capacity | capacity | 0.2 C | ✗ | 65.0% | 0.032 | 10.5→3.5 | 10.3→4.2 | 23.5 | 100% | 4 |
| 5 | – | Coulombic efficiency | efficiency | -20 °C 185 mA | ✓ | 0.3% | 0.020 | 85.0→100.0 | 99.5→98.0 | 19.1 | 100% | 3 |
| 5 | – | Specific capacity | capacity | -20 °C 185 mA | ✗ | 3316.7% | 0.005 | 0.3→1.1 | 0.0→1.0 | 80.2 | 11% | 3 |
| 5 | – | Coulombic efficiency | efficiency | PV-SPE | ✓ | 0.4% | 0.004 | 89.0→100.0 | 97.3→92.0 | 17.3 | 100% | 3 |
| 5 | – | capacity | capacity | 28 °C 193/580 mA | ✓ | 0.4% | 0.000 | 2.0→2.0 | 1.9→1.9 | 2.2 | 97% | 3 |
| 5 | – | Coulombic efficiency | efficiency | PV-SPE | ✓ | 3.9% | 0.038 | 93.0→100.0 | 0.0→92.0 | 92.0 | 100% | 3 |
| 5 | – | capacity | capacity | NCM811 pouch cells | ✗ | 79.4% | 0.004 | 2.0→2.0 | 1.1→1.9 | 39.1 | 100% | 3 |
| 5 | – | Coulombic efficiency | efficiency | NCM811 pouch cells | ✓ | 0.1% | 0.001 | 72.1→100.0 | 27.2→99.0 | 61.2 | 100% | 3 |
| 5 | – | – | capacity | 0.5 C (spurious) | | | | | | | | |
| 5 | – | – | capacity | 1 C (spurious) | | | | | | | | |
| 5 | – | – | capacity | 2 C (spurious) | | | | | | | | |
| 5 | – | – | capacity | 5 C (spurious) | | | | | | | | |
| 5 | – | – | capacity | This work (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S1 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S2 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S3 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S4 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S5 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S6 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S7 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S8 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S9 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S10 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S11 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S12 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S13 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S14 (spurious) | | | | | | | | |
| 5 | – | – | efficiency | PNT-SPE (spurious) | | | | | | | | |
| 5 | – | – | capacity | CNT-SPE (spurious) | | | | | | | | |
| 5 | – | – | capacity | HNT-SPE (spurious) | | | | | | | | |
| 5 | – | – | capacity | This work (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S1 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S4 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S15 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S16 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S17 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S18 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S19 (spurious) | | | | | | | | |
| 5 | – | – | capacity | Ref.S20 (spurious) | | | | | | | | |

### 10.1038/s41467-026-78048-0  —  10/12 curves matched, 3 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Capacity (mAh/g) | capacity | PTS-PVHL | ✗ | 13.4% | 0.121 | 67.1→70.0 | 159.9→160.0 | 9.8 | 100% | 9 |
| 5 | a | Coulombic efficiency (%) | efficiency | PTS-PVHL | ✓ | 4.5% | 0.445 | 100.8→95.0 | 97.8→95.0 | 2.9 | 100% | 3 |
| 5 | b | Capacity (mAh/g) | capacity | PTS-PVHL | ✗ | 10.6% | 0.088 | 258.7→145.0 | 101.2→110.0 | 36.7 | 100% | 6 |
| 5 | b | Coulombic efficiency (%) | efficiency | PTS-PVHL | ✗ | 5.6% | 0.231 | 89.7→95.0 | 101.0→95.0 | 12.6 | 100% | 3 |
| 5 | b | Capacity (mAh/g) | capacity | PVHL | ✗ | 41.6% | 0.118 | 180.4→80.0 | 24.3→0.0 | 13.5 | 44% | 5 |
| 5 | b | Coulombic efficiency (%) | efficiency | PVHL | ✗ | 18.6% | 0.114 | 89.5→95.0 | 99.8→60.0 | 48.3 | 44% | 3 |
| 5 | c | Capacity (mAh/g) | capacity | PTS-PVHL | ✓ | 4.1% | 0.140 | 145.9→130.0 | 127.5→135.0 | 16.4 | 100% | 5 |
| 5 | c | Coulombic efficiency (%) | efficiency | PTS-PVHL | ✗ | 29.6% | 0.335 | 52.7→99.0 | 99.7→99.0 | 89.2 | 100% | 3 |
| 5 | c | Coulombic efficiency (%) | efficiency | PVHL | ✗ | 9.0% | 0.074 | 99.7→95.0 | 52.2→60.0 | 10.8 | 91% | 3 |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | capacity | PVHL (spurious) | | | | | | | | |
| 5 | d | Capacity (mAh/g) | capacity | PTS-PVHL | ✓ | 2.2% | 0.061 | 194.9→190.0 | 134.7→135.0 | 2.0 | 100% | 4 |
| 5 | d | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | d | – | efficiency | PTS-PVHL (spurious) | | | | | | | | |

### 10.1038/s41467-026-78129-0  —  11/13 curves matched, 8 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | – | Discharge capacity (mAh/g) | capacity | Bare SPE | ✗ | 7.1% | 0.038 | 154.5→155.0 | 160.5→160.0 | 0.7 | 96% | 24 |
| 6 | – | Discharge capacity (mAh/g) | capacity | Layered SPE | ✓ | 3.7% | 0.029 | 169.4→170.0 | 166.4→168.0 | 0.6 | 96% | 24 |
| 6 | – | Coulombic efficiency (%) | efficiency | Li|Bare SPE|LFP | ✓ | 0.6% | 0.063 | 94.0→99.0 | 99.6→99.0 | 6.0 | 83% | 4 |
| 6 | – | Discharge capacity (mAh/g) | capacity | Li|Layered SPE|LFP | ✓ | 2.9% | 0.020 | 136.7→135.0 | 112.6→110.0 | 0.9 | 100% | 6 |
| 6 | – | Capacity (mAh/g) | capacity | Li|Bare SPE|LFP | ✓ | 4.5% | 0.025 | 0.0→112.0 | 136.7→60.0 | – | 100% | 4 |
| 6 | – | Discharge capacity (mAh/g) | capacity | Li|Bare SPE|LFP | ✗ | 6.2% | 0.044 | 86.8→85.0 | 114.7→115.0 | 3.2 | 100% | 8 |
| 6 | – | Coulombic efficiency (%) | efficiency | Li|Layered SPE|LFP pouch cell | ✗ | 2.5% | 0.070 | 89.7→99.0 | 102.7→99.0 | 14.6 | 72% | 3 |
| 6 | – | Discharge capacity (mAh/g) | capacity | Li|Layered SPE|LFP | ✓ | 2.5% | 0.021 | 159.4→160.0 | 134.7→140.0 | 3.0 | 100% | 6 |
| 6 | – | Coulombic efficiency (%) | efficiency | Li|Layered SPE|LFP | ✓ | 0.6% | 0.059 | 99.6→99.0 | 99.5→99.0 | 0.1 | 100% | 5 |
| 6 | – | Discharge capacity (mAh) | capacity | Li|Layered SPE|LFP pouch cell | ✓ | 2.5% | 0.001 | 6.3→6.3 | 5.4→5.4 | 1.2 | 99% | 6 |
| 6 | – | Coulombic efficiency (%) | efficiency | Li|Layered SPE|LFP | ✓ | 0.0% | 0.004 | 99.0→99.0 | 99.0→99.0 | 0.0 | 100% | 6 |
| 6 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | – | – | efficiency | **missing** (rejected implausible) | | | | | | | | |

### 10.1038/s41467-026-78701-8  —  3/4 curves matched, 3 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 3 | b | Discharge capacity (mAh g−1) | capacity | EF51 | ✓ | 0.5% | 0.026 | 215.0→213.0 | 176.4→175.0 | 0.1 | 100% | 6 |
| 3 | b | – | capacity | SEF541 (spurious) | | | | | | | | |
| 5 | c | Coulombic efficiency (%) | efficiency | SEF541 | ✓ | 0.0% | 0.002 | 99.8→99.8 | 100.0→99.9 | 0.1 | 100% | 12 |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | capacity | SEF541 (spurious) | | | | | | | | |
| 5 | e | Discharge capacity (mAh g–1) | capacity | BE | ✓ | 1.7% | 0.063 | 202.6→200.0 | 156.6→155.0 | 0.2 | 100% | 11 |
| 5 | e | – | capacity | EF51 (spurious) | | | | | | | | |
| 5 | e | – | capacity | SEF541 (spurious) | | | | | | | | |

### 10.1038/s41467-026-79335-6  —  11/11 curves matched, 3 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | – | Terminal Voltage-discharge (V) | capacity | NiCo3-N/rGO | ✗ | 12.9% | 0.061 | 2.8→2.8 | 2.7→2.0 | 23.6 | 100% | 2 |
| 4 | – | Terminal Voltage-charge (V) | capacity | NiCo4-N/rGO | ✗ | 36.7% | 0.267 | 3.7→2.8 | 4.3→2.2 | 37.2 | 100% | 2 |
| 4 | – | Terminal Voltage-discharge (V) | capacity | NiCo2-N/rGO | ✗ | 8.7% | 0.041 | 2.8→2.8 | 2.6→2.2 | 14.5 | 100% | 2 |
| 4 | – | Terminal Voltage-charge (V) | capacity | NiCo2-N/rGO | ✗ | 26.7% | 0.208 | 4.2→2.5 | 4.5→4.2 | 61.3 | 82% | 16 |
| 4 | – | Terminal Voltage-discharge (V) | capacity | Co-N/rGO | ✗ | 12.5% | 0.059 | 2.8→2.8 | 2.6→2.0 | 22.2 | 100% | 2 |
| 4 | – | Terminal Voltage-charge (V) | capacity | Co-N/rGO | ✗ | 36.4% | 0.282 | 4.2→2.0 | 4.5→4.2 | 103.7 | 82% | 16 |
| 4 | – | Specific Capacity (mAh/g) | capacity | Ni-N/rGO | ✗ | 103.4% | 0.347 | 0.0→2.0 | 4.6→4.2 | – | 82% | 16 |
| 4 | – | – | capacity | Ni-N/rGO (spurious) | | | | | | | | |
| 4 | – | – | capacity | NiCo2-N/rGO 1% H2O (spurious) | | | | | | | | |
| 4 | – | – | capacity | Co-N/rGO 1% H2O (spurious) | | | | | | | | |
| 4 | – | – | capacity | NiCo2-N/rGO 3% H2O (spurious) | | | | | | | | |
| 4 | – | – | capacity | Co-N/rGO 3% H2O (spurious) | | | | | | | | |
| 4 | – | – | capacity | NiCo2-N/rGO 5% H2O (spurious) | | | | | | | | |
| 4 | – | – | capacity | Co-N/rGO 5% H2O (spurious) | | | | | | | | |
| 4 | – | – | capacity | NiCo2-N/rGO (spurious) | | | | | | | | |
| 4 | – | – | capacity | Co-N/rGO (spurious) | | | | | | | | |
| 5 | – | Specific Capacity (mAh/g) | capacity | Co-N/rGO | ✓ | 2.7% | 0.267 | 500.0→500.0 | 500.0→470.0 | 6.0 | 100% | 3 |
| 5 | – | Specific Capacity (mAh/g) | capacity | Co-N/rGO | ✓ | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 99% | 3 |
| 5 | – | Specific Capacity (mAh/g) | capacity | NiCo2-N/rGO | ✗ | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 9% | 5 |
| 5 | – | Specific Capacity (mAh/g) | capacity | NiCo2-N/rGO | ✓ | 2.0% | 0.200 | 500.0→500.0 | 500.0→460.0 | 8.0 | 100% | 5 |
| 5 | – | – | capacity | NiCo2-N/rGO discharge (spurious) | | | | | | | | |
| 5 | – | – | capacity | Co-N/rGO discharge (spurious) | | | | | | | | |
| 5 | – | – | capacity | NiCo2-N/rGO charge (spurious) | | | | | | | | |
| 5 | – | – | capacity | Co-N/rGO charge (spurious) | | | | | | | | |