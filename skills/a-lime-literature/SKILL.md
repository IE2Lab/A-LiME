# A-LiME Literature Mining

Use this skill when the user wants OpenClaw to operate the A-LiME literature
mining pipeline, including scheduled paper search, publisher routing, text
extraction, and graph digitization.

## Repository

The repository root is `/Users/riteshk/codes/A-LiME`.

## Main Commands

Run the end-to-end search and extraction pipeline:

```bash
cd /Users/riteshk/codes/A-LiME
python run_search_and_extract.py
```

Run a single DOI by editing `SAMPLE_DOI` in `download_and_extract.py`, then:

```bash
cd /Users/riteshk/codes/A-LiME
python download_and_extract.py
```

## Required Environment

Publisher API keys:

```bash
ELSEVIER_API_KEY=...
TDM_API_KEY=...
SPRINGER_API_KEY=...
```

Text LLM backend:

```bash
A_LIME_LLM_BACKEND=openai-compatible
A_LIME_LLM_MODEL=...
A_LIME_LLM_BASE_URL=...
A_LIME_LLM_API_KEY=...
```

If using OpenClaw's native LLM/task capability rather than an
OpenAI-compatible endpoint, configure:

```bash
A_LIME_LLM_BACKEND=command
A_LIME_LLM_COMMAND=/path/to/openclaw-llm-wrapper
A_LIME_LLM_TIMEOUT=300
```

The command must accept `{"prompt": "..."}` on stdin and print raw model text or
JSON with a `text`, `output`, `response`, or `content` field.

## Operational Notes

- Search topics, journal filters, and year limits live in
  `libs/search-paper/config.py`.
- Search results and routing reports are written under `libs/search-paper/processed`.
- Per-paper extraction outputs are written under `<provider>_LMB_image/<doi>`.
- Do not assume `OPENAI_API_KEY` is required. A-LiME can run against
  `A_LIME_LLM_*` instead.
- If a scheduled run fails, inspect the terminal output first, then
  `libs/search-paper/processed/routing_report.csv`, then the relevant provider image
  directory for `extracted_data.json`.
