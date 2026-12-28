# Use A-LiME from Claude Code (MCP)

`mcp_server.py` exposes the extraction pipeline as a
[Model Context Protocol](https://modelcontextprotocol.io) server. Once it is
installed, an agent such as Claude Code can run A-LiME on a paper when you ask
it to, for example *"extract the ionic conductivities from the tables in
~/papers/electrolyte.pdf"*, and then answer from the extracted data.

By default the server needs **no LLM API key**. Every text and vision call the
pipeline makes goes through the local Claude Code CLI (`claude -p`) and is
billed to the account it is signed in with. Publisher TDM keys are still
read from `.env` when a paper is downloaded by DOI.

## Install

Set up the project once (see [Install and configure](installation.md)), then
register the server.

**Only in this repository.** The repository's `.mcp.json` already defines the
server. Open the folder in Claude Code and approve `a-lime` when prompted
(or run `/mcp`).

**In every project.** Register it at user scope with an absolute path:

```bash
claude mcp add --scope user a-lime -- \
    uv run --directory /path/to/A-LiME python mcp_server.py
```

Other MCP clients use the same command. A JSON config for them looks like
this:

```json
{
  "mcpServers": {
    "a-lime": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/A-LiME", "python", "mcp_server.py"]
    }
  }
}
```

Outputs are always written inside the A-LiME folder
(`local_LMB_image/`, `<provider>_LMB_image/`), whichever project you call it
from.

## Tools

| Tool | What it does |
|---|---|
| `extract_from_pdf` | Queue a PDF already on disk. Options: `sources` (`figures`, `tables`, `text`, `all`), `doi`, `si_paths`, `digitization_method`, `table_method`, `model`, `extra_figures` (e.g. `2a,5b,10`, plots the captions do not select). |
| `extract_from_doi` | Download a paper by DOI, then extract. Also takes `supplementary` (`off`, `download`, `extract`). |
| `get_job` | Report a job's state. `wait_seconds` (up to 55) waits for it to finish. A finished job includes a summary of each paper. |
| `get_results` | Read a summary, or one section or item of `extracted_data.json` (e.g. `section="graph_digitization", item="Figure4"`). |
| `list_jobs`, `cancel_job` | Manage jobs. |
| `list_extractions` | Papers already extracted on this machine. |

The extraction tools return a job id straight away, because one paper takes
minutes: roughly one model call per figure and per table, plus a few for the
text. The agent polls `get_job` until the job finishes. Jobs run one at a time
by default; any others wait in a queue.

Summaries are kept small on purpose. For each figure, the summary lists the
panels, axes, series and point counts, and the digitizer's own warnings (for
example *"only panels A, G and J were extracted"*). For each table it gives
row and measurement counts. The agent fetches the actual values section by
section, and the full file is always at the `output_path` given in the
summary.

## Configuration

Set these in the `env` block of the MCP config, or in `.env`:

| Variable | Default | Meaning |
|---|---|---|
| `A_LIME_MCP_BACKEND` | `claude-code` | `claude-code` uses the signed-in Claude Code CLI. `env` uses whatever `A_LIME_LLM_*` configures (OpenAI, Ollama, OpenRouter, …), and the vision model then comes from `A_LIME_VLM_MODEL` (an OpenRouter id such as `google/gemini-2.5-flash` when `A_LIME_LLM_BACKEND=openrouter`). |
| `A_LIME_CLAUDE_MODEL` | CLI default | Model used for extraction calls, e.g. `sonnet` or `haiku`. A tool call's `model` argument overrides it. |
| `A_LIME_CLAUDE_BIN` | auto | Path to `claude`. Otherwise the server looks on `PATH`, then `~/.claude/local/claude`, then the binary bundled with the VS Code extension. |
| `A_LIME_MCP_MAX_JOBS` | `1` | Number of jobs that run at once. |
| `A_LIME_MCP_JOBS_DIR` | `mcp_jobs/` | Where each job's `job.json`, `log.txt` and `result.json` are kept. |
| `A_LIME_MCP_LOG_LEVEL` | `WARNING` | Log level of the server itself. |
| `A_LIME_VLM_MAX_POINTS` | `0` | A positive value caps visual readings per series. Sampling retains endpoints and abrupt changes. |
| `A_LIME_PANEL_CROP` | `on` | Crop each flagged panel out of its figure and read it in a call of its own. Needs Tesseract to find the panel letters; panels it cannot find are read from the whole figure. `off` disables it. |
| `A_LIME_LLM_TIMEOUT`, `A_LIME_VLM_TIMEOUT` | `1800` | Seconds allowed per text or vision call. |

The CLI accepts the same backend directly:

```bash
python download_and_extract.py --pdf paper.pdf --sources figures,tables \
    --llm-backend claude-code --llm-model sonnet --vlm-model claude-code/sonnet
```

## How it works

- **Each job runs in a subprocess.** The child runs `download_and_extract.main` with
  the repository as its working directory, so the CLI's argument checks also
  apply to tool calls. Pipeline output goes to the job's `log.txt`, never to
  the server's stdout, which carries the MCP protocol. A crash in one paper
  cannot take the server down. Cancelling a job, or stopping the server,
  terminates the job's whole process group.
- **Model calls are isolated turns.** Each one runs `claude -p` with no tools
  (`--tools ""`), no MCP servers (`--strict-mcp-config`), no saved session,
  and a short extraction system prompt in place of Claude Code's agent
  prompt. Without MCP servers, the nested CLI cannot start A-LiME again.
  Images are sent as content blocks in a `stream-json` message. `--bare` is
  not used, because it turns off the OAuth sign-in this backend relies on.
- **Jobs outlive the server session.** A later session still finds a finished
  job in `mcp_jobs/`. A job whose server stopped before it finished is
  reported as `lost`.

## Cost and quality

Calls count against the Claude account the CLI is signed in to. A 14-page
paper with `sources="figures,tables"` and `model="sonnet"` finished in about
1.5 minutes. With no model set, extraction uses the CLI's default model,
which may be a larger and more expensive one than the task needs. `haiku` is
the cheapest choice. Quality depends on the model you pick: caption mining
decides which figure panels to digitize, and the vision model may skip panels
it cannot read reliably (it says so in the figure's warnings). Use a larger
model for dense, multi-panel figures.
