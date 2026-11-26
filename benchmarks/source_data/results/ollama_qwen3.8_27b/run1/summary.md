## Source-Data benchmark — ollama_qwen3.8_27b

- papers: 20, figures with ground truth: 24 (predicted for 21), panels: 48 (36 with ≥1 matched curve)
- curves: 234 ground truth, 135 predicted in those panels, 101 matched
- detection (matched, i.e. found and plausibly read): recall 43%, precision 75%, F1 55%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 42, FP 93, FN 192 → precision 31%, recall 18%, F1 23%, accuracy 13% (correct ÷ ground truth ∪ predicted); 42% of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 84; same-label fragments merged before matching: 16; non-cycling series ignored: 148
- misses by cause: figure not predicted 21, panel not predicted 17, dual axis collapsed 42, rejected implausible 49, no prediction of that kind 4
- not benchmarkable (no figure image on disk): 4 figure(s), 64 curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Capacity retention | 14 | 20 | 3 | 17 | 11 | 15.0% | 21.4% | 17.6% |
| Charge capacity | 5 | 0 | 0 | 0 | 5 | – | 0.0% | 0.0% |
| Coulombic efficiency | 73 | 12 | 3 | 9 | 70 | 25.0% | 4.1% | 7.1% |
| Discharge capacity | 32 | 32 | 7 | 25 | 25 | 21.9% | 21.9% | 21.9% |
| Specific capacity | 110 | 71 | 18 | 53 | 92 | 25.4% | 16.4% | 19.9% |
| Micro-average | 234 | 135 | 31 | 104 | 203 | 23.0% | 13.2% | 16.8% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 234 | 135 | 101 | 42 | 31% | 18% | 23% | 13% |
| capacity | 147 | 103 | 88 | 36 | 35% | 24% | 29% | 17% |
| efficiency | 73 | 12 | 7 | 3 | 25% | 4% | 7% | 4% |
| retention | 14 | 20 | 6 | 3 | 15% | 21% | 18% | 10% |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 101 | 7.4% | 44% | 56% | 0.083 | 3.0% | 4.9% | 4.6 | 100% | 9% | 5 |
| capacity | 88 | 7.9% | 43% | 56% | 0.064 | 2.7% | 4.9% | 4.5 | 99% | 10% | 6 |
| efficiency | 7 | 14.0% | 43% | 43% | 0.117 | 32.8% | 2.2% | 38.4 | 100% | 0% | 2 |
| retention | 6 | 4.1% | 50% | 83% | 0.101 | 0.0% | 4.8% | 9.3 | 100% | 0% | 4 |



### 10.1038/s41467-023-40394-8  —  10/22 curves matched, 7 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | d | GF-PPZ-16 | capacity | Charge (×8) | ✓ | 2.4% | 0.008 | 151.6→152.0 | 154.7→158.0 | 1.9 | 98% | 40 |
| 4 | d | GF-PPZ-16 | capacity | Discharge (×8) | ✓ | 3.4% | 0.020 | 150.6→152.0 | 155.1→158.0 | 1.0 | 98% | 40 |
| 4 | f | Charge capacity | capacity | Charge | ✓ | 0.2% | 0.023 | 161.0→160.6 | 160.3→160.6 | 0.5 | 98% | 9 |
| 4 | f | Discharge capacity | capacity | Discharge | ✓ | 0.3% | 0.033 | 160.3→160.6 | 158.7→160.6 | 1.0 | 98% | 9 |
| 4 | g | CM-PPZ-16 | capacity | CM-PPZ-16 ⚠dual | ✓ | 4.8% | 0.107 | 163.7→160.0 | 102.1→130.0 | 18.9 | 100% | 7 |
| 4 | g | GF-PPZ-16 | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | GF-PPZ-16 | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 4 | g | CM-PPZ-16 | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 4 | g | PP-PPZ-16 | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | g | PP-PPZ-16 | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 4 | g | – | capacity | GF-PPZ-16 (spurious) | | | | | | | | |
| 4 | g | – | capacity | PP-PPZ-16 (spurious) | | | | | | | | |
| 4 | h | GF-PPZ-16(0.5C) | capacity | GF-PPZ-16 ⚠dual | ✗ | 5.1% | 0.042 | 159.6→160.0 | 124.0→140.0 | 9.9 | 99% | 11 |
| 4 | h | GF-PEO-16(0.5C) | capacity | GF-PEO-16 ⚠dual | ✗ | 14.3% | 0.054 | 131.7→130.0 | 39.1→0.0 | 29.7 | 100% | 9 |
| 4 | h | GF-PPZ-16(0.5C) | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 4 | h | GF-PEO-16(0.5C) | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 4 | i | GF-PPZ-16(1C) | capacity | GF-PPZ-16 ⚠dual | ✗ | 14.7% | 0.288 | 157.2→157.0 | 98.0→98.0 | 0.1 | 100% | 11 |
| 4 | i | GF-PPZ-16(1C) | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 4 | j | GF-PPZ-16 | capacity | GF-PPZ-16 ⚠dual | ✓ | 0.6% | 0.006 | 160.0→160.0 | 153.4→155.0 | 1.0 | 100% | 6 |
| 4 | j | GF-PPZ-16 | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 4 | j | GF-LE | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | j | GF-LE | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 4 | j | – | capacity | GF-LE (spurious) | | | | | | | | |
| 6 | b | Discharge Capacity | capacity | Pouch cell ⚠dual | ✓ | 1.4% | 0.137 | 142.0→142.0 | 149.8→152.0 | 1.6 | 100% | 9 |
| 6 | b | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |

