## Source-Data benchmark — pipeline

- papers: 1, figures with ground truth: 2 (predicted for 0), panels: 7 (0 with ≥1 matched curve)
- curves: 22 ground truth, 0 predicted in those panels, 0 matched
- detection (matched, i.e. found and plausibly read): recall 0%, precision –, F1 0%
- strict (correct within 5% MAPE over ≥80% of the curve): TP 0, FP 0, FN 22 → precision –, recall 0%, F1 0%, accuracy 0% (correct ÷ ground truth ∪ predicted); – of matched curves are correct
- predicted series carrying two y-quantities (dual axis collapsed): 0; same-label fragments merged before matching: –; non-cycling series ignored: –
- misses by cause: figure not predicted 0, panel not predicted 0, dual axis collapsed 0, rejected implausible 0, no prediction of that kind 0, cause unrecorded 22
- not benchmarkable (no figure image on disk): – figure(s), – curve(s) — excluded from the numbers above

### Per-property extraction

Each true positive has the correct property label and passes the strict curve criteria. The micro-average pools curve counts across properties.

| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Capacity retention | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Charge capacity | 2 | 0 | 0 | 0 | 2 | – | 0.0% | 0.0% |
| Coulombic efficiency | 9 | 0 | 0 | 0 | 9 | – | 0.0% | 0.0% |
| Discharge capacity | 11 | 0 | 0 | 0 | 11 | – | 0.0% | 0.0% |
| Specific capacity | 0 | 0 | 0 | 0 | 0 | – | – | – |
| Micro-average | 22 | 0 | 0 | 0 | 22 | – | 0.0% | 0.0% |

### Curve-family results

| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |
|---|---|---|---|---|---|---|---|---|
| all | 22 | 0 | 0 | 0 | – | 0% | 0% | 0% |
| capacity | 13 | 0 | 0 | 0 | – | 0% | 0% | 0% |
| efficiency | 9 | 0 | 0 | 0 | – | 0% | 0% | 0% |
| retention | 0 | 0 | 0 | 0 | – | – | – | – |

Value errors over matched curves:

| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 0 | – | – | – | – | – | – | – | – | – | – |
| capacity | 0 | – | – | – | – | – | – | – | – | – | – |
| efficiency | 0 | – | – | – | – | – | – | – | – | – | – |
| retention | 0 | – | – | – | – | – | – | – | – | – | – |



### 10.1038/s41467-023-40394-8  —  0/22 curves matched, 0 correct, 0/2 figures predicted

| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 | d | GF-PPZ-16 | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | d | GF-PPZ-16 | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | f | – | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | f | – | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | g | GF-PPZ-16 | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | g | GF-PPZ-16 | efficiency | **missing** (cause unrecorded) | | | | | | | | |
| 4 | g | CM-PPZ-16 | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | g | CM-PPZ-16 | efficiency | **missing** (cause unrecorded) | | | | | | | | |
| 4 | g | PP-PPZ-16 | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | g | PP-PPZ-16 | efficiency | **missing** (cause unrecorded) | | | | | | | | |
| 4 | h | GF-PPZ-16(0.5C) | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | h | GF-PPZ-16(0.5C) | efficiency | **missing** (cause unrecorded) | | | | | | | | |
| 4 | h | GF-PEO-16(0.5C) | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | h | GF-PEO-16(0.5C) | efficiency | **missing** (cause unrecorded) | | | | | | | | |
| 4 | i | GF-PPZ-16(1C) | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | i | GF-PPZ-16(1C) | efficiency | **missing** (cause unrecorded) | | | | | | | | |
| 4 | j | GF-PPZ-16 | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | j | GF-PPZ-16 | efficiency | **missing** (cause unrecorded) | | | | | | | | |
| 4 | j | GF-LE | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 4 | j | GF-LE | efficiency | **missing** (cause unrecorded) | | | | | | | | |
| 6 | b | – | capacity | **missing** (cause unrecorded) | | | | | | | | |
| 6 | b | – | efficiency | **missing** (cause unrecorded) | | | | | | | | |