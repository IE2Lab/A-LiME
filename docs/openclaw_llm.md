# OpenClaw and LLM Backend Configuration

A-LiME text extraction no longer constructs `ChatOpenAI(model_name='gpt-4')`
inside each miner. The text miners now use `libs.llm.build_text_llm()`, which
can be configured through environment variables.

## OpenAI-Compatible Backend

Use this when OpenClaw and A-LiME should point at the same local or hosted
OpenAI-compatible model server.

```bash
export A_LIME_LLM_BACKEND=openai-compatible
export A_LIME_LLM_BASE_URL=http://localhost:11434/v1
export A_LIME_LLM_MODEL=llama3.1
export A_LIME_LLM_API_KEY=not-needed
```

For OpenAI itself, omit `A_LIME_LLM_BASE_URL` and use:

```bash
export A_LIME_LLM_MODEL=gpt-4
export OPENAI_API_KEY=sk-...
```

## OpenClaw Command Bridge

Use this when you want A-LiME to delegate each text prompt to an external
OpenClaw command or wrapper script.

```bash
export A_LIME_LLM_BACKEND=command
export A_LIME_LLM_COMMAND="/path/to/openclaw-llm-wrapper"
export A_LIME_LLM_TIMEOUT=300
```

The command receives JSON on stdin:

```json
{"prompt": "the full extraction prompt"}
```

It may print either the raw model text response or JSON containing one of these
fields:

```json
{"text": "..."}
```

Accepted field names are `text`, `output`, `response`, and `content`.

This bridge keeps the Python extraction code independent from the exact
OpenClaw CLI/API shape. The wrapper should call OpenClaw's native LLM/task
capability using the same auth profile OpenClaw uses for scheduled automation.

## Running the Pipeline

After configuring the backend:

```bash
python run_search_and_extract.py
```

Publisher access still requires the relevant publisher API keys:

```bash
export ELSEVIER_API_KEY=...
export TDM_API_KEY=...
export SPRINGER_API_KEY=...
```

The VLM graph digitizer is separate from text extraction and still uses
`litellm` through the `vlm_model` argument in `download_and_extract.py` and
`run_search_and_extract.py`.