### 10.1038/s41467-026-71876-0  —  16/31 curves matched, 7 correct, 3/3 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2 | – | Capacity (mAh/g) | capacity | Discharge ⚠dual | ✗ | 12.1% | 0.136 | 228.3→205.6 | 125.7→99.9 | 6.5 | 98% | 5 |
| 2 | – | Capacity (mAh/g) | capacity | Charge ⚠dual | ✓ | 0.3% | 0.005 | 205.6→205.0 | 125.1→205.0 | 39.2 | 100% | 4 |
| 2 | – | Capacity (mAh/g) | capacity | Charge ⚠dual | ✗ | 23.1% | 0.329 | 206.3→235.0 | 187.3→235.0 | 9.2 | 30% | 5 |
| 2 | – | Capacity (mAh/g) | capacity | Discharge ⚠dual | ✓ | 4.2% | 0.059 | 188.6→195.0 | 179.5→186.0 | 0.2 | 99% | 4 |
| 2 | – | Capacity (mAh/g) | capacity | Discharge ⚠dual | ✓ | 1.8% | 0.015 | 130.9→130.0 | 95.1→94.0 | 0.3 | 100% | 4 |
| 2 | – | Capacity (mAh/g) | capacity | Charge ⚠dual | ✗ | 44.5% | 0.373 | 130.9→165.0 | 95.1→165.0 | 27.3 | 100% | 4 |
| 2 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 2 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 2 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 2 | – | – | capacity | 20 mA/g (spurious) | | | | | | | | |
| 2 | – | – | capacity | 40 mA/g (spurious) | | | | | | | | |
| 2 | – | – | capacity | 100 mA/g (spurious) | | | | | | | | |
| 2 | – | – | capacity | 200 mA/g (spurious) | | | | | | | | |
| 2 | – | – | capacity | 400 mA/g (spurious) | | | | | | | | |
| 2 | – | – | capacity | 1000 mA/g (spurious) | | | | | | | | |
| 2 | – | – | capacity | 2000 mA/g (spurious) | | | | | | | | |
| 2 | – | – | retention | 20 (spurious) | | | | | | | | |
| 2 | – | – | retention | 40 (spurious) | | | | | | | | |
| 2 | – | – | retention | 100 (spurious) | | | | | | | | |
| 2 | – | – | retention | 200 (spurious) | | | | | | | | |
| 2 | – | – | retention | 400 (spurious) | | | | | | | | |
| 2 | – | – | retention | 1000 (spurious) | | | | | | | | |
| 2 | – | – | retention | 2000 (spurious) | | | | | | | | |
| 3 | – | Capacity (mAh/g) | capacity | Capacity ⚠dual | ✗ | 63.0% | 0.362 | 159.9→160.0 | 92.0→150.0 | 36.2 | 99% | 2 |
| 3 | – | Coulombic efficiency (%) | efficiency | Coulombic efficiency ⚠dual | ✓ | 0.8% | 0.021 | 61.7→99.0 | 99.8→99.0 | 61.9 | 99% | 2 |
| 3 | – | Coulombic efficiency (%) | efficiency | Coulombic efficiency ⚠dual | ✓ | 1.0% | 0.092 | 99.9→99.0 | 100.0→99.0 | 0.0 | 100% | 2 |
| 3 | – | Capacity (mAh/g) | capacity | Capacity ⚠dual | ✓ | 2.3% | 0.011 | 200.5→200.0 | 40.7→40.0 | 0.3 | 100% | 9 |
| 3 | – | Coulombic efficiency (%) | efficiency | Coulombic efficiency ⚠dual | ✗ | 14.0% | 0.211 | 55.2→100.0 | 99.5→100.0 | 80.3 | 100% | 9 |
| 3 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 3 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 3 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 3 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 3 | – | – | retention | 20 (spurious) | | | | | | | | |
| 3 | – | – | retention | 40 (spurious) | | | | | | | | |
| 3 | – | – | retention | 66 (spurious) | | | | | | | | |
| 3 | – | – | retention | 100 (spurious) | | | | | | | | |
| 3 | – | – | efficiency | Capacity (spurious) | | | | | | | | |
| 6 | – | Capacity (mAh/g) | capacity | Li-In|LYHC|LTOC|NCM88 ⚠dual | ✗ | 15.9% | 0.082 | 123.0→155.0 | 44.6→42.0 | 9.2 | 96% | 2 |
| 6 | – | Capacity (mAh/g) | capacity | Li-In|LYHC|LTOC-5AlF3|LCO | ✗ | 90.7% | 0.212 | 0.0→3.9 | 49.3→4.6 | – | 40% | 2 |
| 6 | – | Capacity (mAh/g) | capacity | Li-In|LYHC|LTOC-5AlF3|LCO ⚠dual | ✗ | 13.8% | 0.103 | 211.0→210.0 | 48.8→50.0 | 0.7 | 100% | 8 |
| 6 | – | Capacity (mAh/g) | capacity | Li-In|LYHC|LTOC-5AlF3|NCM88 ⚠dual | ✗ | 10.3% | 0.095 | 195.1→175.0 | 48.4→165.0 | 69.5 | 100% | 2 |
| 6 | – | Capacity (mAh/g) | capacity | Li-In|LYHC|LTOC-5AlF3|LCO ⚠dual | ✓ | 2.0% | 0.013 | 152.8→155.0 | 133.4→130.0 | 3.4 | 99% | 2 |
| 6 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 6 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 6 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 6 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 6 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |

