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

# Any OpenRouter model for text and vision (OPENROUTER_API_KEY in .env)
python flows/alime_flow.py --once --llm-backend openrouter \
    --llm-model anthropic/claude-sonnet-4.5 --vlm-model google/gemini-2.5-flash
```

Search topics, journals, and year range come from
`libs/search-paper/config.py` (see [Search and extract in bulk](bulk_search.md));
API keys come from `.env`.

Every per-paper option of `download_and_extract.py` is available on the flow
under the same name — `--llm-backend`, `--llm-model`, `--llm-base-url`,
`--vlm-model`, `--sources`, `--table-method`, `--digitization-method`,
`--use-vlm-filter`, `--no-knowledge-graph`, `--kg-points` — plus the run-level
`--max-papers`, `--backlog-per-run`, `--search-mode`, `--max-attempts`,
`--max-workers`, `--include-closed` and `--no-report-llm`. `python flows/alime_flow.py --help` lists them all.

The LLM backend and models default to `A_LIME_LLM_BACKEND`, `A_LIME_LLM_MODEL`,
`A_LIME_VLM_MODEL` and `A_LIME_LLM_BASE_URL` in `.env`, so a scheduled run
needs no flags. The model names in `.env` belong with the backend written next
to them: if `.env` says `ollama` / `qwen3.6:35b` and you pass
`--llm-backend openai`, those Ollama tags are not used as OpenAI model ids —
the run falls back to `gpt-5-mini` / `openai/gpt-5-mini` unless you also pass
`--llm-model` / `--vlm-model`. With `--llm-backend openrouter` both models are
OpenRouter ids (`vendor/model`, default `openai/gpt-5-mini`) and the vision
model is sent to OpenRouter too, unless it starts with `ollama/` (local vision)
or `claude-code`. Likewise `--sources` and `--table-method` default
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

**If you have run `prefect config set PREFECT_API_URL=…`, set it to empty here.**
The `prefect server start` banner suggests that command. Once it is set, the
launchd job reads it too, and `--once` fails with
`RuntimeError: Failed to reach API` whenever the server is not running. A
plain install doesn't have this problem: `prefect config view` shows
`PREFECT_API_URL` from the built-in `local` profile, but flow runs ignore
that value and use a temporary server. To make a configured URL fall back the
same way, add this to the plist (empty, not left out, because an unset
variable falls back to the configured URL):

```xml
<key>EnvironmentVariables</key>
<dict>
    <key>PREFECT_API_URL</key><string></string>
</dict>
```

`flows/run_every_n_days.sh` (below) handles both cases for you. It reports to
the server live when one is running at the configured or default address, and
uses a temporary server when none is.

#### Seeing Option A runs in the Prefect UI

Yes, you can. Option A has no long-running server, but a `--once` run on the
temporary server still records the flow run, its task runs and its logs in
`~/.prefect/prefect.db`. That is the same database `prefect server start`
reads. So whenever you want to look at runs:

```bash
.venv/bin/prefect server start    # then open http://127.0.0.1:4200 → Runs
```

and every past launchd run is there, alongside Option B's. If the server is
already up when a run starts and `PREFECT_API_URL` points at it, the run also
shows up live while it is going. Plain-text output is in `logs/alime.log` and
`logs/alime.err` either way.

**Start the server with the project's Prefect, not another one on `PATH`.**
Every Prefect install shares `~/.prefect/prefect.db`, and the newest one to
touch it upgrades its schema. An older `prefect` (for example a base Anaconda
install) then refuses to start:

```
alembic.util.exc.CommandError: Can't locate revision identified by 'f416ea180ae1'
```

The database is fine. That `prefect` is simply older than the one that
migrated it. Use `.venv/bin/prefect` (or `uv run prefect`), and check with
`which -a prefect` and `prefect version`. Upgrading the other install also
works, but don't downgrade the database.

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
.venv/bin/prefect server start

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

### Every N days (for example every 3rd day from the day you start)

Cron cannot do this. `0 3 */3 * *` fires on days 1, 4, 7 … 28, 31 and then on
the 1st again, so the gap drops to 1–2 days at each month end, and the cycle
follows the calendar rather than your start day. `launchd`'s
`StartCalendarInterval` has the same limit.

**Option A:** launchd fires `flows/run_every_n_days.sh` daily, and the script
runs the flow only on the start date, +N, +2N, …:

```xml
<key>ProgramArguments</key>
<array>
    <string>/bin/zsh</string>
    <string>/Users/YOU/research/A-LiME/flows/run_every_n_days.sh</string>
    <string>3</string>             <!-- N -->
    <string>2026-11-29</string>    <!-- start date: runs on it, +3, +6, … -->
    <!-- optional: extra alime_flow.py flags, one <string> each -->
