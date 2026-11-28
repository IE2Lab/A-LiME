## Source-Data benchmark — ollama_qwen3.8_27b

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



### 10.1038/s41467-026-74094-w  —  9/13 curves matched, 7 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Specific capacity | capacity | PVC-24h capacity | ✓ | 1.3% | 0.040 | 167.4→167.0 | 165.1→165.0 | 0.2 | 92% | 13 |
| 5 | a | Coulombic efficiency | efficiency | PVC-24h CE | ✓ | 4.5% | 0.174 | 98.3→98.0 | 98.9→97.0 | 1.6 | 92% | 13 |
| 5 | c | Specific capacity | capacity | PVC-24h capacity 1C | ✓ | 1.6% | 0.110 | 159.3→155.0 | 141.5→141.0 | 2.2 | 98% | 11 |
| 5 | c | Coulombic efficiency | efficiency | PVC-24h CE 1C | ✓ | 1.1% | 0.108 | 98.8→95.0 | 99.4→99.0 | 3.5 | 98% | 11 |
| 5 | e | cycle1 | capacity | PVC capacity 5C | ✓ (review pairing) | 3.0% | 0.010 | 156.3→125.0 | 106.7→107.0 | 17.3 | 100% | 9 |
| 5 | e | LE% | efficiency | PVC CE 5C | ✓ (review pairing) | 2.1% | 0.075 | 93.0→95.0 | 92.9→94.0 | 1.0 | 100% | 9 |
| 5 | e | LE% | capacity | LE capacity 5C | ✗ | 7.4% | 0.028 | 176.4→125.0 | 82.7→78.0 | 15.5 | 97% | 5 |
| 5 | e | cycle1 | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | e | cycle1 | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | e | cycle1 | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | e | – | efficiency | LE CE 5C (spurious) | | | | | | | | |
| 5 | f | cycle1 | efficiency | PVC CE 10C | ✓ (review pairing) | 4.8% | 0.274 | 95.7→90.0 | 89.5→83.0 | 1.3 | 87% | 11 |
| 5 | f | cycle1 | capacity | PVC capacity 10C | ✗ (review pairing) | 26.6% | 0.169 | 163.7→155.0 | 93.2→107.0 | 12.1 | 87% | 11 |
| 5 | f | cycle1 | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | – | capacity | LE capacity 10C (spurious) | | | | | | | | |
| 5 | f | – | efficiency | LE CE 10C (spurious) | | | | | | | | |

### 10.1038/s41467-026-74573-0  —  14/27 curves matched, 3 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Specific Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP | ✓ (review pairing) | 0.9% | 0.008 | 156.1→155.0 | 113.8→114.0 | 0.6 | 93% | 5 |
| 5 | a | Specific Capacity (mAh g-1) | capacity | PUDA-50@LATP | ✗ (review pairing) | 37.4% | 0.031 | 150.5→155.0 | 1.8→0.0 | 1.2 | 93% | 4 |
| 5 | a | Coulombic efficiency (%) | efficiency | PUDA-50@LATP | ✗ (review pairing) | 22.1% | 0.040 | 99.7→90.2 | 100.0→65.3 | 27.9 | 62% | 2 |
| 5 | a | Specific Capacity (mAh g-1) | capacity | PEO@LATP | ✗ (review pairing) | 53.8% | 0.059 | 149.1→155.0 | 9.3→0.0 | 6.3 | 93% | 3 |
| 5 | a | Coulombic efficiency (%) | efficiency | Tri-PUDA-x@LATP | ✗ (review pairing) | 5.1% | 0.076 | 99.4→94.4 | 75.6→74.1 | 2.5 | 29% | 4 |
| 5 | a | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | efficiency | PEO@LATP (spurious) | | | | | | | | |
| 5 | c | Specific Capacity (mAh g-1) | capacity | PEO@LATP | ✗ (review pairing) | 21.3% | 0.033 | 161.1→170.0 | 0.0→0.0 | 0.0 | 50% | 6 |
| 5 | c | Specific Capacity (mAh g-1) | capacity | PUDA-50@LATP | ✗ (review pairing) | 7.0% | 0.024 | 169.0→170.0 | 4.0→5.0 | 0.6 | 50% | 6 |
| 5 | c | Specific Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP | ✗ (review pairing) | 4.6% | 0.038 | 170.3→170.0 | 118.5→115.0 | 1.9 | 50% | 6 |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | e | Specific Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP | ✓ (review pairing) | 1.7% | 0.009 | 117.9→110.0 | 84.8→85.0 | 5.4 | 94% | 5 |
| 5 | e | Coulombic efficiency (%) | efficiency | Tri-PUDA-x@LATP | ✗ (review pairing) | 13.2% | 0.178 | 95.9→95.0 | 99.5→80.0 | 19.5 | 94% | 5 |
| 5 | e | Specific Capacity (mAh g-1) | capacity | PUDA-50@LATP | ✗ (review pairing) | 19577.3% | 0.035 | 150.0→110.0 | 0.0→0.0 | 0.0 | 100% | 5 |
| 5 | e | Coulombic efficiency (%) | efficiency | PUDA-50@LATP | ✗ (review pairing) | 48.8% | 0.342 | 86.0→90.0 | 1805.7→20.0 | 2077.6 | 100% | 4 |
| 5 | e | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | e | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | Discharge Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP | ✗ (review pairing) | 7.8% | 0.084 | 209.9→155.0 | 104.7→115.0 | 24.3 | 98% | 7 |
| 5 | f | Coulombic efficiency (%) | efficiency | Tri-PUDA-x@LATP | ✓ | 0.9% | 0.044 | 77.2→95.0 | 95.7→95.0 | 24.1 | 98% | 7 |
| 5 | f | – | capacity | **missing** (rejected implausible) | | | | | | | | |

