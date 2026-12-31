# Configuration reference

Every setting below can go in `.env` at the repository root, or be exported in
the shell. Command-line flags take precedence where a flag exists.

## Models

Covered in detail in [Choose a model backend](model_backends.md).

| Variable | Default | Meaning |
|---|---|---|
| `A_LIME_LLM_BACKEND` | `openai-compatible` | `openai-compatible`, `ollama`, `openrouter`, `claude-code` or `command` |
| `A_LIME_LLM_MODEL` | depends on backend | Text model |
| `A_LIME_LLM_BASE_URL` | — | Ollama server or OpenAI-compatible endpoint |
| `A_LIME_LLM_API_KEY` | — | Key for the text backend; falls back to `OPENAI_API_KEY` |
| `A_LIME_LLM_COMMAND` | — | Command for the `command` backend |
| `A_LIME_LLM_TIMEOUT` | `300` (`3600` Ollama, `600` OpenRouter, `1800` Claude Code) | Seconds per text call |
| `A_LIME_LLM_NUM_PREDICT` | `65536` | Ollama text generation cap |
| `A_LIME_VLM_MODEL` | `openai/gpt-4o` | Vision model (litellm id) |
| `A_LIME_VLM_TIMEOUT` | `3600` (`600` OpenRouter, `1800` Claude Code) | Seconds per vision call |
| `A_LIME_VLM_NUM_PREDICT` | `65536` | Ollama vision generation cap |
| `A_LIME_OLLAMA_NUM_CTX` | `262144` | Ollama context window |
| `A_LIME_OLLAMA_RETRIES` | `2` | Resends after an Ollama server error (5xx) |
| `A_LIME_OPENROUTER_REASONING` | model default | `minimal`, `low`, `medium`, `high` or `none` |
| `A_LIME_OPENROUTER_MAX_TOKENS` | model default | Output cap on OpenRouter |
| `A_LIME_OPENROUTER_RETRIES` | `2` | Retries after a 429 or 5xx |
| `A_LIME_CLAUDE_MODEL`, `A_LIME_CLAUDE_BIN`, `A_LIME_CLAUDE_SYSTEM_PROMPT` | — | Claude Code backend |

## What to extract

| Variable | Default | Meaning |
|---|---|---|
| `A_LIME_SOURCES` | `figures` | Sources for the search script and the flow: `figures`, `tables`, `text` or `all` |
| `A_LIME_TABLE_METHOD` | `auto` | Table reader for the search script and the flow: `auto`, `vlm` or `text` |
| `A_LIME_PANEL_CROP` | `on` | Read each flagged panel from its own crop. Needs Tesseract to find panel letters. |
| `A_LIME_VLM_MAX_POINTS` | `0` (no cap) | Positive value caps readings per series. Sampling keeps endpoints and sharp changes. |
| `A_LIME_SOLUBILITY_PHOTOS` | `check` | Vial-photograph solubility: `check`, `caption` or `off`. See [Solubility](solubility.md). |
| `A_LIME_SOLUBILITY_PHOTO_MAX` | `3` | Figures considered per document for vial photographs |
| `A_LIME_RECIPE_MAX_CALLS` | `2` | Model calls per paper for composing electrolyte recipes |
| `A_LIME_STRUCTURE_SMILES` | `1` | `0` turns off reading SMILES from structure drawings |
| `A_LIME_MOL2SM_PYTHON` | `mol2sm/.venv` | Interpreter for the mol2sm worker |

## Repair

| Variable | Default | Meaning |
|---|---|---|
| `A_LIME_REPAIR` | `off` | Chemical-name repair: `off`, `rules` or `llm` |
| `A_LIME_REPAIR_MODEL` | the text model | Model for name repair |
| `A_LIME_UNIT_REPAIR` | `off` | Unit repair: `off`, `rules` or `llm` |
| `A_LIME_UNIT_REPAIR_MODEL` | the text model | Model for unit repair |
| `A_LIME_UNIT_REPAIR_MAX_CALLS` | `12` | Model calls per document for unit repair |

## Data files

| Variable | Default | Meaning |
|---|---|---|
| `A_LIME_DB` | `data/alime.db` | Run database (paper status, issues, reviews) |
| `A_LIME_MONITOR` | `on` | `off` disables run recording and issue collection |
| `A_LIME_PAPER_REGISTRY` | `data/paper_registry.csv` | Paper registry |
| `A_LIME_CHEMICAL_TABLE` | `data/solvent_salt_list.csv` | Chemical lookup table |
| `A_LIME_UPDATE_CHEMICAL_REGISTRY` | `1` | `0` stops extraction from adding identities and densities to the lookup table |
| `A_LIME_COMPONENT_REVIEW` | `data/component_review.csv` | Separator, binder, current-collector and carbon names to review |
| `A_LIME_UPDATE_COMPONENT_REVIEW` | `1` | `0` stops extraction from adding names to that list |
| `A_LIME_NAME_RESOLUTIONS` | `data/paper_name_resolutions.json` | Verified paper-specific name resolutions |
| `A_LIME_FETCH_METADATA` | `1` | `0` skips the publication-date lookup |
| `A_LIME_KG` | `data/alime_kg.ttl` | Merged knowledge-graph corpus |
| `A_LIME_KG_STORE` | — | Persistent Oxigraph store directory |
| `A_LIME_KG_BASE` | built-in | Base IRI for knowledge-graph resources |

## MCP server

See [Use from Claude Code (MCP)](mcp.md#configuration) for `A_LIME_MCP_BACKEND`,
`A_LIME_MCP_MAX_JOBS`, `A_LIME_MCP_JOBS_DIR` and `A_LIME_MCP_LOG_LEVEL`.

## Credentials

| Variable | Used by |
|---|---|
| `ELSEVIER_API_KEY`, `SPRINGER_API_KEY`, `TDM_API_KEY` | Publisher TDM downloads |
| `OPENALEX_API_KEY` | Search and open-access lookup |
| `OPENAI_API_KEY` | `openai-compatible` backend |
| `OPENROUTER_API_KEY` | `openrouter` backend |
