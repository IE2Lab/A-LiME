# Fix Wiley Image Extraction & Add VLM-Based Figure Relevance Filter

## Problem Analysis

After examining the `wiley_LMB_image/10.1002_batt.202300080/` directory and the pipeline code, I've identified **two distinct root causes**:

### Issue 1: Wrong images extracted from Wiley PDFs

The current [`extract_figures_from_pdf()`](https://github.com/IE2Lab/A-LiME/blob/main/crawling/wiley_download.py) uses `pdfminer` to walk PDF layout objects and extract raw `LTImage` bitmap streams. This is fundamentally flawed for Wiley PDFs because:

- **What it extracts**: Individual embedded bitmap objects (icons, logos, decorative elements, PDF watermarks)
- **What we see**: `Figure1.png` = "VIP" badge, `Figure2.png` = computer icon, `Figure3.png` = open-access padlock icon — **none of these are actual paper figures**
- **The real figures** (like the cycling plots in `Figure5.png`, `Figure6.png`, `Figure7.png`) only appear later because they happen to also be embedded as bitmaps. The numbering is completely wrong — `Figure5.png` is actually the paper's Figure 2 (rate performance), `Figure6.png` is the paper's Figure 3, etc.

The `< 1000 bytes` and `< 100px` filters are too permissive — the VIP badge (44KB, 660×660) passes easily.

### Issue 2: Wrong plots sent to MatGD digitization

The CaptionMiner correctly identifies figure numbers from captions (e.g., `["3", "a"]`, `["5", "a"]`, `["7", "a"]`), but since the **extracted image numbering doesn't match the actual paper figure numbering**, `Figure3.png` (which is actually the padlock icon) gets sent to MatGD, producing garbage output.

---

## Proposed Changes

### Component 1: Fix Wiley Figure Extraction

#### [MODIFY] [wiley_download.py](https://github.com/IE2Lab/A-LiME/blob/main/crawling/wiley_download.py)

Replace the current `pdfminer`-based raw bitmap extraction with **PyMuPDF (`fitz`)** rendering, which produces high-quality rasterized images of each page, followed by figure-region cropping based on caption text positions.

**Strategy**: Use PyMuPDF to:

1. Render each page at high DPI (300 DPI)
2. Extract embedded images via `page.get_images()` + `fitz.Pixmap` (which correctly retrieves the actual figure composites, not sub-elements)
3. Apply a minimum size filter (width ≥ 200px AND height ≥ 200px) to discard logos/icons/badges
4. Apply an **aspect ratio filter** — most scientific figures have aspect ratios between 0.3 and 3.0 (very narrow/tall or very wide/short images are likely decorative)

> **Important**
>
> This requires adding `PyMuPDF` to `requirements.txt`. PyMuPDF's image extraction is fundamentally different from pdfminer's: it retrieves the actual embedded image objects at their full resolution, including vector-rendered charts that are stored as high-res bitmaps in Wiley PDFs.

---

### Component 2: Add VLM-Based Figure Relevance Filter

#### [NEW] [figure_classifier.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/figure/figure_classifier.py)

Create a lightweight figure classifier that uses an open-source VLM from HuggingFace to determine if an extracted image is a **relevant scientific plot** (specifically a cycling-performance, rate-capability, or electrochemical measurement graph) before it goes to MatGD digitization.

**Model choice**: Use **`microsoft/Florence-2-base`** (≈0.2B params, runs on CPU in ~2–5 seconds per image). This is one of the smallest capable VLMs that supports zero-shot image classification and captioning. It does not require a GPU.

**Alternative model option**: **`Salesforce/blip2-opt-2.7b`** — more capable but significantly heavier (~5GB, requires GPU for practical use).

**Classification approach**:

1. Load the VLM model + processor (lazy-loaded, cached after first use)
2. For each extracted image, ask the model a visual question: *"Is this image a scientific graph or plot with axes, data points, and labels? Answer yes or no."*
3. If the answer is "no" or confidence is low, skip the image
4. Add an optional fallback: also check if the image contains axis-like structures using simple OpenCV heuristics (detect horizontal/vertical lines + text regions)

#### [MODIFY] [download_and_extract.py](https://github.com/IE2Lab/A-LiME/blob/main/download_and_extract.py)

Add the VLM classification step between image extraction (step 2) and graph digitization (step 5). Each candidate figure will be pre-screened before being sent to MatGD.

---

### Component 3: Dependencies

#### [MODIFY] [requirements.txt](https://github.com/IE2Lab/A-LiME/blob/main/requirements.txt)

Add:
```
PyMuPDF>=1.24.0
transformers>=4.40.0
torch>=2.0.0
```

---

## User Review Required

> **Important**
>
> **Model selection**: Florence-2-base (~0.5GB download, runs on CPU) vs BLIP-2 (~5GB, needs GPU). Florence-2 is much lighter but may be slightly less accurate for edge cases. Which do you prefer?

> **Warning**
>
> **First-run latency**: The VLM model will be downloaded from HuggingFace on first use (~0.5GB for Florence-2). Subsequent runs use the cached model. This adds ~10–15 seconds of model loading time per pipeline run.

## Open Questions

1. **Should the VLM filter be optional?** I can add a `--use-vlm-filter` flag so the pipeline can run without it (e.g., for papers where you trust the extraction). Default would be **enabled**.

2. **Confidence threshold**: Should we use a strict threshold (reject anything the model is uncertain about) or a permissive one (only reject obvious non-plots)? I'd recommend **permissive** to avoid losing real figures.

3. **GPU vs CPU**: Do you have a GPU available on your development machine, or should I optimize purely for CPU inference?

## Verification Plan

### Automated Tests
- Re-run the pipeline on DOI `10.1002/batt.202300080` and verify:
  - No icons/logos/badges appear in the extracted figures
  - Figure numbering matches the paper's actual figure numbering  
  - Only cycling-performance plots are sent to MatGD
  - The VLM correctly classifies: padlock icon → reject, VIP badge → reject, actual graph → accept

### Manual Verification
- Visually inspect the extracted `FigureN.png` files in `wiley_LMB_image/`
- Compare extracted data against the actual paper figures
