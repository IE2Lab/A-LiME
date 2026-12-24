# Pipeline architecture

This page follows one paper through `download_and_extract.py` and explains the
design choices that shape the output. Module names point into `libs/`.

```mermaid
flowchart TD
    A["Acquire manuscript<br/>(TDM, then open access)"] --> B["Collect SI and scan it<br/>for context"]
    B --> C["Read the manuscript<br/>(XML or PDF reader)"]
    C --> F["Figures:<br/>pick, then digitize"]
    C --> T["Tables:<br/>read into records"]
    C --> X["Text:<br/>values in prose"]
    F --> M["Combine and enrich:<br/>formulations, cell design,<br/>SMILES, mole fractions"]
    T --> M
    X --> M
    M --> J["extracted_data.json"]
    J --> S["Extract each SI document<br/>the same way"]
    S --> K["Knowledge graph and<br/>observation view"]
```

## 1. Acquire

The publisher is detected from the DOI prefix (`libs/crawling/provider_detect.py`).
Elsevier and Springer TDM return XML with figure images; Wiley TDM and all
open-access copies return PDF, from which figures and captions are extracted
with PyMuPDF. [Download papers without extracting](download_only.md) lists the
full fallback order.

## 2. Supplementary information first

SI is collected right after the manuscript and before any mining
(`libs/supplementary/`). A context scan then asks the text model for
chemical aliases, densities, test conditions and cell-design facts in the SI.
Every fact must quote a real passage. These facts are passed to every
extractor of the main paper, because SI often defines what a main-text figure
only names. See [Supplementary materials](supplementary_materials.md).

## 3. Read the manuscript

A provider-specific reader (`libs/reader/`) turns the XML or PDF into
paragraphs, captions and sections (`libs/Preprocess.py`). Several
deterministic scans run here at no model cost:

- the experimental section, and every sentence that states a composition (a
  concentration, percentage or ratio beside an electrolyte word), so that
  extractors see recipes stated far from the figure that uses them;
- a cell-build scan for cell format, lithium thickness, N/P ratio and
  electrolyte amount;
- formulation labels such as `1 M E1` and the recipes that define them
  (`libs/formulations.py`, `libs/recipes.py`). See
  [Electrolyte compositions](electrolyte_composition.md).

## 4. Read the sources

**Figures** (`--sources figures`). The caption miner (`libs/caption/`) asks the
text model which figures and panels show quantitative results. The result
miner (`libs/result/`) mines cell metadata from the text around them. An
optional CLIP classifier (`libs/figure/figure_classifier.py`,
`--use-vlm-filter`) drops icons, logos and photographs. Each figure is then
digitized once, however many of its panels were flagged:

- `ocr` uses MatGD (`MatGD-main/`) with OpenCV and Tesseract;
- `vlm` and `calibrated` use `libs/figure/vlm_digitizer.py`, which takes an
  inventory of the panels, crops each one, reads it with the caption and
  relevant text as context, and makes a follow-up call for right-axis series.

**Tables** (`--sources tables`, `libs/table/`). XML tables are parsed from
markup. PDF tables are found by their `Table n` caption and the shape of the
blocks below it, then rendered at 200 dpi for the vision model.

**Text** (`--sources text`, `libs/text/`). Sentences that state a measured
value are harvested deterministically and mined in batches.

**Solubility photographs** (`libs/solubility/`). Vial photographs are read
through their captions. A deterministic gate decides whether any model is
called. See [Solubility](solubility.md).

## 5. Combine and enrich

Every source is combined into one output and enriched. Each step is an
enrichment of data already extracted, so a failure is recorded as a warning
and never fails the paper:

1. A cell-less measurement takes the paper's battery chemistry from the cells
   that name an anode.
2. Formulation labels are resolved to their recipes. Ingredients whose role
   conflicts with the lookup table are held for review, not converted.
3. Paper-level cell design fills results that do not state their own. A value
   given for one cell format (a coin-cell volume) never fills another. Each
   filled value carries a `source` marker. An unstated temperature
   becomes 25 °C, marked the same way.
4. Electrode facts are collected from the whole text and SI.
5. Names without SMILES are looked for in structure drawings, then
   (optionally) repaired from definitions the paper states.
6. Newly resolved solvents and salts are added to the lookup table.
7. Every electrolyte gets mole fractions, and every solubility a mole-fraction
   value.
8. Optional unit repair re-checks units against the source.

[Chemical names and structures](chemical_identity.md) and
[Repair and review](data_quality.md) describe these steps.

## 6. Write the outputs

`extracted_data.json` is written first. Each SI document is then extracted
with the same sources and attached under `supplementary_extraction`. Finally
the knowledge graph and observation view are built from the JSON
(`libs/kg/`).

## Design principles

**The JSON is the source of truth.** The knowledge graph, the observation view,
corpus statistics and the registry are all rebuilt offline from
`extracted_data.json`, with no model calls. Any of them can be deleted and
regenerated.

**Keep what was printed.** Every normalised name, unit and value keeps its
original text (`as_stated`, `value_as_stated`). Reported units and amounts are
never overwritten; conversions and repairs are added beside them.

**Null rather than a guess.** An unstated concentration, ratio basis or unit
stays `null`. A plausible wrong mole fraction is worse than none. Defaults that
are applied, such as 25 °C, are marked with their source so they can be
filtered out.

**A table value is a measurement, not a one-point curve.** A table row has no
x-axis. Forcing it into a data series either drops it (series metrics need
both coordinates) or invents an axis. Table and text values are therefore
measurement records (`libs/records/schema.py`).

**One description, one cell.** Figure series and table rows go through the same
normalisation functions, so a table row and a curve describing the same cell
get the same identity in the graph, and the two sources join.

**The printed number outranks the model's arithmetic.** When a model copies
`7.2 × 10⁻⁵` correctly but reports a value an order of magnitude off, the
parsed printed value wins and a warning is added.

**Credit the right paper.** A review's comparison table reports other groups'
results. Each value carries `cited_reference` and each row `is_this_work`, so
quoted values are not counted as the paper's own findings.

**Warn, don't correct.** Plausibility bounds (`libs/records/validate.py`) are
deliberately wide and catch values wrong by orders of magnitude, such as a
dropped exponent or a citation marker fused into a number. Such values are
kept with a warning, never changed.

## Known limits

- A table that continues across a page break is captured only up to the
  break, with a warning.
- PDF table detection is anchored on a `Table n` caption. A table with no
  label is missed. XML sources are unaffected.
- A fully scanned page with no text layer cannot be searched for captions or
  grounded facts; there is no OCR prepass.
- OCR digitization extracts numbers only, with no cell or electrolyte metadata.