### 10.1038/s41467-026-72527-0  —  3/15 curves matched, 0 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | g | PVDF | capacity | PVDF | ✗ | 9.3% | 0.052 | 174.1→180.0 | 171.6→180.0 | 1.5 | 91% | 11 |
| 4 | g | PVDF-BTO | capacity | PVDF+BTO | ✗ | 8.4% | 0.069 | 182.8→180.0 | 176.3→180.0 | 3.6 | 91% | 11 |
| 4 | g | PVDF-BCTZ | capacity | PVDF+BCTZ | ✗ | 16.6% | 0.138 | 189.3→183.7 | 180.5→183.7 | 4.6 | 91% | 11 |
| 4 | h | PVDF | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | h | PVDF | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 4 | h | PVDF-BTO | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | h | PVDF-BTO | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 4 | h | PVDF-BCTZ | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | h | PVDF-BCTZ | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 4 | i | PVDF | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | i | PVDF | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 4 | i | PVDF-BTO | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | i | PVDF-BTO | efficiency | **missing** (panel not predicted) | | | | | | | | |
| 4 | i | PVDF-BCTZ | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | i | PVDF-BCTZ | efficiency | **missing** (panel not predicted) | | | | | | | | |

### 10.1038/s41467-026-72634-y  —  0/14 curves matched, 0 correct, 0/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 3 | b | – | efficiency | **missing** (figure not predicted) | | | | | | | | |
| 3 | b | – | efficiency | **missing** (figure not predicted) | | | | | | | | |
| 3 | b | – | efficiency | **missing** (figure not predicted) | | | | | | | | |
| 3 | b | – | efficiency | **missing** (figure not predicted) | | | | | | | | |
| 3 | d | – | capacity | **missing** (figure not predicted) | | | | | | | | |
| 3 | d | – | efficiency | **missing** (figure not predicted) | | | | | | | | |
| 3 | d | – | capacity | **missing** (figure not predicted) | | | | | | | | |
| 3 | d | – | efficiency | **missing** (figure not predicted) | | | | | | | | |
| 3 | d | – | capacity | **missing** (figure not predicted) | | | | | | | | |
| 3 | d | – | efficiency | **missing** (figure not predicted) | | | | | | | | |
| 3 | d | – | capacity | **missing** (figure not predicted) | | | | | | | | |
| 3 | d | – | efficiency | **missing** (figure not predicted) | | | | | | | | |
| 3 | h | – | capacity | **missing** (figure not predicted) | | | | | | | | |
| 3 | h | – | efficiency | **missing** (figure not predicted) | | | | | | | | |

