# Source-Data benchmark

Measures how accurately A-LiME digitizes cycling-performance figures, using
ground truth that costs no annotation: the **Source Data** workbooks Nature
Portfolio journals require with every article. Those workbooks hold the
authors' own numbers behind each plotted panel — cycle number, discharge
capacity, Coulombic efficiency per series — so a digitized curve can be
compared with what was actually plotted.

What it measures: figure-level recall, series recall/precision per panel,
per-point error of the digitized values, initial/final value and capacity
retention error, x-range coverage, and legend-label attribution. What it does
not measure: electrolyte composition and cell-component metadata (the
workbooks do not state them) — those still need a manual audit or the
text-vs-figure consistency check.

## Per-property evaluation

Following Appendix B.1 and Table B4 of Mohanty *et al.*, the report gives
precision, recall, and F1 for each evaluated property, followed by a
micro-average computed from pooled TP, FP, and FN counts. ElectroChemLLM
compares standardized claims with manual annotations. A-LiME evaluates one
digitized cycling curve against one workbook series, so the two studies'
scores have different denominators. [ElectroChemLLM, Appendix B.1, pp. 30–31](https://arxiv.org/pdf/2611.00638v1#page=30)

The five rows use the Source Data parser's labels for charge capacity,
discharge capacity, specific capacity, Coulombic efficiency, and capacity
retention. The parser also assigns a generic “Capacity” header to
`specific_capacity`, so that row can include absolute capacity. The scorer
compares values on the plotted scale. Composition, electrode identity, and
other fields without workbook annotations are outside this benchmark.

For each existing panel-level curve pairing, a **property TP** requires both
the correct property label and a curve that meets the configured error and
coverage thresholds. A wrong label contributes one FP to the reported
property and one FN to the reference property. A missing curve contributes
one FN, including when a scored paper has no predictions in any reference
panel. Each prediction contributes to one row. For a dual-axis prediction,
the scorer uses the declared property in the assigned curve family. If that
family has no single declared property, the prediction counts as an FP in
an `unresolved` row.

F1 is `2TP / (2TP + FP + FN)`. A dash means a zero denominator. For
example, a property with reference curves and zero predictions has undefined
precision, 0% recall, and 0% F1. The JSON report exposes the counts and rates
under `by_property` and `property_micro`. The existing curve-family table
also gives credit for a correct numerical curve paired within the broader
capacity family. Only papers with an output for the selected route enter
the run. Predictions are assessed in panels with workbook ground truth.

Published runs are available for the [Qwen digitizer](results/ollama_qwen3.8_27b/summary.md)
and the [full pipeline](results/pipeline/summary.md).

## Run

```bash
# 1. Collect articles: figures, captions, paragraphs, Source Data workbooks.
python -m benchmarks.source_data collect --dois 10.1038/s41467-023-40394-8
python -m benchmarks.source_data collect --discover 30 --since 2021-01-01   # via OpenAlex

# 2. See what became ground truth (per paper: tabular / no_source_data / no_tabular_sheets).
python -m benchmarks.source_data parse --list

# 3. Digitize each figure that has ground truth with the pipeline's VLM digitizer.
python -m benchmarks.source_data digitize --vlm-model ollama/qwen3.8:27b

# 4. Score, and read the report.
python -m benchmarks.source_data score  --vlm-model ollama/qwen3.8:27b
python -m benchmarks.source_data report --vlm-model ollama/qwen3.8:27b
```

`score --pipeline <image_dir>` scores the full pipeline's `extracted_data.json`
files instead of the digitizer's output (for the same DOIs), which adds PDF
figure recovery and CaptionMiner's panel selection to what is measured.

Downloads live in `benchmarks/source_data/data/<doi>/` (git-ignored);
results in `benchmarks/source_data/results/<model>/` as one JSON per paper,
`summary.json` and a readable `summary.md`.

## Yield

Not every article is usable, and `collect` records why:

| status | meaning |
|---|---|
| `tabular` | cycling series were read from the workbook — scorable |
| `no_source_data` | the article has no Source Data file |
| `no_tabular_sheets` | a workbook exists but its sheets carry embedded Origin/Excel graph objects, or no cycling block |
| `no_figure_images` | Source Data exists but the article page has no HTML figures (just-accepted manuscripts are PDF-only) |
| `download_failed` | network/HTTP failure |

Only main-text figures are scored; supplementary-figure sheets are parsed
but skipped, since the pipeline never sees supplementary images.

## How scoring works

- **Ground truth** (`parse.py`): every block in a sheet whose header has a
  cycle-number column. Blocks can sit side by side in one header row; a
  units row and a series-label row may follow; `(a). …` marker rows name the
  panel. Numbers stored as text are read; sheets whose "data" is an embedded
  graph object yield nothing.
- **Matching** (`score.py`): per figure panel, a ground-truth curve may pair
  only with a prediction of the same kind (capacity-like / Coulombic
  efficiency / retention). Among those the assignment minimises normalised
  point error with a bonus for an exact legend-label match, and a pair is
  kept only if the error is plausible for "the same curve". Unmatched ground
  truth is a miss; unmatched prediction in a ground-truth panel is spurious.
- **Errors** are measured where the model put its points (the dense ground
  truth is interpolated there) — a VLM emits a sparse sample of a 500-point
  curve, and interpolating *its* points onto the authors' grid would
  penalise sparsity rather than wrong values. Initial/final value and
  retention are compared at the prediction's own first/last x, because a
  Source Data column can run past the plotted axis.
- `NMAE` is the point MAE divided by the panel's capacity range (or the
  curve's own spread for efficiency), so flat CE curves and 0-capacity
  failed cells are still comparable.
- **Two curve-level views.** *Detection*: recall = matched ÷ all
  ground-truth curves in figures the digitizer could see (figures with no
  image on disk are excluded and reported separately); precision = matched ÷
  cycling-type predicted curves in those panels (CV curves, voltage profiles
  and other non-cycling series the model also read are ignored). A pair is
  matched only if it is plausibly the same curve (normalised error ≤ 0.5);
  a correct legend label attached to wrong numbers is still rejected.
  *Strict* (the record-level definition of Gou et al. 2024): a curve is a
  true positive only if it is matched **and** correct — mean absolute error
  within `--tolerance` (default 5%) over at least `--min-coverage` (default
  80%) of its x range; a wrong or spurious prediction is a false positive,
  a missing or wrong curve a false negative. From those: strict precision,
  recall, F1, and **accuracy** = TP ÷ (TP + FP + FN), the share of every
  curve involved (ground truth ∪ predicted) that came out right. Both views
  are given overall and per quantity. Every miss is attributed to a cause:
  figure not predicted, panel not predicted, dual-axis collapsed, rejected
  as implausible (a candidate existed but was too far off), or no
  prediction of that kind.
- A predicted series carrying capacity and efficiency is counted under
  `pred_series_multi_fom`. The scorer assigns it to efficiency if all its
  y values are above 60 and at most 102, and to capacity otherwise. A
  second reference curve needs a separate prediction to earn credit.

## Adding a publisher

`collect.py` knows Nature Portfolio article pages. Another publisher needs
a page parser returning the same `Article` record (figure number, caption,
full-size image URL, Source Data URLs); `parse.py` and `score.py` are
publisher-agnostic.
