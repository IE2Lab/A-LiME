# Extract one paper

`download_and_extract.py` runs the whole pipeline on one paper: it acquires the
manuscript and its supplementary information (SI), reads the sources you ask
for, and writes `extracted_data.json` and a knowledge graph.
`uv run python download_and_extract.py --help` lists every option.

## Choose the input

**By DOI.** The publisher is detected from the DOI prefix. Elsevier,
Springer Nature and Wiley are tried through their TDM APIs when a key is
configured; everything else, and any failed TDM download, falls back to
open-access copies found through OpenAlex.

```bash
uv run python download_and_extract.py 10.1002/adma.202515906
uv run python download_and_extract.py --doi 10.1016/j.est.2023.108706   # same thing
```

`--provider elsevier|springer|wiley|openalex` forces a route, and `--oa-url`
supplies an open-access PDF URL directly.

**From PDFs on disk.** `--pdf` skips the download. It accepts one or more
files. Text is read from the PDF itself, so section headings may be lost.

```bash
uv run python download_and_extract.py --pdf paper1.pdf paper2.pdf
```

Add a DOI to a single `--pdf` to label the output and to fetch and mine that
paper's SI. `--provider` and `--oa-url` do not apply with `--pdf`.

```bash
uv run python download_and_extract.py --pdf paper.pdf --doi 10.1002/adma.74635
```

**With SI you saved yourself.** `--si` imports local SI files instead of
searching online. It needs a DOI and works with either a downloaded or a local
manuscript. PDF and DOCX SI are mined; other accepted formats are stored only.

```bash
uv run python download_and_extract.py --pdf paper.pdf --doi 10.1002/adma.74635 \
    --si supporting.pdf methods.docx --sources all
```

## Choose what to read

`--sources` takes a comma-separated list. The default is `figures`.

| Source | What is read | Typical cost |
|---|---|---|
| `figures` | Plots identified from captions are digitized into series | One text call to pick figures, then vision calls per figure |
| `tables` | Every table, read into measurement records | One call per table |
| `text` | Values stated in prose and never plotted | One or two calls per paper |
| `all` | All three | |

```bash
uv run python download_and_extract.py 10.1002/advs.202201718 --sources figures,tables
uv run python download_and_extract.py --pdf review.pdf --sources tables   # a review whose figures are schematics
```

Tables and text matter most where figures yield little. A review whose
figures are all schematics can still hold a hundred conductivities in its
comparison tables.

### How tables are read

`--table-method auto` (the default) picks a reader by where the table came
from:

| Table source | Reader | Why |
|---|---|---|
| Publisher XML (Elsevier `ce:table`, JATS `table-wrap`) | text model | The markup already holds exact cells |
| PDF (Wiley, OpenAlex, `--pdf`) | vision model (`--vlm-model`) | The PDF text layer fuses superscript citation markers into numbers (`78²¹` arrives as `7821`). The rendered image keeps them apart. |

`--table-method vlm` or `--table-method text` forces one reader.

## Choose how figures are digitized

| `--digitization-method` | How it works | Metadata per series |
|---|---|---|
| `ocr` | MatGD finds markers and lines with OpenCV and reads axis ticks with Tesseract. No model call. | None |
| `vlm` | A vision model reads each flagged panel, with the caption and relevant paper text as context | Chemistry, cell components, electrolyte, conditions |
| `calibrated` | As `vlm`, then readings are refined from tick-calibrated image pixels | As `vlm` |

`download_and_extract.py` defaults to `ocr`. The search script, the flow and
the MCP server default to `vlm`. Pass `--vlm-model` with `vlm` or
`calibrated`; it defaults to `A_LIME_VLM_MODEL`, then `openai/gpt-4o`.

```bash
uv run python download_and_extract.py 10.1002/adma.202515906 \
    --digitization-method vlm --vlm-model ollama/qwen3.8:27b
```

`--use-vlm-filter` pre-screens figures with a CLIP classifier and skips icons,
logos and photographs before digitization.

The vision path asks for every distinguishable marker and prioritises
endpoints and sharp changes on crowded traces. `A_LIME_PANEL_CROP=off` sends
the whole figure instead of one crop per panel, and a positive
`A_LIME_VLM_MAX_POINTS` caps readings per series.

