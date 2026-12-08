# Search stage

The first stage of A-LiME's bulk pipeline. It searches OpenAlex (or Crossref)
for battery papers, drops reviews and off-topic hits, checks which papers are
open access, and hands the list on to extraction.

You normally do not run it on its own: `run_search_and_extract.py` and the
Prefect flow (`flows/alime_flow.py`) call it and extract every open-access
paper it returns.

```bash
# Search and extract (from the repository root)
uv run python run_search_and_extract.py

# Search only: writes the CSVs in processed/
cd libs/search-paper && uv run python oa_pipeline.py
```

| File | Role |
|---|---|
| `config.py` | Every setting, as the `CONFIG` dict |
| `oa_pipeline.py` | Search, filtering, open-access check and output |
| `relevance.py` | SPECTER2 relevance filter |
| `test_oa_pipeline.py`, `test_relevance.py` | Tests |
| `processed/` | Output CSVs; `filtered_search_hits.csv` shows why each hit was kept or dropped |
| `raw_json/` | Raw API responses, for debugging |

The default search asks for liquid-electrolyte battery papers from the last 30
days (`search_mode: "incremental"`). Use `"backfill"` once to seed a corpus
from a year range. Set your contact email in `config.py`, and an
`OPENALEX_API_KEY` environment variable for larger runs.

**[COMPLETE_GUIDE.md](COMPLETE_GUIDE.md)** documents every setting, the
filters, the output columns, the tests and troubleshooting. The
[bulk search guide](https://ie2lab.github.io/A-LiME/bulk_search/) covers the
extraction side.