### 10.1038/s41467-026-72839-1  —  0/2 curves matched, 0 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | c | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 4 | r | – | capacity | **missing** (panel not predicted) | | | | | | | | |

### 10.1038/s41467-026-72848-0  —  7/7 curves matched, 4 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2 | a | Discharge Capacity | capacity | CCC | ✓ | 4.1% | 0.008 | 100.7→102.0 | 14.7→15.0 | 0.2 | 100% | 6 |
| 2 | a | Discharge Capacity | capacity | RPIC | ✓ | 0.4% | 0.001 | 102.8→102.0 | 78.1→78.0 | 0.5 | 100% | 6 |
| 6 | a | CCC | capacity | CCC ⚠dual | ✗ | 10.6% | 0.139 | 86.9→85.0 | 43.3→45.0 | 3.1 | 100% | 5 |
| 6 | a | – | efficiency | RPIC (spurious) | | | | | | | | |
| 6 | b | RPIC | capacity | RPIC ⚠dual | ✗ | 22.6% | 0.308 | 111.3→110.0 | 60.5→90.0 | 27.5 | 99% | 5 |
| 6 | b | – | capacity | CCC (spurious) | | | | | | | | |
| 6 | c | CCC | capacity | CCC ⚠dual | ✗ | 5.3% | 0.139 | 77.9→75.0 | 55.1→50.0 | 4.1 | 100% | 6 |
| 6 | c | – | capacity | RPIC (spurious) | | | | | | | | |
| 6 | d | Discharge capacity | capacity | RPIC ⚠dual | ✓ | 4.2% | 0.135 | 1.5→1.5 | 1.1→1.2 | 9.0 | 100% | 6 |
| 6 | g | Discharge capacity | capacity | RPIC ⚠dual | ✓ | 2.6% | 0.122 | 3.5→3.5 | 2.9→2.8 | 3.1 | 89% | 8 |

### 10.1038/s41467-026-73012-4  —  5/15 curves matched, 1 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Discharge capacity (mAh g-1) | capacity | LPSC ⚠dual | ✗ | 32.5% | 0.139 | 196.0→160.0 | 44.0→35.0 | 0.6 | 100% | 10 |
| 5 | a | Discharge capacity (mAh g-1) | capacity | LPSCF ⚠dual | ✗ | 16.7% | 0.083 | 195.1→160.0 | 51.0→70.0 | 17.6 | 100% | 10 |
| 5 | a | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | a | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | a | – | capacity | LPSCF-LiF (spurious) | | | | | | | | |
| 5 | b | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | b | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | b | – | capacity | **missing** (panel not predicted) | | | | | | | | |
| 5 | c | Discharge capacity (mAh g-1) | capacity | LPSCF-LiF ⚠dual | ✓ | 3.6% | 0.047 | 187.9→188.0 | 170.3→162.0 | 4.5 | 100% | 11 |
| 5 | c | Discharge capacity (mAh g-1) | capacity | LPSCF ⚠dual | ✗ | 17.4% | 0.174 | 188.1→190.0 | 121.5→140.0 | 9.1 | 100% | 11 |
| 5 | c | Discharge capacity (mAh g-1) | capacity | LPSC ⚠dual | ✗ | 63.1% | 0.341 | 190.9→190.0 | 53.2→10.0 | 22.6 | 100% | 11 |
| 5 | c | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | d | – | capacity | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | d | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | d | – | efficiency | LPSCF-LiF (spurious) | | | | | | | | |

