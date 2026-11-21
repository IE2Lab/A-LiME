# Walkthrough: Multi-Publisher Support for A-LiME

## Summary

Expanded A-LiME from Elsevier-only to support **three publishers**: Elsevier, Wiley, and Springer Nature. The DOI is auto-detected to the correct publisher, and the downstream LLM mining pipeline (CaptionMiner → ResultMiner → ExperimentalMiner → Merge → graph digitization) works identically for all three.

## Changes Made

### New Files (3)

| File | Purpose |
|---|---|
| [provider_detect.py](https://github.com/IE2Lab/A-LiME/blob/main/crawling/provider_detect.py) | DOI prefix → publisher detection with CrossRef fallback |
| [springer_download.py](https://github.com/IE2Lab/A-LiME/blob/main/crawling/springer_download.py) | Springer Nature JATS XML download + figure image extraction |
| [wiley_download.py](https://github.com/IE2Lab/A-LiME/blob/main/crawling/wiley_download.py) | Wiley PDF download + embedded image/caption extraction via pdfminer |

### Modified Files (4)

| File | Changes |
|---|---|
| [Preprocess.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/Preprocess.py) | Added `provider` and `image_base_dir` parameters; routes to `GeneralXmlReader` for Springer JATS XML |
| [__init__.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/reader/__init__.py) | Added `Provider_xml_readers` mapping dict |
| [download_and_extract.py](https://github.com/IE2Lab/A-LiME/blob/main/download_and_extract.py) | Full refactor: auto-detects provider, delegates to provider-specific download helpers, unified pipeline |
| [README.md](https://github.com/IE2Lab/A-LiME/blob/main/README.md) | Documented multi-publisher support, new env vars, limitations |

## Architecture

```mermaid
flowchart TD
    DOI["DOI Input"] --> DETECT["detect_provider()"]
    DETECT -->|"10.1016/*"| ELS["_download_elsevier()"]
    DETECT -->|"10.1002/*"| WIL["_download_wiley()"]
    DETECT -->|"10.1007/*"| SPR["_download_springer()"]
    ELS --> PP["Preprocessing(provider='elsevier')"]
    WIL --> PP2["Preprocessing(provider='wiley')"]
    SPR --> PP3["Preprocessing(provider='springer')"]
    PP --> MINE["LLM Pipeline (unchanged)"]
    PP2 --> MINE
    PP3 --> MINE
    MINE --> OUT["extracted_data.json"]
```

## Key Design Decisions

1. **Auto-detection over explicit flags** — The pipeline detects the publisher from the DOI prefix (e.g. `10.1016` → Elsevier). Falls back to CrossRef API for unknown prefixes.

2. **Existing `GeneralXmlReader` reused** — The codebase already had a JATS XML reader (`GeneralXmlReader` in [xml.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/reader/xml.py)) that handles Springer Nature articles. No new reader code was needed.

3. **Wiley PDF extraction** — Since Wiley only provides PDFs via TDM, figure extraction uses `pdfminer.six` (already a dependency) to extract embedded images and regex-based caption matching.

4. **Backwards compatible** — The default `provider='elsevier'` and `image_base_dir=None` (→ `./elsevier_LMB_image/`) ensure existing Elsevier workflows continue unchanged.

## Verification

All imports and provider detection tested successfully:

```
10.1016/j.est.2023.108706  → elsevier ✓
10.1002/batt.202300080      → wiley    ✓
10.1007/s10008-020-04517-x  → springer ✓
10.1038/s41586-020-2649-2   → springer ✓
10.1186/s13059-020-02064-y  → springer ✓
```

## Next Steps

To run the pipeline on a Wiley paper, pass its DOI on the command line.

```bash
uv run python download_and_extract.py --doi 10.1002/adma.202515906
```