### 10.1038/s41467-026-76058-6  —  6/6 curves matched, 6 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | a | Capacity (Ah) | capacity | 13.5 Ah cell capacity | ✓ | 4.9% | 0.245 | 12.9→13.5 | 10.6→11.0 | 1.0 | 100% | 6 |
| 4 | a | CE (%) | efficiency | 13.5 Ah cell CE | ✓ | 4.5% | 0.451 | 97.4→100.0 | 101.1→93.0 | 10.8 | 100% | 6 |
| 4 | b | Capacity (Ah) | capacity | 27 Ah module capacity | ✓ | 1.5% | 0.067 | 26.8→27.0 | 21.1→22.0 | 2.5 | 100% | 6 |
| 4 | b | CE (%) | efficiency | 27 Ah module CE | ✓ | 2.7% | 0.267 | 100.1→100.0 | 98.4→95.0 | 3.3 | 100% | 6 |
| 4 | c | Capacity (Ah) | capacity | 27 Ah module no-FPMC capacity | ✓ | 1.5% | 0.144 | 27.0→27.5 | 24.4→25.0 | 0.8 | 100% | 5 |
| 4 | c | CE (%) | efficiency | 27 Ah module no-FPMC CE | ✓ | 2.1% | 0.205 | 97.8→100.0 | 92.6→96.0 | 1.3 | 100% | 5 |

### 10.1038/s41467-026-76060-y  —  5/6 curves matched, 2 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | h | Capacity (mAh cm-2) | capacity | AMI 12.6 mg cm-2 | ✗ | 5.6% | 0.420 | 1.5→1.5 | 1.7→1.6 | 7.2 | 100% | 7 |
| 6 | h | – | capacity | **missing** (no prediction of that kind) | | | | | | | | |
| 6 | h | – | capacity | AMI 0.3C N/P=0.7 (spurious) | | | | | | | | |
| 6 | i | Capacity (mAh g-1) | capacity | AMI | ✗ | 22.6% | 0.484 | 152.4→180.0 | 138.4→174.0 | 5.8 | 91% | 6 |
| 6 | i | Capacity (mAh g-1) | capacity | OIP | ✓ | 2.9% | 0.045 | 151.8→150.0 | 85.6→82.0 | 1.7 | 100% | 5 |
| 6 | i | – | efficiency | AMI (spurious) | | | | | | | | |
| 6 | i | – | efficiency | OIP (spurious) | | | | | | | | |
| 6 | j | Capacity (mAh g-1) | capacity | AMI | ✓ (review pairing) | 3.4% | 0.068 | 187.8→190.0 | 167.9→178.0 | 4.3 | 94% | 6 |
| 6 | j | Capacity (mAh g-1) | capacity | OIP | ✗ (review pairing) | 9.0% | 0.140 | 177.8→190.0 | 100.8→100.0 | 4.0 | 100% | 6 |
| 6 | j | – | efficiency | AMI (spurious) | | | | | | | | |
| 6 | j | – | efficiency | OIP (spurious) | | | | | | | | |

