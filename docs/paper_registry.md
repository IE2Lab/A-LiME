# Paper registry and run database

A-LiME keeps two records of the papers it has handled.

| File | Tracked in Git | Purpose |
|---|---|---|
| `data/paper_registry.csv` | yes | One readable row per DOI: how the manuscript was obtained, what ran on it, and what happened to its SI |
| `data/alime.db` | no | SQLite database of runs, paper statuses, recorded issues and review decisions. It is what lets repeated runs skip finished papers. |

## Paper registry

Every entry point updates the registry: `download_and_extract.py` (by DOI or
`--pdf`), `run_search_and_extract.py`, `flows/alime_flow.py`, the MCP server
and `download_pdf.py`. Each row is rebuilt from what is on disk (the JSON, the
manuscript and the SI manifest), and a live run adds what only it knows: the
entry point, SI mode, outcome and any error.

| Column | Meaning |
|---|---|
| `doi`, `title`, `publication_date` | Paper identity |
| `manuscript_source` | `elsevier_tdm_xml`, `springer_tdm_xml`, `wiley_tdm_pdf`, `openalex_oa_pdf`, `local_pdf`, or `none` for SI-only runs |
| `manuscript_file` | Repository-relative path (name only for a file outside the repository) |
| `entry_point` | `download_and_extract`, `run_search_and_extract`, `alime_flow`, `download_pdf`, or `backfill` |
| `status` | Last outcome: `extracted`, `no_target_figures`, `no_data_extracted`, `failed`, `downloaded`, `si_only`, `no_output`, … |
| `sources` | Sources read, separated by `;` |
| `extracted_at`, `output_path` | When and where |
| `si_mode` | `off`, `download` or `extract`, as last requested |
| `si_discovery` | Discovery status from the SI manifest |
| `si_found`, `si_downloaded`, `si_user_supplied`, `si_unavailable` | SI file counts: eligible, downloaded, supplied by hand, and blocked or failed |
| `si_mined`, `si_with_data` | SI files run through extraction, and those that yielded data |
| `si_extraction` | `not_run`, `complete`, `partial` or `failed` (empty when there is no SI) |
| `si_manifest` | Path of the SI manifest |
| `attempts` | Live runs recorded for this DOI |
| `first_recorded_at`, `last_updated_at`, `last_error`, `notes` | History |

Rebuild it from what is already on disk (output folders, SI manifests, and
`data/alime.db` read-only). It is safe to re-run: rows recorded by a live run
only have blank columns filled in.

```bash
uv run python backfill_paper_registry.py --dry-run   # print the rows
uv run python backfill_paper_registry.py             # write the CSV
```

`A_LIME_PAPER_REGISTRY` writes to a different file.

## Run database

`data/alime.db` records each DOI's status, attempts and last error, the
knowledge graph built for it, the issues each run recorded, and review
decisions. The search script and the flow consult it to skip papers in a
terminal state; [Schedule extraction runs](automation.md#what-makes-repeated-runs-cheap)
lists which statuses are retried.

```bash
sqlite3 data/alime.db "SELECT status, COUNT(*) FROM papers GROUP BY status;"
uv run python flow_stats.py                       # outcomes per Prefect run, newest first
uv run python flow_stats.py --out reports/flow_stats
```

`A_LIME_DB` moves the database, and `A_LIME_MONITOR=off` stops recording
altogether.