### 10.1038/s41467-026-74049-1  —  8/15 curves matched, 3 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | – | Specific capacity | capacity | Li-In-S|LPSC|LCO ⚠dual | ✗ | 9.9% | 0.051 | 121.8→130.0 | 106.9→120.9 | 5.2 | 100% | 2 |
| 5 | – | Specific capacity | capacity | Li|LPSC|NCM811 ⚠dual | ✓ | 2.1% | 0.005 | 93.9→90.0 | 56.2→55.0 | 1.3 | 95% | 2 |
| 5 | – | Charge capacity | capacity | Li-In-S|LPSC|NCM811 pouch cell ⚠dual | ✗ | 11.3% | 0.083 | 218.7→152.4 | 160.5→142.4 | 20.1 | 19% | 2 |
| 5 | – | Discharge capacity | capacity | Li-In-S|LPSC|NCM811 ⚠dual | ✓ | 0.2% | 0.001 | 173.2→173.2 | 149.4→150.0 | 0.3 | 100% | 2 |
| 5 | – | Specific capacity | capacity | Li-In-S|LPSC|NCM811 | ✗ | 15.0% | 0.104 | 152.4→193.7 | 142.4→190.0 | 4.7 | 100% | 9 |
| 5 | – | Specific capacity | capacity | Li-In-S|LPSC|NCM811 ⚠dual | ✗ | 3.9% | 0.018 | 130.0→121.8 | 102.8→106.8 | 8.6 | 50% | 2 |
| 5 | – | Specific capacity | capacity | Li|LPSC|LCO ⚠dual | ✓ | 0.0% | 0.000 | 119.1→80.0 | 48.0→48.0 | 19.7 | 97% | 2 |
| 5 | – | Specific capacity | capacity | Li|LPSC|NCM811 | ✗ | 343.7% | 0.416 | 0.0→180.0 | 93.8→160.0 | – | 100% | 9 |
| 5 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |

### 10.1038/s41467-026-74051-7  —  5/11 curves matched, 4 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 3 | – | Capacity / mAh | capacity | 0.5 C, 25 °C ⚠dual | ✓ | 0.0% | 0.000 | 8.4→8.5 | 8.5→8.5 | 1.2 | 98% | 2 |
| 3 | – | Coulombic efficiency / % | efficiency | 0.3 C, -40 °C ⚠dual | ✗ | 33.6% | 0.460 | 96.8→65.0 | 99.2→65.0 | 2.5 | 100% | 2 |
| 3 | – | Specific capacity / mAh g-1 | capacity | Temperature sweep ⚠dual | ✓ | 3.3% | 0.032 | 62.7→60.0 | 113.8→110.0 | 1.8 | 100% | 2 |
| 3 | – | Specific capacity / mAh g-1 | capacity | 5 C, 50 °C ⚠dual | ✓ | 0.5% | 0.004 | 109.8→110.0 | 109.5→110.0 | 0.3 | 100% | 2 |
| 3 | – | Coulombic efficiency / % | efficiency | 1 C, 25 °C ⚠dual | ✓ | 2.2% | 0.095 | 120.7→102.0 | 99.8→102.0 | 17.3 | 100% | 2 |
| 3 | – | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 3 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 3 | – | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 3 | – | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 3 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 3 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |

### 10.1038/s41467-026-74094-w  —  7/15 curves matched, 0 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | – | Specific capacity | capacity | PVC ⚠dual | ✗ | 11.6% | 0.045 | 165.8→185.0 | 164.7→145.0 | 21.0 | 100% | 9 |
| 5 | – | Specific capacity | capacity | PVC ⚠dual | ✗ | 7.0% | 0.025 | 159.3→167.4 | 150.9→167.4 | 5.3 | 6% | 8 |
| 5 | – | Specific capacity | capacity | LE ⚠dual | ✗ | 16.7% | 0.034 | 0.0→120.0 | 88.6→85.0 | – | 100% | 8 |
| 5 | – | cycle1 | capacity | PVC ⚠dual | ✗ | 15.0% | 0.044 | 164.1→165.0 | 116.5→115.0 | 1.3 | 100% | 11 |
| 5 | – | cycle1 | capacity | PVC ⚠dual | ✗ | 19.9% | 0.058 | 156.3→160.0 | 121.0→141.5 | 11.0 | 25% | 11 |
| 5 | – | LE% | capacity | LE ⚠dual | ✗ | 10.0% | 0.032 | 176.4→130.0 | 82.7→95.0 | 26.2 | 97% | 5 |
| 5 | – | cycle1 | capacity | This work | ✗ | 94.4% | 0.222 | 105.7→1.0 | 93.2→10.0 | 911.8 | 70% | 3 |
| 5 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | – | cycle1 | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | – | cycle1 | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | LE% | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | – | cycle1 | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | – | cycle1 | capacity | **missing** (rejected implausible) | | | | | | | | |