### 10.1038/s41467-026-76381-y  —  20/20 curves matched, 13 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | c | Specific Capacity | capacity | PDOL-PE/LATP | ✓ (review pairing) | 1.2% | 0.021 | 201.9→200.0 | 164.5→163.0 | 0.0 | 99% | 6 |
| 5 | c | Specific Capacity | capacity | PDOL-PLMT | ✓ (review pairing) | 0.8% | 0.015 | 201.3→200.0 | 182.7→181.0 | 0.3 | 99% | 6 |
| 5 | c | Specific Capacity | capacity | PDOL-PE | ✓ (review pairing) | 2.9% | 0.042 | 194.2→200.0 | 101.9→105.0 | 0.0 | 99% | 6 |
| 5 | d | Specific Capacity | capacity | PDOL-PE/LATP | ✗ (review pairing) | 5.6% | 0.057 | 194.4→195.0 | 138.7→162.0 | 11.7 | 97% | 6 |
| 5 | d | Specific Capacity | capacity | PDOL-PLMT | ✓ (review pairing) | 4.7% | 0.052 | 198.9→195.0 | 149.8→175.0 | 14.4 | 97% | 6 |
| 5 | d | Specific Capacity | capacity | PDOL-PE | ✗ (review pairing) | 14.3% | 0.081 | 187.2→195.0 | 57.2→78.0 | 9.4 | 97% | 6 |
| 5 | e | Specific Capacity | capacity | PDOL-PE/LATP | ✓ (review pairing) | 4.2% | 0.036 | 202.7→205.0 | 124.5→126.0 | 0.1 | 96% | 6 |
| 5 | e | Specific Capacity | capacity | PDOL-PLMT | ✓ (review pairing) | 3.2% | 0.031 | 201.3→205.0 | 170.9→174.0 | 0.0 | 95% | 6 |
| 5 | e | Specific Capacity | capacity | PDOL-PE | ✗ (review pairing) | 20.5% | 0.052 | 208.1→205.0 | 24.1→24.0 | 0.1 | 96% | 5 |
| 5 | g | Specific Capacity | capacity | PDOL-PE | ✗ (review pairing) | 6.3% | 0.076 | 193.2→185.0 | 152.7→160.0 | 7.5 | 93% | 7 |
| 5 | g | Specific Capacity | capacity | PDOL-PLMT | ✗ (review pairing) | 5.1% | 0.068 | 192.4→195.0 | 180.8→185.0 | 0.9 | 93% | 7 |
| 5 | g | Specific Capacity | capacity | PDOL-PE/LATP | ✓ (review pairing) | 4.4% | 0.052 | 180.2→185.0 | 166.5→170.0 | 0.5 | 93% | 7 |
| 6 | c | Capacity retention | retention | PDOL-PLMT | ✓ | 1.6% | 0.105 | 100.0→100.0 | 85.9→85.9 | 0.0 | 100% | 9 |
| 6 | c | Capacity retention | retention | PDOL-PE | ✗ | 44.5% | 0.127 | 100.0→95.0 | 0.0→15.0 | 15.8 | 100% | 10 |
| 6 | c | CE | efficiency | PDOL-PLMT | ✓ | 0.1% | 0.007 | 100.0→99.0 | 99.5→99.5 | 1.1 | 100% | 5 |
| 6 | c | CE | efficiency | PDOL-PE | ✗ | 7.3% | 0.141 | 92.2→90.0 | 58.8→65.0 | 8.4 | 100% | 7 |
| 6 | d | Capacity retention | retention | PDOL-PLMT | ✓ | 0.3% | 0.018 | 100.0→95.0 | 85.5→85.5 | 4.5 | 100% | 7 |
| 6 | d | Capacity retention | retention | PDOL-PE | ✓ | 2.8% | 0.027 | 100.0→95.0 | 44.2→44.2 | 2.3 | 100% | 8 |
| 6 | d | CE | efficiency | PDOL-PLMT | ✓ (review pairing) | 0.1% | 0.013 | 99.1→99.5 | 100.0→99.8 | 0.6 | 100% | 4 |
| 6 | d | CE | efficiency | PDOL-PE | ✓ (review pairing) | 0.1% | 0.010 | 98.5→99.5 | 99.5→99.5 | 1.0 | 100% | 4 |

### 10.1038/s41467-026-76505-4  —  14/14 curves matched, 2 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | j | AlC-LPSC | capacity | AlC-LPSC/NCM83 | ✗ | 6.4% | 0.152 | 174.9→205.0 | 161.1→155.0 | 16.5 | 91% | 32 |
| 4 | j | AlC-LPSC | efficiency | AlC-LPSC/NCM83 | ✗ | 5.8% | 0.197 | 81.9→95.0 | 99.7→118.0 | 2.6 | 91% | 32 |
| 4 | j | LPSC | capacity | LPSC/NCM83 | ✗ | 6.4% | 0.139 | 173.0→210.0 | 148.0→135.0 | 21.3 | 91% | 32 |
| 4 | j | LPSC | efficiency | LPSC/NCM83 | ✗ | 5.1% | 0.170 | 85.8→95.0 | 99.5→115.0 | 5.0 | 91% | 32 |
| 5 | a | LPSC | capacity | LPSC | ✗ | 15.5% | 0.252 | 176.4→175.0 | 83.1→82.0 | 0.3 | 100% | 11 |
| 5 | a | AlC-LPSC | capacity | AlC-LPSC | ✗ | 14.9% | 0.254 | 175.8→175.0 | 119.7→120.0 | 0.5 | 100% | 11 |
| 5 | d | LPSC | capacity | LPSC | ✗ | 11.4% | 0.188 | 176.1→125.0 | 102.6→90.0 | 13.7 | 97% | 4 |
| 5 | d | LPSC | efficiency | LPSC | ✗ | 7.2% | 0.096 | 77.7→98.0 | 100.0→99.0 | 27.6 | 97% | 4 |
| 5 | d | AlC-LPSC | capacity | AlC-LPSC | ✗ | 6.3% | 0.115 | 172.1→125.0 | 107.2→107.0 | 23.3 | 100% | 5 |
| 5 | d | AlC-LPSC | efficiency | AlC-LPSC | ✗ | 5.0% | 0.151 | 79.3→99.0 | 100.0→100.0 | 25.1 | 100% | 5 |
| 5 | g | Figure.5g | capacity | AlC-LPSC | ✗ (review pairing) | 10.2% | 0.151 | 165.1→110.0 | 87.6→97.0 | 35.1 | 100% | 6 |
| 5 | g | Figure.5g | efficiency | AlC-LPSC | ✗ (review pairing) | 7.3% | 0.031 | 69.0→99.0 | 100.1→100.0 | 44.1 | 100% | 6 |
| 5 | g | – | capacity | LPSC (spurious) | | | | | | | | |
| 5 | g | – | efficiency | LPSC (spurious) | | | | | | | | |
| 5 | h | Figure.5h | capacity | AlC-LPSC | ✓ (review pairing) | 4.5% | 0.140 | 176.1→146.0 | 125.6→125.0 | 14.3 | 100% | 6 |
| 5 | h | Figure.5h | efficiency | LPSC | ✓ (review pairing) | 4.1% | 0.152 | 79.4→99.0 | 100.0→100.0 | 25.0 | 100% | 6 |
| 5 | h | – | capacity | LPSC (spurious) | | | | | | | | |
| 5 | h | – | efficiency | AlC-LPSC (spurious) | | | | | | | | |

