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

# Choose the models and what to read from each paper
python flows/alime_flow.py --once --llm-backend openai \
    --llm-model gpt-5-mini --vlm-model openai/gpt-5-mini \
    --sources figures,tables,text
```

Search topics, journals, and year range still come from
`libs/search-paper/config.py`; API keys come from `.env`.

Every per-paper option of `download_and_extract.py` is available on the flow
under the same name — `--llm-backend`, `--llm-model`, `--llm-base-url`,
`--vlm-model`, `--sources`, `--table-method`, `--digitization-method`,
`--use-vlm-filter`, `--no-knowledge-graph`, `--kg-points` — plus the run-level
`--max-papers`, `--max-attempts`, `--max-workers`, `--include-closed` and
`--no-report-llm`. `python flows/alime_flow.py --help` lists them all.

The LLM backend and models default to `A_LIME_LLM_BACKEND`, `A_LIME_LLM_MODEL`,
`A_LIME_VLM_MODEL` and `A_LIME_LLM_BASE_URL` in `.env`, so a scheduled run
needs no flags. The model names in `.env` belong with the backend written next
to them: if `.env` says `ollama` / `qwen3.6:35b` and you pass
`--llm-backend openai`, those Ollama tags are not used as OpenAI model ids —
the run falls back to `gpt-5-mini` / `openai/gpt-5-mini` unless you also pass
`--llm-model` / `--vlm-model`. Likewise `--sources` and `--table-method` default
to `A_LIME_SOURCES` and `A_LIME_TABLE_METHOD`.

## Scheduling it

There are two ways to make it recur, and the choice matters — picking the wrong
one produces a process that looks healthy but never fires.

### Option A: launchd triggers a one-shot run (recommended on a laptop)

Nothing runs between jobs, it survives reboot, and `launchd` fires a missed job
when the machine wakes — which matters if the Mac is asleep at the scheduled
time. Each run still gets all the Prefect machinery (per-paper retries,
isolation, reporting) because `--once` executes the full flow.

Create `~/Library/LaunchAgents/com.alime.mining.plist`, replacing the paths:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.alime.mining</string>

    <key>ProgramArguments</key>
    <array>
        <string>/Users/YOU/research/A-LiME/.venv/bin/python</string>
        <string>/Users/YOU/research/A-LiME/flows/alime_flow.py</string>
        <string>--once</string>
    </array>

    <key>WorkingDirectory</key>
    <string>/Users/YOU/research/A-LiME</string>

    <!-- 14:00 every day -->
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key><integer>14</integer>
        <key>Minute</key><integer>0</integer>
    </dict>

    <key>StandardOutPath</key>
    <string>/Users/YOU/research/A-LiME/logs/alime.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/YOU/research/A-LiME/logs/alime.err</string>
</dict>
</plist>
```

```bash
mkdir -p logs
launchctl load ~/Library/LaunchAgents/com.alime.mining.plist
launchctl start com.alime.mining        # test it immediately
launchctl list | grep alime             # check it is registered
```

`launchd` starts the process with a minimal environment, so use the absolute
path to `.venv/bin/python` as above rather than relying on `PATH`, and keep
`WorkingDirectory` set to the project root.

### Option B: Prefect's own scheduler

This gives you the Prefect UI and run history at http://127.0.0.1:4200, at the
cost of two long-running processes.

**`--serve` alone is not enough.** Without a real server, `serve` starts a
*temporary (ephemeral)* server, and an ephemeral server runs no scheduler — so
the cron schedule never produces a run. The process polls forever and nothing
fires. Prefect only mentions this in a passing warning:

```
WARNING | prefect.runner - Cannot schedule flows on an ephemeral server
```

`flows/alime_flow.py` now refuses to start in that state rather than let it
look healthy. The working sequence is:

```bash
# Terminal 1 — the server, which is what actually runs the scheduler
prefect server start

# Terminal 2 — point at it, then serve
export PREFECT_API_URL=http://127.0.0.1:4200/api
python flows/alime_flow.py --serve --cron "0 14 * * *"   # 14:00 daily
python flows/alime_flow.py --serve --cron "0 3 * * 1"    # 03:00 Mondays
```

Verify the schedule is real rather than waiting on the clock:

```bash
export PREFECT_API_URL=http://127.0.0.1:4200/api
prefect deployment ls
prefect deployment run 'a-lime-literature-mining/a-lime-scheduled'   # trigger now
```

Both processes must keep running for the schedule to fire, so wrap each in its
own `launchd` agent with `KeepAlive=true` if you want this to survive logout.
Note that if the Mac is asleep at the scheduled time, Prefect's scheduler
misses that window — another reason Option A is the safer default on a laptop.

## Configuring the search for periodic runs

`libs/search-paper/config.py` has a `search_mode` setting, and getting it wrong
is the difference between a job that finds new papers and one that quietly
finds nothing.

| Mode | Query | Use it for |
|---|---|---|
| `incremental` | Papers published in the last `lookback_days`, sorted newest-first | Every scheduled run |
| `backfill` | The `start_year`–`end_year` catalogue, ranked by relevance | Once, to seed the database |

