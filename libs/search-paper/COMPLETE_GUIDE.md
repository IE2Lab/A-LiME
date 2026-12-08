# Search stage guide

This folder is the first stage of A-LiME's bulk pipeline. It searches the
literature for battery papers, removes off-topic hits, checks which papers are
open access, and hands the list to extraction.

```
Search OpenAlex (or Crossref) per topic
    ↓ drop unwanted work types, review-like titles, off-topic papers (SPECTER2)
    ↓ check open-access status and PDF locations (Unpaywall + OpenAlex)
    ↓ write CSVs to processed/ and return the papers
```

You normally do not run it on its own. `run_search_and_extract.py` and the
Prefect flow (`flows/alime_flow.py`) import `oa_pipeline.py`, run it with this
folder as the working directory, and send each open-access paper on to
extraction. Papers already in `data/alime.db` are skipped there.

| File | Role |
|---|---|
| `config.py` | Every setting, as the `CONFIG` dict; edit this file |
| `oa_pipeline.py` | Search, filtering, open-access check and output |
| `relevance.py` | SPECTER2 relevance filter |
| `test_oa_pipeline.py`, `test_relevance.py` | Tests, collected by the project's pytest run |
| `processed/` | CSV outputs (below) |
| `raw_json/` | Raw API responses, one file per topic and provider, for debugging |

## Run it

```bash
# Normal use: search, then extract every open-access hit
uv run python run_search_and_extract.py

# Search only, writing the CSVs below without extracting anything
cd libs/search-paper && uv run python oa_pipeline.py
```

## Configure it (`config.py`)

### Where and what to search

| Key | Default | Meaning |
|---|---|---|
| `search_provider` | `"openalex"` | `"openalex"` or `"crossref"` |
| `topics` | `[LIQUID_ELECTROLYTE_QUERY]` | One search per entry; results are pooled and each DOI is extracted once |
| `openalex_search_fields` | `"title_and_abstract"` | Where topics are matched. `"all"` also searches full text and brings in many papers that only mention the words. |
| `openalex_title_terms` | electrolyte words | Additionally require one of these in the title (OpenAlex boolean syntax, no outer parentheses). `""` turns it off. |
| `journals` | `[]` | Restrict to these journal names; empty means every journal |
| `openalex_api_key` | `None` | Prefer the `OPENALEX_API_KEY` environment variable |
| `openalex_email`, `unpaywall_email` | — | Your contact email. Unpaywall requires it, and OpenAlex gives faster service to identified clients. |

Topics use OpenAlex boolean syntax: `AND`, `OR`, `NOT`, parentheses and quoted
phrases. `config.py` builds the default topic from named pieces (`_BATTERY`,
`_LIQUID`, `_FIGURES_OF_MERIT`, `_NOT_SOLID`): it asks for a battery term, a
liquid-electrolyte term and a figure of merit, and excludes solid and polymer
electrolytes. Combine the same pieces to write your own.

### Which papers come back

| Key | Default | Meaning |
|---|---|---|
| `search_mode` | `"incremental"` | `"incremental"`: papers published in the last `lookback_days`, newest first. `"backfill"`: the `start_year`–`end_year` catalogue, ranked by relevance. |
| `lookback_days` | `30` | Window for incremental mode. Make it longer than your schedule interval so a missed run leaves no gap. |
| `start_year`, `end_year` | `2000`, `2026` | Range for backfill mode |
| `rows_per_topic` | `300` | Cap on hits per topic |

Use `backfill` once to seed a corpus, then `incremental` for every scheduled
run. Relevance ranking has no recency bias, so a scheduled run left in
backfill mode fetches the same top papers every time and never finds new ones.

In incremental mode `rows_per_topic` keeps the **newest** N papers and drops
the rest for good, because those older papers rank lower on every later run
too. When the window holds more papers than the cap, a warning is logged and
a `search_window_truncated` issue is recorded. Raise the cap, shorten the
window, or narrow the topic. The
[scheduling guide](https://ie2lab.github.io/A-LiME/automation/) has more
detail.

### Filters

Three filters run before the open-access check, so dropped papers cost no API
calls or downloads:

| Key | Default | Meaning |
|---|---|---|
| `work_types` | article, conference paper, preprint, SI | [OpenAlex work types](https://help.openalex.org/data/work-types/) to keep. Sent with the search, so excluded types do not use up `rows_per_topic`. `[]` keeps every type. |
| `exclude_title_pattern` | reviews, perspectives, errata, … | Case-insensitive regex on the title. OpenAlex types most reviews as `article`, so this is what removes them. `None` turns it off. |
| `relevance_filter` | `True` | Score each hit's title and abstract with SPECTER2 against one prototype paper per battery chemistry |
| `relevance_threshold` | `0.87` | Minimum best-match score. Lower it if relevant papers are dropped; raise it (for example to `0.91`) to be stricter. |
| `relevance_chemistries` | `[]` | Limit the prototypes to some chemistries (names from `BATTERY_CHEMISTRIES`); empty means any |

The SPECTER2 model (about 440 MB) is downloaded from the Hugging Face Hub on
first use. `relevance.py` explains the method.

### Open-access check and output

| Key | Default | Meaning |
|---|---|---|
| `api_timeout` | `30` | Seconds per API request |
| `request_delay` | `0.5` | Seconds between requests |
| `filter_only_oa` | `True` | Only open-access papers in the final output |
| `output_*` | see below | Output file names |
| `supplementary` | `mode: "extract"` | SI defaults for `run_search_and_extract.py`; its `--supplementary` flags override them |

## Outputs (`processed/`)

| File | Contents |
|---|---|
| `filtered_search_hits.csv` | Every search hit, kept or dropped, with `drop_reason`, `relevance_score` and `relevance_chemistry`. Use it to tune the filters. |
| `all_papers_checked.csv` | Every hit that passed the filters, with its open-access status |
| `open_access_papers.csv` | Open-access papers only |
| `oa_dois_only.txt` | Their DOIs, one per line |

Rows carry `doi`, `title`, `journal`, `year`, `publication_date`, `publisher`,
`authors`, `type`, `abstract`, `is_oa`, `oa_status`, `oa_url`, `oa_urls` (every
known PDF location, Unpaywall's first, then OpenAlex's), and
`article_locations` (landing pages, used later to find supplementary files).

`oa_status` is Unpaywall's classification: `gold` (open-access journal),
`hybrid` (open article in a subscription journal), `bronze` (free to read,
license unclear), `green` (repository or preprint copy) or `closed`.

## Tests

```bash
PYTHONPATH=. uv run --with pytest python -m pytest -q libs/search-paper
```

The relevance tests use a fake embedder. Set `A_LIME_RUN_MODEL_TESTS=1` to
also run them against the real SPECTER2 model.

## Troubleshooting

| Symptom | Check |
|---|---|
| No new papers on scheduled runs | `search_mode` must be `"incremental"` |
| A `search_window_truncated` warning | Raise `rows_per_topic`, shorten `lookback_days`, or narrow the topic |
| Relevant papers missing | Look up their `drop_reason` in `filtered_search_hits.csv`; lower `relevance_threshold` or relax `exclude_title_pattern` |
| Many off-topic papers | Keep `openalex_search_fields` at `"title_and_abstract"`, set `openalex_title_terms`, or raise `relevance_threshold` |
| `429` responses from OpenAlex | Set `OPENALEX_API_KEY`, or raise `request_delay` |
| Papers found but not extracted | Only open-access papers are routed by default; the flow's `--include-closed` also tries closed papers through Elsevier and Wiley keys |