### 10.1038/s41467-026-76535-y  —  2/6 curves matched, 2 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | c | CCCV cell1 | retention | CC-CV charging | ✓ (review pairing) | 1.3% | 0.057 | 100.0→100.0 | 80.6→80.0 | 0.6 | 100% | 11 |
| 4 | c | Smart cell3 | retention | Smart charging | ✓ (review pairing) | 1.5% | 0.057 | 100.0→100.0 | 80.3→80.0 | 0.3 | 99% | 9 |
| 4 | c | CCCV cell2 | retention | **missing** (rejected implausible) | | | | | | | | |
| 4 | c | CCCV cell3 | retention | **missing** (rejected implausible) | | | | | | | | |
| 4 | c | Smart cell1 | retention | **missing** (rejected implausible) | | | | | | | | |
| 4 | c | Smart cell2 | retention | **missing** (rejected implausible) | | | | | | | | |

### 10.1038/s41467-026-76953-y  —  10/10 curves matched, 4 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | d | S/LSPS0.45 | capacity | S/LSPS0.45 | ✗ | 12.2% | 0.104 | 1358.9→1423.0 | 869.7→1272.0 | 25.4 | 69% | 6 |
| 4 | d | S/LPSC | capacity | S/LPSC | ✗ | 3.7% | 0.036 | 1279.1→1320.0 | 298.8→300.0 | 0.6 | 69% | 6 |
| 4 | e | S/LSPS0.45 | capacity | S/LSPS0.45 | ✓ | 0.3% | 0.004 | 1097.0→1180.0 | 958.6→958.0 | 6.2 | 100% | 3 |
| 4 | e | S/LSPS0.45 | efficiency | S/LSPS0.45 | ✓ | 0.2% | 0.016 | 96.7→99.5 | 99.9→99.8 | 3.1 | 100% | 3 |
| 4 | e | S/LPSC | capacity | S/LPSC | ✗ | 16.5% | 0.123 | 842.5→700.0 | 399.4→400.0 | 9.7 | 100% | 3 |
| 4 | e | – | efficiency | S/LPSC (spurious) | | | | | | | | |
| 4 | f | S/LSPS0.45 | capacity | S/LSPS0.45 | ✓ | 2.0% | 0.020 | 907.8→800.0 | 804.5→800.0 | 11.4 | 100% | 4 |
| 4 | f | S/LSPS0.45 | efficiency | S/LSPS0.45 | ✓ | 0.1% | 0.012 | 89.2→99.5 | 99.9→99.8 | 11.7 | 100% | 3 |
| 4 | f | S/LPSC | capacity | S/LPSC | ✗ | 33.9% | 0.053 | 402.9→250.0 | 101.1→150.0 | 34.9 | 100% | 3 |
| 4 | f | – | efficiency | S/LPSC (spurious) | | | | | | | | |
| 5 | l | Specific Capacity (mAh g-1) | capacity | Discharge capacity | ✗ | 8.0% | 0.201 | 1018.0→1260.0 | 1139.2→1140.0 | 21.4 | 100% | 3 |
| 5 | l | CE% | efficiency | Coulombic efficiency | ✗ | 9.3% | 0.288 | 137.7→99.5 | 99.7→99.8 | 27.9 | 100% | 3 |