### Digitize figures the captions do not select

Only cycling plots and plots of electrolyte properties are digitized by
default. `--extra-figures 2a,5b,10` adds panels of the main manuscript by name,
whatever they plot (voltammograms, spectra, simulation results). A number
without a letter means the whole figure. Each added figure costs the same model
calls as a selected one. The MCP tools take the same list as `extra_figures`.

### Reuse figures digitized earlier

`--figures-from PATH` keeps figures that were already digitized and skips
CaptionMiner, ResultMiner and digitization for the main manuscript. `PATH` is a
directory of `Fig<N>_vlm.json` predictions, such as a Source Data benchmark run,
or an `extracted_data.json` whose `graph_digitization` is kept. The manuscript
is still downloaded for its text and tables. Every later step runs on the
reused figures: SI context, formulations, electrodes, SMILES and unit repair,
the registry update and the knowledge graph. Add `--sources tables,text` so
that SI figures are not digitized either. The figures' `text_extraction`
summaries are left empty because ResultMiner does not run.

```bash
uv run python download_and_extract.py 10.1038/s41467-026-76381-y \
    --figures-from benchmarks/source_data/data/10.1038_s41467-026-76381-y/pred/ollama_qwen3.8_27b \
    --sources tables,text --vlm-model ollama/qwen3.8:27b --repair llm --repair-units llm
```

## Supplementary information

| `--supplementary` | Effect |
|---|---|
| `extract` | Download SI and mine PDF and DOCX files (the default whenever a DOI is known) |
| `download` | Store SI files without mining them |
| `discover` | Record SI links only |
| `off` | No SI (the default for `--pdf` without a DOI) |

`--supplementary-root` changes where SI is stored (default
`data/supplementary`), and `--supplementary-policy` takes a JSON file of
collection limits. [Supplementary materials](supplementary_materials.md)
explains discovery, storage and how SI feeds the main extraction.

## Optional repair steps

Both are off by default. Each accepts `rules` (no model calls) or `llm`.

| Flag | What it repairs |
|---|---|
| `--repair` | Chemical names that did not resolve to SMILES, using definitions the paper states. `--repair-model` overrides the model. |
| `--repair-units` | Missing or misread units, recovered from source evidence. `--repair-units-model` and `--repair-units-max-calls` (default 12) control the model. |

See [Repair and review](data_quality.md).

## Knowledge graph

Every run writes `knowledge_graph.ttl` and `observations.jsonl` beside the JSON.
They are built offline from the JSON and cost no model calls.
`--no-knowledge-graph` skips both, and `--kg-points` also writes every
digitized point as an `alime:DataPoint` node. See
[Knowledge graph](knowledge_graph.md).

## Where results go

Each paper gets a folder named after its DOI, with `/` replaced by `_`, under
a folder for the route that supplied the manuscript:

| Route | Output folder | Manuscript |
|---|---|---|
| Elsevier TDM | `elsevier_LMB_image/` | `elsevier_LMB_xml/` |
| Springer TDM | `springer_LMB_image/` | `springer_LMB_xml/` |
| Wiley TDM | `wiley_LMB_image/` | `wiley_LMB_xml/` |
| OpenAlex OA PDF | `openalex_LMB_image/` | `openalex_LMB_pdf/` |
| `--pdf` | `local_LMB_image/` (named after the file stem) | your file |

A paper folder holds:

| File | Contents |
|---|---|
| `extracted_data.json` | Everything extracted; see [extracted_data.json](output_format.md) |
| `knowledge_graph.ttl`, `observations.jsonl` | The graph and observation view of the same data |
| `Figure<N>.png`, `captions.json`, `metadata.json` | Figures and captions taken from the paper |
| `digitized_Figure<N>/` | Per-figure digitizer output (JSON, and CSVs for OCR) |
| `tables/` | Rendered table images and table records |
| `structures/` | Structure-drawing crops and `review.html` |

Every run is also recorded in the [paper registry and run
database](paper_registry.md), so the search script and the flow skip papers
already done.
