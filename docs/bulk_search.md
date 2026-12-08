# Search and extract in bulk

`run_search_and_extract.py` searches the literature, filters the hits, and
sends every open-access paper through the extraction pipeline:

```bash
uv run python run_search_and_extract.py
```

Papers already recorded in `data/alime.db` are skipped, so running it again
downloads nothing twice. For a recurring run, use the
[Prefect flow](automation.md), which wraps the same stages with retries, run
caps and a report.

## Configure the search

The search is configured in
[`libs/search-paper/config.py`](https://github.com/IE2Lab/A-LiME/blob/main/libs/search-paper/config.py).
The [search-stage guide](https://github.com/IE2Lab/A-LiME/blob/main/libs/search-paper/COMPLETE_GUIDE.md)
documents every key; the ones you will change most are:

| Key | Default | Meaning |
|---|---|---|
| `search_provider` | `openalex` | `openalex` or `crossref` |
| `topics` | `[LIQUID_ELECTROLYTE_QUERY]` | One search per entry. OpenAlex boolean syntax (`AND`, `OR`, `NOT`, quoted phrases). |
| `openalex_search_fields` | `title_and_abstract` | Where topics are matched. `all` also searches full text and brings in many off-topic hits. |
| `openalex_title_terms` | electrolyte words | Additionally require one of these words in the title |
| `search_mode` | `incremental` | `incremental` (recent papers, newest first) or `backfill` (a year range, by relevance) |
| `lookback_days` | `30` | Window for `incremental` mode |
| `start_year`, `end_year` | `2000`, `2026` | Range for `backfill` mode |
| `rows_per_topic` | `300` | Cap on hits per topic |
| `supplementary` | `mode: extract` | SI defaults for this script |

The default topic, `LIQUID_ELECTROLYTE_QUERY`, asks for a battery term, a
liquid-electrolyte term and a figure of merit (ionic conductivity, Coulombic
efficiency, capacity retention, …), and excludes solid and polymer
electrolytes.

[Schedule extraction runs](automation.md#configuring-the-search-for-periodic-runs)
explains why scheduled runs must use `incremental` mode and how
`rows_per_topic` can silently drop papers.

## Filters applied before any download

Hits are filtered before any API call or download:

1. **Work type** (`work_types`): research articles, conference papers,
   preprints and SI records by default.
2. **Title** (`exclude_title_pattern`): reviews, perspectives, comments,
   errata and similar. OpenAlex types most reviews as `article`, so the title
   check is what removes them.
3. **Relevance** (`relevance_filter`, `relevance_threshold`): each hit's title
   and abstract is embedded with SPECTER2 and compared with a prototype paper
   per battery chemistry. Hits below the threshold (default `0.87`) are
   dropped. The model (about 440 MB) is downloaded from the Hugging Face Hub on
   first use.

Every hit, kept or dropped, is written to
`libs/search-paper/processed/filtered_search_hits.csv` with its drop reason and
score, so you can tune the filters.

## Acquisition

Whichever index found a paper, Elsevier, Wiley and Springer DOIs are tried
through their TDM APIs first when a key is configured. On a missing key or a
failed download, the open-access copies listed by Unpaywall and OpenAlex are
tried in turn. A failure is recorded only after every route is exhausted, and
transient failures stay eligible for the flow's retries. See
[Download papers without extracting](download_only.md).

## Per-paper options

The script reads per-paper settings from the environment rather than flags:

| Setting | Source | Default |
|---|---|---|
| Text backend and models | `A_LIME_LLM_BACKEND`, `A_LIME_LLM_MODEL`, `A_LIME_VLM_MODEL` | hosted `openai`, `gpt-5-mini` |
| Sources | `A_LIME_SOURCES` | `figures` |
| Table reader | `A_LIME_TABLE_METHOD` | `auto` |
| Digitization | fixed in the script | `vlm` |

It does accept the SI flags (`--supplementary`, `--supplementary-root`,
`--supplementary-policy`) and the repair flags (`--repair`, `--repair-units`
and their model options):

```bash
A_LIME_SOURCES=all uv run python run_search_and_extract.py --repair rules
```

The Prefect flow exposes every per-paper option as a flag.