### 10.1038/s41467-026-77095-x  —  15/34 curves matched, 11 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | BE | capacity | BE | ✓ | 3.6% | 0.038 | 300.0→230.0 | 124.2→120.0 | 10.8 | 100% | 8 |
| 5 | a | BE | efficiency | BE | ✓ | 0.1% | 0.002 | 88.0→99.0 | 99.2→99.0 | 12.8 | 99% | 4 |
| 5 | a | TFFE | capacity | TFFE | ✗ | 40.8% | 0.434 | 300.0→310.0 | 155.9→150.0 | 3.6 | 100% | 7 |
| 5 | a | TFFE | efficiency | TFFE | ✓ | 0.1% | 0.008 | 93.3→99.5 | 99.9→99.8 | 6.8 | 100% | 7 |
| 5 | a | FFE | capacity | FFE | ✗ | 6.9% | 0.066 | 300.0→230.0 | 153.3→140.0 | 9.8 | 99% | 6 |
| 5 | a | FFE | efficiency | FFE | ✓ | 0.8% | 0.017 | 84.8→99.0 | 96.8→99.0 | 14.1 | 99% | 4 |
| 5 | a | TFE | capacity | TFE | ✗ | 8.9% | 0.092 | 300.0→310.0 | 136.7→135.0 | 2.0 | 100% | 7 |
| 5 | a | TFE | efficiency | TFE | ✓ | 0.2% | 0.019 | 93.8→99.0 | 99.4→99.0 | 6.0 | 89% | 4 |
| 5 | e | BE | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | e | BE | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | e | TFFE | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | e | TFFE | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | f | BE | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | f | BE | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | f | TFFE | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | f | TFFE | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | g | BE | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | g | BE | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | g | TFFE | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | g | TFFE | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | h | BE | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | h | BE | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 5 | h | TFFE | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | h | TFFE | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 6 | b | BE | capacity | BE | ✗ | 15.0% | 0.351 | 10.4→10.0 | 6.5→4.5 | 17.6 | 100% | 13 |
| 6 | b | TFFE | capacity | TFFE | ✓ | 1.4% | 0.032 | 10.4→10.0 | 8.0→8.0 | 2.8 | 94% | 11 |
| 6 | b | TFFE | efficiency | TFFE | ✓ | 1.6% | 0.162 | 97.1→100.0 | 99.1→96.0 | 6.0 | 94% | 11 |
| 6 | b | BE | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 6 | b | – | efficiency | BE (spurious) | | | | | | | | |
| 6 | c | BE | capacity | BE | ✓ | 4.5% | 0.068 | 9.9→10.0 | 6.3→6.0 | 3.3 | 100% | 5 |
| 6 | c | TFFE | capacity | TFFE | ✓ | 4.8% | 0.098 | 10.9→10.0 | 8.0→8.0 | 6.4 | 100% | 10 |
| 6 | c | TFFE | efficiency | TFFE | ✓ | 1.5% | 0.145 | 97.6→100.0 | 99.5→96.0 | 5.9 | 100% | 10 |
| 6 | c | BE | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 6 | c | – | efficiency | BE (spurious) | | | | | | | | |
| 6 | d | TFFE | efficiency | TFFE | ✓ | 2.4% | 0.090 | 97.5→100.0 | 96.9→96.0 | 3.3 | 98% | 7 |
| 6 | d | TFFE | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | d | – | capacity | TFFE (spurious) | | | | | | | | |

### 10.1038/s41467-026-77604-y  —  1/10 curves matched, 1 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | g | NHEA | capacity | NHEA | ✓ | 0.0% | 0.000 | 1000.0→1000.0 | 1000.0→1000.0 | 0.0 | 100% | 5 |
| 4 | g | NHEA@CeOx | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | NHEA@CeOx | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | Pt | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | Pt | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | NHEA | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | i | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | i | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | j | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | j | – | capacity | **missing** (panel not predicted) | | | | | | | | |

### 10.1038/s41467-026-77650-6  —  10/20 curves matched, 6 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | d | PLPA | capacity | PLPA | ✓ | 4.8% | 0.025 | 195.9→130.0 | 81.2→85.0 | 23.9 | 100% | 8 |
| 6 | d | PLPA | efficiency | PLPA | ✓ | 0.4% | 0.016 | 74.3→95.0 | 99.7→99.5 | 29.4 | 100% | 7 |
| 6 | d | PVPL | capacity | PVPL | ✗ | 11.2% | 0.031 | 196.4→130.0 | 21.5→23.0 | 6.7 | 100% | 7 |
| 6 | d | PVPL | efficiency | PVPL | ✓ | 0.4% | 0.028 | 96.0→95.0 | 100.0→99.5 | 0.5 | 100% | 6 |
| 6 | e | PLPA | efficiency | 1.8 mAh cm⁻² at 0.5C | ✓ (review pairing) | 0.2% | 0.012 | 85.7→95.0 | 99.7→99.5 | 11.7 | 94% | 6 |
| 6 | e | Specific capacity (mAh g-1) | capacity | 1.8 mAh cm⁻² at 0.5C | ✓ (review pairing) | 2.4% | 0.049 | 178.2→160.0 | 145.7→152.0 | 13.2 | 94% | 6 |
| 6 | e | Coulombic efficiency (%) | efficiency | 3.2 mAh cm⁻² at 0.1C/0.33C | ✓ (review pairing) | 0.3% | 0.016 | 83.7→95.0 | 99.4→99.5 | 14.0 | 94% | 6 |
| 6 | e | PLPA | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | e | – | capacity | 3.2 mAh cm⁻² at 0.1C/0.33C (spurious) | | | | | | | | |
| 6 | f | PLPA | capacity | PLPA | ✗ | 15.5% | 0.047 | 203.5→110.0 | 81.0→80.0 | 32.9 | 100% | 10 |
| 6 | f | PLPA | efficiency | PLPA | ✗ | 0.4% | 0.015 | 78.7→95.0 | 99.9→99.5 | 22.2 | 31% | 5 |
| 6 | f | PVPL | capacity | PVPL | ✗ | 16.7% | 0.022 | 213.2→110.0 | 7.5→8.0 | 3.8 | 87% | 6 |
| 6 | f | PVPL | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 6 | h | PVPL | capacity | **missing** (panel not predicted) | | | | | | | | |
| 6 | h | PVPL | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 6 | h | PLPA | capacity | **missing** (panel not predicted) | | | | | | | | |
| 6 | h | PLPA | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 6 | i | PVPL | capacity | **missing** (panel not predicted) | | | | | | | | |
| 6 | i | PVPL | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 6 | i | PLPA | capacity | **missing** (panel not predicted) | | | | | | | | |
| 6 | i | PLPA | efficiency | **missing** (panel not predicted) | | | | | | | | |