### 10.1038/s41467-026-74573-0  —  9/27 curves matched, 0 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | a | Specific Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP ⚠dual | ✗ | 33.0% | 0.285 | 156.1→205.0 | 113.8→152.0 | 1.2 | 93% | 5 |
| 5 | a | Specific Capacity (mAh g-1) | capacity | PEO@LATP ⚠dual | ✗ | 49.6% | 0.462 | 159.9→205.0 | 144.8→10.0 | 85.7 | 11% | 3 |
| 5 | a | Specific Capacity (mAh g-1) | capacity | PUDA-50@LATP ⚠dual | ✗ | 51.3% | 0.218 | 150.5→205.0 | 1.8→0.0 | 1.2 | 93% | 4 |
| 5 | a | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | a | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | a | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | a | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | c | Specific Capacity (mAh g-1) | capacity | PEO@LATP | ✗ | 20.3% | 0.084 | 163.2→175.0 | 44.7→10.0 | 21.7 | 40% | 5 |
| 5 | c | Specific Capacity (mAh g-1) | capacity | PUDA-50@LATP | ✗ | 7.4% | 0.028 | 169.0→175.0 | 4.0→5.0 | 0.5 | 50% | 6 |
| 5 | c | Specific Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP | ✗ | 3.0% | 0.026 | 170.3→175.0 | 152.1→150.0 | 3.6 | 60% | 7 |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | c | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | c | – | efficiency | **missing** (no prediction of that kind) | | | | | | | | |
| 5 | e | Specific Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP ⚠dual | ✗ | 55.7% | 0.312 | 117.9→170.0 | 84.8→135.0 | 7.5 | 94% | 8 |
| 5 | e | Specific Capacity (mAh g-1) | capacity | PUDA-50@LATP ⚠dual | ✗ | 185186.7% | 0.127 | 174.4→170.0 | 0.0→10.0 | 5.9 | 100% | 6 |
| 5 | e | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | e | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | e | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | e | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | f | Charge Capacity (mAh g-1) | capacity | Tri-PUDA-x@LATP ⚠dual | ✗ | 15.2% | 0.159 | 162.0→160.0 | 100.2→130.0 | 19.4 | 98% | 7 |
| 5 | f | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | f | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |

### 10.1038/s41467-026-76058-6  —  3/3 curves matched, 2 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | a | Capacity (Ah) | capacity | 13.5 Ah cell, 0.3 C / 0.5 C ⚠dual | ✗ | 8.4% | 0.380 | 12.9→13.5 | 10.6→11.5 | 2.7 | 100% | 2 |
| 4 | b | Capacity (Ah) | capacity | 27 Ah module, 0.3 C / 0.5 C ⚠dual | ✓ | 2.4% | 0.092 | 26.8→27.0 | 21.1→22.0 | 2.5 | 100% | 2 |
| 4 | c | Capacity (Ah) | capacity | 27 Ah module without FPMC, 0.3 C / 0.5 C ⚠dual | ✓ | 2.5% | 0.229 | 27.0→27.0 | 24.4→25.0 | 2.4 | 100% | 2 |

### 10.1038/s41467-026-76060-y  —  0/6 curves matched, 0 correct, 0/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 6 | – | – | capacity | **missing** (figure not predicted) | | | | | | | | |
| 6 | – | – | capacity | **missing** (figure not predicted) | | | | | | | | |
| 6 | – | – | capacity | **missing** (figure not predicted) | | | | | | | | |
| 6 | – | – | capacity | **missing** (figure not predicted) | | | | | | | | |
| 6 | – | – | capacity | **missing** (figure not predicted) | | | | | | | | |
| 6 | – | – | capacity | **missing** (figure not predicted) | | | | | | | | |

