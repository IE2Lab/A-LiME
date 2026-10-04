# Supplementary acquisition validation — 2026-10-04

The first release was checked against ten Nature Communications papers already
referenced by this repository's Source Data benchmark. This is a small,
convenience sample, not a representative publisher-wide benchmark.

Article pages were fetched with the production transport and collector. The
displayed attachment labels were inspected separately, including peer-review
and movie files; inline references with URL fragments were deduplicated.
Nine articles' actual attachment sections are retained as small offline
fixtures under `tests/fixtures/supplementary/nature_live/`. The original 2023
example has a reduced synthetic fixture and was also checked live.

| DOI / article | Attachments found | Eligible under default policy | Excluded |
| --- | ---: | ---: | --- |
| [10.1038/s41467-023-40394-8](https://www.nature.com/articles/s41467-023-40394-8) | 6 | 5 | Peer review |
| [10.1038/s41467-026-72848-0](https://www.nature.com/articles/s41467-026-72848-0) | 8 | 3 | Peer review, four movies |
| [10.1038/s41467-026-76505-4](https://www.nature.com/articles/s41467-026-76505-4) | 5 | 4 | Peer review |
| [10.1038/s41467-026-74051-7](https://www.nature.com/articles/s41467-026-74051-7) | 5 | 4 | Peer review |
| [10.1038/s41467-026-74049-1](https://www.nature.com/articles/s41467-026-74049-1) | 6 | 5 | Peer review |
| [10.1038/s41467-026-77650-6](https://www.nature.com/articles/s41467-026-77650-6) | 5 | 4 | Peer review |
| [10.1038/s41467-026-76953-y](https://www.nature.com/articles/s41467-026-76953-y) | 5 | 4 | Peer review |
| [10.1038/s41467-026-72634-y](https://www.nature.com/articles/s41467-026-72634-y) | 5 | 4 | Peer review |
| [10.1038/s41467-026-72839-1](https://www.nature.com/articles/s41467-026-72839-1) | 3 | 2 | Peer review |
| [10.1038/s41467-026-77095-x](https://www.nature.com/articles/s41467-026-77095-x) | 6 | 5 | Peer review |
| **Total** | **54** | **40** | **14 excluded** |

All ten discoveries completed; no page was silently removed as blocked. The
collector matched all 40 manually reviewed eligible links, with no extra
eligible links on these pages (sample precision and recall: 40/40). This says
nothing about other journals, older page layouts, or files omitted from the
publisher's attachment sections.

For `10.1038/s41467-023-40394-8`, actual binary transfer was verified for all
five eligible files: two PDFs, two ZIPs, and one XLSX, totaling 48,844,276 bytes.
An initial 20 MiB per-file smoke-test cap rejected the workbook as `too_large`;
raising the bounded cap and using `--retry-failed` acquired the workbook while
reusing the four completed files. Final binary-download success for that paper:
5/5. The other nine papers were discovery-only; their download yield is unknown.

Raw smoke-test data were saved under `/private/tmp/alime-supplementary-smoke`
and pilot pages under `/private/tmp/alime-supplementary-pilot`, outside tracked
project data. These temporary files may be removed by the operating system;
the small reviewed HTML fixtures and this report are the durable evidence.

The final combined verification run reported **223 passed, 4 failed**. It covered
the new acquisition and integration tests, existing route/download/Prefect
tests, the Source Data benchmark, and the search pipeline. All new tests passed;
the 57 acquisition-only tests also run without loading extraction models.

```bash
.venv/bin/python -m pytest \
  tests/test_supplementary.py tests/test_supplementary_integration.py \
  tests/test_plan_route.py tests/test_download_and_extract.py \
  tests/test_alime_flow.py tests/test_source_data_benchmark.py \
  libs/search-paper/test_oa_pipeline.py -q
```

The existing broader extraction/search regression suite has four pre-existing
failures. All four were reproduced against untouched `HEAD` versions copied to
a temporary directory:

- `test_elsevier_handles_failed_image_download`: expects captions for failed images.
- `test_vlm_filter_skips_non_plot_images`: expects two filter messages but receives one.
- `test_unsupported_provider_error`: expects unsupported-provider output before the existing API-key check.
- `test_openalex_search_normalizes_results`: assumes backfill year filtering while the configured mode is incremental.

Those unrelated behaviors were not changed as part of supplementary acquisition.

## Publisher expansion — 2026-10-04

The new publisher routes were verified separately from the original Nature
pilot. **150 tests passed** across acquisition, publisher adapters, pipeline
integration and the existing Source Data benchmark:

```bash
.venv/bin/python -m pytest \
  tests/test_supplementary.py tests/test_supplementary_publishers.py \
  tests/test_supplementary_integration.py tests/test_source_data_benchmark.py -q
```

Of these, 93 acquisition/publisher tests run without extraction-model imports.
The integration run needed access to the existing Stanza cache outside the
workspace; it passed after that sandbox permission was granted. The broader
extraction/search suite described above was not rerun for this expansion.

Tests cover the six reported ACS DOI inputs through mocked exact-parent Figshare
records, Wiley HTML fallback, wrong-parent rejection, embargoes, malformed API
responses, bounded pagination, stable asset IDs, alternate download URLs,
extensionless attachment endpoints, scoped API credentials on redirects, and
robots availability versus actual file denial. The publisher HTML examples are
synthetic fixtures, not evidence of live access or complete publisher coverage.
`tests/fixtures/supplementary/elsevier_live/esci_100644.xml` retains a small
metadata excerpt from actual cached XML, including main figures that must be
excluded and one SI DOCX attachment.

### Live download results

The production CLI was run into `/private/tmp/alime-si-publishers-check` with
normal format validation and bounded transfers. None of the production
collection manifests or extraction records were changed by these checks.

| DOI | Result | Validated bytes |
| --- | --- | ---: |
| `10.1021/acsapm.6c02177` | Figshare SI PDF downloaded | 1,033,734 |
| `10.1021/acscentsci.6c01164` | Figshare SI PDF downloaded | 5,790,275 |
| `10.1021/acsnano.6c08168` | Figshare SI PDF downloaded | 548,696 |
| `10.1021/acsomega.6c06179` | Figshare SI PDF downloaded | 3,028,182 |
| `10.1021/acsenergylett.6c02291` | No Figshare search results; publisher HTTP 403 | — |
| `10.1021/acselectrochem.6c00171` | No Figshare search results; publisher HTTP 403 | — |
| `10.1002/aenm.71566` | No Figshare search results; publisher HTTP 403 | — |
| `10.1016/j.esci.2026.100644` | Cached XML identified SI; Elsevier object API downloaded DOCX | 7,384,345 |

Thus four of the six reported ACS cases now downloaded successfully in this
sample. Both parent-DOI and DOI-text Figshare searches returned no results for
the two remaining ACS examples and the sampled Wiley example. Those papers
remain blocked; an empty repository result does not establish absence of SI.
The Elsevier transfer used the configured API key and an EID advertised in
cached XML, not a guessed filename. The META discovery endpoint is tested with
fixtures; it was not needed for this live cached-XML example. No live success
claim is made here for Wiley, Springer/BMC, RSC, MDPI, IOP or PNAS.

The first Figshare transfer exposed a transport issue: the redirected S3 host
returned HTTP 403 for `/robots.txt` while the attachment itself was public.
The downloader now treats an unavailable robots file in accordance with
[RFC 9309 section 2.3.1.3](https://www.rfc-editor.org/rfc/rfc9309.html#section-2.3.1.3).
Explicit robots restrictions, server/network errors, rate limits and actual
attachment 401/403 responses remain enforced. Successful PDFs were checked for
readability and the DOCX for ZIP/OOXML integrity. Temporary downloads are not
tracked and may be cleaned by the operating system.

## SI PDF extraction integration — 2026-10-04

The user requested SI extraction under the main paper DOI and explicitly chose
to enable it by default. `run_search_and_extract.py`, the DOI command line in
`download_and_extract.py`, and `flows/alime_flow.py` now select
`--supplementary extract` by default. Acquisition-only and disabled modes remain
available. Programmatic helpers and local-PDF commands retain their prior defaults.

The affected regression run passed **349 tests**:

```bash
.venv/bin/python -m pytest \
  tests/test_supplementary.py tests/test_supplementary_publishers.py \
  tests/test_supplementary_extraction.py tests/test_supplementary_integration.py \
  tests/test_pdf_figures.py tests/test_tables.py tests/test_kg_builder.py \
  tests/test_kg_corpus.py tests/test_alime_flow.py \
  tests/test_source_data_benchmark.py tests/test_plan_route.py -q
```

A subsequent run including two additional SI edge cases and direct extraction
regressions passed **60 tests**, with the three previously documented unrelated
direct-extraction failures deselected:

```bash
.venv/bin/python -m pytest \
  tests/test_supplementary_extraction.py tests/test_download_and_extract.py \
  -k 'not test_elsevier_handles_failed_image_download and not test_vlm_filter_skips_non_plot_images and not test_unsupported_provider_error' -q
```

The runs overlap in SI tests; their counts should not be summed as unique tests.
They verify separate document directories, parent-DOI checks, input/output
checksum validation, reuse and invalidation when bytes or settings change,
per-file failure isolation, explicit unsupported formats, main-result preservation,
SI success when the main paper has no target figures, and opt-out/default CLI
behavior. A synthetic multi-page PDF verifies that Figure 1 and Figure S1 stay
distinct and that Supplementary Fig. 2 retains its original label. Supplementary
table labels are covered too. Graph tests combine one main document with two SI
documents containing repeated labels and text-row indices: they retain one paper
node, three figure nodes and six distinct measurement nodes with SI provenance.

Scientific model calls are mocked in these integration tests. No paid/live
end-to-end SI mining run was performed, so these checks establish integration
and identity behavior, not extraction accuracy on a literature corpus. Extraction
currently supports PDFs only; other downloaded formats are explicitly reported
as unsupported for mining. Cross-document scientific context reconciliation is
not implemented. Existing benchmark Source Data handling remains separate.

## Acquisition order, DOCX and SI context — 2026-10-04

This update supersedes the PDF-only and no-cross-document-context limitations
in the preceding historical entry. SI acquisition and a bounded context prepass
now run after main acquisition/preparation and before main mining. Full extraction
then runs main → SI, followed by one combined knowledge graph. Main and SI keep
the parent DOI and separate document/measurement identities.

The reported DOI `10.1038/s44456-026-00017-1` has a downloaded DOCX attachment
(`44456_2026_17_MOESM1_ESM.docx`, 197,803 bytes), which the earlier PDF-only path
correctly classified as unsupported. The new DOCX reader was checked offline on
that actual attachment: it recovered two embedded figures, Figure S1 and Figure
S2, with captions and no preparation diagnostics. There are no Word tables in
that attachment. Figure S2's caption includes the reported 50 mA g−1 current
condition and room temperature. This verifies parsing, not successful scientific
model extraction or assignment of that condition to every main-paper cell.

New deterministic tests cover:

- Main download → SI download/context → main extraction → SI extraction ordering.
- DOCX split text runs, table cells, embedded raster figures and parent identity.
- Quoted facts, rejected fabricated subjects/values, and unscoped evidence.
- Chemical alias lookup, nonfatal lookup failure and supplementary source evidence.
- Sample-specific conditions/N/P ratio, preservation of explicit main values,
  and conflicting SI values remaining unresolved.
- Component and solution densities changing mole fractions without modifying a
  shared lookup; sample-specific solution densities remain distinct in caching.
- Temperature-specific density matching, including Kelvin conversion and rejection
  of missing or varying temperatures.
- Alias/density enrichment of the older experimental miner's parallel-list schema.
- SI structure provenance and PDF scheme-page images with distinct figure IDs.
- Context fact provenance in the parent DOI graph, byte revalidation, corrupted
  cache recovery, and downstream invalidation when a partial scan gains facts.

The broader affected regression run passed **608 tests**, with three previously
known direct-extraction failures deselected. One additional test failed because
its pre-existing XML fixture is absent:
`tests/fixtures/supplementary/elsevier_live/esci_100644.xml`
(`test_real_cached_elsevier_attachment_metadata`). It did not reach publisher
parser code. No substitute fixture was fabricated.

```bash
.venv/bin/python -m pytest \
  tests/test_supplementary.py tests/test_supplementary_publishers.py \
  tests/test_supplementary_context.py tests/test_supplementary_extraction.py \
  tests/test_supplementary_integration.py tests/test_unit_conversion.py \
  tests/test_structure.py tests/test_cell_design.py tests/test_pdf_figures.py \
  tests/test_tables.py tests/test_kg_builder.py tests/test_kg_corpus.py \
  tests/test_alime_flow.py tests/test_source_data_benchmark.py \
  tests/test_plan_route.py tests/test_download_and_extract.py \
  -k 'not test_elsevier_handles_failed_image_download and not test_vlm_filter_skips_non_plot_images and not test_unsupported_provider_error' -q
```

After the final cache/provenance changes and an additional retry test, the focused
context/extraction/graph run passed **57 tests** (overlapping the broader run):

```bash
.venv/bin/python -m pytest tests/test_supplementary_context.py \
  tests/test_supplementary_extraction.py tests/test_kg_builder.py \
  tests/test_kg_corpus.py -q
```

Scientific model calls in these tests were mocked; no live end-to-end model
accuracy claim is made. The prepass relies on readable PDF text or DOCX text and
uses conservative matching. Scanned text, unsupported embedded images, unknown
sample scope and conflicting evidence can still leave metadata unresolved.
Full table/prose measurement mining requires `--sources all`; the context prepass
reads supporting table/prose passages even when only figures are selected.
