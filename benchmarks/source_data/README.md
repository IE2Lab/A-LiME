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

Capacity direction and physical basis are recorded separately. The direction comes
from an explicit legend or axis label. Units distinguish absolute (Ah or mAh),
gravimetric, areal and volumetric capacity. A generic capacity with an unstated
basis retains the label `capacity`. Numerically compatible units are converted to
the reference unit before scoring. The property table reports capacity variants,
Coulombic efficiency and retention.

For each existing panel-level curve pairing, a **property TP** requires both
the correct property label and a curve that meets the configured error and
coverage thresholds. A generic capacity name (`capacity`, `specific_capacity`)
is not a wrong label for a `charge_capacity` or `discharge_capacity` reference,
or the reverse: the name states no direction, so the prediction is counted
under the reference property. This holds unless the two units (or the mass
basis that "specific" implies) disagree; charge versus discharge, or a
different basis, remains a wrong label. A wrong label contributes one FP to the reported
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

Published runs are available for the [Qwen digitizer](https://github.com/IE2Lab/A-LiME/blob/main/benchmarks/source_data/results/ollama_qwen3.8_27b/summary.md)
and the [full pipeline](https://github.com/IE2Lab/A-LiME/blob/main/benchmarks/source_data/results/pipeline/summary.md).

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

## Comparing local models

The benchmark is the quickest way to check whether a new or updated local
model reads figures better than the one you use now. Run `collect` once; a new
model then only needs the digitize, score and report steps, and nothing is
downloaded again.

```bash
model=ollama/<tag>
python -m benchmarks.source_data digitize --strategy panel --vlm-model "$model"
python -m benchmarks.source_data score    --strategy panel --vlm-model "$model"
python -m benchmarks.source_data report   --strategy panel --vlm-model "$model"
```

Each model's predictions are stored under its own name, both in each paper's
`pred/` folder and in `benchmarks/source_data/results/`, so results from
different models sit side by side. Figures that already have a prediction are
skipped; use `--force` to redo them after changing prompts or the reader.

For a fair comparison, keep everything fixed except the model:

- **Thinking level.** Vision requests use `xhigh` when the model offers it,
  and otherwise fall back to a lower level without stopping. Run
  `ollama show <tag>` to see which levels a model offers.
- **Context and output limits.** `A_LIME_OLLAMA_NUM_CTX` and
  `A_LIME_VLM_NUM_PREDICT` count reasoning tokens too, so a lower limit can
  cut off long answers, which shows up as a "response was cut off" warning on
  the figure. Lowering the context to fit a larger model in memory changes the
  conditions of the comparison.
- **Strategy and papers.** Compare the same `--strategy` on the same
  `--papers`. A different set of papers changes the reference curves.
- **Model version.** Ollama tags such as `latest` move when you pull again.
  Note the model ID from `ollama list`.

`digitize` saves the model name with each prediction, but not the thinking
level or token limits, so write those down next to the results. For a fully
controlled run, use `compare-thinking` (below). Local runs are slow: one
figure at `xhigh` can take several minutes. Interrupted runs reuse completed
figures when started again.

## Comparing Qwen thinking levels

From the repository root, run this with Ollama serving `qwen3.8:27b`.

```bash
.venv/bin/python -m benchmarks.source_data compare-thinking
```

The command runs `low`, `medium` and `xhigh` on Figures 4 and 5 of
`10.1038/s41467-026-76953-y` and Figure 5 of `10.1038/s41467-026-77667-x`.
It checks the model's advertised levels before extraction. Every inventory,
panel read and retry uses the selected level, temperature 0.1, seed 42 and the
same context and output-token limits. Set `A_LIME_OLLAMA_NUM_CTX` and
`A_LIME_VLM_NUM_PREDICT` before running to override those limits for all levels.

The pooled and per-paper tables are in
`benchmarks/source_data/results/ollama_qwen3.8_27b_thinking/comparison.md`,
with counts and settings in `comparison.json`. Higher strict accuracy, recall
and exact-property precision are better. Lower grid MAPE means smaller numeric
errors. The paired grid MAPE uses the same identifiable workbook curves across
levels. A missing curve still counts against recall, including when a whole
figure produces no readable output.

Predictions are saved per level and figure under the report's `predictions/`
directory. Rerun the same command after an interruption to reuse completed
figures with matching inputs and settings. Use `--force` for fresh extractions
after changing the reader or prompts.

## Comparing extraction strategies

`digitize`, `score`, `report` and `export` accept `--strategy whole|panel|calibrated`.
The default is `panel`. The whole-figure route uses the original model cache.
The panel route inventories printed panels, legend entries and axis sides from
the image and caption. It reads native-resolution crops and retries missing
entries individually. When a crop cannot be located, the reader can use the
whole image scoped to one panel. Predictions and warnings are retained per figure.

The calibrated route reuses the saved panel readings. It fits independent linear
axes from printed tick labels, identifies marker centers or line pixels, and
saves a full-resolution overlay. Each accepted point carries the source pixel.
Overlapping colors, uncertain axis fits, and traces inconsistent with the
visual readings can leave a series with VLM estimates. The `coordinate_source`
field records that outcome. A line pixel samples a visible stroke and can fall
between measured cycles.

The following commands compare all routes on the same evaluation papers. The
whole-figure predictions for this cohort are available in a populated model cache.
For a new cohort, run `digitize --strategy whole` with the same model and papers
first. The calibrated cache records the hash of the panel result it consumed.

```bash
model=ollama/qwen3.8:27b
papers=(10.1038/s41467-026-76953-y 10.1038/s41467-026-77667-x)
python -m benchmarks.source_data digitize --strategy panel --vlm-model "$model" --papers "${papers[@]}"
python -m benchmarks.source_data digitize --strategy calibrated --vlm-model "$model" --papers "${papers[@]}"
python -m benchmarks.source_data compare --vlm-model "$model" --papers "${papers[@]}"
```

`compare` requires figure outputs for every route in the selected cohort.
Omit `--papers` to compare all tabular papers and write a separate
`<model>_comparison_all` report. Use `--force` on the panel digitization
when replacing predictions produced by a different reader version.
Its report includes panel recall, exact-property precision, strict accuracy and
median fixed-grid MAPE. The density comparison uses the same identifiable workbook
columns in every route, excludes ambiguous pairings, and samples up to 6, up to
24, or all available points. It preserves endpoints and iteratively adds the
observed point with the largest vertical interpolation error. These are
retrospective point budgets on each recovered trace.

For production extraction use `download_and_extract.py --digitization-method calibrated`
for pixel refinement. With supplementary extraction enabled, verified `.xlsx`
assets classified as Source Data are ingested directly when figures or tables
are requested. The supplementary document records the parent DOI, asset checksum,
worksheet, source columns, header row and the original row for each numeric pair.
Image benchmark scoring excludes workbook-derived records.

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
  graph object yield nothing. A column with a blank header that carries its
  own series label takes the header of the named column to its left (one
  merged "Discharge capacity" cell over several samples). A capacity column
  that starts at 0, rises, and is followed by a Voltage column is the axis of
  a voltage profile, not a cycling series.
- **Reviewed corrections** (`reviewed_panels.json`, keyed by DOI). A workbook
  is not the figure: authors often supply a charge and a discharge column
  where the panel draws one, efficiency columns for a capacity-only panel,
  rows past the drawn axis, or leave out a curve the panel draws. Each entry
  records what the published figure shows, with its evidence:
  - `sheets.<sheet>.panel` moves a sheet to another panel;
  - `sheets.<sheet>.y_columns.<column>` retypes a workbook column (1-based),
    or marks it `not_plotted` so it is neither ground truth nor a miss;
  - `sheets.<sheet>.labels.<column>` names the sample of a column whose
    workbook gives none (or puts the name where the parser does not look),
    so a prediction pairs with its own curve rather than the closest one;
  - `x_limits.<figure><panel>` gives the drawn x range, used for coverage
    and the fixed fidelity grid;
  - `absent.<figure><panel>.series` lists curves (`label`, `family`) the panel
    draws but the workbook omits; predictions of them are set aside rather
    than counted as spurious.

  The report states how many columns and predictions were excluded this way.
- **Matching** (`score.py`): per figure panel, a ground-truth curve may pair
  only with a prediction of the same kind (capacity-like / Coulombic
  efficiency / retention). Among those the assignment minimises normalised
  point error with a bonus for an exact legend-label match, and a pair is
  kept only if the error is plausible for "the same curve". Unmatched ground
  truth is a miss; unmatched prediction in a ground-truth panel is spurious.
- The scorer checks x-axis meaning, y-axis quantity, units and available legend or
  sample identity. Old predictions without x metadata can still be matched using
  their remaining evidence. The per-paper JSON flags ambiguous assignments and
  records workbook columns and the predicted panel for inspection. The reviewed
  limits and sheet corrections in `reviewed_panels.json` apply only at scoring time.
- The existing strict score measures numerical error at the predicted cycles and
  uses their x-span for coverage, measured against the reviewed plot limits
  intersected with the workbook range when the panel has them. Full-curve fidelity separately reconstructs on
  101 evenly spaced x values across the reviewed plot limits intersected with the
  workbook range. Elsewhere it uses the workbook extent and records that choice.
  It interpolates only within predicted support and reports grid coverage and
  missing endpoint counts through the number of contributing curves.
- Absolute errors are reported in reference units. Transition error covers both
  sides of changes exceeding 3 times the median absolute step and 5% of the reference
  amplitude (with a floor of one tenth of peak magnitude). Near-zero error uses
  grid values within 1% of the peak absolute reference value. Conflicting readings
  at the same x are marked unscorable for interpolation.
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
  as implausible (a candidate existed but was too far off), candidate
  matched elsewhere (a plausible reading went to another workbook curve,
  typically an unplotted twin column that needs review), or no prediction
  of that kind.
- A predicted series carrying capacity and efficiency is counted under
  `pred_series_multi_fom`. The scorer assigns it to efficiency if all its
  y values are above 60 and at most 102, and to capacity otherwise. A
  second reference curve needs a separate prediction to earn credit.

## Adding a publisher

`collect.py` knows Nature Portfolio article pages. Another publisher needs
a page parser returning the same `Article` record (figure number, caption,
full-size image URL, Source Data URLs); `parse.py` and `score.py` are
publisher-agnostic.
