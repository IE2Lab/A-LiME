# Supplementary-material collection

A-LiME can discover and download supplementary files independently of main-paper
extraction. The DOI/search command-line entry points now **download and extract
SI PDFs and DOCX by default**. They download the main document and SI before
mining, scan SI for supporting chemistry and experimental context, then extract
the main manuscript followed by each SI document. Raw attachments and provenance
are retained. Workbooks, CSV, legacy DOC and archive contents are not yet mined;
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
# Direct DOI extraction plus SI PDF/DOCX extraction (the default).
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
mines supported PDFs and DOCX. SI uses the main run's selected sources: figures by default;
select `all` to also mine tables and text. Extra SI documents incur extra model
work on the first run. The SI context scan reads relevant text and table passages
even in figure-only mode; `--sources all` enables full table and prose measurement
extraction as well. The standalone `python -m libs.supplementary` remains an
acquisition-only tool. Local `--pdf` runs with a DOI also default to `extract`;
without a DOI they leave SI off. The DOI must identify a single main PDF.

To use SI you saved manually, pass `--si PATH [PATH ...]` to
`download_and_extract.py`, with either a downloaded or local main manuscript:

```bash
python download_and_extract.py --pdf paper.pdf --doi 10.1002/adma.74635 \
    --si supporting.pdf methods.docx --sources all
```

`--si` requires a DOI and `--supplementary extract` (the default) or `download`.
It validates and copies files through the existing manual-import workflow,
skips online SI discovery/downloads, and retains previously acquired SI.
Import failures are printed and recorded in the supplementary summary without
aborting main-paper extraction. PDF and DOCX SI are mined; other accepted formats
are stored and reported as unsupported for extraction. Use `download` to only
import the files. Without `--si`, online SI acquisition runs as usual.

Programmatic helper functions retain their backward-compatible `off` default;
callers can pass `supplementary="extract"` and
`supplementary_options={"root": "data/supplementary", "policy": {...}}`.
`run_download_and_extraction()` additionally accepts `paper_context` with location
metadata. Main-paper status is preserved; a separate `supplementary` summary is
added to the result. Collection runs immediately after main-content acquisition
and preparation, before main text mining/digitization. Newly downloaded Elsevier
XML is therefore available for SI discovery. When main extraction raises, the exception carries the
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

Each SI PDF or DOCX is prepared and mined in its own directory under the collection
root. Its `doi` is the **parent paper DOI**, never a repository deposit DOI or
filename. `Figure S1`, `Fig. S1`, `Supplementary Fig. 1` and `Table S1` labels are
recognized; original figure labels and page numbers are retained when the PDF
caption locator provides them. DOCX retains ordered paragraph/table block IDs,
reads table cells (including merged cells), and extracts embedded raster figures.
Unsupported embedded image formats produce diagnostics; no Office automation or
external document relationships are executed.

The main paper's `extracted_data.json` receives a `supplementary_extraction`
list. Each item uses the normal document schema (`graph_digitization`,
`table_extraction`, `text_measurements`, etc.), plus `source_document` containing
the parent DOI, asset ID, role, filename, input SHA-256 and extraction directory.
Main records stay intact. This document boundary preserves conflicting
observations and prevents identical figure/table/row labels from overwriting
one another. The combined knowledge graph uses the same paper DOI node with
separate SI document scopes and `prov:used` links to source documents.

Completed SI extraction is reused only when its input checksum, extractor
version, selected sources, model settings and SI-context fingerprint match, and the saved JSON checksum
still validates. Changed attachments/settings get a new work directory. Per-file
failures do not discard successful SI documents or change a successful main
extraction into a failure. Summaries and manifest `extraction` entries report
partial/unsupported/failed outcomes; completed prior revisions remain on disk.
SI from a failed or skipped main route is retained in its per-asset output with
the parent DOI, but does not mark that paper as successfully extracted or create
a replacement main knowledge graph. When a main paper contains no target
figures but its SI yields data, the combined outcome can be `extracted`.

Existing paper-completion gates still skip already-extracted DOIs in normal
search/Prefect runs, so this change does not automatically remine the historical
corpus. Rerun a DOI directly to refresh its main extraction with SI context;
unchanged raw attachments are reused.

## SI context before main extraction

The order for a successful DOI route is:

1. Acquire/prepare the main document, then discover/download SI.
2. Verify SI file checksums and scan supported SI documents for cited context.
3. Extract the main manuscript with that context available.
4. Extract each SI document with the same context and selected sources.
5. Attach SI results under the parent DOI and write the combined knowledge graph.

`libs/supplementary/context.py` asks the configured text model for chemical aliases,
component/solution densities, test conditions and cell-design facts. Facts must
quote an actual passage, contain their claimed subject/value/unit, and identify
an asset and page or DOCX block. Quotes from tables are included. Each fact is
retained in `supplementary_context.facts` with its input hash and citation, even
when its applicability cannot be established. The context is also supplied to
figure, table and text model prompts so named samples can be interpreted in
context. Model interpretation still requires scientific review; textual grounding
alone cannot prove that a fact belongs to a particular experiment.

Deterministic enrichment is conservative:

- Unambiguous full-name definitions can resolve missing SMILES through the
  existing name lookup. Reported abbreviations remain unchanged. Unresolved
  structures are searched across prepared SI figures, uncaptioned DOCX images,
  and PDF pages mentioning schemes or molecular/chemical structures. The existing
  optional structure-recognition worker and its confidence checks still apply;
  conflicting structures remain unresolved.
