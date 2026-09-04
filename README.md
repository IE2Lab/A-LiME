<div align="center">
  <img src="Documentation/docs/logo/logo2.png" alt="IE² Lab logo" width="120">

  # A-LiME

  **Automated Literature Mining Engine**

  Turn scientific papers and battery-cycling figures into structured,
  analysis-ready data.

  [![Version](https://img.shields.io/badge/version-0.1.0-2ea44f?style=for-the-badge)](pyproject.toml)
  [![Python](https://img.shields.io/badge/python-3.10-3776ab?style=for-the-badge&logo=python&logoColor=white)](pyproject.toml)
  [![License](https://img.shields.io/badge/license-MIT-f5c518?style=for-the-badge)](LICENSE)
  [![CI](https://img.shields.io/badge/CI-GitHub_Actions-2088ff?style=for-the-badge&logo=githubactions&logoColor=white)](https://github.com/IE2Lab/A-LiME/actions/workflows/ci.yml)

  [Installation](#installation) · [Usage](#usage) · [Pipeline](#pipeline-overview) · [Output](#output-format) · [Limitations](#known-limitations)
</div>

---

## Highlights

- **Multi-publisher ingestion** — Download and parse papers from Elsevier, Springer Nature, and Wiley.
- **LLM-powered extraction** — Identify cycling figures and mine battery materials, cell metadata, and experimental conditions.
- **Graph digitization** — Recover numerical series from cycling plots with OpenCV, OCR, and vision models.
- **Automation-ready** — Run one paper, process searches in bulk, or schedule resilient Prefect workflows.

## Supported Publishers

| Publisher | Content Format | Figure Source | API Key Variable |
|---|---|---|---|
| **Elsevier** (ScienceDirect) | XML (Elsevier DTD) | Dedicated image API | `ELSEVIER_API_KEY` |
| **Springer Nature** (Nature, BMC, etc.) | JATS XML (TDM API) | `<graphic>` tags in XML | `SPRINGER_API_KEY` |
| **Wiley** (Wiley-VCH) | PDF (TDM API) | Extracted from PDF | `TDM_API_KEY` |

The pipeline automatically detects the publisher from the DOI prefix and routes to the appropriate download and parsing logic.

## Pipeline Overview

The full pipeline proceeds in 6 steps:

1. **Download** — Fetch paper content (XML or PDF) and figure images from the publisher API
2. **Parse figures** — Extract figure metadata, captions, and convert images to PNG
3. **Preprocess text** — Parse paragraphs, headings, and experimental sections from XML/PDF
4. **Identify cycling figures** — LLM-based CaptionMiner identifies which figures show cycling performance; ResultMiner extracts battery metadata from text
5. **Digitize plots** — MatGD graph digitizer extracts numerical (x, y) data series from the identified cycling figure images using OpenCV + OCR
6. **Extract & merge** — Mine experimental conditions and merge everything into a unified JSON output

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
Text extraction can also use an OpenClaw command bridge via
`A_LIME_LLM_BACKEND=command`; see `docs/openclaw_llm.md`.

### Local LLMs via Ollama

The whole pipeline (text mining + VLM figure digitization) can run on local
models served by [Ollama](https://ollama.com) instead of the OpenAI API — no
API key needed. Start `ollama serve`, pull the models you want, and set:

```
A_LIME_LLM_BACKEND=ollama
A_LIME_LLM_MODEL=llama3.1            # text-mining model
A_LIME_VLM_MODEL=llama3.2-vision     # vision model for figure digitization
A_LIME_LLM_BASE_URL=http://localhost:11434
```

`run_search_and_extract.py` picks this up automatically (see the
`LLM_BACKEND` block in its `__main__` section); the vision model must be a
multimodal one (e.g. `llama3.2-vision`, `qwen2.5vl`, `llava`). Thinking
models (e.g. the qwen3 family) are detected automatically and run with
thinking disabled — otherwise they reason for minutes per extraction call.

## Usage

### Single paper

```bash
python download_and_extract.py
```

Edit the `SAMPLE_DOI` variable in `download_and_extract.py` to target a specific paper. The publisher is auto-detected from the DOI prefix:

```python
# Elsevier
SAMPLE_DOI = "10.1016/j.est.2023.108706"

# Springer Nature
SAMPLE_DOI = "10.1007/s10008-020-04517-x"

# Wiley
SAMPLE_DOI = "10.1002/batt.202300080"
```

### Search and extract in bulk

```bash
python run_search_and_extract.py
```

Searches Crossref or OpenAlex using `libs/search-paper/config.py`, then routes
every Open Access hit through the extraction pipeline. Papers already in the
database are skipped, so running this repeatedly re-downloads nothing.

### Continuously, on a schedule

```bash
python flows/alime_flow.py --once   # run the whole pipeline now
```

A Prefect flow that searches for new papers, extracts only the ones not already
in the database, retries transient failures per paper, and finishes with an
agent-written report of anything that needs attention (failed SMILES
conversions, download failures, …) in `reports/`.

To make it recur, schedule `--once` with `launchd`. Prefect's own `--serve
--cron` scheduler also works but additionally requires a running
`prefect server start`, because an ephemeral server has no scheduler and the
cron would silently never fire.

See [docs/automation.md](docs/automation.md) for the full setup, how the dedup
database works, and how to add new failure types to the reporting agent.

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
  }
}
```

### VLM digitization (`--digitization-method vlm`, `schema_version` 2)

Each figure entry is **per series**: every curve carries the electrolyte it was
measured in and the conditions it was measured under, because curves in one
panel usually differ by exactly those things. Values that are the same for
every curve are stated once in `shared` and copied into each series; the
series' `inherited` list records which of its fields came from `shared`
rather than being stated for that curve.

```json
"Figure7": {
  "schema_version": 2,
  "target_panels": ["D"],
  "source": "Figure7.png",
  "cell_components": {
    "cathode": null, "anode": null, "binder": null, "separator": null,
    "counter_or_reference_electrode": null,
    "other": ["PPC-600", "PPC-700"]
  },
  "shared": {
    "electrolyte": {
      "solvents": [{"name": "PC", "amount": null, "SMILES": "CC1COC(=O)O1"}],
      "salts": [], "additives": []
    },
    "conditions": {"C_rate": null, "current_density": null,
                   "voltage_range": null, "temperature": "70 °C"}
  },
  "panels": {
    "A": {"description": "CV curves", "x_label": "Voltage", "x_unit": "V",
          "y_label": "Current density", "y_unit": "A/g"},
    "D": {"description": "Capacitance retention", "x_label": "t", "x_unit": "day",
          "y_label": "ΔC", "y_unit": "%"}
  },
  "series": [
    {
      "label": "KOH",
      "panel": "A",
      "electrolyte": {
        "solvents": [{"name": "PC", "amount": null, "SMILES": "CC1COC(=O)O1"}],
        "salts": [{"name": "KOH", "concentration": "6 M", "SMILES": null}],
        "additives": []
      },
      "conditions": {"C_rate": null, "current_density": null,
                     "voltage_range": "0-1 V", "temperature": "70 °C"},
      "inherited": ["solvents", "temperature"],
      "data_points": [{"x": 0.0, "y": -0.5}, {"x": 0.1, "y": 0.35}]
    },
    {
      "label": "LiPF6",
      "panel": "A",
      "electrolyte": {
        "solvents": [{"name": "PC", "amount": null, "SMILES": "CC1COC(=O)O1"}],
        "salts": [{"name": "LiPF6", "concentration": "1 M",
                   "SMILES": "[Li+].F[P-](F)(F)(F)(F)F"}],
        "additives": []
      },
      "conditions": {"C_rate": null, "current_density": null,
                     "voltage_range": "0-2.5 V", "temperature": "70 °C"},
      "inherited": ["solvents", "temperature"],
      "data_points": [{"x": 0.0, "y": -0.4}, {"x": 0.1, "y": 0.2}]
    }
  ],
  "warnings": ["Panel G is a schematic and contains no quantitative data."],
  "method": "vlm",
  "model": "ollama/qwen3.8:27b"
}
```

`SMILES` is resolved for every solvent/salt/additive name, first from
`data/solvent_salt_list.csv` (acronyms such as `PC`, `DMC`, and salts assembled
from their cation and anion rows, e.g. `LiPF6`, `Zn(TFSI)2`), then from
PubChem; it is `null` when neither knows the name. `cell_components` holds
electrodes, binders, separators and counter electrodes so they are never
mistaken for electrolyte components. Each figure also writes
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

## Known Limitations

- **Multi-panel figures**: Publishers serve composite figures (e.g., Figure 3 with panels a–d). MatGD processes the full image; sub-panel cropping is not yet implemented.
- **OCR accuracy**: Axis tick labels may be misread on low-resolution images or unusual fonts.
- **Log scales**: Not currently supported by MatGD.
- **Wiley figure extraction**: Since Wiley only provides PDFs, figure extraction relies on embedded image extraction from pdfminer.six, which may miss some figures or produce lower quality compared to XML-based pipelines.
- **Springer image availability**: Some Springer Nature articles may not include downloadable graphic URLs in their TDM XML, limiting figure extraction.
