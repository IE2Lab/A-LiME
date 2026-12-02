<div align="center">
  <img src="docs/img/a-lime-logo.png" alt="A-LiME logo" width="120">

  # A-LiME

  **Autonomous Literature Mining Engine**

  Turn scientific papers and battery-cycling figures into structured,
  analysis-ready data.

  [![Version](https://img.shields.io/badge/version-0.1.0-2ea44f?style=for-the-badge)](pyproject.toml)
  [![Python](https://img.shields.io/badge/python-3.10-3776ab?style=for-the-badge&logo=python&logoColor=white)](pyproject.toml)
  [![License](https://img.shields.io/badge/license-MIT-f5c518?style=for-the-badge)](LICENSE)
  [![CI](https://img.shields.io/badge/CI-GitHub_Actions-2088ff?style=for-the-badge&logo=githubactions&logoColor=white)](https://github.com/IE2Lab/A-LiME/actions/workflows/ci.yml)

  [Documentation](https://ie2lab.github.io/A-LiME/) · [Installation](#installation) · [Usage](#usage) · [Pipeline](#pipeline-overview) · [Output](#output-format)
</div>

---

## Highlights

- **Multi-publisher ingestion** — Download and parse papers from Elsevier, Springer Nature, and Wiley.
- **LLM-powered extraction** — Identify cycling figures and mine battery materials, cell metadata, and experimental conditions.
- **Graph/table digitization** — Recover numerical series from plots and tables with OpenCV, OCR, and vision models.
- **Source Data benchmark** — Evaluate digitized cycling curves against the authors’ workbook values, with per-property precision, recall, and F1. [Benchmark methods and reports](benchmarks/source_data/README.md)
- **Automation-ready** — Run one paper, process searches in bulk, or schedule resilient Prefect workflows.
- **Agent-ready** — An MCP server lets Claude Code and other agents run extractions on request, with no separate LLM key.
- **Knowledge graph** — Every paper's materials, cells, electrolytes, test protocols and performance land in an ontology-backed RDF graph you can query across papers with SPARQL.
- **Autonomous data correction** - 

## Supported Publishers through TDM

| Publisher | Content Format | Figure Source | API Key Variable |
|---|---|---|---|
| **Elsevier** (ScienceDirect) | XML (Elsevier DTD) | Dedicated image API | `ELSEVIER_API_KEY` |
| **Springer Nature** (Nature, BMC, etc.) | JATS XML (TDM API) | `<graphic>` tags in XML | `SPRINGER_API_KEY` |
| **Wiley** (Wiley-VCH) | PDF (TDM API) | Extracted from PDF | `TDM_API_KEY` |

The pipeline detects the publisher from the DOI and tries its TDM API when a
key is configured. Missing credentials, denied access, metadata-only Elsevier
responses, and download failures fall back to OpenAlex: the DOI is looked up
and available OA PDF copies are tried in turn. `OPENALEX_API_KEY` and
`OPENALEX_EMAIL` can be set in the environment for the lookup. Known OA links
from search results are reused first and refreshed through OpenAlex if they fail.
If no listed copy works, the landing pages of locations OpenAlex marks open
access are read for a `citation_pdf_url` link, subject to `robots.txt`.
This policy is shared by `download_and_extract.py`, `download_pdf.py`,
`run_search_and_extract.py`, and `flows/alime_flow.py`.

Successful fallback extraction writes to
`openalex_LMB_image/<DOI with / replaced by _>/extracted_data.json`, with the
PDF under `openalex_LMB_pdf/`. Both the JSON and run database record the actual
`openalex` download provider. If neither route succeeds, the run reports failure;
SI extraction can still proceed independently.

For acquisition without extraction, run:

```bash
uv run python download_pdf.py --doi 10.1002/adma.202515906 --output-dir downloads
```

This saves manuscript PDF/XML under `downloads/<DOI with / replaced by _>/`
and prints its path and provider. Elsevier/Springer TDM return XML;
Wiley and the OpenAlex fallback return PDF.

### Paper registry

`data/paper_registry.csv` (tracked in git) lists every paper processed, one
row per DOI: how the manuscript was obtained (`elsevier_tdm_xml`,
`springer_tdm_xml`, `wiley_tdm_pdf`, `openalex_oa_pdf`, `local_pdf`, or
`none` for SI-only runs), which entry point ran it, the last status, and what
happened to its supplementary files (found, downloaded, supplied by hand,
unavailable, mined, yielded data). `download_and_extract.py` (DOI or `--pdf`),
`run_search_and_extract.py`, `flows/alime_flow.py`, the MCP server and
`download_pdf.py` all update it. The columns are documented in
`libs/paper_registry.py`. To rebuild it from what is already on disk (output
folders, SI manifests, and `data/alime.db` read-only), run:

```bash
uv run python backfill_paper_registry.py            # add --dry-run to preview
```

## Pipeline Overview

The full pipeline proceeds in 6 steps:

1. **Download** — Fetch paper content (XML or PDF) and figure images from the publisher API
2. **Parse figures** — Extract figure metadata, captions, and convert images to PNG
3. **Preprocess text** — Parse paragraphs, headings, and experimental sections from XML/PDF
4. **Identify cycling figures** — LLM-based CaptionMiner identifies which figures show cycling performance; ResultMiner extracts battery metadata from text
5. **Digitize plots** — MatGD graph digitizer extracts numerical (x, y) data series from the identified cycling figure images using OpenCV + OCR
6. **Extract & merge** — Mine experimental conditions and merge everything into a unified JSON output, plus an RDF knowledge graph of the same data (`knowledge_graph.ttl`, see [Knowledge graph](#knowledge-graph-knowledge_graphttl))

Figures are the default source. Two more can be switched on with
[`--sources`](#data-sources---sources): **tables** (every table of the paper,
read into measurement records) and **text** (values stated in prose and never
plotted). They matter most where the figure path yields least — a review whose
figures are all schematics can still hold a hundred conductivities in its
comparison tables.

## Installation

### Shortcut

```bash
uv sync
```

### 1. Create a Python 3.10 virtual environment

```bash
uv venv --python 3.10
```

### 2. Activate virtual environment

```bash
source .venv/bin/activate
```

### 3. Install the packages from requirements file

```bash
uv pip install -r requirements.txt
```

### 4. Install the MatGD graph digitizer (editable mode)

```bash
uv pip install -e ./MatGD-main
```

### 5. (Optional) Install OCR support for axis reading

MatGD can use Tesseract OCR to read axis tick labels and units from plots. This is optional but recommended for better data extraction.

```bash
# macOS
brew install tesseract

# Then install the Python wrapper
uv pip install pytesseract>=0.3.10
```

### 6. Configure API keys

Create a `.env` file in the project root with:

You can also copy `.env.example` for the local Qwen configuration and add
the API keys for publishers you use. Keep `.env` private; it is ignored by Git.

```
# Text LLM. Either use OPENAI_API_KEY, or configure A_LIME_LLM_* below.
OPENAI_API_KEY=sk-...

# Optional OpenAI-compatible local/hosted backend.
A_LIME_LLM_BACKEND=openai-compatible
A_LIME_LLM_MODEL=gpt-4
A_LIME_LLM_BASE_URL=
A_LIME_LLM_API_KEY=

ELSEVIER_API_KEY=...
TDM_API_KEY=...          # Wiley TDM API token (UUID)
SPRINGER_API_KEY=...     # Springer Nature API key
```

You only need the API keys for the publishers you intend to query.

### Local LLMs via Ollama

The whole pipeline (text mining + VLM figure digitization) can run on local
models served by [Ollama](https://ollama.com) instead of the OpenAI API — no
API key needed. Start `ollama serve`, pull the models you want, and set:

```
A_LIME_LLM_BACKEND=ollama
A_LIME_LLM_MODEL=qwen3.8:27b        # text-mining model
A_LIME_VLM_MODEL=qwen3.8:27b        # vision model for figure digitization
A_LIME_LLM_BASE_URL=http://localhost:11434
A_LIME_OLLAMA_NUM_CTX=262144        # shared context window
A_LIME_LLM_NUM_PREDICT=65536       # text generation cap
A_LIME_VLM_NUM_PREDICT=65536       # vision generation cap
A_LIME_LLM_TIMEOUT=3600            # text request timeout, seconds
A_LIME_VLM_TIMEOUT=3600            # vision request timeout, seconds
A_LIME_PANEL_CROP=on               # read each panel from its own crop (off: whole figure)
A_LIME_VLM_MAX_POINTS=0            # default uncapped; set a positive per-series budget if needed
```

`run_search_and_extract.py` picks this up automatically (see the
`LLM_BACKEND` block in its `__main__` section); the vision model must be a
multimodal one (e.g. `llama3.2-vision`, `qwen2.5vl`, `llava`). Native Ollama
vision requests use `xhigh` when the model advertises it, including for
`qwen3.8:27b`. Text mining, chemical-name repair (`--repair llm`) and unit
repair (`--repair-units llm`) also use `xhigh` when their selected Ollama
model belongs to the Qwen family and advertises that level. Each repair
agent uses its own model override if one is configured.
Requests allow up to one hour by default.

The search script and Prefect flow default to VLM figure digitization. For
`download_and_extract.py`, select `--digitization-method vlm --vlm-model ollama/qwen3.8:27b`
or use `--digitization-method calibrated` with the same model for pixel refinement.
All three ask for every distinguishable marker and prioritize endpoints and sharp
changes on crowded traces. Leaving `A_LIME_VLM_MAX_POINTS` unset or at `0`
allows more than six readings per series.

Ollama requests default to a 262,144-token context window, shared by the
input, reasoning, and final answer. Larger contexts require more memory;
lower `A_LIME_OLLAMA_NUM_CTX` for smaller models or memory-constrained hosts.
Text and vision generation are each capped at 65,536 tokens by default,
including reasoning. Override the text cap with `A_LIME_LLM_NUM_PREDICT`.

The vision model's answer is capped at `A_LIME_VLM_NUM_PREDICT` tokens
(default 65536, including reasoning). A figure with many long series can
exceed it; the log then
says `Ollama stopped <model> after num_predict=... tokens`, the leading part
of the answer is kept with a "response was cut off" warning on the figure,
and raising the cap recovers the missing series.

### Hosted models via OpenRouter

[OpenRouter](https://openrouter.ai) serves many vendors' models (OpenAI,
Anthropic, Google, Qwen, …) behind one API key. Every model call in the
pipeline can use it: text mining, figure and table digitization, chemical-name
repair (`--repair llm`) and unit repair (`--repair-units llm`). Set:

```
OPENROUTER_API_KEY=sk-or-...
A_LIME_LLM_BACKEND=openrouter
A_LIME_LLM_MODEL=anthropic/claude-sonnet-4.5          # text model (vendor/model)
A_LIME_VLM_MODEL=openrouter/google/gemini-2.5-flash   # vision model
A_LIME_OPENROUTER_REASONING=medium    # optional: minimal|low|medium|high|none
A_LIME_OPENROUTER_MAX_TOKENS=         # optional output cap; default is the model's own
A_LIME_OPENROUTER_RETRIES=2           # retries after a 429 or 5xx
```

Model ids are the ones listed at <https://openrouter.ai/models>. On the
command line:

```bash
python download_and_extract.py --doi 10.1038/... \
    --llm-backend openrouter --llm-model anthropic/claude-sonnet-4.5 \
    --digitization-method vlm --vlm-model openrouter/google/gemini-2.5-flash

python flows/alime_flow.py --once --llm-backend openrouter \
    --llm-model anthropic/claude-sonnet-4.5 --vlm-model google/gemini-2.5-flash
```

The flow, `run_search_and_extract.py` and the MCP server (`A_LIME_MCP_BACKEND=env`)
send the vision model to OpenRouter when the text backend is `openrouter`, so
the `openrouter/` prefix is optional there; `ollama/<tag>` still keeps vision
local. Elsewhere (`download_and_extract.py`, `digitize_image.py`) only an
`openrouter/...` vision model goes to OpenRouter. The backend reads only
`OPENROUTER_API_KEY` (never `OPENAI_API_KEY`) and ignores `A_LIME_LLM_BASE_URL`,
so a `.env` written for Ollama does not leak into it. `--repair-model` and
`--repair-units-model` take OpenRouter ids too.

## Usage

### Single paper

```bash
python download_and_extract.py
```

### Running on PDFs already on disk

If you already have the PDF (a download from elsewhere, a preprint, a file a
colleague sent), skip the publisher download with `--pdf`. It accepts one or
more files and runs figure/caption extraction plus the full pipeline on each;
results go to `local_LMB_image/<file stem>/extracted_data.json`.

```bash
# one or several PDFs; every other option (LLM backend, digitization method, ...) applies as usual
python download_and_extract.py --pdf paper1.pdf paper2.pdf \
    --llm-backend ollama --llm-model qwen3.8:27b \
    --digitization-method vlm --vlm-model ollama/qwen3.8:27b

# use a local manuscript and automatically download/extract its SI
python download_and_extract.py --pdf paper1.pdf --doi 10.1000/abc.123

# supply SI saved manually, without online SI requests
python download_and_extract.py --pdf paper1.pdf --doi 10.1000/abc.123 \
    --si supporting.pdf extra-methods.docx --sources all
```

With `--pdf --doi`, SI defaults to `--supplementary extract`, just as for a
DOI-only run; use `--supplementary off` to disable it or `download` to store
SI without mining it. Without a DOI, local PDF runs leave SI off. A DOI is
required for `--si` to associate the files with their parent paper, and it
can only accompany a single main PDF. `--si` also works with DOI-only runs.
Local SI files are validated, copied into the SI store, and reused on later
runs; their originals are untouched. Previously acquired SI remains available.

`--provider` and `--oa-url` do not apply with `--pdf`; the output records
`"provider": "local"`. Text is read from the PDF itself, so section headings
may be lost (see the keyword fallback in `libs/Preprocess.py`).

Edit the `SAMPLE_DOI` variable in `download_and_extract.py` to target a specific paper. The publisher is auto-detected from the DOI prefix:

```python
# Elsevier
SAMPLE_DOI = "10.1016/j.est.2023.108706"

# Springer Nature
SAMPLE_DOI = "10.1007/s10008-020-04517-x"

# Wiley
SAMPLE_DOI = "10.1002/batt.202300080"
```

### Data sources (`--sources`)

By default the pipeline reads **figures** only — exactly as it always has.
Add `tables` and/or `text` to also extract measurement records:

```bash
# Figures only (the default; nothing about the existing pipeline changes)
python download_and_extract.py 10.1002/advs.202201718

# Figures + every table in the paper
python download_and_extract.py 10.1002/advs.202201718 --sources figures,tables

# Tables only — the right choice for a review whose figures are all schematics
python download_and_extract.py --pdf review.pdf --sources tables

# Everything
python download_and_extract.py 10.1002/advs.202201718 --sources all
```

A table is read by whichever reader suits how it arrived (`--table-method auto`,
the default):

| Source | Reader | Why |
|---|---|---|
| Publisher XML (Elsevier `ce:table`, JATS `table-wrap`) | text LLM | The markup already holds exact cells; there is nothing to recognise. |
| PDF (Wiley, OpenAlex, `--pdf`) | vision model (`--vlm-model`) | PyMuPDF cannot segment a journal table, and the PDF text layer fuses superscript citation markers into the numbers — `78²¹` arrives as `7821`. The rendered region shows the superscript, so the value and its reference stay separate. |

Force one reader with `--table-method vlm` or `--table-method text`.

For bulk runs and the scheduled flow, set `A_LIME_SOURCES=figures,tables,text`
(and optionally `A_LIME_TABLE_METHOD`) rather than editing the scripts; the
flow also takes `--sources` / `--table-method` directly.

**Cost**: one model call per table (papers have 0–5) plus one or two for the
whole text harvest, against one vision call per figure in the existing path.

### Search and extract in bulk

```bash
python run_search_and_extract.py
```

Searches Crossref or OpenAlex using `libs/search-paper/config.py`, then routes
every Open Access hit through the extraction pipeline. Papers already in the
database are skipped, so running this repeatedly re-downloads nothing.

Topics are OpenAlex boolean queries (`AND` / `OR` / `NOT`, quotes for phrases)
matched against title + abstract — not the full text, which is where most
off-topic hits come from. The default topic, `LIQUID_ELECTROLYTE_QUERY`, asks
for a battery term, a liquid-electrolyte term and a figure of merit (ionic
conductivity, Coulombic efficiency, capacity retention …) while excluding
solid/polymer electrolytes; `openalex_title_terms` additionally requires an
electrolyte word in the title so the hits are electrolyte studies rather than
electrode papers that mention the electrolyte.

Whichever index found a paper, Elsevier, Wiley, and Springer first try their
TDM pipeline when credentials are configured. Failure or missing credentials
routes acquisition to known OA PDF copies and an OpenAlex DOI lookup. A paper
without a PDF link in the search result is still looked up in OpenAlex. Failed
acquisition is recorded only after fallback is exhausted; transient failures
remain eligible for the scheduled flow's retry policy.

Search hits are filtered before any API call or download (all configured in
`config.py`): by OpenAlex work type (`work_types` — research articles,
conference papers, preprints by default), by title (`exclude_title_pattern`
drops reviews, perspectives, comments, errata …, since OpenAlex types most
reviews as `article`), and by relevance — with `relevance_filter` on, each
hit's title + abstract is scored with SPECTER2 against a prototype paper per
battery chemistry (`libs/search-paper/relevance.py`) and hits below
`relevance_threshold` are dropped. Every hit, kept or dropped, lands in
`libs/search-paper/processed/filtered_search_hits.csv` with its drop reason
and score. The SPECTER2 model (~440 MB) is fetched from the Hugging Face Hub
on first use.

### Continuously, on a schedule

```bash
python flows/alime_flow.py --once   # run the whole pipeline now

# same per-paper options as download_and_extract.py, plus run-level caps
python flows/alime_flow.py --once --llm-backend openai --llm-model gpt-5-mini \
    --vlm-model openai/gpt-5-mini --sources figures,tables,text --max-papers 10
```

A Prefect flow that searches for new papers, extracts only the ones not already
in the database, retries transient failures per paper, and finishes with an
agent-written report of anything that needs attention (failed SMILES
conversions, download failures, …) in `reports/`. Without flags the LLM
backend and models come from `A_LIME_LLM_*` in `.env`; `--help` lists every
option.

To make it recur, schedule `--once` with `launchd`. Prefect's own `--serve
--cron` scheduler also works but additionally requires a running
`prefect server start`, because an ephemeral server has no scheduler and the
cron would silently never fire.

See [docs/automation.md](docs/automation.md) for the full setup, how the dedup
database works, and how to add new failure types to the reporting agent.

### From Claude Code or another agent (MCP)

`mcp_server.py` lets an agent run the pipeline when you ask it to, e.g.
*"extract the cycling data from ~/papers/foo.pdf"*. It needs no LLM API key:
model calls go through the signed-in Claude Code CLI.

```bash
claude mcp add --scope user a-lime -- \
    uv run --directory /path/to/A-LiME python mcp_server.py
```

Inside this repository, `.mcp.json` already registers it. The same backend
also works from the CLI with `--llm-backend claude-code --vlm-model
claude-code`. See [docs/mcp.md](docs/mcp.md) for the tools and settings.

## Output Format

The pipeline produces an `extracted_data.json` in `<provider>_LMB_image/<doi_safe>/` with:

```json
{
  "doi": "10.1016/...",
  "provider": "elsevier",
  "title": "Paper Title",
  "text_extraction": {
    "...": "LLM-extracted battery metadata (cells, materials, C-rates, etc.)"
  },
  "graph_digitization": {
    "Figure7": { "...": "one entry per digitized figure, shape depends on --digitization-method" }
  },
  "table_extraction": [ { "...": "one record set per table; only with --sources tables" } ],
  "text_measurements": { "...": "one record set for the whole paper; only with --sources text" }
}
```

### Measurement records (`--sources tables` / `--sources text`)

A table row — or a sentence stating a value — is one typed subject plus its
reported values. Each becomes a **record**. Schema version 4 adds `subject.type`:
`chemical_substance`, `electrolyte_formulation`, `cell`, `material`, or `unknown`.
Legacy records without a subject retain their cell interpretation.

Pure substances use `subject.name`, `aliases`, `cas` and optional `role`/`purity`.
CAS numbers are validated as identifiers, not extracted as numerical properties.
SMILES are resolved through the existing lookup, with resolver provenance.
These rows have empty cell/recipe fields and receive no assumed temperature or
paper-level cell design. Explicit temperature and pressure stay with each value;
melting/boiling/flash points are properties, not measurement conditions. Missing
units and result ownership remain unknown. Price columns are retained as `other`
with their printed header and currency, rather than treated as physical properties.

PDF table detection includes image bodies below searchable table captions, so a
raster table is passed to the VLM even when its cells have no PDF text layer.
Fully scanned pages without searchable captions still need an OCR detection step.

For example, a cell record retains the existing composition fields:

```json
{
  "schema_version": 4,
  "source": { "kind": "table", "label": "Table 3", "number": "3",
              "caption": "Composite polymer electrolytes with active fillers.",
              "page": 11, "source_kind": "pdf", "image": "Table3_p11.png" },
  "method": "table-vlm",
  "shared": { "battery_chemistry": [], "cell_components": {}, "electrolyte": {}, "conditions": {} },
  "rows": [{
    "label": "3D LLZO nanofibers",
    "subject": {"type": "cell", "name": "3D LLZO nanofibers"},
    "row_index": 3,
    "battery_chemistry": ["lithium-metal"],
    "cell_components": { "other": [{ "name": "LLZO", "form": "nanofiber" }] },
    "electrolyte": { "solvents": [{ "name": "PEO", "amount": 1.0, "unit": "v:v" }],
                     "salts": [{ "name": "LiTFSI", "concentration": null, "unit": null }],
                     "additives": [] },
    "conditions": { "temperature": { "value": 30, "unit": "°C" } },
    "inherited": ["solvents", "salts"],
    "cited_reference": "[104]",
    "is_this_work": false,
    "measurements": [{
      "property_fom": "ionic_conductivity",
      "property_as_stated": "Conductivity [S cm-1]",
      "value": 0.00032, "unit": "S/cm",
      "canonical_value": 0.00032, "canonical_unit": "S/cm",
      "value_as_stated": "3.2 × 10−4",
      "qualifier": null, "cited_reference": "[104]",
      "conditions": { "temperature": { "value": 30, "unit": "°C" } },
      "warnings": []
    }]
  }],
  "warnings": ["1 of 6 record(s) report values credited to other papers ..."]
}
```

### VLM digitization (`--digitization-method vlm`, `schema_version` 8)

Each figure entry is **per series**: every curve carries the battery
chemistry, cell components, electrolyte and conditions it was measured under,
because curves in one panel usually differ by exactly those things. Values
that are the same for every curve are stated once in `shared` and copied into
each series; the series' `inherited` list records which of its fields came
from `shared` rather than being stated for that curve.

Categorical comparisons (for example, conductivity and viscosity across five
electrolytes) are split into one sample/property series per category. Each
series has its own complete composition; alternative diluents are never
combined into one electrolyte. The original curve grouping is retained in
`source_series_label` and `source_series_index`. A point stores its category
in `x` and `x_category`, its plotting position in `x_index`, and a figure-local
`sample_ref` shared with the series and with the other property of that sample:

```json
{"x": "LiFSI-TEP/C1-2Cl", "x_category": "LiFSI-TEP/C1-2Cl", "x_index": 1,
 "sample_ref": "sample:example", "y": 2.03}
```

The VLM supplies a `sample` metadata block on each categorical point. The
normalizer promotes it to the resulting series so existing chemical enrichment
works on each actual formulation. Numeric curves keep numeric `x`. Legacy
indices can be mapped with an explicit panel `x_categories` object such as
`{"1": "LiFSI-TEP/C1-2Cl"}`. The normalizer does not infer labels from warning
sentences or guess recipes from names. Unassignable combined metadata is kept
under `unresolved_sample_metadata`, withheld from sample composition, and
flagged with `sample_metadata_status: "unresolved"`.

For aggregation, `libs.records.figures.figure_measurement_records(figure,
source={"doi": ..., "figure": ...})` generates rows in the table/text measurement
format after enrichment, including normalized units, sample metadata, conditions,
and series/point provenance. The knowledge graph automatically exports these as
`alime:Measurement` nodes, linked by `fromFigure` and `fromSeries`, even without
`--include-points`. Category indices do not produce numeric x-axis extents.
Categorical sample identities are scoped to their figure, so incomplete recipes
with different sample labels cannot silently merge. Chemical identities still
use the existing chemical normalization.

An unstated temperature retains the pipeline assumption
`{"value": 25, "unit": "°C", "source": "default"}`. Categorical sample warnings
identify that assumption, and the measurement view and RDF protocols preserve
the `source`/`valueSource` marker for filtering. Reported temperatures override
defaults; unstated concentrations and mixture ratios remain null.

Names are canonicalised so the same thing has one spelling across papers:

- `battery_chemistry` is a list drawn only from a fixed vocabulary
  (`lithium-ion`, `lithium-metal`, `lithium-sulfur`, `lithium-air`, `sodium-ion`,
  `zinc-ion`, `zinc-air`, `supercapacitor`, … see `BATTERY_CHEMISTRIES` in
  `libs/figure/component_names.py`). Anything unrecognised is recorded as
  `other`, the model's wording is kept in `battery_chemistry_as_stated`, and a
  warning is added.
- Each cell component is `{"name", "form", "as_stated"}`: `name` is the bare
  material identity (`Ni`, `Li`, `NCM811`, `PVDF`, `Celgard`), `form` the
  morphology if stated (`foam`, `foil`, `mesh`, …), and `as_stated` the raw
  text, so `Ni-foam` becomes `{"name": "Ni", "form": "foam"}`.
- Every amount is a number plus a normalised `unit`: solvent shares of a ratio
  (`EC/DMC 1:1 v/v` → EC `1 v:v`, DMC `1 v:v`; a lone solvent is `1 v:v`),
  salt concentrations (`1 M`, `4 m`, `20 wt%`), additive amounts (`2 wt%`).
  A concentration written into a name (`1 M LiPF6`) is moved into its field.
- Every panel says what it plots, so nobody has to re-read "ΔC / %" from the
  axis: `property_fom` lists the measured property / figure of merit on the
  y-axis from a fixed vocabulary (`discharge_capacity`, `coulombic_efficiency`,
  `capacity_retention`, `specific_capacitance`, `energy_density`,
  `ionic_conductivity`, `voltage`, `impedance`, … see `PROPERTY_FOMS` in
  `libs/figure/property_names.py`; a dual-axis panel lists two), and
  `x_quantity` what it is plotted against (`cycle_number`, `c_rate`, `time`,
  `voltage`, `temperature`, `real_impedance`, … see `X_QUANTITIES`). The model
  chooses from the lists; if it gives nothing the concept is inferred from the
  axis label and unit; anything unrecognised is `other` with the text kept in
  `property_fom_as_stated` and a warning. Both are copied onto every series.
- Every measurement condition is `{"value", "unit"}`: `voltage_range` holds
  `[low, high]` (a single cut-off is a one-element list) with unit `V`;
  `temperature` a number with unit `°C` or `K` (room temperature → `25 °C`);
  `current_density` a number with a normalised unit (`A/g`, `mA/cm2`); `C_rate`
  a number or list with unit `C` (`C/10` → `0.1`). Strings such as
  `"0.0-3.2 V"` are parsed into this shape if a model emits them.

To fill those amounts, every sentence in the paper that states a composition
(a concentration, percentage or ratio next to an electrolyte cue word) is
collected by `Preprocessing.get_electrolyte_statements()` and placed at the
front of the model's context, since such sentences usually sit in the
experimental section far from the figure they describe.

```json
"Figure7": {
  "schema_version": 8,
  "target_panels": ["D"],
  "source": "Figure7.png",
  "shared": {
    "battery_chemistry": ["supercapacitor"],
    "battery_chemistry_as_stated": ["EDLC"],
    "cell_components": {
      "cathode": null, "anode": null,
      "binder": {"name": "PVDF", "form": null, "as_stated": "PVdF binder"},
      "separator": null,
      "current_collector": {"name": "Ni", "form": "foam", "as_stated": "Ni-foam"},
      "counter_or_reference_electrode": null,
      "other": []
    },
    "electrolyte": {
      "solvents": [{"name": "PC", "amount": 1.0, "unit": "v:v", "SMILES": "CC1COC(=O)O1"}],
      "salts": [], "additives": []
    },
    "conditions": {"C_rate": null, "current_density": null,
                   "voltage_range": null, "temperature": {"value": 70.0, "unit": "°C"}}
  },
  "panels": {
    "A": {"description": "CV curves",
          "property_fom": ["current_density"], "property_fom_as_stated": ["current density"],
          "x_quantity": "voltage",
          "x_label": "Voltage", "x_unit": "V", "y_label": "Current density", "y_unit": "A/g"}
  },
  "series": [
    {
      "label": "KOH",
      "panel": "A",
      "property_fom": ["current_density"],
      "x_quantity": "voltage",
      "battery_chemistry": ["supercapacitor"],
      "battery_chemistry_as_stated": ["EDLC"],
      "cell_components": {
        "cathode": {"name": "PPC-600", "form": null, "as_stated": "PPC-600"},
        "anode": null,
        "binder": {"name": "PVDF", "form": null, "as_stated": "PVdF binder"},
        "separator": null,
        "current_collector": {"name": "Ni", "form": "foam", "as_stated": "Ni-foam"},
        "counter_or_reference_electrode": null,
        "other": []
      },
      "electrolyte": {
        "solvents": [{"name": "PC", "amount": 1.0, "unit": "v:v", "SMILES": "CC1COC(=O)O1"}],
        "salts": [{"name": "KOH", "concentration": 6.0, "unit": "M", "SMILES": "[K+].[OH-]"}],
        "additives": []
      },
      "conditions": {"C_rate": null, "current_density": {"value": 1.0, "unit": "A/g"},
                     "voltage_range": {"value": [0.0, 1.0], "unit": "V"},
                     "temperature": {"value": 70.0, "unit": "°C"}},
      "inherited": ["battery_chemistry", "binder", "current_collector", "solvents", "temperature"],
      "data_points": [{"x": 0.0, "y": -0.5}, {"x": 0.1, "y": 0.35}]
    }
  ],
  "warnings": ["Panel G is a schematic and contains no quantitative data."],
  "method": "vlm",
  "model": "ollama/qwen3.8:27b"
}
```

`SMILES` is resolved for every solvent/salt/additive name, first from
`data/solvent_salt_list.csv` (acronyms such as `PC`, `DMC`, and salts assembled
from their cation and anion rows, e.g. `LiPF6`, `EMIMBF4`, `Zn(TFSI)2`), then
from PubChem (a PubChem hit whose elements contradict a formula-like name, such as `HF` returning hafnium, is rejected); it is `null` when neither knows the name. Each figure also writes
`digitized_Figure<N>/Figure<N>_vlm.json` with the same content.

### OCR digitization (`--digitization-method ocr`, MatGD)

```json
"Figure3": {
  "target_panels": ["b"],
  "source": "Figure3.png",
  "x_axis": {"label": "Cycle Number", "unit": null, "scale": "linear", "...": ""},
  "y_axis": {"label": "Specific Capacity", "unit": "mAh/g", "...": ""},
  "series": [
    {
      "label": "blue_markers",
      "color": [50, 100, 200],
      "points": [[1.0, 150.2], [2.0, 148.5]],
      "pixel_points": [[120, 300], [135, 305]],
      "confidence": 0.95
    }
  ],
  "warnings": [],
  "csv_files": ["Figure3_series_0.csv"],
  "debug_image": "Figure3_debug.png"
}
```

Each OCR-digitized figure also produces per-series CSV files
(`x, y, pixel_x, pixel_y, label, color_r, color_g, color_b, confidence`), a
debug overlay PNG, and a JSON summary. The OCR path extracts no electrolyte
or condition metadata.

### Standalone script for comparing digitization output from OCR vs VLM

```python
# Local Ollama vision model
uv run python digitize_image.py fig.png --vlm-model ollama/qwen3-vl:32b

# Hosted model, only panels b and c, with the caption as context
uv run python digitize_image.py fig.png --vlm-model gemini/gemini-2.0-flash --panels b,c --caption "Fig. 3 ..."

# VLM readings refined from image pixels
uv run python digitize_image.py fig.png --method calibrated --vlm-model claude-code

# No LLM
uv run python digitize_image.py fig.png --method ocr --ocr-method markers
```

#### Options:

- `--method`: `vlm` (the default), `calibrated` or `ocr`.
- `--vlm-model`: any litellm id, such as `openai/...`, `gemini/...`, `anthropic/...`, `ollama/<tag>`, `openrouter/<vendor>/<model>` or `claude-code`. If you leave it out, it uses A_LIME_VLM_MODEL, then openai/gpt-4o. API keys are read from .env.
Context: --caption, --caption-file and --context-file pass in the caption and paper text.
- What to extract: `--panels a-d` limits it to some panels, and `--max-points` caps points per series.
- Fewer model calls: `--no-inventory` saves one call, and `--no-right-axis` skips the extra call for dual-axis plots. `--no-crop` sends the whole figure instead of per-panel crops.
- OCR only: `--ocr-method auto|markers|dbscan` and `--no-ocr`.
- Multiple images: you can pass several at once.
- Output: goes to `digitized/<image stem>/`, which is added in `.gitignore`.

- VLM methods: one `<stem>_vlm.json` (the same layout the pipeline produces) plus one CSV per series.
- OCR: MatGD's JSON, CSVs and debug overlay.

### Other functionalities

#### Paper-local electrolyte shorthand

The pipeline scans manuscript and SI passages for explicit formulation
labels before extracting measurements. A label such as `1 M E1` is expanded
only when the source defines its complete recipe: the concentration belongs
to the conducting salt, while volume ratios belong to the solvents. Conventional
`denoted as` definitions are parsed deterministically; other conventions can
use the configured text model, with quotation, ingredient and quantity checks.
Definitions remain scoped to the DOI and main-manuscript definitions are also
passed to SI extraction. No paper-local formulation is added as a chemical alias.

`formulation_context` stores the definitions and evidence. Applied corrections
retain the previous recipe in `electrolyte_resolution`. Conflicting definitions,
unverified abbreviated chemical names, and solvent/salt assignments contradicting
the lookup table are preserved under `electrolyte_validation` for review rather
than exported as incorrectly categorized ingredients. Mole fractions are withheld
for those incomplete recipes. The chemical registry independently rejects role
conflicts so a bad extracted role cannot become learned lookup metadata.
Existing extractions need to be reprocessed to gain these corrections; SI cache
keys include the inherited formulation context.

#### Updating the lookup CSVs

Extraction now **automatically registers resolved solvent and salt identities** in
`data/solvent_salt_list.csv` after name and structure repair. This includes
solvent/salt components in figures, tables and text, and standalone substance
records whose stated role is solvent, diluent or salt. The registrar is offline:
it uses structures already resolved by the pipeline and records their provenance.
Unresolved names, unsupported structures and conflicting name assignments are
reported in `chemical_registry_update`; they are not added.

Both existing and incoming SMILES undergo RDKit Cleanup and canonical isomeric
SMILES serialization before comparison. Atom maps and equivalent atom/fragment
ordering do not create new identities. Counterions, stoichiometry, hydration,
isotopes and stereochemistry remain part of identity. No fragment removal,
neutralization, or tautomer/stereochemistry collapse is applied. See the
[RDKit standardization reference](https://www.rdkit.org/docs/source/rdkit.Chem.MolStandardize.rdMolStandardize.html).
Complete salts can be stored as `category=salt`, alongside the cation/anion rows
used to assemble salt names. A shared ion alone is not a duplicate of a full salt.

Existing CSV rows are preserved in order, including aliases such as LiFSI and
LiFSA that share a standardized structure and may have their own density fields.
Only previously unseen structures are appended; repeated candidates within a
batch or later runs do not add duplicate rows. Additional names and extraction
source/DOI/CAS/CID evidence are stored in `data/solvent_salt_list.identities.json`.
The lookup reads that file too, including ion aliases needed to resolve salts.
New full names are globally reusable. Paper-specific names such as `C1-2Cl` are
DOI-scoped. An otherwise unnamed new chemical gets a paper-qualified CSV name;
when a full name becomes available, that name replaces the generated label.
Names resolving to conflicting structures are flagged instead of overwritten.
Keep the CSV and its identities JSON together when copying or versioning them.

Concurrent writers use a file lock and atomic replacement. A byte-for-byte
`solvent_salt_list.csv.pre-registry.bak` backup is kept before the first CSV
change. Lookups reload automatically when the CSV or identity metadata changes.
The standardization policy and RDKit version are recorded in the metadata.

For existing extractions, preview and then apply the same offline process:

```bash
python -m SMILES.registry path/to/extracted_data.json
python -m SMILES.registry path/to/extracted_data.json --write
# Validate the current table without adding extracted candidates or removing rows:
python -m SMILES.registry --write
```

Multiple JSON paths are supported. `--table` selects a different CSV for this
command. `A_LIME_CHEMICAL_TABLE` selects the registry used by the pipeline and
SMILES lookup. Set `A_LIME_UPDATE_CHEMICAL_REGISTRY=0` to disable automatic
registration during extraction; explicit `--write` remains available.

Registration adds identities, initially leaving new physical-property columns
blank. Density lookup can then fill those blanks or append an unseen identity
from PubChem or the solvent-only empirical fallback described below. Existing
alias rows and curated densities are preserved; only explicitly marked empirical
estimates may be upgraded to PubChem results. All extracted property values and
their conditions remain in measurement records. The electrode alias updater
below remains independent.

#### Electrode composition and preparation (`libs/figure/electrodes.py`)

Cathodes and anodes retain their reported mention in `as_stated`, alongside
their normalized `name` and an additional `composition` formula. Composition
lookup uses `data/cathode_anode_list.csv` (`abbr,name,category,composition`),
matching abbreviations, full names or equivalent elemental compositions within
the electrode role. `NMC811` and `NCM811` therefore resolve to
`LiNi0.8Mn0.1Co0.1O2`. Generic families, metals and carbon allotropes receive no
guessed formula. Ambiguous full names remain unresolved.

Each `cell_components.cathode` / `.anode` additionally carries separate
`crystal_system`, `space_group`, `phase`, `coating`, `morphology`,
`active_material_content`, `conductive_additive`, `conductive_additive_content`,
`binder` and `binder_content`. Unknown fields are `null`. Contents use numerical
quantities with explicit units, for example `{"value": 80, "unit": "wt%"}`.
They describe the dry electrode recipe, separately from elemental stoichiometry,
composite sulfur fraction, coating amount and areal loading. A layered designation
such as `P2` belongs to `phase`; a space group never implies a crystal system.

Missing `crystal_system` and `space_group` default to the matching electrode
lookup row after paper/SI evidence is applied. For example, LFP receives
`orthorhombic` and `Pnma`. Exact aliases take precedence over formula matches;
ambiguous polymorphs receive only values shared by all matching rows. Explicit
paper values are preserved. A conflicting or unrecognized reported phase,
composition, or crystal designation prevents incompatible defaults. Lookup
defaults are re-evaluated when evidence changes. Each default has a
`crystal_system_source` or `space_group_source` of `table:cathode_anode_list.csv`,
plus matched rows and references in `electrode_lookup`; this provenance is also
exported to the knowledge graph. These are reference defaults, not evidence that
the paper measured the structure. Blank or inapplicable lookup values stay null.

A dedicated text scan finds electrode facts throughout the manuscript; the SI
context scan uses the same citation checks. Missing fields are filled only for
the matching electrode and sample. Conflicting formulas/recipes are retained in
`electrode_conflicts`; supporting quotes and locations are in `electrode_evidence`.
Paper-local numbered/doped/coated sample aliases remain local. A newly encountered
portable abbreviation is appended to the CSV only when explicitly defined with
its formula in the source. Existing rows are never overwritten; additions record
their DOI and quote in `data/cathode_anode_list.evidence.jsonl`. Concurrent workers
use a file lock and atomic CSV replacement.

Figure, table, running-text and legacy experimental outputs preserve these
fields. New figure results use schema version 8 and table/text measurement sets
use version 4. The knowledge graph exposes them on the cathode/anode component, using
quantity nodes for contents. Cell identity compares element counts rather than
formula ordering, and includes reported crystallography, coating, morphology and
recipe so different electrodes stay distinct. Old graph hashes are regenerated
when material metadata changes.

Existing results can be upgraded without re-digitizing figures:

```bash
# Preview lookup/metadata normalization; no LLM calls.
python backfill_extracted_data.py --offline
# Also scan local main/SI files with the configured text LLM.
python backfill_extracted_data.py 'wiley_LMB_image/*' --offline --electrodes
# Save, retain the existing backup, rebuild paper graphs and merge the corpus.
python backfill_extracted_data.py 'wiley_LMB_image/*' --offline --electrodes --write --merge
```

`--offline` disables publication-date lookups. `--electrodes` uses the configured
LLM backend, which may be remote. Without `--write`, extracted results and the
composition CSV are unchanged. SI files must match the parent DOI and their
manifest checksums. Facts not recovered from local sources remain `null`.

#### SMILES from structure drawings (`libs/structure/`, `mol2sm`)

Names still without SMILES after that lookup are usually paper-specific
acronyms (`F4MEP`, `TTE`, `Pip13FSI`) whose structure is drawn in one of the
paper's figures. Once all extractors have run, the pipeline:

1. pre-screens every `Figure<N>.png` for structure drawings: the caption says
   so ("chemical structures of ...") or CLIP rates the image or one of its
   quadrants as a structure drawing;
2. detects and recognizes each drawing with [mol2sm](mol2sm/README.md)
   (MolDetv2 + DECIMER), in its own Python 3.12 environment through a
   worker process, since TensorFlow cannot share A-LiME's environment;
3. asks the VLM which of the unresolved names each numbered drawing depicts,
   using the labels printed in the figure and the caption's panel letters;
4. keeps a pair only if recognition confidence >= 0.5, the SMILES has no
   wildcard/radical atoms or stray neutral fragments, a charged drawing (e.g.
   only the cation of an ionic liquid) is not assigned to a neutral compound,
   metals in the structure are named, and formula-like names match the elements.

Recovered entries carry `"smiles_source": "figure_structure"` and a
`structure_evidence` block; `figure_structures` in `extracted_data.json`
records every decision, and `<paper>/structures/Figure<N>/review.html` shows
each crop beside its predicted structure. Treat these SMILES as needing review.
Setup is in `libs/structure/worker.py`. Without `mol2sm/.venv` the step is
skipped, and `A_LIME_STRUCTURE_SMILES=0` turns it off. For papers extracted
before this step existed, run
`python resolve_structure_smiles.py '<image_dir>/*' [--write]`.

#### Mole fractions (`libs/unit/`)

Papers state solvents as v:v, w:w or vol%, salts as M, mM or m, additives as
wt% or mM, polymer electrolytes as EO:Li. Once SMILES are final (after the
structure step), every electrolyte entry gets a `mol_fraction` beside its
reported `amount`/`concentration` and `unit`, which stay as they were. The
block holding the electrolyte gets a `molar_composition` summary:

```json
"electrolyte": {
  "solvents": [{"name": "DME", "amount": 1.0, "unit": "v:v", "SMILES": "COCCOC", "mol_fraction": 0.8832}],
  "salts": [{"name": "LiFSI", "concentration": 1.0, "unit": "M", "SMILES": "...", "mol_fraction": 0.1168}]
},
"molar_composition": {
  "status": "ok",
  "electrolyte_density": 0.8688, "electrolyte_density_source": "major_solvent:DME",
  "assumptions": ["electrolyte density taken as 0.8688 g/mL (major_solvent:DME)"],
  "warnings": [], "unresolved": []
}
```

The experimental miner's parallel lists get a parallel `mol_fraction` list in
`Li_salt` and `solvent`. `status` is `ok` (every entry resolved), `partial`
(fractions cover only the resolved entries; `unresolved` says why the rest are
missing: no amount, no SMILES, unknown density), `unresolved` or
`inconsistent`. Filter on it before comparing papers.

Molecular weights come from SMILES (salts per formula unit). Pure-component
density priority is: reported paper/SI density, `data/solvent_salt_list.csv`,
PubChem (including answers cached in `data/density_cache.json`), then the
solvent-only empirical additive-volume model supplied in
`libs/unit/ie6b03809_si_002.py` ([Mathieu and Bouteloup,
DOI: 10.1021/acs.iecr.6b03809](https://doi.org/10.1021/acs.iecr.6b03809)).
The predictor requires an explicitly identified solvent role, a single neutral
carbon-containing molecule, and supported atom/ring parameters. It is never used
for salts, ions, mixtures or whole electrolyte solutions. Its g/cc output is
numerically identical to g/mL. Importing the supplied script is safe; its original
command-line interface remains available.

PubChem densities and empirical estimates are written to the CSV when their
structure is missing or its density is blank. No duplicate structures are added,
and existing alias rows are retained. `ref_density` includes the PubChem CID and
URL or explicitly names the empirical method, SI script and DOI. Empirical
predictions have no invented measurement temperature, remain labeled as
estimates in conversion assumptions, and stay below PubChem even after being
saved in the table. A later PubChem measurement can replace a saved prediction.
Writes use the same registry lock/atomic replacement and backup as registration.
`A_LIME_CHEMICAL_TABLE` selects the table;
`A_LIME_UPDATE_CHEMICAL_REGISTRY=0` disables automatic CSV density writes too.
For programmatic previews, use `DensityLookup(write_back=False)`;
`DensityLookup(empirical=False)` disables prediction. Offline mode can still use
the local predictor and earlier PubChem cache entries without network access.

A molarity also needs the electrolyte density: the
paper's value when reported, otherwise the density of the solvent present in
the largest volume. That approximation overstates the salt share of
concentrated electrolytes; such results carry a warning, and when the salt
alone would outweigh the solution the conversion falls back to "solution
volume = solvent volume". The knowledge graph carries each fraction as
`alime:molFraction` (unit `mol/mol`) and the status on the electrolyte.
`python -m libs.unit` reports coverage over every `extracted_data.json`
without modifying them; `libs/unit/molar.py` documents the method and every
convention.

#### Optional source-grounded unit repair

`--repair-units rules|llm` adds unit inspection and repair during the original
extraction run, after SI/identity/formulation enrichment and before final JSON
and graph export. It is independently controlled from `--repair` (SMILES), and
defaults to `off`. The same hook runs for main manuscripts and extracted SI.

```bash
uv run python download_and_extract.py --doi 10.1002/adma.202515906 \
  --llm-backend ollama --llm-model qwen3.8:27b \
  --digitization-method vlm --vlm-model ollama/qwen3.8:27b \
  --repair llm --repair-units llm
```

The rules mode recovers explicitly scoped units from source sentences and
structured XML/DOCX table headers. The LLM mode adds bounded evidence search for
remaining candidates. Both use the same deterministic verifier and existing
converters. Missing/unknown units, bare percentages, inferred ratio bases, and
explicit source disagreements are inspected, including recipes whose original
conversion succeeded using assumptions. Valid units need no model calls.

The model cannot invent units, calculate fractions, choose a density model, or
repair missing SMILES/densities. Quotes must bind the sample, chemical/property,
and unchanged numeric amount. Conflicting main/SI statements, unsupported
percentage denominators, ambiguous sample scope, image-only table headers,
axis changes and header multipliers remain for review. Conditions and missing
axis units are inspected but automatic condition/curve changes are deferred.

Original `value`, `amount`, `concentration`, and `unit` fields remain intact.
Accepted entries carry `unit_repair.effective_unit`, the original input hash and
source evidence; mole fractions and canonical values are recomputed through
the existing conversion functions. Legacy parallel-list blocks use indexed
`unit_repairs`. The top-level `unit_repair` report distinguishes accepted input
repairs from downstream conversion status. A verified unit may still leave a
recipe unresolved because another dependency is missing. KG quantities and
observations retain original units and expose `alime:effectiveUnitLabel` and
`alime:unitRepairEvidence`. Source changes invalidate cached interpretations.
Outstanding per-record `unit_inspection` results remain flagged in the graph;
the issue digest marks earlier warnings superseded only for the matching
candidate and DOI.
Historical files without raw-unit provenance cannot always distinguish an old
default from an explicitly extracted unit; re-extraction with repair enabled
captures that distinction. A `not_needed` unit report does not certify that
densities, chemical identities, or the rest of the extraction are complete.

`--repair-units-model` overrides the configured text model only for this stage.
`--repair-units-max-calls` caps model calls per document (default 12, up to three
steps per candidate). Environment equivalents are `A_LIME_UNIT_REPAIR`,
`A_LIME_UNIT_REPAIR_MODEL`, and `A_LIME_UNIT_REPAIR_MAX_CALLS`. The search CLI and
Prefect flow expose the same options; flow parameters use underscores.

Existing results can be inspected separately without repeating extraction:

```bash
# Dry run: write a report; leave extraction files and lookup tables intact.
uv run python -m libs.repair.units path/to/extracted_data.json --repair-units rules

# Apply verified repairs, back up originals, update JSON/KG/observations together.
uv run python -m libs.repair.units path/to/extracted_data.json --repair-units llm --write

# Remove unit interpretations and recalculate from the original extracted units.
uv run python -m libs.repair.units path/to/extracted_data.json --rollback --write
```

The standalone command reads `.env`; `--doi` can select an existing main output,
and `--report` chooses the report path. Its density lookup is offline with CSV
write-back disabled. Selecting a parent also processes its authoritative SI
files and synchronizes embedded copies and manifest checksums. Writes are
staged, backed up as `*.before-unit-repair`, locked and replaced atomically per
file; errors during replacement restore files already changed. The merged
corpus is not rebuilt automatically. Existing point exports are preserved and
an existing JSON-LD graph is refreshed alongside Turtle. Keep repair opt-in while evaluating its
precision on your papers; passing validation does not guarantee every source
error or omission was detected.

### Knowledge graph (`knowledge_graph.ttl`)

Every extraction also writes `knowledge_graph.ttl` next to `extracted_data.json`:
the same data as RDF, so that the same material or chemical is **one node
across papers** and questions like "every lithium-metal cell that used LiTFSI
in DME with capacity retention above 80 %" become a single SPARQL query
instead of a script over hundreds of JSON files. It is built offline from the
JSON (no model call, no network), so the JSON stays the source of truth and the
graph can always be rebuilt. Disable it and the observation export with
`--no-knowledge-graph`. The unified observation view includes digitized points;
`--kg-points` additionally writes the legacy `alime:DataPoint` representation.

```bash
python build_knowledge_graph.py            # backfill every paper already on disk
python build_knowledge_graph.py --merge    # ... and merge them into data/alime_kg.ttl
python build_knowledge_graph.py --query electrolytes # distinct extracted descriptions with names and DOIs
python build_knowledge_graph.py --query salts       # canned queries: papers, salts, solvents, additives, materials, retention
python build_knowledge_graph.py --query query.rq    # or any SPARQL SELECT (file or inline)
python build_knowledge_graph.py --ontology          # regenerate ontology/alime.ttl from the code's vocabularies
```

What the graph holds (ontology in [`ontology/alime.ttl`](ontology/alime.ttl),
generated from `libs/kg/ontology.py`):

- `alime:Paper` (`https://doi.org/<doi>`) → `alime:Figure` → `alime:Panel` /
  `alime:DataSeries`. Figures and series are scoped by extraction (provider,
  plus the output directory for a rerun), so a paper extracted twice keeps
  both sets under one paper node, each with its own `alime:ExtractionRun`. A panel says what it plots (`alime:measuresProperty`,
  `alime:againstQuantity`, SKOS concepts generated from `PROPERTY_FOMS` and
  `X_QUANTITIES`); a series points at the cell it was measured on
  (`alime:testedCell`), the conditions (`alime:underProtocol`), which fields it
  inherited from the figure's `shared` block, and its data file.
- `alime:Cell` — one node per distinct description (chemistry + components +
  electrolyte; wording differences do not split a cell), reachable from its
  paper by `alime:hasCell`. Components are typed
  by role (`alime:Cathode`, `alime:Binder`, `alime:CurrentCollector`, …) and
  link to a cross-paper `alime:Material` (`res:material/Ni`) plus a `form`
  concept (`foam`, `foil`, …). The electrolyte lists `alime:Solvent` /
  `alime:Salt` / `alime:Additive` entries, each with an `alime:Quantity`
  (value + QUDT unit where known + the unit string) and a cross-paper
  `alime:Chemical` keyed on its SMILES (InChIKey when RDKit is installed),
  linked to PubChem by `skos:exactMatch` when the lookup went through PubChem.
- Performance as facts, not curves: `pointCount`, x/y extents and, for a
  capacity-like quantity plotted against cycle number or time,
  `initialValue`, `finalValue`, `retention` (final / initial) and
  `cycleCount`; `meanValue` for efficiencies.
- Provenance: `prov:wasGeneratedBy` → `alime:ExtractionRun` with method,
  model and `schema_version`; every canonicalised value keeps its raw text in
  `alime:asStated`; figure warnings are carried over.
- The legacy `text_extraction` cells become `alime:Cell` nodes tagged
  `alime:extractionSource "text"`; OCR (MatGD) figures contribute series and
  points only; pre-schema-4 VLM outputs are normalised on the way in.

Alignment with the community battery ontology (EMMO domain-battery /
[BattINFO](https://github.com/BIG-MAP/BattINFO)) is declared as
`rdfs:subClassOf` links from a pinned mapping file
(`libs/kg/mappings/emmo_battery.json`). EMMO IRIs are UUID-based, so they are
resolved by label from a local copy of the ontology once:
`python build_knowledge_graph.py --emmo-ttl battery.ttl electrochemistry.ttl`.

**Measurements from tables and text** (`--sources tables,text`) become
`alime:Measurement` nodes linked by `alime:measurementSubject` to a Chemical,
Electrolyte, Cell or Material. `alime:subjectType` distinguishes the JSON subject
types; `alime:hasMeasurement` remains the inverse link used by older queries.
For a legacy cell record:

```turtle
res:.../cell/a8e107a05f
    alime:extractionSource "figure", "table" ;     # both sources describe it
    alime:hasMeasurement res:.../table/3/row/3/measurement/0 .

res:.../table/3/row/3/measurement/0
    a alime:Measurement ;
    alime:measuresProperty prop:ionic_conductivity ;
    alime:value 0.00032 ; alime:unitLabel "S/cm" ;
    alime:canonicalValue 0.00032 ; alime:canonicalUnit "S/cm" ;
    alime:valueAsStated "3.2 × 10−4" ;
    alime:fromTable res:.../table/3 ;
    alime:citedReference "[104]" ; alime:isThisWork false ;
    alime:underProtocol res:.../measurement/0/protocol .
```

A single reported value is deliberately **not** modelled as a one-point
`alime:DataSeries`. A table row has no x-axis, and the series metrics
(`xMin`, `yMin`, `retention`, ...) summarise a curve — given a fabricated
axis they would describe nothing, and given an honest `null` the value would
be dropped before it reached the graph. `alime:Measurement` says what it is.

Because `alime:measuresProperty` is the same concept IRI the panels use, one
query spans curves and table values:

```sparql
# Every ionic conductivity this paper reports as its own work, any source
SELECT ?cell ?v ?unit WHERE {
  ?cell alime:hasMeasurement ?m .
  ?m alime:measuresProperty prop:ionic_conductivity ;
     alime:canonicalValue ?v ; alime:canonicalUnit ?unit .
  FILTER NOT EXISTS { ?m alime:isThisWork false }
}
```

Python script for finding all viscosity measurements extracted (without using an LLM model call):
```python
uv run python build_knowledge_graph.py --query "SELECT ?doi ?kind ?source ?value ?unit WHERE {
  ?o a alime:Observation ; alime:measuresProperty prop:viscosity ; alime:inPaper/dcterms:identifier ?doi ;
     alime:observationKind ?kind ; alime:extractionSource ?source ; alime:value ?value .
  OPTIONAL { ?o alime:unitLabel ?unit } } ORDER BY ?doi"
```

#### Asking in plain language

```bash
python build_knowledge_graph.py --ask "which lithium-metal cells used LiTFSI, and what retention did they reach?"
```

Simple electrolyte lists run directly against the saved graph.

```bash
uv run python build_knowledge_graph.py --ask "list out all the unique lithium, sodium, and zinc electrolytes extracted"
```

The inventory groups identical extracted descriptions across cells and papers.
It shows component roles, names and amounts where available, reported formulation
labels and source DOIs. The offline filter recognizes lithium (Li), sodium (Na)
and zinc (Zn). It matches the linked cell's battery chemistry, the salt's
extracted name or SMILES, or the reported electrolyte label. A mixed
formulation can match several metals and appears once. Use `--query electrolytes`
for the full inventory, including descriptions with unknown chemistry.

The configured text LLM receives a summary of the ontology and can write a
SPARQL query for more specific questions. If a query fails, returns no rows,
or returns only identifiers for a chemical or formulation, the model can retry.
For Ollama, each SPARQL generation request has a 120-second read timeout and a
2,048-token output cap. Smaller configured limits take precedence. The query
uses the configured model context so Ollama can reuse a loaded model.
If Ollama returns an empty final answer, the CLI exits and reports Ollama's
stop reason and token count when available.
The CLI prints the executed SPARQL above the rows. The
backend comes from `.env` (`A_LIME_LLM_BACKEND=ollama`, `A_LIME_LLM_MODEL=...`,
see above) or from the flags, which win:

```bash
python build_knowledge_graph.py --ask "..." --llm-backend ollama --llm-model llama3.1
```

#### Validation, alignment and the optional extras

```bash
uv pip install rdkit pyshacl oxrdflib      # all optional; see [project.optional-dependencies] kg
python build_knowledge_graph.py --validate  # SHACL shapes in ontology/alime-shapes.ttl (pyshacl)
python build_knowledge_graph.py --fetch-emmo   # download EMMO domain modules, pin the alignment
```

- **RDKit** gives chemicals an InChIKey, so two papers whose SMILES spell the
  same substance differently still share one node. Without it the SMILES
  string itself is the key.
- **pySHACL** runs [`ontology/alime-shapes.ttl`](ontology/alime-shapes.ttl)
  over the merged corpus: a salt without a concentration, a chemical without
  SMILES, a series without a label. Violations are a to-do list for the
  extraction side; the scheduled flow records them as a `kg_validation` issue.
- **EMMO alignment.** `--fetch-emmo` downloads the EMMO domain-battery and
  domain-electrochemistry modules (pinned versions in
  `libs/kg/mappings/emmo_battery.json`) into `ontology/external/` (not
  committed) and resolves each mapped label to its UUID IRI, which the
  ontology then declares as `rdfs:subClassOf` (`alime:Cell` ⊂ EMMO
  `BatteryCell`, `alime:Cathode` ⊂ `PositiveElectrode`, …). No domain module
  defines an electrolyte-salt class, so `alime:Salt` stays unaligned.

#### Scaling and browsing

```bash
python build_knowledge_graph.py --merge --store data/alime_kg.oxigraph   # persistent store (oxrdflib)
python build_knowledge_graph.py --query salts --store data/alime_kg.oxigraph
python build_knowledge_graph.py --export graphml --out kg.graphml   # Gephi, Cytoscape, yEd
python build_knowledge_graph.py --export neo4j --out neo4j_import/  # nodes.csv + edges.csv for neo4j-admin import
```

The Turtle corpus is loaded into memory on every query, which is fine to
roughly a million triples (thousands of papers). Past that, `--store` (or
`A_LIME_KG_STORE=...` in `.env`, which the scheduled flow also honours) keeps
the corpus in an on-disk Oxigraph database that `--query`, `--ask`,
`--validate` and `--export` read directly. The exports turn the instance data
(not the ontology) into a property graph: one node per resource with its
literal properties as attributes, one typed edge per relationship.

## Building the documentation

Edit the Markdown articles in `docs/` and list new pages in `docs/_toc.yml`.
Running `python corpus_stats.py` also refreshes the **Extracted data summary**
in the documentation. With `--out reports/corpus_stats_YYYYMMDD`, the report
directory receives the same HTML plus the other local outputs. If you pass
individual paper files, the summary reflects that selection. To publish the
latest snapshot, include `docs/_static/corpus-stats/index.html` in your commit
and push to `main`.

From the repository root, run the following in a Python virtual environment.

```bash
python -m pip install -r requirements-docs.txt
sphinx-autobuild -b dirhtml -d site/doctrees docs site/html
```

Open the local URL printed by the server. Changes to the documentation trigger
a rebuild. Each article’s download menu includes its Markdown source, an
editable Jupyter notebook, and a PDF option that opens the browser’s print dialog.

To run the strict build used by CI:

```bash
sphinx-build -W --keep-going -b dirhtml -d site/doctrees docs site/html
```
