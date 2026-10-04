# Supplementary-material discovery and download: implementation plan

Date: 2026-10-04. Original plan retained below. The first implementation covers
the A–C functionality, including a ten-paper live discovery pilot.
See [the collection guide](supplementary_materials.md) and
[validation report](supplementary_validation.md) for current behavior. Since the
initial A–C release, additional publisher routes and PDF mining from phase E
have been implemented. At the user's request, the three DOI/search command-line
entry points now default to SI download and extraction. The remaining plan is
historical design context. DOCX mining and grounded SI chemistry/metadata context
are now implemented, with acquisition and the context prepass before main mining.
Workbook/archive mining, browser rendering and broader scientific reconciliation
remain future work. See the collection guide for conservative matching rules and
validation limits.

**Yes, this is feasible.** Use `requests.Session` to fetch article pages and attachments, Beautiful Soup with `lxml` to discover and classify links, and publisher-specific adapters where HTML conventions differ. These dependencies already exist in this repository. Beautiful Soup parses HTML; it does not download files or execute JavaScript. Its parser and selector capabilities fit the discovery step ([Beautiful Soup documentation](https://www.crummy.com/software/BeautifulSoup/bs4/doc/)).

The recommended first deliverable is a reliable attachment collector with an auditable manifest. Feeding supplementary PDFs into mining should follow as a separate milestone, because the current extraction pipeline assumes one principal document per paper.

## 1. What the repository currently does

This plan is based on the current working tree, including existing uncommitted changes. Implementation must be reconciled with those changes rather than replacing them.

| Location | Observed behavior | Implication |
| --- | --- | --- |
| `libs/search-paper/oa_pipeline.py` | Searches OpenAlex or Crossref. `search_openalex()` retains PDF candidates; `process_all_papers()` calls Unpaywall and appends OpenAlex candidates. | OA discovery currently uses both services, not OpenAlex alone. Preserve that behavior. |
| `_openalex_pdf_urls()` and `_oa_pdf_locations()` | Flatten candidate URLs; some candidates may be landing pages. Structured location metadata is not carried into the normalized paper record. | Preserve explicit landing pages separately for attachment discovery. Do not repurpose `oa_url` to mean a supplement. |
| `run_search_and_extract.py` | `plan_route()` selects main-content acquisition; `extract_one()` calls `run_download_and_extraction()`. | Supplement discovery must be independent of the main-document route. `provider="openalex"` describes an acquisition route, not the hosting publisher. |
| `download_and_extract.py` | `_download_openalex()` tries candidate PDFs. `_fetch_pdf()` accepts PDF responses; `_run_extraction_pipeline()` handles one content path and one image directory. | Attachments require a separate multi-format downloader and separate output directories. |
| `flows/alime_flow.py` and `libs/monitor/store.py` | Previously handled papers are filtered through paper-level completion/attempt state. | A supplement retry or backfill must not require rerunning successful main-paper mining. |
| `benchmarks/source_data/collect.py` | Uses `requests`, Beautiful Soup and a session with delays/retries. `parse_article_html()` selects absolute HTTP links containing `MOESM` and a Source Data label. | Strong Nature-specific starting point, but it intentionally omits ordinary SI PDFs and most other attachments. |
| `_workbooks_from()` in that benchmark | Keeps direct `.xlsx`/`.xlsm` files and `.xlsx` members of ZIP files; flattens archive member names. | It is a benchmark workbook selector, not a general supplementary downloader. General collection needs streaming, validation and collision handling. |
| `tests/test_source_data_benchmark.py` | Offline tests for the benchmark. | Preserve its contract and scoring behavior while adding acquisition tests separately. |
| `libs/search-paper/download_v2.py`, `check _downloadable.py` | Standalone scripts with fixed CSV paths and PDF-oriented logic. | Integrate with the active root-level pipeline first; do not make these scripts the new shared service. |

Also, the search configuration's `supplementary-materials` work type refers to separately indexed works. It does not enumerate attachments belonging to every article. Attachments should retain a parent-paper relationship rather than become independent papers automatically.

## 2. Scope and operating assumptions

For each selected paper, discover publicly accessible supplementary attachments, download eligible files, and record their relationship to the paper. Initial priority: Nature Communications/Nature Portfolio, followed by the other publishers used by the pipeline and battery literature.

Recommended initial behavior:

- Collection is opt-in; existing commands preserve their current behavior until enabled.
- Within enabled collection, download research SI PDFs, document files, tabular data, and ZIP packages. Record other discovered formats, including movies, with a configurable download policy.
- Keep `supplementary_information`, `supplementary_data`, `source_data`, `supplementary_methods`, `supplementary_media`, and `other_attachment` as distinct roles. Preserve the publisher's original label too.
- Identify peer-review files, reporting summaries and editorial material separately; exclude them from automatic mining and from default downloads.
- Retain ambiguous links for inspection rather than silently treating every downloadable PDF as SI.
- Keep raw files unchanged. Downloading a workbook or archive does not mean it has been parsed into standardized battery measurements.
- Honor the existing paper-selection policy. A collector may accept explicit DOIs for backfill, but the search stage's OA filter is not broadened implicitly.

Article access and attachment access are separate observations. OA metadata is useful for selecting locations, but it does not establish that every supplement is downloadable or carries the same license. Record attachment-specific rights when stated; otherwise record them as unknown. Repository copies may have the manuscript without the publisher's attachments.

## 3. Evidence and limits of the approach

OpenAlex location objects expose `landing_page_url`, `pdf_url`, source, version and licensing information. Use these as article-location metadata, not as a complete attachment inventory ([OpenAlex locations](https://help.openalex.org/data/locations/)).

The benchmark's example DOI, `10.1038/s41467-023-40394-8`, currently exposes a Supplementary Information PDF, a Peer Review File PDF, a description of additional supplementary files, two Supplementary Data ZIP files, and a Source Data XLSX. This confirms that the desired file classes can coexist on one page and require separate classification ([Nature article](https://www.nature.com/articles/s41467-023-40394-8)). This inspection verified page links, not successful binary downloads or general publisher coverage. The paper is a discovery fixture even if its chemistry does not pass the current production search filters.

Structured XML can provide stronger evidence than label matching. JATS defines `<supplementary-material>` and associated linking attributes; an XML adapter can inspect those elements rather than scan all external links ([JATS supplementary material](https://jats.nlm.nih.gov/publishing/tag-library/1.4/element/supplementary-material.html)).

The recommendations below are proposed engineering choices. Exact selectors, endpoint availability and download success for Wiley, Elsevier, ACS and RSC still require representative fixtures and live validation. No universal success rate is claimed.

## 4. Proposed architecture

Keep reusable code in an importable package, provisionally `libs/supplementary/`, rather than importing application logic from the benchmark or the hyphenated `search-paper` directory.

```text
Selected paper: DOI + structured article locations
                  |
        Resolve article/repository pages
                  |
       Publisher adapter + generic fallback
                  |
     Candidates + labels + discovery evidence
                  |
      Classify / deduplicate / apply policy
                  |
       Stream / validate / checksum / save
                  |
        Per-paper acquisition manifest
                  |
       Optional later extraction by format
```

Proposed modules:

| Module | Responsibility |
| --- | --- |
| `models.py` | Paper context, locations, candidate assets, attempt results, manifest version. |
| `resolve.py` | Choose article pages, resolve DOI redirects, retain location provenance and document versions. |
| `discover.py` | Adapter dispatch, bounded fallback traversal, URL normalization, candidate reconciliation. |
| `adapters/` | Pure HTML/XML parsing functions for each supported publisher and a conservative generic parser. |
| `download.py` | Shared session, throttling, retries, streamed transfer, content validation, atomic writes. |
| `manifest.py` | Persistent asset state, attempts, checksums, aliases, resume and rediscovery rules. |
| `service.py` | Coordinate collection for one paper; return an additive summary to callers. |
| `__main__.py` | Standalone discovery/download/backfill commands. |

Parser functions should accept supplied HTML/XML plus its final base URL and return candidates without performing network calls. Keep transport separate so tests can use small fixtures.

## 5. Preserve article locations during search

Add optional structured fields to normalized paper metadata:

- Canonical DOI and OpenAlex work ID, when available.
- Publisher landing page from the primary location, even if the best downloadable manuscript is in a repository.
- Ordered locations with `landing_page_url`, `pdf_url`, source/host, OA indicator, version and license.
- Equivalent Unpaywall landing-page metadata when returned by the existing lookup.

Keep existing `oa_url` and `oa_urls` intact for compatibility. Store nested locations as JSON in a clearly named CSV column, or in a linked JSON sidecar with a stable identifier; prefer one JSON column initially to keep CSV rows portable. Test round trips and tolerate absent fields in old CSV files. Avoid an additional metadata API call when the current search response already contains the required information.

For legacy rows or explicit DOI input, resolve `https://doi.org/<doi>` and optionally enrich missing locations once, with caching. Validate article identity using page DOI metadata or an adapter-specific identifier before attributing attachments. A conflicting DOI must stop automatic attribution. If identity cannot be established, record that uncertainty.

Preserve repository/publication versions. Do not silently join supplements from a preprint to a version-of-record manuscript as though their experimental details necessarily match.

## 6. Discovery procedure and publisher adapters

For each paper:

1. Inspect available structured XML or cached article HTML first.
2. Fetch the canonical publisher page, resolving redirects. Then consider relevant repository landing pages if discovery was incomplete or the publisher could not be accessed.
3. Select an adapter by the actual page host and document structure. DOI prefix is a hint only.
4. Inspect attachment sections, anchor text, accessible labels, nearby captions, metadata and publisher file links.
5. Follow explicit supplementary index pages or linked dataset records within a bounded traversal. Default: at most two link levels and five discovery pages per paper, configurable; mark truncation when a limit is reached.
6. Normalize relative and protocol-relative links against the final page URL, respecting a valid HTML base URL where appropriate. Remove fragments, preserve meaningful query parameters, and retain original URLs as evidence.
7. Merge repeated candidates while retaining all labels, discovery pages and alternate URLs. Reconcile identical downloaded content by checksum within the paper.

Recognize phrases including “Supplementary Information,” “Supporting Information,” “Electronic Supplementary Information,” “Electronic Supplementary Material,” “Supplemental Material,” “Supplementary Data,” “Additional file,” and “Source Data.” Prefer explicit sections and publisher metadata over a global substring search. An in-text reference to “Supplementary Fig. S1” is evidence of a citation, not necessarily a downloadable file.

| Adapter / sequence | Proposed discovery strategy | Validation needed |
| --- | --- | --- |
| Nature Portfolio — first | Extend the benchmark's label/tracking-attribute approach to all attachment roles; use `MOESM` as corroborating evidence. Support relative links and current/legacy media hosts. | Main SI, multiple ZIPs, Source Data, peer review, PDF-only accepted pages, missing attachments. |
| Springer/BMC — next | Inspect supplementary sections and JATS supplementary elements when XML is already available. Keep Nature and Springer page parsers distinct. | Relative XML asset references, multiple “Additional file” entries, current and older layouts. |
| Wiley — next | Parse Supporting Information sections and explicitly advertised attachment URLs. Use existing authorized structured content only if it exposes attachments. | Do not assume the main-PDF TDM endpoint also serves SI. Distinguish blocking from absence. |
| Elsevier — next | Inspect supplementary attachment sections, embedded structured metadata, and available article XML. Resolve document-local references only through verified publisher mechanisms. | Some XML is metadata-only; attachment locators may need additional resolution. Do not invent URLs from sequence numbers. |
| ACS — extension | Inspect SI links and explicitly linked Figshare records; use a public API where a verified record ID is available. | Verify the parent article relationship and enumerate record files. An unrelated title match is insufficient. |
| RSC — extension | Follow ESI/supplementary links and any linked supplement index; collect individual assets. | Cover older index pages as well as current article layouts; do not assume a DOI always yields a predictable filename. |
| Generic fallback | Collect high-confidence attachments from explicit supplementary sections and structured links. | Unknown layouts remain unsupported or uncertain rather than being reported as definitively empty. |

Figshare exposes public article/file endpoints, making an API adapter a reasonable option for explicitly linked deposits ([Figshare API](https://docs.figshare.com/v2/)). RSC describes supplementary information as potentially including multiple formats, so PDF-only discovery would be unnecessarily restrictive ([RSC author guidance](https://www.rsc.org/publishing/publish-with-us/publish-a-journal-article/digital-discovery)).

Do not generate possible `_MOESM1`, `_MOESM2`, `mmc1`, or `_si_001` filenames and probe them indiscriminately. Patterns help interpret links actually found; they do not prove an attachment exists or belongs to the article.

Use static HTML/XML first. Add an optional Playwright adapter only if fixtures demonstrate an essential JavaScript-rendered page and normal permitted browser rendering resolves it. A browser is not a general solution to access restrictions. Initial blocked pages should receive a clear status; bypassing authentication or challenges is outside this feature.

## 7. Download validation and resource controls

Use a dedicated downloader rather than extending `_fetch_pdf()` into a generic function and risking changes to main-paper behavior. Requests supports streamed response bodies and session reuse ([Requests advanced usage](https://requests.readthedocs.io/en/latest/user/advanced/)).

Proposed starting limits, to tune against the pilot corpus:

| Setting | Initial proposal |
| --- | --- |
| Request concurrency | One request at a time per host, coordinated across flow workers. |
| Minimum interval | Two seconds per host, adjusted for publisher requirements. |
| Retry budget | Three total attempts for transient network failures, HTTP 429 and appropriate 5xx responses; exponential backoff with jitter and `Retry-After`. |
| Timeouts | Separate connect/read timeouts plus a bounded total transfer duration. |
| Transfer limits | 100 MiB per asset, 500 MiB per paper, 50 assets per paper; configurable. |
| Archive handling | Preserve ZIP intact by default; no automatic expansion in the first milestone. |

Implementation requirements:

- Stream to a temporary `.part` file; publish the final filename only after validation. Close responses on every path.
- Use a descriptive user agent and follow applicable publisher download guidance and crawl restrictions. Treat 401/403/challenge pages as access outcomes, not an invitation to retry indefinitely.
- Identify formats from response headers, filename hints and actual bytes. Reject HTML error/login pages even when the filename ends in `.pdf` or the server advertises a PDF content type.
- Check PDF signatures and basic readability; distinguish OOXML workbooks/documents from ordinary ZIPs; validate expected container members without extracting them. CSV/TXT validation needs bounded text decoding and HTML rejection rather than a binary signature alone.
- Enforce byte limits while streaming even if `Content-Length` is absent or wrong. Record a limit outcome instead of claiming successful acquisition.
- Sanitize names from both URL paths and `Content-Disposition`; retain the original name in metadata. Prevent absolute paths, traversal and filename collisions.
- Record SHA-256 and byte size. Existing files count as reusable only when their manifest and validation agree; a path's existence alone is insufficient.
- Follow only HTTP(S) URLs and validate redirect destinations. Do not forward publisher/API credentials to attachment CDNs or unrelated hosts. Reject local/private network destinations for automatically discovered links.
- Preserve signed download URLs for fetching; avoid stripping their query strings for deduplication. Redact sensitive parameters from ordinary logs and use stable publisher IDs/checksums when available.
- Record known attachment license and the provenance of that statement; do not infer a license from the parent paper alone.

If ZIP expansion is later enabled, add member-count, expanded-byte and compression-ratio limits, reject unsafe paths and links, avoid recursive archive expansion by default, and record each child's archive/member provenance. The benchmark's basename flattening must not become the general archive implementation.

## 8. Storage, identity and manifest

Use a provider-independent, configurable root so changing the main-paper acquisition route does not create duplicate attachment collections:

```text
data/supplementary/<safe-doi-slug>--<short-doi-hash>/
    manifest.json
    assets/
        <asset-id>__supplementary-information.pdf
        <asset-id>__source-data.xlsx
        <asset-id>__supplementary-data.zip
    derived/                         # reserved for later extraction
```

The DOI hash avoids collisions introduced by filename sanitization. Use the normalized DOI as the logical paper key, not the directory name. Give each asset a persistent ID on first discovery; preserve it across URL refreshes using verified publisher identifiers, URL aliases and content checksums. Never use discovery order as the sole identity.

The versioned manifest should contain:

| Level | Required information |
| --- | --- |
| Paper | DOI, title when known, structured locations, requested collection policy, schema version. |
| Discovery | Pages attempted, final URLs, fetch times, parser/adapter versions, page fingerprints, per-page outcomes, traversal limits reached. |
| Asset | Stable ID, role, publisher label/description, original filename, discovery evidence, candidate and final URLs, attachment identifier where available. |
| Download | Local relative path, declared and detected format, bytes, SHA-256, HTTP status, ETag/Last-Modified when supplied, validation result. |
| State | Current status, attempts with timestamps and concise errors, retry eligibility, next permitted attempt, skip reason. |
| Relationships | Parent DOI, manuscript/location version, URL aliases, optional parent archive/member, license and license source. |

Use atomic manifest updates and a per-paper lock so overlapping backfill and scheduled runs cannot corrupt state. Preserve prior successful assets if later discovery fails or publisher links disappear; record historical changes rather than deleting files automatically.

Separate discovery state from download state. For example:

- Discovery: `complete`, `partial`, `none_found`, `blocked`, `failed`, `unsupported_layout`, `not_attempted`.
- Asset: `discovered`, `downloaded`, `skipped_policy`, `too_large`, `blocked`, `not_found`, `failed`, `invalid_content`.

`none_found` means no candidates were found on the successfully inspected supported pages. It does not prove the article has no supplementary material anywhere. `complete` means the planned discovery scope was inspected; it does not mean every discovered attachment was downloaded. Report totals for discovered, eligible, downloaded, skipped and failed assets separately.

Initially the manifest is the authoritative attachment state. Add summary paths/counts and issues to orchestration outputs; avoid a database migration unless querying attachment state across the corpus warrants it. If a database index is later added, it should index the manifest rather than create competing sources of truth.

## 9. Integration and backfill

Proposed controls, not currently implemented:

- `--supplementary off|discover|download`, default `off`.
- A format/role policy and resource limits in configuration.
- Standalone `python -m libs.supplementary` commands accepting DOI lists or existing search CSVs, with discovery-only, retry-failed, and refresh-discovery modes.

The acquisition service should accept DOI and location metadata, not require a successfully downloaded main PDF. Run it independently of main-document failures or extraction-route skips when collection is enabled for a selected paper. For normal successful routes, it can run before the existing download/extraction call so attachments survive subsequent LLM or figure-processing failures.

Concrete call-site plan:

1. Extend search output with optional article-location metadata, preserving old fields and readers.
2. Add the service and standalone command; demonstrate acquisition without importing model-heavy extraction modules.
3. Add optional collection to `run_download_and_extraction()` for direct DOI calls. Keep the existing main-paper result status; attach a supplementary summary separately.
4. Pass paper context and options through `run_search_and_extract.extract_one()`. For a skipped main-paper route, call the same service explicitly before returning. Ensure successful routes do not invoke it twice.
5. Wire the same options through Prefect and preserve the supplementary summary in task results. Do not allow supplementary exceptions to escape as a main-extraction failure; report a separate issue and retain retryable state.
6. Add a separate backfill selection over supplied CSVs/DOIs, and later stored papers if useful. Do not pass these requests through the existing `Store.is_done()` / `filter_new()` gate.

For scheduled runs, either supply a separate bounded supplement retry queue or run the standalone backfill command alongside the main flow. Keep its retry budget independent: an extracted paper remains extracted if one supplementary URL returns 503.

Resume rules:

- Skip validated downloaded assets on rerun; retry only eligible missing/failed assets.
- Rediscovery refreshes expired attachment URLs before a new download attempt when appropriate.
- Treat “no candidates found” as a dated observation. Permit explicit refresh and a configurable interval, especially for newly accepted papers.
- On a changed asset, preserve the previous content and record a new revision/checksum.
- Backfill must not redownload the main manuscript, invoke LLMs, reset paper status, or overwrite scientific extraction outputs.

After the shared collector stabilizes, the benchmark may consume only manifest assets classified as `source_data`. Preserve its `Article` interface and existing benchmark statuses. Do not import benchmark scoring or workbook-parsing dependencies into production acquisition.

## 10. Later integration with standardized data extraction

The first milestone ends at validated raw assets and provenance. Supplementary mining is a distinct follow-up because extra files introduce new document boundaries, labels and data sources.

For supplementary PDFs:

1. Create a document context containing parent DOI, asset ID, role, version and local path.
2. Reuse PDF preparation/extraction components with a dedicated directory per asset. Do not send multiple files to the current same-DOI output directory.
3. Audit caption parsing and figure selection for `Fig. S1`, `Figure S1`, `Supplementary Fig. 1`, and supplementary table labels. Preserve original labels even when an internal numeric index is needed.
4. Include document identity in figure/table/record keys. Main Figure 1 and supplementary Figure S1 must remain distinct.
5. Extend provenance in text/table records and figure/KG outputs with document role, asset ID, page or original label, and input checksum. Existing table/text records already carry a `source` object; audit figure and KG paths separately before changing schemas.
6. Extract per document, then reconcile measurements using existing normalization. Retain conflicting or duplicate observations with evidence rather than silently overriding the main paper.
7. Add cross-document methods/context retrieval deliberately, with citations to the originating asset. Do not concatenate all documents without boundaries or assume every supplement describes the same cell configuration.

For non-PDF assets, plan format-specific readers later: XLSX/CSV/TXT for numeric data; DOCX if it occurs often enough; archive members only after safe expansion. Download unsupported scientific formats without claiming they were mined. Do not execute macros or scripts embedded in attachments.

Source Data can provide original numerical values, but it is also benchmark ground truth. Preserve an evaluation mode that excludes those values from digitization inputs when measuring figure-recovery accuracy; otherwise the evaluation would leak its answers into the extractor. Expanding benchmark coverage to supplementary figures requires an explicit separate evaluation change.

## 11. Implementation sequence and completion gates

| Phase | Deliverable | Completion gate |
| --- | --- | --- |
| A: Fixtures and metadata | Small manually inspected corpus; explicit location schema; parent DOI checks. | Legacy CSVs still work; new metadata survives round trips; fixture inventory is documented. |
| B: Nature collector | Importable service, Nature adapter, downloader, manifest and standalone CLI. | Discovers intended SI/Source Data roles on fixtures; excludes peer review by default; validates PDF/XLSX/ZIP downloads; reruns are idempotent. |
| C: Pipeline and backfill | Optional collection in direct/search/Prefect paths, independent retry/backfill and additive reporting. | Main-paper failure and supplement failure are independently observable; an already-extracted DOI can be backfilled without extraction. |
| D: Publisher coverage | Springer/BMC, Wiley, Elsevier; then ACS/RSC according to actual corpus frequency. | Each advertised adapter has reviewed positive, negative and failure fixtures plus a small opt-in live check. |
| E: Supplementary mining | PDF document contexts, supplementary labels, provenance and controlled merging; other formats separately. | No output collisions; standardized results identify their exact source; existing benchmark ground truth remains isolated. |

Recommended implementation boundary for the first release: A–C. Broader publisher coverage should be reported adapter by adapter, rather than claiming universal support after the Nature implementation succeeds.

## 12. Verification plan

Acquisition changes need tests because failures can silently substitute HTML for data, misattribute assets or corrupt resumable state. Use offline fixture and mocked-transport tests in routine CI; live publisher checks should be explicit and small.

**Discovery and attribution**

- Nature page containing SI PDF, description PDF, peer-review PDF, ZIPs and Source Data XLSX.
- Multiple attachments, repeated links, relative links, alternate media hosts, encoded filenames, query-string downloads and intermediary index pages.
- Explicit SI section with no files versus unsupported layout versus blocked/JavaScript-only response.
- Main-PDF links, references to other papers' supplements, navigation links and unrelated datasets excluded.
- DOI mismatch, missing identity evidence, repository-only manuscript and version mismatch.
- JATS supplementary links and publisher-specific fixtures as adapters are added.

**Transfer and state**

- HTML returned with HTTP 200 and a misleading PDF name/content type; truncated PDF; corrupt ZIP; valid OOXML files.
- Redirects, missing `Content-Length`, size-limit interruption, invalid filename, identical basenames and duplicate bytes under different URLs.
- 429 with `Retry-After`, transient 5xx, terminal 404, blocked response, disconnect mid-transfer and retry exhaustion.
- Partial files never appear as successful assets; reruns reuse good files and retry only eligible failures.
- Manifest write interruption and concurrent runs do not lose successful asset state.
- When archive expansion is introduced: traversal, links, collisions, oversized expansion and nested archives.

**Integration and regression**

- Feature disabled produces existing main-paper behavior and no supplementary HTTP calls.
- Main succeeds/SI fails, main fails/SI succeeds, both succeed, and partial SI download outcomes remain distinguishable.
- Main-route skip still permits enabled discovery for an already-selected paper.
- CSV-only backfill of completed DOIs does not call main extraction or change paper completion status.
- No new required imports of workbook, browser or LLM packages for the basic collector.
- Existing route, download, flow and source-data benchmark tests continue to pass.

Begin with roughly 10–20 manually labeled Nature pages spanning publication dates and asset combinations. For each new publisher, add several representative positives plus absence/error cases. Report discovery precision/recall against the manually enumerated eligible links, download success among eligible discovered assets, bytes transferred, and failure categories. Keep access-blocked papers in the report rather than silently excluding them. All deterministic fixtures must pass before rollout; live yield is evidence to report, not a success percentage to invent in advance.

## 13. Files expected to change during implementation

| File / area | Planned change |
| --- | --- |
| `libs/supplementary/` — new | Collector package, adapters, manifest and CLI. |
| `libs/search-paper/oa_pipeline.py` | Preserve explicit structured article locations from already-fetched metadata. |
| `libs/search-paper/config.py` | Optional collection policy and limits; no implicit activation. |
| `run_search_and_extract.py` | Forward context/options and return supplementary summaries, including on main-route skips. |
| `download_and_extract.py` | Optional acquisition call for direct DOI usage; keep main-paper extraction status independent. |
| `flows/alime_flow.py` | Option propagation, supplementary reporting, separately scheduled retry/backfill selection. |
| `libs/monitor/store.py` | Only if an indexed supplementary summary becomes necessary; not required for manifest-first collection. |
| `benchmarks/source_data/collect.py` | Optional later reuse of shared discovery/downloading with its Source Data-only contract intact. |
| `tests/test_supplementary_*.py`, `tests/fixtures/supplementary/` — new | Focused discovery, download, state and orchestration tests. |
| Existing route/download/flow/benchmark tests | Regression coverage for opt-in behavior and independent outcomes. |
| `.gitignore` | Ignore raw attachment payloads, temporary transfers and caches where not already covered; retain compact test fixtures. |
| Search README and collection documentation | Explain commands, states, supported adapters, limitations and backfill behavior. |

No new runtime dependency is expected for static discovery and downloads. Browser support, extra scientific-file parsers and supplementary mining dependencies should be introduced only in their respective later milestones.

At the conclusion of the original planning task, only this document had been
added. The subsequent implementation is documented in the collection guide;
the proposal above remains the reference for later milestones.
