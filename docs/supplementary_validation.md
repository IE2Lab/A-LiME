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