- Component densities match exact chemical names/validated aliases. Solution
  densities match exact sample labels. Temperature-specific densities require
  matching, unambiguous measurement temperatures; absent or varying temperatures
  do not qualify. These values override the density lookup only for the relevant
  record and never enter its shared/global cache. Mole fractions are computed
  after SI name/structure enrichment, with density evidence retained beside them.
- Temperature, current density, C-rate, voltage range, capacity, N/P ratio,
  electrolyte amount, loading, thickness and cell format/configuration are
  retained when reported. Exact sample labels or an explicit statement covering
  all experiments allow missing/default values to be filled. Explicit main values
  are preserved; disagreements are stored in `supplementary_conflicts`.
  Unscoped facts remain evidence instead of becoming paper-wide defaults.

Context facts are also represented as provenance entities in the knowledge graph
under the parent DOI, including facts that cannot yet be assigned to a measurement.
SI-derived values carry a `supplementary` source marker and citation; alias and
structure SMILES record their own source evidence.

The prepass scans up to 200 pages per PDF and 80,000 relevant characters per paper,
in batches of at most 10,000 characters. Structure-page rendering is capped at 12
pages per PDF. DOCX parsing bounds archive entries, uncompressed sizes and image
pixels. Limits, unsupported images and model errors produce diagnostics and
partial context. Scanned PDFs without a usable text layer cannot supply grounded
text facts through this prepass. There is no additional OCR prepass.

Context is cached under `context/<input-and-model-hash>/context.json`; complete
cached scans require validated source bytes and preparation directories. Partial
scans are retried. The downstream fingerprint includes accepted facts/status, so
new facts from a successful retry invalidate previous SI extraction. Missing SI
or context/model failures do not prevent main-paper extraction. Inspect the
`supplementary.context` summary and `supplementary_enrichment_diagnostics` for
incomplete enrichment.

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
.venv/bin/python -m pytest tests/test_supplementary.py tests/test_supplementary_publishers.py tests/test_supplementary_extraction.py tests/test_supplementary_integration.py tests/test_supplementary_context.py
```

The acquisition-only tests do not need the extraction models. Integration tests
import the existing pipeline and therefore need its normal dependencies/model
cache. Collection currently targets macOS/Linux (`fcntl` locks); Windows support
would require a portable lock implementation.

## Why SI downloads were failing (as of 13 Oct
26)
Before the changes, 75 of 103 papers in data/supplementary/ were failing:

Publisher	Failing	Real cause
Wiley (10.1002)	46 / 46	Every Wiley web URL returns 403 to scripts, whether or not the paper is OA. Figshare has almost no Wiley deposits.
Elsevier	7	A bug, not a block. Elsevier's attachment listing (its META API) shows these papers have no SI at all, only figure images. They were reported as failed and re-tried every hour.
ECS (10.1149)	6	IOPscience's robots.txt disallows crawlers.
Springer (10.1007)	2	link.springer.com's robots.txt disallows everything.
MDPI, PNAS, ACS, ChemRxiv	6	403 responses. ACS also moved to a new URL scheme.
Small publishers	8	Page layouts the generic parser doesn't recognise.

## What still can't be reached (~57 papers)
Most of these are subscription Wiley papers (~40) and ECS papers (6). There is no API or repository copy for them, and the only automated way in would be getting around Wiley's bot protection. I didn't build that: it breaks Wiley's terms and could get your institution's TDM access blocked.

The workable fallback is a manual import: you download the SI in your browser and run `python -m libs.supplementary import --doi X file.pdf`. That checks the file and attaches it to the paper's manifest so extraction picks it up. ChemRxiv has a public API and would be the next adapter worth adding. Recent ACS papers should start succeeding once ACS deposits their SI on Figshare, since failed papers are re-checked periodically.

To apply the changes to your existing data once Europe PMC is back, run the line below. It will take about an hour, because Europe PMC asks for 10 seconds between requests.

```bash
uv run --no-sync python -m libs.supplementary --refresh-discovery --dois $(python3 -c "import json,glob;print(' '.join(json.load(open(p))['doi'] for p in glob.glob('data/supplementary/*/manifest.json')))")
```

## Adding SI by hand

For papers no automatic route reaches, save the files from your browser into an inbox folder. Acquisition picks them up on its next run.

```bash
uv run --no-sync python -m libs.supplementary todo           # one inbox folder per unreachable paper
# open each folder's README.txt link, save the SI files into that folder
uv run --no-sync python -m libs.supplementary import --inbox  # optional: import now and see what was accepted
```

Each folder under `data/supplementary/inbox/` needs a `DOI.txt` naming the parent paper. `todo` writes it, together with a `README.txt` holding the article link. To add files without a folder:

```bash
uv run --no-sync python -m libs.supplementary import --doi 10.1002/adma.74635 ~/Downloads/adma74635-sup-0001.pdf
```

Imported files are checked like downloads: a saved HTML or challenge page is rejected, and so is a format the policy excludes. Importing the same bytes twice does nothing, and the inbox itself is never changed.

**How each entry point uses imported files**

- `download_and_extract.py` and `run_search_and_extract.py` with `--supplementary extract`: `collect` imports the paper's inbox files before mining, so the SI is used the next time the paper runs.
- `flows/alime_flow.py --supplementary extract`: each run first imports the whole inbox. It then re-queues every paper whose SI was imported after its last extraction attempt. Without this, the flow would skip papers already in the database. A re-queued paper runs once per import, whether that attempt succeeds or fails. Papers whose route is an unrecorded skip (no API key) are logged and not re-queued.
