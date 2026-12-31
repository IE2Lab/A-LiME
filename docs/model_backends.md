# Choose a model backend

A-LiME makes two kinds of model call:

- **Text** calls find the relevant figures, mine the paper's prose and
  experimental section, read tables from publisher XML, and run the optional
  repair steps. The backend is set by `A_LIME_LLM_BACKEND` and the model by
  `A_LIME_LLM_MODEL`.
- **Vision** calls read figures and tables rendered from PDFs. The model is set
  by `A_LIME_VLM_MODEL` or `--vlm-model`, as a
  [litellm](https://docs.litellm.ai/docs/providers) model id with a provider
  prefix, such as `openai/gpt-4o` or `ollama/qwen3.8:27b`.

Set both in `.env`. Command-line flags (`--llm-backend`, `--llm-model`,
`--llm-base-url`, `--vlm-model`) override `.env` for one run.

| Backend | Key needed | Text model default | Use it for |
|---|---|---|---|
| `openai-compatible` | `OPENAI_API_KEY` or `A_LIME_LLM_API_KEY` | `gpt-4` | The OpenAI API, or any OpenAI-compatible endpoint given by `A_LIME_LLM_BASE_URL` |
| `ollama` | none | `llama3.1` | Running every call on local models |
| `openrouter` | `OPENROUTER_API_KEY` | `openai/gpt-5-mini` | Hosted models from many vendors behind one key |
| `claude-code` | none (uses the signed-in `claude` CLI) | the CLI's default | The MCP server and direct runs without an API key |
| `command` | depends on the command | — | Wrapping any other tool. The command named by `A_LIME_LLM_COMMAND` reads `{"prompt": …}` on stdin and prints the answer |

The search script and the Prefect flow call the hosted backend `openai`
rather than `openai-compatible`. Their hosted defaults are `gpt-5-mini` for
text and `openai/gpt-5-mini` for vision. They do not support `claude-code` as
the text backend.

## OpenAI or a compatible endpoint

```
A_LIME_LLM_BACKEND=openai-compatible
A_LIME_LLM_MODEL=gpt-4o
A_LIME_VLM_MODEL=openai/gpt-4o
OPENAI_API_KEY=sk-...
# A_LIME_LLM_BASE_URL=https://your-endpoint/v1   # optional
```

`--openai-api-key` on `download_and_extract.py` overrides the key for one run.

## Local models with Ollama

Start `ollama serve`, pull a text model and a multimodal vision model, then
set:

```
A_LIME_LLM_BACKEND=ollama
A_LIME_LLM_MODEL=qwen3.8:27b
A_LIME_VLM_MODEL=qwen3.8:27b
A_LIME_LLM_BASE_URL=http://localhost:11434
OLLAMA_API_BASE=http://localhost:11434
```

`download_and_extract.py` and `digitize_image.py` need the `ollama/` prefix on
the vision model (`--vlm-model ollama/qwen3.8:27b`). The search script and the
flow add it themselves when the backend is `ollama`.

| Variable | Default | Meaning |
|---|---|---|
| `A_LIME_OLLAMA_NUM_CTX` | `262144` | Context window shared by input, reasoning and answer, for text and vision. Lower it on memory-constrained hosts. |
| `A_LIME_LLM_NUM_PREDICT` | `65536` | Text generation cap, including reasoning |
| `A_LIME_VLM_NUM_PREDICT` | `65536` | Vision generation cap, including reasoning |
| `A_LIME_LLM_TIMEOUT` | `3600` | Seconds per text request |
| `A_LIME_VLM_TIMEOUT` | `3600` | Seconds per vision request |
| `A_LIME_OLLAMA_RETRIES` | `2` | Resends after a server error (5xx); `0` turns them off |

**Reasoning level.** Vision requests use the `xhigh` thinking level when the
model advertises it. Text mining, name repair (`--repair llm`) and unit repair
(`--repair-units llm`) also use `xhigh` when the selected model is in the Qwen
family and advertises that level. Run `ollama show <tag>` to see which levels
a model offers.

**Cut-off answers.** If a figure with many long series exceeds
`A_LIME_VLM_NUM_PREDICT`, the log says
`Ollama stopped <model> after num_predict=... tokens`. The figure keeps the
part of the answer that arrived and gets a "response was cut off" warning.
Raising the cap recovers the missing series.

**Server errors.** A 500 from Ollama usually means the model runner crashed,
which also fails the requests waiting behind it. A-LiME waits a few seconds and
sends the request again with the generation cap held to 65,536 tokens. On Apple
silicon the MLX runner has been seen to crash (`[metal::malloc] Resource limit
(499000) exceeded`) from about 150,000 tokens into one answer, so keep both
`NUM_PREDICT` settings below that.

## Hosted models through OpenRouter

[OpenRouter](https://openrouter.ai) serves many vendors' models behind one
API key. Every model call can use it.

```
A_LIME_LLM_BACKEND=openrouter
OPENROUTER_API_KEY=sk-or-...
A_LIME_LLM_MODEL=anthropic/claude-sonnet-4.5
A_LIME_VLM_MODEL=openrouter/google/gemini-2.5-flash
A_LIME_OPENROUTER_REASONING=medium    # optional: minimal|low|medium|high|none
A_LIME_OPENROUTER_MAX_TOKENS=         # optional output cap; default is the model's own
A_LIME_OPENROUTER_RETRIES=2           # retries after a 429 or 5xx
```

Model ids are listed at <https://openrouter.ai/models>.

- The flow, the search script and the MCP server (with
  `A_LIME_MCP_BACKEND=env`) send the vision model to OpenRouter whenever the
  text backend is `openrouter`, so the `openrouter/` prefix is optional there.
  `ollama/<tag>` still keeps vision local.
- `download_and_extract.py` and `digitize_image.py` send a vision model to
  OpenRouter only when it starts with `openrouter/`.
- This backend reads only `OPENROUTER_API_KEY` and ignores
  `A_LIME_LLM_BASE_URL`, so a `.env` written for Ollama never sends the key to
  localhost.

```bash
uv run python download_and_extract.py 10.1038/s41467-023-40394-8 \
    --llm-backend openrouter --llm-model anthropic/claude-sonnet-4.5 \
    --digitization-method vlm --vlm-model openrouter/google/gemini-2.5-flash
```

## Claude Code CLI

The `claude-code` backend sends each call to the locally signed-in `claude`
CLI as an isolated turn with no tools. No API key is needed, and calls are
billed to the CLI's account. It is the default for the
[MCP server](mcp.md).

```bash
uv run python download_and_extract.py --pdf paper.pdf \
    --llm-backend claude-code --vlm-model claude-code/sonnet
```

| Variable | Meaning |
|---|---|
| `A_LIME_CLAUDE_MODEL` | Model alias or id (`sonnet`, `haiku`, `opus`). Unset means the CLI's default. |
| `A_LIME_CLAUDE_BIN` | Path to `claude`. Otherwise `PATH`, then `~/.claude/local/claude`, then the binary bundled with the VS Code extension. |
| `A_LIME_CLAUDE_SYSTEM_PROMPT` | Replaces the short extraction system prompt. |

## Mixing backends

Text and vision can use different providers. For example, local text with a
hosted vision model:

```bash
uv run python download_and_extract.py 10.1002/adma.202515906 \
    --llm-backend ollama --llm-model qwen3.8:27b \
    --digitization-method vlm --vlm-model openai/gpt-4o
```

The flow treats `.env` model names as belonging to the backend written next to
them. If `.env` says `ollama` and you pass `--llm-backend openai`, the Ollama
tags are not reused as OpenAI ids; the flow falls back to that backend's
defaults unless you also pass `--llm-model` and `--vlm-model`.
