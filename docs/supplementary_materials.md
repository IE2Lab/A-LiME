# Supplementary-material collection

A-LiME can discover and download supplementary files independently of main-paper
extraction. The DOI/search command-line entry points now **download and extract
SI PDFs by default**, as requested. They store raw attachments and provenance,
then mine PDFs using the same source/model settings as the main paper. They do
not expand archives or mine DOCX, workbooks, CSV or other non-PDF attachments;
those receive an explicit `unsupported_format` extraction outcome.

The collector implements the acquisition portion of
[the implementation plan](implementation_plan_supplementary_materials.md),
including resumable downloads, CLI/backfill, and optional direct/search/Prefect
integration. Publisher support now includes these routes:

| Publisher | Discovery route | Coverage limits |
| --- | --- | --- |
| Nature | DOI-verified article HTML and linked supplement indexes | Existing live pilot; layouts can change. |
| ACS | Exact parent-DOI search in the public Figshare API, verified record details, then HTML fallback | Does not depend on access to `pubs.acs.org` when a public deposit exists. |
| Wiley | Same Figshare route for `10.1002`/`10.1111`, then supporting-information HTML links | Figshare coverage is incomplete; publisher blocks can still prevent discovery. |
| Elsevier | Existing article XML, then the documented object metadata API, then HTML | API requires `ELSEVIER_API_KEY`; availability depends on API entitlements and published attachments. |
| Springer/BMC, RSC | DOI-verified HTML with publisher-specific supplementary link recognition | Requires accessible article HTML; no browser challenge bypass. |
| MDPI, IOP, PNAS | DOI-verified HTML, supplementary sections and explicit asset patterns | Parser support; not a publisher-wide live coverage claim. |
| Others | Conservative generic HTML fallback | Requires explicit supplement labels and verified article identity. |

Beautiful Soup handles HTML; structured repository/API routes cover cases where
publisher HTML is blocked. A Figshare title match alone is never accepted:
record details must identify the exact parent DOI. Main figures and article
PDFs are excluded from Elsevier attachment metadata. Download URLs come from
metadata, or from an attachment EID advertised by Elsevier; filenames are not
probed. Explicit alternative attachment URLs are tried after transfer failures.

Elsevier XML defaults to `elsevier_LMB_xml/<doi-with-slash-replaced>.xml` and
must contain the matching DOI. Use `--cached-xml-dir PATH` for another location.
The standalone CLI loads `.env`; an existing `ELSEVIER_API_KEY` can therefore be
reused. Keys are sent only to the official Elsevier HTTPS content API, never to
redirect destinations on other hosts or into manifests. Cached public attachment
URLs can work without an API key. Missing credentials remain visible in discovery
diagnostics when no cached attachment route succeeds.