### 10.1038/s41467-026-77667-x  —  3/10 curves matched, 1 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | TTE | efficiency | TTE | ✗ | 6.3% | 0.430 | 85.0→98.0 | 98.9→85.0 | 29.5 | 100% | 6 |
| 5 | a | TFME | efficiency | TFME | ✓ | 0.2% | 0.013 | 85.9→99.0 | 99.6→99.5 | 15.4 | 100% | 5 |
| 5 | a | TTE | capacity | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | a | TFME | capacity | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | a | – | capacity | TTE (spurious) | | | | | | | | |
| 5 | a | – | capacity | TFME (spurious) | | | | | | | | |
| 5 | c | TFME | capacity | TFME | ✗ | 23.7% | 0.496 | 207.2→190.0 | 209.6→160.0 | 16.9 | 100% | 7 |
| 5 | c | TTE | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | TFME (spurious) | | | | | | | | |
| 5 | d | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | d | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | d | – | capacity | TTE (spurious) | | | | | | | | |
| 5 | d | – | capacity | TFME (spurious) | | | | | | | | |
| 5 | e | – | capacity | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | e | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | e | – | efficiency | Coulombic efficiency (spurious) | | | | | | | | |

### 10.1038/s41467-026-78041-7  —  25/31 curves matched, 17 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | HNT-SPE | capacity | HNT-SPE | ✗ | 8.8% | 0.157 | 159.1→158.0 | 155.9→155.0 | 0.1 | 98% | 10 |
| 5 | a | CNT-SPE | capacity | CNT-SPE | ✗ | 10.9% | 0.210 | 167.4→160.0 | 162.2→158.0 | 1.9 | 98% | 10 |
| 5 | a | PNT-SPE | capacity | PNT-SPE | ✗ | 7.0% | 0.137 | 167.7→165.0 | 165.7→165.0 | 1.2 | 98% | 10 |
| 5 | c | PNT-SPE | capacity | PNT-SPE | ✓ | 1.7% | 0.020 | 153.7→150.0 | 126.9→125.0 | 0.7 | 100% | 3 |
| 5 | c | PNT-SPE | efficiency | PNT-SPE | ✓ | 0.0% | 0.003 | 91.7→100.0 | 100.0→100.0 | 9.0 | 100% | 3 |
| 5 | c | CNT-SPE | capacity | CNT-SPE | ✓ | 2.6% | 0.027 | 142.4→150.0 | 111.2→115.0 | 1.4 | 100% | 3 |
| 5 | c | CNT-SPE | efficiency | CNT-SPE | ✓ | 1.4% | 0.141 | 91.3→100.0 | 99.9→98.0 | 11.5 | 100% | 3 |
| 5 | c | PV-SPE | capacity | PV-SPE | ✗ | 33.0% | 0.171 | 122.7→150.0 | 39.9→50.0 | 0.8 | 100% | 3 |
| 5 | c | HNT-SPE | capacity | HNT-SPE | ✗ | 32.2% | 0.219 | 146.7→150.0 | 68.0→100.0 | 20.3 | 100% | 3 |
| 5 | c | HNT-SPE | efficiency | HNT-SPE | ✓ | 2.9% | 0.281 | 91.4→100.0 | 99.9→96.0 | 13.3 | 100% | 3 |
| 5 | c | PV-SPE | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | PV-SPE (spurious) | | | | | | | | |
| 5 | d | Specific capacity | capacity | PNT-SPE | ✗ | 5.2% | 0.082 | 171.5→110.0 | 105.8→103.0 | 31.9 | 100% | 3 |
| 5 | d | Coulombic efficiency | efficiency | PNT-SPE | ✓ | 0.0% | 0.001 | 87.1→100.0 | 97.3→100.0 | 11.7 | 100% | 3 |
| 5 | f | PNT-SPE | capacity | PNT-SPE | ✓ | 4.9% | 0.040 | 106.8→110.0 | 80.4→85.0 | 2.1 | 99% | 3 |
| 5 | f | PNT-SPE | efficiency | PNT-SPE | ✓ | 3.0% | 0.006 | 98.4→100.0 | 100.0→96.0 | 5.6 | 99% | 3 |
| 5 | f | PV-SPE | efficiency | PV-SPE | ✗ | 3.4% | 0.043 | 89.0→100.0 | 95.8→92.0 | 15.6 | 44% | 3 |
| 5 | f | CNT-SPE | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | CNT-SPE | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | HNT-SPE | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | HNT-SPE | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | PV-SPE | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | – | capacity | CNT-SPE (spurious) | | | | | | | | |
| 5 | f | – | efficiency | CNT-SPE (spurious) | | | | | | | | |
| 5 | f | – | capacity | HNT-SPE (spurious) | | | | | | | | |
| 5 | f | – | efficiency | HNT-SPE (spurious) | | | | | | | | |
| 5 | f | – | capacity | PV-SPE (spurious) | | | | | | | | |
| 5 | h | NCM811 | capacity | NCM811 coin cell | ✓ | 0.8% | 0.007 | 207.9→196.0 | 164.6→165.0 | 5.0 | 97% | 3 |
| 5 | h | NCM811 | efficiency | NCM811 coin cell | ✓ | 0.5% | 0.006 | 96.3→100.0 | 99.9→99.0 | 4.8 | 97% | 3 |
| 5 | h | LCO | capacity | LCO coin cell | ✓ | 0.2% | 0.002 | 208.7→175.0 | 149.8→150.0 | 13.9 | 96% | 3 |
| 5 | h | LCO | efficiency | LCO coin cell | ✓ | 0.5% | 0.000 | 92.5→100.0 | 99.9→99.0 | 9.0 | 96% | 3 |
| 5 | i | capacity | capacity | PNT-SPE | ✓ | 1.9% | 0.093 | 2.9→2.5 | 2.4→2.5 | 13.8 | 99% | 3 |
| 5 | i | Coulombic efficiency | efficiency | PNT-SPE | ✓ | 0.7% | 0.064 | 96.2→100.0 | 99.9→99.0 | 4.8 | 99% | 3 |
| 5 | j | 28℃ | capacity | 28 °C 193/580 mA | ✓ | 0.4% | 0.004 | 2.0→2.0 | 1.9→1.9 | 2.2 | 97% | 3 |
| 5 | j | 28℃ | efficiency | 28 °C 193/580 mA | ✓ | 0.4% | 0.004 | 93.0→100.0 | 99.8→99.0 | 8.4 | 97% | 3 |
| 5 | j | -20℃ | capacity | -20 °C 185 mA | ✗ | 5.4% | 0.032 | 2.0→1.1 | 1.1→1.0 | 35.4 | 97% | 3 |
| 5 | j | -20℃ | efficiency | -20 °C 185 mA | ✓ | 1.6% | 0.021 | 72.1→100.0 | 99.9→98.0 | 40.5 | 97% | 3 |
| 5 | j | – | capacity | NCM811 pouch cells (spurious) | | | | | | | | |
| 5 | j | – | efficiency | NCM811 pouch cells (spurious) | | | | | | | | |

