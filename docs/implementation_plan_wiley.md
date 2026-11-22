# Expand A-LiME to Wiley & Springer Nature Journals

Currently the entire pipeline — download, XML parsing, figure extraction, preprocessing — is hardcoded for Elsevier. This plan adds first-class support for **Wiley** and **Springer Nature** while keeping the downstream LLM mining stages (CaptionMiner → ResultMiner → ExperimentalMiner → Merge → graph digitization) completely unchanged.

## Key Differences Between Providers

| Aspect | Elsevier | Wiley | Springer Nature |
|---|---|---|---|
| **Content format** | XML (Elsevier DTD via `ce:` namespace) | **PDF only** (via TDM API) | XML (JATS via TDM API) |
| **Figure access** | Dedicated image API per `ref` | Embedded in PDF — no separate API | Embedded in XML as `<graphic>` tags or supplementary links |
| **Search API** | Scopus search → DOI list | N/A (DOIs needed upfront) | `springernature_api_client` search → DOI list |
| **Existing reader** | `ElsevierXmlReader` | None | `GeneralXmlReader` (already exists but unused in pipeline) |
| **API keys** | `ELSEVIER_API_KEY` | `TDM_API_KEY` | `SPRINGER_API_KEY` |

> **Important**
>
> **Wiley only provides PDFs** — there is no structured XML or separate image API. This means figure extraction for Wiley papers requires PDF-based figure/caption extraction (e.g., via `pdfminer` + heuristic parsing or an LLM-assisted approach), which is inherently less reliable than the XML-based pipelines for Elsevier and Springer.

## Open Questions

> **Important**
>
> **Q1: Wiley figure extraction strategy** — Since Wiley only provides PDFs, how should we extract figures?
>
> - **Option A**: Use `pdfminer.six` to extract embedded images from the PDF, then use an LLM to match captions to figures. This is partially automated but may miss figures or produce low-quality extractions.
> - **Option B**: Skip figure/graph digitization for Wiley papers entirely and only extract text (via PDF reader). The text-mining pipeline (CaptionMiner, ResultMiner, ExperimentalMiner) can still work from PDF-extracted text.
> - **Option C**: Use PyMuPDF (`fitz`) for higher-fidelity image extraction from PDFs (would require adding a new dependency).
> 
> My recommendation is **Option A** (pdfminer + LLM caption matching) since `pdfminer.six` is already a dependency, with a graceful fallback that still runs text mining even if figure extraction fails. What do you prefer?

> **Important**
>
> **Q2: DOI-based vs. search-based entry point** — The current `download_and_extract.py` takes a single DOI. Should the new multi-publisher entry point:
>
> - **Option A**: Accept a DOI and auto-detect the publisher (recommended — simplest UX change)?
>
> - **Option B**: Accept a DOI + explicit publisher flag?
>
> - **Option C**: Also add search-based workflows (Springer keyword search → DOI list → batch processing)?

> **Important**
>
> **Q3: Output directory structure** — Currently outputs go to `elsevier_LMB_xml/` and `elsevier_LMB_image/`. Should we:
>
> - **Option A**: Use publisher-specific directories (`wiley_LMB_pdf/`, `springer_LMB_xml/`, etc.)?
>
> - **Option B**: Use a single unified directory (`papers_xml/`, `papers_image/`) with provider metadata in the output JSON?

## Proposed Changes

### 1. Provider Detection Utility

#### [NEW] [provider_detect.py](https://github.com/IE2Lab/A-LiME/blob/main/crawling/provider_detect.py)

A utility that takes a DOI and determines the publisher by resolving the DOI prefix or querying CrossRef:

```python
def detect_provider(doi: str) -> str:
    """Returns 'elsevier', 'wiley', or 'springer' based on DOI prefix/resolution."""
```

DOI prefixes are a reliable heuristic:

- `10.1016/` → Elsevier
- `10.1002/`, `10.1111/` → Wiley
- `10.1007/`, `10.1038/` → Springer Nature

Falls back to CrossRef API for ambiguous prefixes.

---

### 2. Wiley Download Module

#### [NEW] [wiley_download.py](https://github.com/IE2Lab/A-LiME/blob/main/crawling/wiley_download.py)

Wraps the existing `wiley_tdm.TDMClient` to download PDFs, then extracts text and figures from the PDF:

- `wiley_pdf_download(api_key, doi, output_dir)` — downloads the PDF via TDM API
- `extract_figures_from_pdf(pdf_path, output_dir)` — uses `pdfminer.six` to extract embedded images
- `extract_captions_from_pdf(pdf_path)` — heuristic extraction of figure captions from PDF text
- `get_wiley_figure_info(pdf_path)` — returns the same `[{label, locator, caption, ...}]` structure as `get_figure_info()`

---

### 3. Springer Nature Download Module

#### [NEW] [springer_download.py](https://github.com/IE2Lab/A-LiME/blob/main/crawling/springer_download.py)

Wraps `springernature_api_client` for XML retrieval:

- `springer_text_download(api_key, doi, output)` — downloads JATS XML via TDM API using `doi:DOI` query
- `springer_image_download(xml_content, doi, output_dir)` — parses `<graphic>` tags from the JATS XML and downloads images via their `xlink:href` URLs
- `get_springer_figure_info(xml_path)` — extracts figure metadata from JATS XML (`<fig>`, `<label>`, `<caption>`, `<graphic>`) into the same structure as Elsevier's `get_figure_info()`