### 10.1038/s41467-026-76381-y  —  13/21 curves matched, 10 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | – | mA·h/g | capacity | PDOL-PE/LATP | ✓ | 0.9% | 0.008 | 201.9→200.0 | 164.5→166.0 | 1.5 | 99% | 2 |
| 5 | – | mA·h/g | capacity | PDOL-PLMT | ✓ | 1.1% | 0.010 | 201.3→200.0 | 182.7→180.0 | 0.8 | 99% | 2 |
| 5 | – | mA·h/g | capacity | PDOL-PE | ✓ | 3.0% | 0.021 | 194.2→200.0 | 101.9→105.0 | 0.0 | 99% | 2 |
| 5 | – | mA·h/g | capacity | PDOL-PE/LATP | ✓ | 3.7% | 0.027 | 198.9→200.0 | 149.8→160.0 | 4.6 | 97% | 2 |
| 5 | – | mA·h/g | capacity | PDOL-PE/LATP | ✓ | 1.3% | 0.010 | 202.7→200.0 | 124.5→123.0 | 0.1 | 96% | 2 |
| 5 | – | mA·h/g | capacity | PDOL-PLMT | ✓ | 0.6% | 0.005 | 201.3→200.0 | 170.9→170.0 | 0.1 | 95% | 2 |
| 5 | – | mA·h/g | capacity | PDOL-PE | ✓ | 4.3% | 0.022 | 208.1→200.0 | 24.1→23.0 | 0.1 | 96% | 2 |
| 5 | – | mA·h/g | capacity | PDOL-PLMT | ✓ | 3.5% | 0.032 | 193.2→200.0 | 144.2→180.0 | 15.4 | 100% | 2 |
| 5 | – | mA·h/g | capacity | PDOL-PE | ✓ | 3.9% | 0.036 | 192.4→200.0 | 180.3→78.0 | 54.7 | 100% | 2 |
| 5 | – | mA·h/g | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | mA·h/g | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | mA·h/g | retention | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | mA·h/g | retention | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | mA·h/g | retention | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | mA·h/g | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | mA·h/g | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | – | retention | PDOL-PLMT (spurious) | | | | | | | | |
| 5 | – | – | retention | PDOL-PE/LATP (spurious) | | | | | | | | |
| 5 | – | – | retention | PDOL-PE (spurious) | | | | | | | | |
| 6 | – | Capacity retention | retention | Li|PDOL-PLMT|NCM811 (Temp) | ✗ | 6.1% | 0.408 | 100.0→60.2 | 94.0→101.3 | 74.3 | 13% | 5 |
| 6 | – | Capacity retention | retention | Li|PDOL-PLMT|NCM811 (Rate) | ✗ | 7.9% | 0.466 | 93.0→100.0 | 85.5→32.9 | 59.1 | 93% | 7 |
| 6 | – | Capacity retention | retention | PDOL-PE ⚠dual | ✓ | 1.7% | 0.014 | 100.0→100.0 | 44.2→45.0 | 0.8 | 100% | 2 |
| 6 | – | Capacity retention | retention | PDOL-PE ⚠dual | ✗ | 27.2% | 0.133 | 100.0→100.0 | 32.9→15.0 | 17.9 | 100% | 2 |
| 6 | – | – | retention | **missing** (rejected implausible) | | | | | | | | |
| 6 | – | – | efficiency | PDOL-PLMT (spurious) | | | | | | | | |
| 6 | – | – | efficiency | PDOL-PLMT (spurious) | | | | | | | | |