### 10.1038/s41467-026-78048-0  —  10/12 curves matched, 3 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Capacity (mAh/g) | capacity | PTS-PVHL | ✗ | 13.4% | 0.121 | 67.1→70.0 | 159.9→160.0 | 9.8 | 100% | 9 |
| 5 | a | Coulombic efficiency (%) | efficiency | PTS-PVHL | ✓ | 4.5% | 0.445 | 100.8→95.0 | 97.8→95.0 | 2.9 | 100% | 3 |
| 5 | b | PTS-PVHL | capacity | PTS-PVHL | ✗ | 10.6% | 0.088 | 258.7→145.0 | 101.2→110.0 | 36.7 | 100% | 6 |
| 5 | b | PTS-PVHL | efficiency | PTS-PVHL | ✗ | 5.6% | 0.231 | 89.7→95.0 | 101.0→95.0 | 12.6 | 100% | 3 |
| 5 | b | PVHL | capacity | PVHL | ✗ | 41.6% | 0.118 | 180.4→80.0 | 24.3→0.0 | 13.5 | 44% | 5 |
| 5 | b | PVHL | efficiency | PVHL | ✗ | 18.6% | 0.114 | 89.5→95.0 | 99.8→60.0 | 48.3 | 44% | 3 |
| 5 | c | PTS-PVHL | capacity | PTS-PVHL | ✓ | 4.1% | 0.140 | 145.9→130.0 | 127.5→135.0 | 16.4 | 100% | 5 |
| 5 | c | PTS-PVHL | efficiency | PTS-PVHL | ✗ | 29.6% | 0.335 | 52.7→99.0 | 99.7→99.0 | 89.2 | 100% | 3 |
| 5 | c | PVHL | efficiency | PVHL | ✗ | 9.0% | 0.074 | 99.7→95.0 | 52.2→60.0 | 10.8 | 91% | 3 |
| 5 | c | PVHL | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | capacity | PVHL (spurious) | | | | | | | | |
| 5 | d | Capacity (mAh/g) | capacity | PTS-PVHL | ✓ | 2.2% | 0.061 | 194.9→190.0 | 134.7→135.0 | 2.0 | 100% | 4 |
| 5 | d | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | d | – | efficiency | PTS-PVHL (spurious) | | | | | | | | |

