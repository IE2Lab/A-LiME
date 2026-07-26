# Running A-LiME on a schedule

This describes how to keep the extracted database growing continuously without
supervising it: a Prefect flow searches for new papers, extracts only the ones
not already in the database, and a reporting agent tells you afterwards what
needs your attention.

## Why not an "AI agent" for the loop itself

The extraction pipeline is already deterministic and non-interactive — the LLM
work happens *inside* it (the text miners and the VLM digitizer). Running it
periodically is a scheduling problem, not an autonomy problem, so the scheduler
is Prefect rather than a conversational agent framework. The agent is reserved
for the part that genuinely needs judgement: reading a run's failures and
deciding what a human should look at.

## Quick start

```bash
# One-off run, right now
python flows/alime_flow.py --once

# Cap the cost the first time a broad topic matches hundreds of papers
python flows/alime_flow.py --once --max-papers 10

# Serve on a schedule (long-running process; Ctrl-C stops it)
python flows/alime_flow.py --serve --cron "0 3 * * *"      # 03:00 daily
python flows/alime_flow.py --serve --cron "0 3 * * 1"      # 03:00 Mondays
```

Search topics, journals, and year range still come from
`libs/search-paper/config.py`; API keys and the LLM backend still come from
`.env`. Nothing about configuring the pipeline changes.

To keep it running across logout/reboot on macOS, wrap the `--serve` command in
a `launchd` agent (a `.plist` in `~/Library/LaunchAgents/` with
`KeepAlive=true`); `launchd` survives sleep and restarts, which `cron` on macOS
does not handle as gracefully.

## What makes repeated runs cheap

Every DOI the pipeline has seen is recorded in a SQLite database
(`data/alime.db`), so a run that finds nothing new costs a single search call
and no LLM tokens. A paper is never processed twice once it reaches a terminal
state:

| Recorded status | Retried on later runs? |
|---|---|
| `extracted` | No — the data is already in the database |
| `no_target_figures` | No — the paper genuinely has no cycling figures |
| `unsupported_provider` | No — the publisher will not become supported by waiting |
| `failed`, `download_failed` | Yes, up to `max_attempts` (default 3) runs |
| `skipped_no_key` | Yes — a missing API key is a local gap, not a property of the paper |

Papers that keep failing are given a budget of `max_attempts` **runs**, not
attempts. Prefect's within-run retries (2 by default, with 60s/300s backoff)
deliberately do not consume that budget — otherwise a single transient
publisher outage would exhaust it in one run and abandon the paper forever.

Inspect or reset the database with ordinary SQL:

```bash
sqlite3 data/alime.db "SELECT status, COUNT(*) FROM papers GROUP BY status;"
sqlite3 data/alime.db "SELECT doi, attempts, last_error FROM papers WHERE status='failed';"

# Force re-extraction of one paper
sqlite3 data/alime.db "DELETE FROM papers WHERE doi='10.1002/batt.202300080';"

# Force a full re-extraction
rm data/alime.db
```

`python run_search_and_extract.py` uses the same database, so it is idempotent
too — running it twice will not re-download anything.

## The reporting agent

The extraction code is forgiving by design: a PubChem lookup that finds
nothing, a figure that will not digitize — neither should abort a paper. That is
right when you are watching, but in an unattended run those messages scroll into
a log nobody reads.

So the code now *records* those failures (`libs/monitor/issues.py`), and after
each run the agent (`libs/monitor/agent.py`) reads them and produces a report in
`reports/`. It works in two layers:

1. A deterministic digest, always produced: failures grouped by kind, the papers
   affected, and — for SMILES specifically — the aggregated chemical names that
   failed, with counts. That list is directly actionable: those are the names to
   add to `SMILES/smiles_dict.json`.
2. An LLM triage paragraph, best effort: the digest goes to whichever text model
   `A_LIME_LLM_*` already points at (OpenAI or a local Ollama model), which
   judges severity and suggests next steps. If no model is reachable the digest
   still stands on its own.

Regenerate the report for the most recent run at any time:

```bash
python -m libs.monitor.agent
```

Example output:

```
WHAT NEEDS ATTENTION
--------------------
- Paper 10.1002/eee.5 failed to download due to a 403 Forbidden error,
  preventing any extraction; this requires manual retrieval or API access
  adjustment.
- SMILES conversion failures for "FEC", "LiTFSI in DME", and "1M LiPF6 in
  EC/DEC (1:1 v/v)" indicate missing entries that should be added to the
  mapping file.
```

### Adding a new failure type

Two steps. Register the kind in `ISSUE_KINDS` in `libs/monitor/issues.py`:

```python
"axis_unit_missing": IssueKind(
    key="axis_unit_missing",
    label="Axis unit could not be read",
    default_severity="warning",
    hint="OCR could not read the y-axis unit, so the series values are unitless.",
),
```

Then call it wherever the failure is detected — anywhere in the pipeline, at any
depth:

```python
from libs.monitor import report_issue

report_issue("axis_unit_missing", f"No y-axis unit on {fig_filename}",
             details={"figure": fig_filename})
```

The DOI and run id are picked up automatically from the enclosing run context,
so no plumbing through function signatures is needed. `report_issue` never
raises — reporting a problem must not create one.

Failure types wired up so far: `smiles_lookup_failed`,
`smiles_lookup_unavailable`, `download_failed`, `no_target_figures`,
`digitization_failed`, `extraction_failed`.

## Notes and limits

- **Tuning concurrency**: the flow runs 2 papers in parallel
  (`ThreadPoolTaskRunner(max_workers=2)` in `flows/alime_flow.py`). Raise it
  cautiously — publisher APIs rate-limit, and the VLM digitizer is the real
  bottleneck.
- **Prefect's own database**: Prefect keeps its run history in
  `~/.prefect/prefect.db`. Starting several flow runs at the exact same moment
  can produce `database is locked` warnings from *Prefect's* SQLite (not
  A-LiME's). Harmless for a single scheduled flow; if you run many
  concurrently, start a real server (`prefect server start`) and point at it.
- **Disable monitoring** entirely with `A_LIME_MONITOR=off`, which turns off
  both dedup recording and issue collection.
- **Move the database** with `A_LIME_DB=/path/to/alime.db`.