### 10.1038/s41467-026-76505-4  —  7/15 curves matched, 0 correct, 2/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 4 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 4 | – | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 4 | – | – | capacity | LPSC/NCM83 (spurious) | | | | | | | | |
| 4 | – | – | capacity | AlC-LPSC/NCM83 (spurious) | | | | | | | | |
| 5 | – | Specific Capacity (mAh/g) | capacity | LPSC ⚠dual | ✗ | 22.7% | 0.178 | 165.1→125.0 | 107.8→85.0 | 2.7 | 8% | 2 |
| 5 | – | Coulombic efficiency (%) | efficiency | AlC-LPSC ⚠dual | ✗ | 26.0% | 0.117 | 69.0→100.0 | 100.1→93.0 | 52.1 | 100% | 2 |
| 5 | – | Specific Capacity (mAh/g) | capacity | AlC-LPSC ⚠dual | ✗ | 8.4% | 0.084 | 176.1→146.5 | 125.6→125.5 | 14.3 | 100% | 2 |
| 5 | – | Specific Capacity (mAh/g) | capacity | AlC-LPSC | ✗ | 23.2% | 0.164 | 147.9→175.8 | 119.7→120.0 | 12.7 | 98% | 7 |
| 5 | – | Specific Capacity (mAh/g) | capacity | LPSC | ✗ | 20.7% | 0.135 | 117.6→175.8 | 85.9→85.0 | 24.7 | 92% | 7 |
| 5 | – | Coulombic efficiency (%) | efficiency | LPSC ⚠dual | ✗ | 19.2% | 0.268 | 77.7→100.0 | 99.8→90.0 | 38.4 | 12% | 2 |
| 5 | – | Specific Capacity (mAh/g) | capacity | AlC-LPSC ⚠dual | ✗ | 13.8% | 0.134 | 172.1→125.0 | 107.2→107.5 | 23.7 | 100% | 2 |
| 5 | – | – | efficiency | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | – | capacity | **missing** (rejected implausible) | | | | | | | | |
| 5 | – | – | efficiency | **missing** (rejected implausible) | | | | | | | | |

### 10.1038/s41467-026-76535-y  —  2/6 curves matched, 2 correct, 1/1 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | c | Capacity Retention(%)-CCCV cell1 | retention | CC-CV charging | ✓ | 0.5% | 0.019 | 100.0→100.0 | 80.6→80.0 | 0.6 | 100% | 3 |
| 4 | c | Capacity Retention(%)-Smart cell3 | retention | Smart charging | ✓ | 2.0% | 0.068 | 100.0→100.0 | 80.3→80.0 | 0.3 | 99% | 8 |
| 4 | c | – | retention | **missing** (rejected implausible) | | | | | | | | |
| 4 | c | – | retention | **missing** (rejected implausible) | | | | | | | | |
| 4 | c | – | retention | **missing** (rejected implausible) | | | | | | | | |
| 4 | c | – | retention | **missing** (rejected implausible) | | | | | | | | |

### 10.1038/s41467-026-76953-y  —  6/9 curves matched, 2 correct, 1/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | d | Specific Capacity (mAh g-1) | capacity | S/LSPS0.45 | ✓ | 3.4% | 0.035 | 1148.6→1423.5 | 1272.1→1272.1 | 21.4 | 100% | 7 |
| 4 | d | Specific Capacity (mAh g-1) | capacity | S/LPSC | ✗ | 38.6% | 0.167 | 914.4→1320.6 | 287.3→700.0 | 21.6 | 83% | 6 |
| 4 | e | Specific Capacity (mAh g-1) | capacity | S/LSPS0.45 ⚠dual | ✗ | 7.0% | 0.093 | 1097.0→1100.0 | 958.6→958.6 | 0.2 | 100% | 14 |
| 4 | e | Specific Capacity (mAh g-1) | capacity | S/LPSC ⚠dual | ✓ | 1.1% | 0.008 | 842.5→842.5 | 399.4→399.4 | 0.0 | 100% | 6 |
| 4 | e | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 4 | f | Specific Capacity (mAh g-1) | capacity | S/LSPS0.45 ⚠dual | ✗ | 6.0% | 0.059 | 907.8→800.0 | 804.5→750.0 | 5.1 | 100% | 11 |
| 4 | f | Specific Capacity (mAh g-1) | capacity | S/LPSC ⚠dual | ✗ | 48.8% | 0.110 | 402.9→250.0 | 101.1→25.0 | 15.1 | 100% | 6 |
| 4 | f | – | efficiency | **missing** (dual axis collapsed) | | | | | | | | |
| 5 | l | – | capacity | **missing** (figure not predicted) | | | | | | | | |

### 10.1038/s41467-026-77095-x  —  0/0 curves matched, 0 correct, 0/0 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|

### 10.1038/s41467-026-77650-6  —  0/0 curves matched, 0 correct, 0/0 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|

### 10.1038/s41467-026-77667-x  —  0/0 curves matched, 0 correct, 0/0 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|