</array>

<!-- checked daily at 03:00; the script decides whether today is a run day -->
<key>StartCalendarInterval</key>
<dict>
    <key>Hour</key><integer>3</integer>
    <key>Minute</key><integer>0</integer>
</dict>
```

Keep `Label`, `WorkingDirectory` and the log paths from the plist above.
`flows/com.alime.mining.plist` is a complete example: copy it to
`~/Library/LaunchAgents/` and change the paths and the start date.
`DRY_RUN=1 flows/run_every_n_days.sh 3 2026-11-29` prints whether today is a
run day, and the next date if not, without running anything. Each daily check
writes one line to `logs/alime.log`.

Avoid `StartInterval` (259200 seconds = 3 days) for this. Its countdown
restarts whenever the agent is loaded again (each login and reboot), so the
cycle moves away from your start day and the time of day drifts. With the
script, if the Mac is asleep for a whole run day, that run is skipped and the
next one happens on schedule. A `lookback_days` longer than the gap (see
below) means no papers are missed.

**Option B:** `--every-days` replaces `--cron` with a Prefect interval schedule
anchored at `--anchor`:

```bash
export PREFECT_API_URL=http://127.0.0.1:4200/api
python flows/alime_flow.py --serve --every-days 3 --anchor 2026-11-29T03:00
```

Runs fall at 03:00 on the anchor day, +3, +6, …. Without `--anchor` the
interval counts from the minute you start `--serve`, so pass the same
`--anchor` each time you restart it, or the cycle will shift.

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
the database as `discovered`, and later runs take them from the backlog (see
below), even once they have left the search window.

Check the volume for a topic before committing to a schedule:

```bash
curl -s "https://api.openalex.org/works?search=YOUR+TOPIC\
&filter=from_publication_date:2026-06-28,has_doi:true&per_page=1&mailto=you@example.com" \
  | python -c "import json,sys; print(json.load(sys.stdin)['meta']['count'], 'papers')"
