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
- A predicted series carrying two y-quantities (`property_fom` with both
  capacity and efficiency, the digitizer's habit on dual-axis panels) is
  scored as its capacity curve and counted under
  `pred_series_multi_fom` — the efficiency curve it swallowed shows up as a
  miss.

## Adding a publisher

`collect.py` knows Nature Portfolio article pages. Another publisher needs
a page parser returning the same `Article` record (figure number, caption,
full-size image URL, Source Data URLs); `parse.py` and `score.py` are
publisher-agnostic.
