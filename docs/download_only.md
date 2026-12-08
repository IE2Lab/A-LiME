# Download papers without extracting

`download_pdf.py` fetches a manuscript without running any extraction:

```bash
uv run python download_pdf.py --doi 10.1002/adma.202515906 --output-dir downloads
```

It saves the manuscript under `downloads/<DOI with / replaced by _>/` and
prints the path and the route that supplied it. Elsevier and Springer TDM
return XML; Wiley TDM and open-access copies return PDF. The download is
recorded in the [paper registry](paper_registry.md) with status `downloaded`.

| Option | Meaning |
|---|---|
| `--provider` | Force `elsevier`, `springer`, `wiley` or `openalex` |
| `--oa-url` | An open-access PDF URL to try; repeat for several |
| `--output-dir` | Where to save |

## Supported publishers

| Publisher | Format | Figures from | Key |
|---|---|---|---|
| Elsevier (ScienceDirect) | XML (Elsevier DTD) | Image API | `ELSEVIER_API_KEY` |
| Springer Nature (Nature, BMC, …) | JATS XML | `<graphic>` tags in the XML | `SPRINGER_API_KEY` |
| Wiley | PDF | Extracted from the PDF | `TDM_API_KEY` |
| Any other publisher | Open-access PDF | Extracted from the PDF | — |

## Acquisition order

The same policy is used by `download_and_extract.py`,
`run_search_and_extract.py`, `flows/alime_flow.py`, the MCP server and
`download_pdf.py`:

1. **Publisher TDM.** The publisher is detected from the DOI prefix. If its
   key is configured, the TDM API is tried. An Elsevier answer with metadata
   only and no full text counts as a failure.
2. **Known open-access links.** Links already known from search results, or
   given with `--oa-url`, are tried next.
3. **OpenAlex lookup.** The DOI is looked up in OpenAlex and each listed
   open-access PDF copy is tried in turn. `OPENALEX_API_KEY` raises the quota.
4. **Landing pages.** For locations OpenAlex marks as open access, the landing
   page is read for a `citation_pdf_url` link, subject to `robots.txt`.

If no route works, the run reports a failure. SI acquisition can still go
ahead on its own.

A paper obtained through the open-access route is written to
`openalex_LMB_image/` (figures and JSON) and `openalex_LMB_pdf/` (PDF), and
both the JSON and the run database record the provider `openalex`.
