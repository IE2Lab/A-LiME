# Supplementary-material collection

A-LiME can discover and download supplementary files independently of main-paper
extraction. Collection is **off by default**. Enabling it stores raw attachments
and provenance; it does not yet mine supplementary PDFs, expand archives, or
ingest workbooks into scientific records.

The first release implements phases A–C of
[the implementation plan](implementation_plan_supplementary_materials.md):
location metadata, a Nature collector, resumable downloads, CLI/backfill, and
optional direct/search/Prefect integration. Nature is the supported publisher
adapter. A conservative generic HTML fallback handles explicitly labeled links
on DOI-verified pages, but is not a coverage guarantee for other publishers.
Dedicated Springer/BMC, Wiley, Elsevier, ACS and RSC adapters, browser rendering,
and supplementary mining remain later phases.

## Standalone collection and backfill

Run from the repository root using the project Python environment. These
commands do not load extraction models or consult/reset the paper database:

```bash
# Inspect links and save a manifest without downloading attachments.
.venv/bin/python -m libs.supplementary \
  --dois 10.1038/s41467-023-40394-8 --mode discover

# Download eligible files; reuse validated files on subsequent runs.
.venv/bin/python -m libs.supplementary \
  --dois 10.1038/s41467-023-40394-8

# Backfill papers from an existing search CSV, including already-extracted DOIs.
.venv/bin/python -m libs.supplementary \
  --csv libs/search-paper/processed/open_access_papers.csv

# Refresh publisher links and explicitly retry failed/blocked/oversized assets.
.venv/bin/python -m libs.supplementary \
  --csv libs/search-paper/processed/open_access_papers.csv \
  --refresh-discovery --retry-failed
```

`--doi` is an alias for `--dois`. Multiple DOIs are accepted; duplicate DOI rows
are processed once. CSV input requires a `doi` column and may contain
`article_locations` as a JSON list, `publisher_landing_page`, and `title`.
Older CSVs work through DOI resolution. Location versions and licenses remain
metadata about the main document; they are not copied to attachment licenses.

The CLI emits one JSON summary per DOI and exits with status 1 if discovery is
incomplete, a requested refresh fails, or an eligible asset cannot be downloaded.
Excluded files are normal policy outcomes. Inspect the manifest for details.

Use `--root PATH` to choose a collection directory. Paths in manifests are
relative to each paper's directory. `--refresh-downloads` re-fetches previously
validated assets and retains earlier revisions when content changes. It can
consume substantial bandwidth, so routine retries should use `--retry-failed`.

## Pipeline integration

```bash
# Direct DOI extraction plus collection.
.venv/bin/python download_and_extract.py 10.1038/s41467-023-40394-8 \
  --provider openalex --oa-url 'MAIN_PDF_URL' --supplementary download

# Search and extraction, with attachment discovery only.
.venv/bin/python run_search_and_extract.py --supplementary discover

# Scheduled-flow entry point.
.venv/bin/python flows/alime_flow.py --once --supplementary download
```

All three entry points accept `--supplementary off|discover|download`,
`--supplementary-root PATH`, and `--supplementary-policy JSON_FILE`. The search
script also reads defaults from `CONFIG["supplementary"]` in
`libs/search-paper/config.py`; CLI flags override them. Direct extraction and
Prefect default to off independently of that search configuration.

Programmatic callers can pass `supplementary="download"` and
`supplementary_options={"root": "data/supplementary", "policy": {...}}`.
`run_download_and_extraction()` additionally accepts `paper_context` with location
metadata. Main-paper status is preserved; a separate `supplementary` summary is
added to the result. When main extraction raises, the exception carries the
supplementary summary and the acquired files remain on disk. Supplementary
failures are reported independently and do not trigger expensive main-paper
extraction retries.

Enabled collection also runs for selected papers whose main-content route is
skipped. Papers excluded by the search OA policy remain excluded. The existing
paper-completion gate still skips already-handled DOIs in normal scheduled
runs: use the standalone CSV backfill command to acquire their attachments or
retry missing files. A separate scheduled backfill invocation can use the same
CSV and manifest state without changing extraction attempt counts.

The routing CSV retains its existing columns; enabled collection adds a sibling
`routing_report.supplementary.json`. Prefect task outcomes and the flow summary
include supplementary results. The benchmark continues using its existing
Source Data-only collector and is unchanged.

## Policy and storage