**Why the mode matters.** OpenAlex ranks a `search` query by relevance, which
has no recency bias and is stable between runs. Measured on a real battery
topic: the relevance-ranked top 100 contained 26 papers from 2020 and **zero**
from the current year. A weekly job in backfill mode would therefore re-fetch
the same papers forever and never see anything new — extracting them once, then
reporting "0 new papers" indefinitely while the field moves on.

Incremental mode adds `sort=publication_date:desc` and a
`from_publication_date` window, which is what makes new work actually surface.

**Set `lookback_days` larger than your schedule interval.** A missed run
(laptop asleep, transient failure) then cannot open a permanent gap, because
the next run's window still covers the skipped period. Overlap costs nothing —
papers already in `data/alime.db` are skipped without being re-downloaded.

| Schedule | Suggested `lookback_days` |
|---|---|
| Weekly | 30 |
| Monthly | 60–90 |

A note on precision: filtering on when OpenAlex *indexed* a record
(`from_created_date`) would be more correct than publication date, since papers
are indexed late and publication dates get backdated. That filter requires a
paid OpenAlex plan (the free tier returns `429 Plan upgrade required`), so the
generous overlap above stands in for it.

### Watch the interaction with `rows_per_topic`

Because incremental results are sorted newest-first, `rows_per_topic` does not
sample the window — it takes the **newest N and discards the rest**. Those
older papers rank below newer ones on every later run too, so they are never
seen. This is silent, so the pipeline now warns and records a
`search_window_truncated` issue whenever the window holds more papers than the
cap:

```
WARNING 'ionic conductivity, liquid electrolyte': 617 papers match this search
but rows_per_topic=50 caps the run at 50. The 567 older paper(s) in the window
will not be seen on this or any later run.
```

If you see that, pick one: raise `rows_per_topic`, shorten `lookback_days`, or
narrow the topic. Note that `rows_per_topic` controls how many papers are
*found*; use the flow's `--max-papers` to bound how many are *extracted* per
run, which is where the real cost is. Papers found but not extracted stay in
the database as `discovered` and are picked up by later runs.

Check the volume for a topic before committing to a schedule:

```bash
curl -s "https://api.openalex.org/works?search=YOUR+TOPIC\
&filter=from_publication_date:2026-06-28,has_doi:true&per_page=1&mailto=you@example.com" \
  | python -c "import json,sys; print(json.load(sys.stdin)['meta']['count'], 'papers')"
```

## What makes repeated runs cheap

Every DOI the pipeline has seen is recorded in a SQLite database
(`data/alime.db`), so a run that finds nothing new costs a single search call
and no LLM tokens. A paper is never processed twice once it reaches a terminal
state:

| Recorded status | Retried on later runs? |
|---|---|
| `extracted` | No — the data is already in the database |
| `no_target_figures` | No — the paper genuinely has no cycling figures |
| `unsupported_provider` | No — the publisher will not become supported by waiting (older records only; every publisher now has the direct-OA route) |
| `failed`, `download_failed` | Yes, up to `max_attempts` (default 3) runs |
| `skipped_no_oa_url` | Yes, up to `max_attempts` runs — an OA copy may appear later (embargo ends, repository deposit) |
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

The `papers` table also records each paper's knowledge graph (`kg_path`,
`kg_triples`, see the README "Knowledge graph" section). After every run that
extracted something, the flow rebuilds the merged corpus graph
`data/alime_kg.ttl` from all per-paper `knowledge_graph.ttl` files; it is a
derived artifact, so deleting it is harmless and
`python build_knowledge_graph.py --merge` recreates it. Pass
`--no-knowledge-graph` to skip both. If `A_LIME_KG_STORE` names a directory,
the merge also refreshes that persistent Oxigraph store, and if `pyshacl` is
installed the corpus is validated afterwards (problems become a
`kg_validation` issue in the report).

```bash
sqlite3 data/alime.db "SELECT doi, kg_triples FROM papers WHERE kg_path IS NOT NULL;"
```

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
   add to `libs/SMILES/smiles_dict.json`.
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
`digitization_failed`, `extraction_failed`, `kg_build_failed` (the JSON was
written but its knowledge graph was not; rebuild it with
`python build_knowledge_graph.py <path/to/extracted_data.json>`),
`kg_validation` (informational: the merged graph breaks a SHACL shape; list
them with `python build_knowledge_graph.py --validate`).

## Notes and limits

- **Tuning concurrency**: the flow runs 2 papers in parallel; change it with
  `--max-workers`. Raise it cautiously — publisher APIs rate-limit, and the
  VLM digitizer is the real bottleneck.
- **Prefect's own database**: Prefect keeps its run history in
  `~/.prefect/prefect.db`. Starting several flow runs at the exact same moment
  can produce `database is locked` warnings from *Prefect's* SQLite (not
  A-LiME's). Harmless for a single scheduled flow; if you run many
  concurrently, start a real server (`prefect server start`) and point at it.
- **`--once` needs no server.** It runs the flow in-process and works fine on
  the ephemeral server. Only *scheduling* requires a real one, which is why
  Option A above sidesteps the problem entirely.
- **Disable monitoring** entirely with `A_LIME_MONITOR=off`, which turns off
  both dedup recording and issue collection.
- **Move the database** with `A_LIME_DB=/path/to/alime.db`.
