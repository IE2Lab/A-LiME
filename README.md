# A-LiME

A-LiME (Automated Literature Mining Engine) is a package to perform automated mining of information from scientific literature, with integrated graph digitization for extracting numerical data from battery cycling plots.

## Pipeline Overview

The full pipeline proceeds in 6 steps:

1. **Download** — Fetch paper XML and figure images from Elsevier via API
2. **Parse figures** — Extract figure metadata, captions, and convert images to PNG
3. **Preprocess text** — Parse paragraphs, headings, and experimental sections from XML
4. **Identify cycling figures** — LLM-based CaptionMiner identifies which figures show cycling performance; ResultMiner extracts battery metadata from text
5. **Digitize plots** — MatGD graph digitizer extracts numerical (x, y) data series from the identified cycling figure images using OpenCV + OCR
6. **Extract & merge** — Mine experimental conditions and merge everything into a unified JSON output

## Installation

### 1. Create a Python 3.10 virtual environment

```bash
uv venv --python 3.10
```

### 2. Activate virtual environment

```bash
source .venv/bin/activate
```

### 3. Install the packages from requirements file

```bash
uv pip install -r requirements.txt
```

### 4. Install the MatGD graph digitizer (editable mode)

```bash
uv pip install -e ./MatGD-main
```

### 5. (Optional) Install OCR support for axis reading

MatGD can use Tesseract OCR to read axis tick labels and units from plots. This is optional but recommended for better data extraction.

```bash
# macOS
brew install tesseract

# Then install the Python wrapper
uv pip install pytesseract>=0.3.10
```

### 6. Configure API keys

Create a `.env` file in the project root with:

```
OPENAI_API_KEY=sk-...
ELSEVIER_API_KEY=...
```

## Usage

```bash
python download_and_extract.py
```

Edit the `SAMPLE_DOI` variable in `download_and_extract.py` to target a specific paper.

## Output Format

The pipeline produces an `extracted_data.json` in `elsevier_LMB_image/<doi_safe>/` with two main sections:

```json
{
  "doi": "10.1016/...",
  "title": "Paper Title",
  "text_extraction": {
    "...": "LLM-extracted battery metadata (cells, materials, C-rates, etc.)"
  },
  "graph_digitization": {
    "Figure3": {
      "target_panels": ["b"],
      "source": "Figure3.png",
      "x_axis": {"label": "Cycle Number", "unit": null, "scale": "linear", ...},
      "y_axis": {"label": "Specific Capacity", "unit": "mAh/g", ...},
      "series": [
        {
          "label": "blue_markers",
          "color": [50, 100, 200],
          "points": [[1.0, 150.2], [2.0, 148.5], ...],
          "pixel_points": [[120, 300], [135, 305], ...],
          "confidence": 0.95
        }
      ],
      "warnings": [],
      "csv_files": ["Figure3_series_0.csv"],
      "debug_image": "Figure3_debug.png"
    }
  }
}
```

Each digitized figure also produces:
- Per-series CSV files with `x, y, pixel_x, pixel_y, label, color_r, color_g, color_b, confidence` columns
- A debug overlay PNG showing detected data regions and extracted series
- A JSON summary of the digitization result

## Known Limitations

- **Multi-panel figures**: Elsevier serves composite figures (e.g., Figure 3 with panels a–d). MatGD processes the full image; sub-panel cropping is not yet implemented.
- **OCR accuracy**: Axis tick labels may be misread on low-resolution images or unusual fonts.
- **Log scales**: Not currently supported by MatGD.