Default eligible roles are supplementary information, supplementary methods,
supplementary data and source data. Peer-review files, reporting summaries,
ambiguous attachments and media are recorded but excluded by default.
Default formats are PDF, XLSX, XLSM, XLS, DOCX, DOC, CSV, TSV, TXT and ZIP.
Archives remain intact and macros are never executed. Legacy DOC/XLS validation
checks the compound-file signature, not full document semantics.

A policy JSON file overrides fields in `libs.supplementary.Policy`, for example:

```json
{
  "roles": ["supplementary_information", "supplementary_methods", "source_data"],
  "formats": ["pdf", "xlsx", "xlsm", "csv", "zip"],
  "max_asset_bytes": 104857600,
  "max_paper_bytes": 524288000,
  "max_assets": 50,
  "max_pages": 5,
  "max_depth": 2,
  "delay": 2.0,
  "attempts": 3,
  "refresh_days": 7.0
}
```

The downloader checks robots policy and uses a descriptive user agent.
Host locks coordinate requests across threads/processes sharing the same root.
Keep one shared root for concurrent workers. Connection/read/transfer timeouts
and streamed byte limits bound requests. Transient failures receive up to three
attempts; long `Retry-After` delays are persisted for a later invocation rather
than holding a worker indefinitely. Automatic cross-run retry has a cooldown;
terminal failures need an explicit retry. Failed/partial discovery is normally
eligible for refresh after one hour; complete/empty/unsupported discovery after
seven days. Explicit refresh overrides that schedule.

```text
data/supplementary/
  .http/                                      # host coordination
  <safe-doi>--<doi-hash>/
    .lock                                     # per-paper coordination
    manifest.json
    assets/<asset-id>__<hash>__<safe-name>
```

The manifest stores discovery observations and history, labels, roles, aliases,
identity evidence, location version, attempts, byte counts, hashes, format
validation, and relative file paths. Asset IDs survive rediscovery. Matching
content under different links is identified through `duplicate_of`; original
asset files are retained. Historical revisions count toward the paper's disk
budget. Raw data and default collection state are git-ignored.

Transfers use temporary files and atomic publication. Existing files are reused
only when their size and checksum match the manifest. HTML/error bodies are
rejected even when called `.pdf`; PDF readability and ZIP/OOXML integrity are
checked. Archive validation itself has expansion/ratio limits, even though no
archive members are written to disk. Path sanitization prevents publisher names
from escaping the asset directory. Only public HTTP(S) destinations are allowed,
including redirects; ambient netrc/proxy authentication is disabled.

Signed URLs may appear in manifests because they are needed to reproduce a
request. Ordinary logs use summaries and sanitized failure messages. Treat
manifests as local acquisition records rather than public reports.

## Interpreting outcomes

Discovery and download states are separate:

| Discovery state | Meaning |
| --- | --- |
| `complete` | The inspected supported page/index scope yielded attachments. |
| `none_found` | Supported, identified pages were inspected without candidates. This does not prove no SI exists anywhere. |
| `partial` | Some discovery succeeded, but a page failed or a traversal/asset limit was reached. |
| `blocked` | Access/challenge/robots restriction prevented inspection. |
| `unsupported_layout` | No supported attachment structure or verified identity was available. |
| `failed` | Acquisition failed, including a conflicting article DOI. |

Assets have their own `discovered`, `downloaded`, `skipped_policy`, `too_large`,
`blocked`, `not_found`, `failed`, or `invalid_content` status. A manifest preserves
successful assets even if a later page fetch or refresh fails. `refresh_failed`
in the summary reports that case without pretending the existing file vanished.

Read per-page observations to distinguish identity mismatch, missing identity,
unsupported markup and access failures. External supplement index pages require
their own matching DOI evidence; identity can be inherited only for explicitly
linked same-host indexes. Dataset API adapters and JavaScript rendering are not
part of this release.

## Validation and remaining rollout work

Offline tests cover labeled Nature fixtures, multiple formats, URL handling,
identity checks, retries, content substitution, corruption, budgets, locking,
backfill and orchestration isolation. The fixture README distinguishes synthetic
markup from actual publisher pages. The [ten-paper live pilot](supplementary_validation.md)
matched all 40 reviewed eligible attachment links; all five eligible files on
the reference DOI were downloaded and validated. This is a small pilot, not a
publisher-wide recall measurement. Collection remains off by default.

```bash
.venv/bin/python -m pytest tests/test_supplementary.py tests/test_supplementary_integration.py
```

The acquisition-only tests do not need the extraction models. Integration tests
import the existing pipeline and therefore need its normal dependencies/model
cache. Collection currently targets macOS/Linux (`fcntl` locks); Windows support
would require a portable lock implementation.