```

### Seeding the database with older papers

Incremental runs never look further back than `lookback_days`. To pull in the
`start_year`–`end_year` catalogue once, run the flow in backfill mode for a
single run. `--search-mode` overrides `search_mode` in `config.py` for that run
only, so there is nothing to switch back:

```bash
python flows/alime_flow.py --once --search-mode backfill --max-papers 20
python flows/alime_flow.py --serve --every-days 3 --anchor 2026-11-29T03:00
```

Backfill returns the `rows_per_topic` most relevant papers of the whole range,
not every paper in it: raise `rows_per_topic` for a deeper seed. The run log
warns when more papers match than the cap allows, and says how many. Papers
over `--max-papers` are recorded as `discovered`. `--search-mode backfill` is
refused with `--serve`: a schedule on it would fetch the same top-ranked
papers every time.

**The backlog.** Each run's own search only returns its window, so on top of
its new papers every run also takes up to `--backlog-per-run` papers (default
10) that earlier runs left waiting: never-attempted `discovered` papers first,
oldest first, then `failed` papers with attempts left. Papers that ran but
yielded nothing (`no_data_extracted` …) are not retried this way. The backlog
counts apart from `--max-papers`; `--backlog-per-run 0` turns it off. The run
summary reports `from_backlog`. So after one backfill run, a 3-day schedule
works through the seed 10 papers at a time alongside new publications.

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
| `failed`, `download_failed` | Yes, up to `max_attempts` (default 3) runs; `failed` also from the backlog once out of the search window |
| `skipped_no_oa_url` | Yes, up to `max_attempts` runs — an OA copy may appear later (embargo ends, repository deposit) |
| `skipped_no_key` | Yes — a missing API key is a local gap, not a property of the paper |

Papers that keep failing are given a budget of `max_attempts` **runs**, not
attempts. Prefect's within-run retries (2 by default, with 60s/300s backoff)
deliberately do not consume that budget — otherwise a single transient
publisher outage would exhaust it in one run and abandon the paper forever.

### Extraction counts per Prefect run

```bash
python flow_stats.py
python flow_stats.py --out reports/flow_stats
```

The first command prints one row per Prefect run, newest first. Rerun it during
extraction to refresh the counts. The second also saves `stats.md` and
`stats.json`. Both read the project's A-LiME database. Use `--db PATH` to
report on a different database.

For a finished extraction pass, the saved totals include the number of papers
searched, selected, and successfully extracted. For an open pass, the report
counts recorded paper outcomes linked to the run. Within-run retries count
once. Skips without an attempt record only appear in the final totals, and a
later attempt in another run can supersede an open run's record for that DOI.
An interrupted run can also appear open. The Prefect UI shows the flow state.

### Track dataset growth

Near the end of each extraction pass, Prefect refreshes both dashboards,
including on runs that find no new papers.

| Dashboard | Local report | Snapshot for GitHub Pages |
|---|---|---|
| [Dataset growth](corpus-growth/index.md) | `reports/corpus_growth/index.html` | `docs/_static/corpus-growth/index.html` |
| [Extracted data summary](corpus-summary/index.md) | `reports/corpus_stats/index.html` | `docs/_static/corpus-stats/index.html` |

The summary also saves JSON, Markdown, PDF and 600 dpi PNG files in
`reports/corpus_stats/`. Each dashboard refresh runs independently. If one
fails, the run report records the issue and the other refresh can still finish.

Commit the two updated HTML snapshots under `docs/_static/` and push to
`main` to publish them through GitHub Pages. To refresh them outside Prefect, run

```bash
python corpus_growth.py
python corpus_stats.py --out reports/corpus_stats --format pdf png --dpi 600
```

Choose **Publisher** under **Group by** to compare publishers over time.
Use the **PDF** or **PNG** buttons beside either chart to download the
current view. PDF preserves vector graphics and embeds the font. PNG is
4,200 pixels wide at 600 dpi. Both formats use a seven-inch print width.
The category chart includes the displayed bars and period legend. The
cumulative chart covers all categories for the selected record type.

Use **Document coverage** to isolate main articles or supplementary
information (SI). **Record type** separates figure series, table rows and
in-text statements. **Count** switches between distinct papers, source
units (figures, tables and text blocks) and records.

The report uses the same merge rules as `corpus_stats.py`, with benchmark
predictions excluded before merging. It includes cited rows. Only papers
with records contribute to the plots. A DOI with both main and SI records
counts once in the combined view. A record can contribute to multiple
chemistry categories.

The first report estimates earlier growth from the retained copies' UTC
extraction timestamps, falling back to SI manifest dates or an undated
group. Re-extraction may have replaced earlier data. **Run / snapshot**
therefore shows one initial baseline followed by observed changes. Each
snapshot covers the whole corpus on disk, including any manual edits since
the previous snapshot. The changes table and CSV preserve negative
corrections. Stacked bars trim the newest layers first if a count falls.

Keep `history.json` alongside the report to preserve the timeline. This
directory is ignored by Git. Use `--out PATH` for an independent history
that leaves the docs snapshot untouched.
The report also writes `publishers.csv` with current counts and `papers.csv`
with each DOI's record count and attribution method. Publisher names come
from document metadata, the local search export or a DOI prefix estimate.
Prefixes can survive a journal transfer. Unknown publishers remain visible.
Springer Nature includes Nature Portfolio. ECS has its own group.

### Inspect or reset the database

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
`kg_triples`, see [Knowledge graph](knowledge_graph.md)). After every run that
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
   failed, with counts. That list is directly actionable: add those names to
   `data/solvent_salt_list.csv` (or, as a direct override, to an optional
   `libs/SMILES/smiles_dict.json`), or try `python -m libs.repair` on the run
   (see [Repair and review](data_quality.md#chemical-name-repair)).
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
  Option A above sidesteps the problem entirely. The exception is when
  `PREFECT_API_URL` is set (exported, or via `prefect config set`) and that
  server is down: see Option A for the fix.
- **Disable monitoring** entirely with `A_LIME_MONITOR=off`, which turns off
  both dedup recording and issue collection.
- **Move the database** with `A_LIME_DB=/path/to/alime.db`.
