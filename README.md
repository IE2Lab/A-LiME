<div align="center">
  <img src="docs/img/a-lime-logo.png" alt="A-LiME logo" width="120">

  # A-LiME

  **Autonomous Literature Mining Engine**

  Turn scientific papers and battery-cycling figures into structured, analysis-ready data.

  [![Version](https://img.shields.io/badge/version-0.1.0-2ea44f?style=for-the-badge)](pyproject.toml)
  [![Python](https://img.shields.io/badge/python-3.10-3776ab?style=for-the-badge&logo=python&logoColor=white)](pyproject.toml)
  [![License](https://img.shields.io/badge/license-MIT-f5c518?style=for-the-badge)](LICENSE)
  [![CI](https://img.shields.io/badge/CI-GitHub_Actions-2088ff?style=for-the-badge&logo=githubactions&logoColor=white)](https://github.com/IE2Lab/A-LiME/actions/workflows/ci.yml)

  [Documentation](https://ie2lab.github.io/A-LiME/) · [Install](#install) · [Quick start](#quick-start) · [Guides](#documentation)
</div>

---

## Highlights

- **Multi-publisher ingestion** — Elsevier, Springer Nature and Wiley through their TDM APIs, with an open-access fallback for any other publisher. Supplementary information is collected and mined too.
- **Figures, tables and text** — Digitize plots with vision models or OCR, read every table into measurement records, and mine values stated only in prose.
- **Normalised chemistry** — Electrolyte recipes, SMILES (including from structure drawings), electrode compositions and mole fractions, with the reported values kept beside them.
- **Evidence-grounded repair** — Optional repair of unresolved chemical names and missing units, accepted only when a quote from the paper supports it.
- **Knowledge graph** — Every paper's cells, electrolytes, protocols and results in an ontology-backed RDF graph you can query across papers with SPARQL, or in plain language.
- **Automation-ready** — Run one paper, process searches in bulk, or schedule resilient Prefect workflows.
- **Agent-ready** — An MCP server lets Claude Code and other agents run extractions on request, with no separate LLM key.
- **Source data benchmark** — Evaluate digitized cycling curves against the authors' workbook values, with per-property precision, recall, and F1. [Benchmark methods and reports](benchmarks/source_data/README.md)

## Supported publishers

| Publisher | Content format | Figure source | API key variable |
|---|---|---|---|
| **Elsevier** (ScienceDirect) | XML (Elsevier DTD) | Image API | `ELSEVIER_API_KEY` |
| **Springer Nature** (Nature, BMC, …) | JATS XML | `<graphic>` tags in the XML | `SPRINGER_API_KEY` |
| **Wiley** | PDF | Extracted from the PDF | `TDM_API_KEY` |
| **Any other** | Open-access PDF via OpenAlex | Extracted from the PDF | — |

Missing credentials or a refused download fall back to open-access copies
found through OpenAlex.

## Install

```bash
uv sync
cp .env.example .env      # then add your model and publisher settings
```

This installs the Python 3.10 dependencies and the bundled MatGD digitizer.
Tesseract OCR, the knowledge-graph extras and the `mol2sm` structure
recognizer are optional; see [Install and configure](https://ie2lab.github.io/A-LiME/installation/).

A-LiME needs a text model and a vision model. It works with OpenAI or any
OpenAI-compatible endpoint, local models through Ollama, OpenRouter, or the
signed-in Claude Code CLI. See
[Choose a model backend](https://ie2lab.github.io/A-LiME/model_backends/).

## Quick start

```bash
# One paper by DOI: figures, tables and text
uv run python download_and_extract.py 10.1002/adma.202515906 \
    --digitization-method vlm --sources all

# A PDF you already have
uv run python download_and_extract.py --pdf paper.pdf --digitization-method vlm

# Search the literature and extract every open-access hit
uv run python run_search_and_extract.py

# The same as a scheduled Prefect flow (one run now, capped at 10 papers)
uv run python flows/alime_flow.py --once --max-papers 10

# Refresh the offline growth and publisher dashboard in reports/corpus_growth/index.html
uv run python corpus_growth.py

# Plot extracted values in reports/corpus_distributions/ (PDF, PNG and source CSVs)
uv run python corpus_distributions.py --plot violin+swarm

# Query the corpus
uv run python build_knowledge_graph.py --merge
uv run python build_knowledge_graph.py --query salts
uv run python build_knowledge_graph.py --ask "which lithium-metal cells used LiTFSI?"
```

Each paper's results go to `<provider>_LMB_image/<paper>/extracted_data.json`,
with `knowledge_graph.ttl` beside it.

To use A-LiME from Claude Code, register the MCP server:

```bash
claude mcp add --scope user a-lime -- uv run --directory /path/to/A-LiME python mcp_server.py
```

## Documentation

The full documentation is at **<https://ie2lab.github.io/A-LiME/>**.

| Topic | Guides |
|---|---|
| Setup | [Install and configure](https://ie2lab.github.io/A-LiME/installation/) · [Model backends](https://ie2lab.github.io/A-LiME/model_backends/) · [Configuration reference](https://ie2lab.github.io/A-LiME/configuration/) |
| Running | [Extract one paper](https://ie2lab.github.io/A-LiME/extract_paper/) · [Bulk search](https://ie2lab.github.io/A-LiME/bulk_search/) · [Scheduling](https://ie2lab.github.io/A-LiME/automation/) · [MCP](https://ie2lab.github.io/A-LiME/mcp/) · [Single image](https://ie2lab.github.io/A-LiME/digitize_image/) |
| How it works | [Pipeline architecture](https://ie2lab.github.io/A-LiME/architecture/) · [Supplementary materials](https://ie2lab.github.io/A-LiME/supplementary_materials/) · [Chemical identity](https://ie2lab.github.io/A-LiME/chemical_identity/) · [Electrolyte compositions](https://ie2lab.github.io/A-LiME/electrolyte_composition/) · [Repair and review](https://ie2lab.github.io/A-LiME/data_quality/) |
| Data | [Extracted data summary](https://ie2lab.github.io/A-LiME/corpus-summary/) · [extracted_data.json](https://ie2lab.github.io/A-LiME/output_format/) · [Knowledge graph](https://ie2lab.github.io/A-LiME/knowledge_graph/) · [Unified observations](https://ie2lab.github.io/A-LiME/unified_observations/) |
| Evaluation | [Source data benchmark](https://ie2lab.github.io/A-LiME/benchmark/) |
| Maintenance | [Upgrade existing extractions](https://ie2lab.github.io/A-LiME/upgrading/) · [Developer guide](https://ie2lab.github.io/A-LiME/development/) |

The documentation source is in [`docs/`](docs/). To preview it locally with live reload:

```bash
python -m pip install -r requirements-docs.txt
sphinx-autobuild -b dirhtml -d site/doctrees docs site/html
```

Then open the address it prints (by default <http://127.0.0.1:8000>). The [developer guide](docs/development.md#documentation) has the strict build that CI runs.

## License

MIT. See [LICENSE](LICENSE).
