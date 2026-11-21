# Walkthrough: Fix Wiley Image Extraction & Add VLM Figure Filter

## Problem

Two issues in the Wiley data extraction workflow:

1. **Wrong images extracted from PDFs**: `pdfminer` extracted raw bitmap streams (VIP badges, padlock icons, computer icons) instead of actual scientific figures. This caused `Figure1.png` to be a "VIP" badge, `Figure2.png` a computer icon, etc.

2. **Wrong plots sent to MatGD**: Because extracted image numbering was wrong, `CaptionMiner` sent non-plot images (icons) to MatGD for digitization, producing garbage output.

## Changes Made

### 1. Replaced pdfminer with PyMuPDF for image extraction

**File**: [wiley_download.py](https://github.com/IE2Lab/A-LiME/blob/main/crawling/wiley_download.py)

- Switched from `pdfminer.layout.LTImage` raw bitmap extraction to `fitz.Page.get_images()` + `doc.extract_image()` which correctly retrieves composed figure images
- Added multi-layer filtering:
  - **Title page skip** (page 0) — Wiley title pages contain only decorative elements
  - **Size filter** (≥200×200px) — rejects small icons
  - **Aspect ratio filter** (0.2–5.0) — rejects extreme shapes (banners, bars)
  - **Colour uniformity check** (>16 unique colours) — rejects simple logos
  - **Byte size filter** (≥5KB) — rejects tiny images
  - **Deduplication** via xref tracking — prevents same image appearing from multiple pages

**Result**: Extraction went from **14 images** (3 icons + 11 figures) → **11 images** (all real figures).

### 2. Created CLIP-based figure relevance classifier

**File**: [figure_classifier.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/figure/figure_classifier.py) (new)

- Uses `openai/clip-vit-base-patch32` via HuggingFace `transformers` zero-shot image classification
- Binary classification: *"scientific graph/chart"* vs *"icon/logo/badge/photo"*
- Lazy model loading (cached after first call, ~600MB)
- Runs on CPU in <1s per image
- OpenCV heuristic fallback (axis line detection) if VLM fails

### 3. Integrated VLM filter into pipeline

**File**: [download_and_extract.py](https://github.com/IE2Lab/A-LiME/blob/main/download_and_extract.py)

- Added `use_vlm_filter=True` parameter to `run_download_and_extraction()`
- Each candidate figure is pre-screened by CLIP before being sent to MatGD
- Non-plots are skipped with a log message

### 4. Updated dependencies

**File**: [requirements.txt](https://github.com/IE2Lab/A-LiME/blob/main/requirements.txt)

Added: `PyMuPDF>=1.24.0`, `transformers>=4.40.0`, `torch>=2.0.0`

## Verification

### CLIP Classification Accuracy (7/7 correct)

| Image | Expected | Result | Confidence |
|-------|----------|--------|------------|
| VIP badge | NON-PLOT | NON-PLOT ✓ | 0.970 |
| Computer icon | NON-PLOT | NON-PLOT ✓ | 0.954 |
| Padlock icon | NON-PLOT | NON-PLOT ✓ | 0.998 |
| Pouch cell photo | NON-PLOT | NON-PLOT ✓ | 0.919 |
| Rate performance plot | PLOT | PLOT ✓ | 0.970 |
| Cycling data plot | PLOT | PLOT ✓ | 0.950 |
| Capacity/voltage plot | PLOT | PLOT ✓ | 0.971 |

### PyMuPDF Extraction (11 figures, all correct)

| File | Size | Page | Content |
|------|------|------|---------|
| Figure1.png | 1214×448 | 3 | Pouch cell photo (Figure 1) |
| Figure2.png | 886×848 | 4 | Rate performance (Figure 2) |
| Figure3.png | 1402×3461 | 5 | Cycling data 3-panel (Figure 3) |
| Figure4.png | 942×1600 | 6 | Formation data (Figure 4) |
| Figure5.png | 1872×767 | 7 | Rate + long-term (Figure 5) |
| Figure6–11 | various | 9–14 | Remaining figures (correct order) |

All 3 modified files pass syntax validation.