API references: [Figshare public API](https://docs.figshare.com/v2/) and
[Elsevier object retrieval](https://dev.elsevier.com/tecdoc_retrieval_request.html).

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
Excluded files are normal policy outcomes. `diagnostics` reports discovery failures
such as API errors or missing Elsevier credentials. Inspect asset attempts in the
manifest for download failures. The retry flag is exactly `--retry-failed`.

Use `--root PATH` to choose a collection directory. Paths in manifests are
relative to each paper's directory. `--refresh-downloads` re-fetches previously
validated assets and retains earlier revisions when content changes. It can
consume substantial bandwidth, so routine retries should use `--retry-failed`.

## Pipeline integration

```bash
# Direct DOI extraction plus SI PDF extraction (the default).
.venv/bin/python download_and_extract.py 10.1038/s41467-023-40394-8 \
  --provider openalex --oa-url 'MAIN_PDF_URL' --sources all

# Search and extraction, including SI; source selection applies to both.
A_LIME_SOURCES=all .venv/bin/python run_search_and_extract.py

# Scheduled-flow entry point.
.venv/bin/python flows/alime_flow.py --once --sources all
```

All three entry points accept `--supplementary off|discover|download|extract`,
`--supplementary-root PATH`, and `--supplementary-policy JSON_FILE`. The search
script also reads defaults from `CONFIG["supplementary"]` in
`libs/search-paper/config.py`; CLI flags override them. Direct extraction and
Prefect command lines default to `extract` independently of that search configuration.

Use `--supplementary off` to disable SI entirely, `discover` for link discovery,
or `download` to acquire raw files without model calls. `extract` downloads and
mines supported PDFs. SI uses the main run's selected sources: figures by default;
select `all` to also mine tables and text. Extra SI documents incur extra model
work on the first run. The standalone `python -m libs.supplementary` remains an
acquisition-only tool. Local `--pdf` runs retain their existing behavior.

Programmatic helper functions retain their backward-compatible `off` default;
callers can pass `supplementary="extract"` and
`supplementary_options={"root": "data/supplementary", "policy": {...}}`.
`run_download_and_extraction()` additionally accepts `paper_context` with location
metadata. Main-paper status is preserved; a separate `supplementary` summary is
added to the result. Collection follows the main attempt so newly downloaded
Elsevier XML is available to discovery. When main extraction raises, the exception carries the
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

## SI data, identity and reuse

Each SI PDF is prepared and mined in its own directory under the collection
root. Its `doi` is the **parent paper DOI**, never a repository deposit DOI or
filename. `Figure S1`, `Fig. S1`, `Supplementary Fig. 1` and `Table S1` labels are
recognized; original figure labels and page numbers are retained when the PDF
caption locator provides them.

The main paper's `extracted_data.json` receives a `supplementary_extraction`
list. Each item uses the normal document schema (`graph_digitization`,
`table_extraction`, `text_measurements`, etc.), plus `source_document` containing
the parent DOI, asset ID, role, filename, input SHA-256 and extraction directory.
Main records stay intact. This document boundary preserves conflicting
observations and prevents identical figure/table/row labels from overwriting
one another. The combined knowledge graph uses the same paper DOI node with
separate SI document scopes and `prov:used` links to source documents.

Completed SI extraction is reused only when its input checksum, extractor
version, selected sources and model settings match, and the saved JSON checksum
still validates. Changed PDFs/settings get a new work directory. Per-file
failures do not discard successful SI documents or change a successful main
extraction into a failure. Summaries and manifest `extraction` entries report
partial/unsupported/failed outcomes; completed prior revisions remain on disk.
SI from a failed or skipped main route is retained in its per-asset output with
the parent DOI, but does not mark that paper as successfully extracted or create
a replacement main knowledge graph. When a main paper contains no target
figures but its SI yields data, the combined outcome can be `extracted`.

Cell/experimental context is mined within each document. Main-paper methods
are not silently assigned to every SI cell; cross-document scientific
reconciliation remains future work. Existing paper-completion gates still
skip already-extracted DOIs in normal search/Prefect runs, so enabling the new
default does not automatically remine the historical corpus.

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
  "max_api_pages": 3,
  "max_api_records": 25,
  "delay": 2.0,
  "attempts": 3,
  "refresh_days": 7.0
}
```

To collect only PDFs, use a policy file containing `{"formats": ["pdf"]}` and
pass `--policy PATH`. The normal role exclusions still apply.

API search is bounded separately from HTML traversal: at most `max_api_pages`
search pages (100 records per page) and `max_api_records` detail lookups per DOI.
Reaching a discovery limit produces `partial`, not a claim of full coverage.

The downloader checks robots policy and uses a descriptive user agent.
Following [RFC 9309 section 2.3.1.3](https://www.rfc-editor.org/rfc/rfc9309.html#section-2.3.1.3),
a 4xx response for `robots.txt` means it is unavailable; it does not prohibit
an otherwise public file. Timeouts, 429 responses, network/5xx failures and explicit
Disallow rules still block collection. A 401/403 on the actual article/API/file
is still reported as blocked.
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
linked same-host indexes. Figshare relationships and Elsevier metadata supply
structured identity evidence. JavaScript rendering is not part of this release.

## Validation and remaining rollout work

Offline tests cover labeled Nature fixtures, multiple formats, URL handling,
identity checks, retries, content substitution, corruption, budgets, locking,
backfill and orchestration isolation. Publisher tests also cover exact-parent
repository matching, API limits, XML attachment filtering, credential scoping,
alternative downloads and unavailable robots files. The fixture README distinguishes synthetic
markup from actual publisher pages. The [ten-paper live pilot](supplementary_validation.md)
matched all 40 reviewed eligible attachment links; all five eligible files on
the reference DOI were downloaded and validated. This is a small pilot, not a
publisher-wide recall measurement. SI extraction is now enabled by default in the three DOI/search command lines.

```bash
.venv/bin/python -m pytest tests/test_supplementary.py tests/test_supplementary_publishers.py tests/test_supplementary_extraction.py tests/test_supplementary_integration.py
```

The acquisition-only tests do not need the extraction models. Integration tests
import the existing pipeline and therefore need its normal dependencies/model
cache. Collection currently targets macOS/Linux (`fcntl` locks); Windows support
would require a portable lock implementation.