---

### 4. Springer Nature XML Reader

#### [MODIFY] [xml.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/reader/xml.py)

The existing `GeneralXmlReader` class already handles JATS XML (used by Springer Nature). It already parses `<p>`, `<title>`, `<sec>` tags and extracts metadata. **No code changes needed** — we just need to route Springer papers to this reader.

---

### 5. Wiley PDF Reader

#### [MODIFY] [pdf.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/reader/pdf.py)

The existing `CDEPdfReader` already parses PDFs using ChemDataExtractor. **No changes needed** — Wiley papers will use this reader.

---

### 6. Preprocessing Refactoring

#### [MODIFY] [Preprocess.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/Preprocess.py)

Currently hardcoded to:

1. Only use `ElsevierXmlReader` for XML files (line 36)
2. Look for images in `./elsevier_LMB_image/` (line 17)

Changes:

- Accept an optional `provider` parameter to select the correct reader
- Accept an optional `image_base_dir` parameter instead of hardcoding `elsevier_LMB_image`
- For XML: route to `ElsevierXmlReader` or `GeneralXmlReader` based on provider
- For PDF: continue using `CDEPdfReader`

```python
class Preprocessing:
    def __init__(self, file_path, provider='elsevier', image_base_dir=None):
        self.provider = provider
        self.image_base_dir = image_base_dir or Path(f'./{provider}_LMB_image')
        ...
```

---

### 7. Unified Entry Point

#### [MODIFY] [download_and_extract.py](https://github.com/IE2Lab/A-LiME/blob/main/download_and_extract.py)

Refactor `run_download_and_extraction()` to be provider-aware:

1. Auto-detect publisher from DOI using `detect_provider()`
2. Branch download logic:
   - **Elsevier**: existing `elsevier_text_download()` + `elsevier_image_download()` (unchanged)
   - **Wiley**: `wiley_pdf_download()` + `extract_figures_from_pdf()`
   - **Springer**: `springer_text_download()` + `springer_image_download()`
3. Branch preprocessing reader selection based on provider
4. Steps 4–6 (CaptionMiner → ResultMiner → digitization → merge) remain **identical** across all providers

The `if __name__ == '__main__'` block loads the relevant API key based on the detected provider.

---

### 8. Reader Registry Update

#### [MODIFY] [__init__.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/reader/__init__.py)

Update exports and the `Default_readers` dict to include the `GeneralXmlReader` mapping.

---

### 9. Environment & Documentation

#### [MODIFY] [.env](https://github.com/IE2Lab/A-LiME/blob/main/.env.example)

Already contains `TDM_API_KEY` and `SPRINGER_API_KEY` — no changes needed.

#### [MODIFY] [README.md](https://github.com/IE2Lab/A-LiME/blob/main/README.md)

Update to document:

- New provider support (Wiley, Springer Nature)
- New environment variables
- Updated usage examples with DOIs from different publishers

#### [MODIFY] [requirements.txt](https://github.com/IE2Lab/A-LiME/blob/main/requirements.txt)

Already includes `wiley-tdm` and `springernature-api-client` — no changes needed.

## Architecture Diagram

```mermaid
flowchart TD
    DOI["DOI Input"] --> DETECT["detect_provider(doi)"]
    DETECT -->|elsevier| ELS["elsevier_download.py<br/>XML + Image API"]
    DETECT -->|wiley| WIL["wiley_download.py<br/>PDF via TDM"]
    DETECT -->|springer| SPR["springer_download.py<br/>JATS XML via TDM"]

    ELS --> XML_FILE["XML File"]
    WIL --> PDF_FILE["PDF File"]
    SPR --> XML_FILE2["JATS XML File"]

    ELS --> IMG["Figure Images"]
    WIL --> PDF_IMG["Figures extracted<br/>from PDF"]
    SPR --> SPR_IMG["Figures from<br/>JATS graphic tags"]

    XML_FILE --> PREPROCESS["Preprocessing<br/>(provider-aware reader)"]
    PDF_FILE --> PREPROCESS
    XML_FILE2 --> PREPROCESS

    IMG --> CAPTIONS["captions.json"]
    PDF_IMG --> CAPTIONS
    SPR_IMG --> CAPTIONS

    PREPROCESS --> PIPELINE["LLM Mining Pipeline<br/>(unchanged)"]
    CAPTIONS --> PIPELINE
    PIPELINE --> OUTPUT["extracted_data.json"]
```

## Verification Plan

### Automated Tests
```bash
# Test provider detection
python -c "from libs.crawling.provider_detect import detect_provider; print(detect_provider('10.1016/j.est.2023.108706'))"  # → elsevier
python -c "from libs.crawling.provider_detect import detect_provider; print(detect_provider('10.1002/batt.202300080'))"   # → wiley
python -c "from libs.crawling.provider_detect import detect_provider; print(detect_provider('10.1007/s10008-020-04517-x'))" # → springer
```

### Manual Verification
- Run the full pipeline on an **Elsevier** DOI to confirm no regressions
- Run on a **Springer Nature** DOI to verify XML download + JATS parsing + figure extraction
- Run on a **Wiley** DOI to verify PDF download + text extraction (+ figure extraction if Option A is chosen)
- Compare output `extracted_data.json` structure across all three providers to ensure consistency