### 10.1038/s41467-026-78129-0  —  11/12 curves matched, 8 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | a | Discharge capacity (mAh/g) | capacity | Bare SPE | ✗ (review pairing) | 7.1% | 0.069 | 154.5→155.0 | 160.5→160.0 | 0.7 | 96% | 24 |
| 6 | a | Discharge capacity (mAh/g) | capacity | Layered SPE | ✓ (review pairing) | 3.7% | 0.053 | 169.4→170.0 | 166.4→168.0 | 0.6 | 96% | 24 |
| 6 | b | Discharge capacity (mAh/g) | capacity | Li|Bare SPE|LFP | ✗ | 9.5% | 0.089 | 111.8→112.0 | 59.8→60.0 | 0.1 | 89% | 4 |
| 6 | b | Layered SPE | capacity | Li|Layered SPE|LFP | ✓ | 2.9% | 0.041 | 136.7→135.0 | 112.6→110.0 | 0.9 | 100% | 6 |
| 6 | b | Layered SPE | efficiency | Li|Layered SPE|LFP | ✓ | 0.9% | 0.089 | 99.5→99.0 | 97.2→99.0 | 2.3 | 100% | 6 |
| 6 | b | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 6 | d | Discharge capacity (mAh/g) | capacity | Li|Bare SPE|LFP | ✗ | 6.2% | 0.095 | 86.8→85.0 | 114.7→115.0 | 3.2 | 100% | 8 |
| 6 | d | Coulombic efficiency (%) | efficiency | Li|Bare SPE|LFP | ✓ (review pairing) | 2.5% | 0.070 | 89.7→99.0 | 99.4→99.0 | 10.8 | 100% | 4 |
| 6 | d | Layered SPE | capacity | Li|Layered SPE|LFP | ✓ | 2.5% | 0.044 | 159.4→160.0 | 134.7→140.0 | 3.0 | 100% | 6 |
| 6 | d | Layered SPE | efficiency | Li|Layered SPE|LFP | ✓ | 0.6% | 0.059 | 99.6→99.0 | 99.5→99.0 | 0.1 | 100% | 5 |
| 6 | e | Discharge capacity (mAh) | capacity | Li|Layered SPE|LFP pouch cell | ✓ | 2.5% | 0.141 | 6.3→6.3 | 5.4→5.4 | 1.2 | 99% | 6 |
| 6 | e | Coulombic efficiency (%) | efficiency | Li|Layered SPE|LFP pouch cell | ✓ | 0.1% | 0.008 | 99.0→99.0 | 99.0→99.0 | 0.0 | 99% | 3 |

### 10.1038/s41467-026-78701-8  —  2/4 curves matched, 2 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 3 | b | EF51 | capacity | EF51 | ✓ | 0.5% | 0.026 | 215.0→213.0 | 176.4→175.0 | 0.1 | 100% | 6 |
| 3 | b | – | capacity | EF51 (spurious) | | | | | | | | |
| 3 | b | – | capacity | SEF541 (spurious) | | | | | | | | |
| 3 | b | – | capacity | SEF541 (spurious) | | | | | | | | |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | c | – | capacity | SEF541 (spurious) | | | | | | | | |
| 5 | c | – | capacity | SEF541 (spurious) | | | | | | | | |
| 5 | e | BE | capacity | BE | ✓ | 1.7% | 0.063 | 202.6→200.0 | 156.6→155.0 | 0.2 | 100% | 11 |
| 5 | e | – | capacity | EF51 (spurious) | | | | | | | | |
| 5 | e | – | capacity | SEF541 (spurious) | | | | | | | | |
| 5 | e | – | capacity | BE (spurious) | | | | | | | | |
| 5 | e | – | capacity | EF51 (spurious) | | | | | | | | |
| 5 | e | – | capacity | SEF541 (spurious) | | | | | | | | |

### 10.1038/s41467-026-79335-6  —  4/5 curves matched, 3 correct, 1/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | – | – | capacity | **missing** (figure not predicted) | | | | | | | | |
| 5 | – | Specific Capacity (mAh/g) | capacity | NiCo2-N/rGO | ✓ (review pairing) | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 100% | 5 |
| 5 | – | Specific Capacity (mAh/g) | capacity | Co-N/rGO | ✓ (review pairing) | 0.0% | 0.000 | 500.0→500.0 | 500.0→500.0 | 0.0 | 99% | 3 |
| 5 | – | Specific Capacity (mAh/g) | capacity | Co-N/rGO | ✗ (review pairing) | 4.0% | 0.400 | 500.0→500.0 | 500.0→470.0 | 6.0 | 38% | 3 |
| 5 | – | Specific Capacity (mAh/g) | capacity | NiCo2-N/rGO | ✓ (review pairing) | 2.0% | 0.200 | 500.0→500.0 | 500.0→460.0 | 8.0 | 100% | 5 |