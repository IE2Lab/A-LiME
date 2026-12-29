# Developer guide

## Repository layout

**Entry points** (repository root):

| Script | Purpose |
|---|---|
| `download_and_extract.py` | Extract one paper by DOI or from PDFs |
| `run_search_and_extract.py` | Search, filter and extract in bulk |
| `flows/alime_flow.py` | Prefect flow for scheduled runs |
| `mcp_server.py` | MCP server for agents |
| `digitize_image.py` | Digitize standalone plot images |
| `download_pdf.py` | Acquire a manuscript without extracting |
| `build_knowledge_graph.py` | Build, merge, query and export the knowledge graph |
| `corpus_stats.py` | Corpus histograms and the documentation's data summary |
| `flow_stats.py` | Extraction outcomes per Prefect run |
| `corpus_growth.py` | [Dataset growth and publisher coverage](automation.md#track-dataset-growth) |
| `backfill_extracted_data.py`, `backfill_paper_registry.py`, `resolve_structure_smiles.py`, `fill_solvent_densities.py` | Maintenance; see [Upgrade existing extractions](upgrading.md) |

**Library** (`libs/`):

| Package | Responsibility |
|---|---|
| `crawling/` | Publisher detection and TDM downloads |
| `reader/`, `Preprocess.py` | XML and PDF readers; paragraphs, captions, sections, composition sentences |
| `caption/`, `result/`, `experimental/`, `merge/` | Text-model miners: target figures, cell metadata, experimental section |
| `figure/` | Figure classification, panel inventory and crops, VLM and calibrated digitization, MatGD bridge, name and unit vocabularies |
| `table/`, `text/` | Table and prose measurement extraction |
| `records/` | The measurement-record schema, normalisation and plausibility bounds |
| `formulations.py`, `recipes.py` | Paper-local electrolyte labels and recipe composition |
| `components/` | Curated names of separators, binders, current collectors and carbons, and their review list |
| `SMILES/` | Name-to-SMILES lookup, standardisation and the lookup-table registry |
| `structure/` | SMILES from structure drawings (client for the mol2sm worker) |
| `unit/` | Unit classification, densities, mole fractions, solubility conversion |
| `solubility/` | Vial-photograph solubility |
| `repair/` | Chemical-name repair; `repair/units/` for unit repair |
| `supplementary/` | SI discovery, download, manifests and SI context |
| `kg/` | Ontology, graph builder, metrics, observations, corpus merge, exports, `--ask`, paper view |
| `monitor/` | Run database, issue recording, reporting agent, review decisions |
| `llm/` | Text-model backends (OpenAI-compatible, Ollama, OpenRouter, Claude Code, command) |
| `search-paper/` | The search stage ([guide](https://github.com/IE2Lab/A-LiME/blob/main/libs/search-paper/COMPLETE_GUIDE.md)) |
| `paper_registry.py` | The paper registry CSV |

**Sub-projects:**
[`MatGD-main/`](https://github.com/IE2Lab/A-LiME/blob/main/MatGD-main/README.md)
(OCR graph digitizer, installed editable by `uv sync`),
[`mol2sm/`](https://github.com/IE2Lab/A-LiME/blob/main/mol2sm/README.md)
(structure recognition, own environment), and
[`benchmarks/source_data/`](benchmark.md).

**Data** (`data/`): the lookup tables (`solvent_salt_list.csv` with its
identities JSON, `cathode_anode_list.csv`, `separator_list.csv`,
`binder_list.csv`, `current_collector_list.csv`,
`conductive_additive_list.csv`), `component_review.csv`, `paper_registry.csv`,
`paper_name_resolutions.json`, `density_cache.json`, the merged graph and its
snapshots, and the untracked `alime.db` and `supplementary/`.

## Tests

```bash
PYTHONPATH=. uv run --with pytest python -m pytest -q
```

`pyproject.toml` collects `tests/`, `libs/search-paper/` and
`MatGD-main/tests/`. Tests never call a model or the network unless they opt
in. `tests/conftest.py` points `A_LIME_DB`, `A_LIME_PAPER_REGISTRY` and the
name-resolution file at temporary paths, turns off the structure worker,
lookup-table registration, name repair and publication-date lookups, and stubs
the Europe PMC route. A test that needs one of these turns it back on
explicitly.

mol2sm has its own suite and environment:

```bash
cd mol2sm && uv venv --python 3.12 && uv pip install -e '.[dev]' && .venv/bin/python -m pytest -q
```

CI (`.github/workflows/ci.yml`) runs both suites on every push and pull
request to `main`, installing `tesseract-ocr` first. Pylint on MatGD runs but
does not fail the build.

## Add a failure type to the run report

Register the kind in `ISSUE_KINDS` in `libs/monitor/issues.py`, then call
`report_issue("<kind>", message, details={...})` wherever it is detected. The
DOI and run id are picked up from the run context, and `report_issue` never
raises. See [The reporting agent](automation.md#adding-a-new-failure-type).

## Documentation

The site is built with Sphinx, MyST and the Sphinx Book theme from `docs/`.
Pages are listed in `docs/_toc.yml`.

```bash
python -m pip install -r requirements-docs.txt
sphinx-autobuild -b dirhtml -d site/doctrees docs site/html     # live preview
sphinx-build -W --keep-going -b dirhtml -d site/doctrees docs site/html   # strict build, as in CI
```

The strict build fails on any warning, including a link to a page or heading
that does not exist. Each page's download menu offers its Markdown source, an
editable notebook and a print-to-PDF option.

[Source-data benchmark](benchmark.md) is included from
`benchmarks/source_data/README.md`, so edit it there. Links in that README must
be absolute URLs, because a relative link to a file outside `docs/` fails the
strict build.

### Publish to GitHub Pages

In **Settings → Pages → Build and deployment**, set **Source** to
**GitHub Actions**. The [Build documentation workflow](https://github.com/IE2Lab/A-LiME/actions/workflows/docs.yml)
checks pull requests and publishes `site/html/` on pushes to `main`.
Selecting **Deploy from a branch** with `main` and `/(root)` serves the
README without the Sphinx theme or the generated guide URLs.

After changing the source, rerun the latest **Build documentation** push
on `main`. Check the [home page](index.md) and [installation guide](installation.md)
once the deploy job succeeds.

### Refresh the extracted data summary

```bash
uv run python corpus_stats.py                                   # also refreshes the docs summary
uv run python corpus_stats.py --out reports/corpus_stats_YYYYMMDD   # plus stats.json, stats.md, PNGs
```

Each run rewrites `docs/_static/corpus-stats/index.html`, which the
[Extracted data summary](corpus-summary/index.md) page embeds. Passing
individual paper files limits the summary to that selection. To publish a new
snapshot, commit that file and push to `main`.
