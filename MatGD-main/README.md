# Material Graph Digitizer

This repository is a reconstruction of the MatGD pipeline described in the
paper and supporting information. The original repository did not include the
implementation code, trained YOLO weights, or labeled datasets, so this version
implements a practical local graph digitizer with OpenCV-based plot detection,
OCR-based axis interpretation, and marker-based data extraction.

The current implementation is best suited for scientific 2D plots where each
curve has visible colored or black markers. It can extract multiple curves from
one plot and export data in real axis units when OCR can read the ticks.

## Installation

This project targets Python 3.10 and uses `uv`.

```bash
uv python install 3.10
uv venv --python 3.10
source .venv/bin/activate
uv pip install -r requirements.txt
uv pip install -e .
```

OCR requires the Tesseract binary plus the Python wrapper:

```bash
brew install tesseract
uv pip install -r requirements-ocr.txt
```

Verify the install:

```bash
python -c "import matgd; print(matgd.__all__)"
tesseract --version
```

## Basic Usage

For marker-based scientific line plots, use:

```bash
matgd extract path/to/figure.png -o outputs --method markers
```

The command writes:

- `outputs/<name>.json`
- `outputs/<name>_series_0.csv`, `outputs/<name>_series_1.csv`, etc.
- `outputs/<name>_debug.png`

The debug image is important. It overlays the detected data region and extracted
series, so use it to verify whether a CSV is trustworthy.

## Extraction Methods

`--method markers`

Extracts data from visible marker components. This is currently the strongest
mode for material-science plots with circles, squares, triangles, diamonds, or
arrow-like colored markers. It detects arbitrary saturated color groups plus
black markers, so it is not limited to two curves.

`--method dbscan`

Clusters foreground pixels with DBSCAN. This is useful as a fallback for simple
colored curves, but it can confuse legends, labels, and text with data. Use this
only when marker extraction is unsuitable.

`--method auto`

Tries marker extraction first and falls back to DBSCAN if too few marker points
are found.

## Axis Scaling

By default, OCR is used to read numeric tick labels and fit pixel-to-value
linear mappings for both axes. When OCR succeeds, CSV `x` and `y` columns are in
real plot units.

Example:

```bash
matgd extract Figure6.png -o outputs/figure6 --method markers
```

The JSON may contain axis metadata like:

```json
{
  "x_axis": {
    "label": "Pressure",
    "unit": "kPa",
    "scale": "linear",
    "tick_values": [0.0, 500.0, 1000.0, 1500.0, 2000.0, 2500.0, 3000.0]
  },
  "y_axis": {
    "label": "CO2 uptake",
    "unit": "mmol/g",
    "scale": "linear",
    "tick_values": [16.0, 14.0, 12.0, 10.0]
  }
}
```

If OCR cannot infer the axis scale reliably, pass explicit ranges:

```bash
matgd extract Figure5.png -o outputs/figure5 \
  --method markers \
  --x-range 0 45 \
  --y-range 0 180
```

Manual ranges override OCR scaling. Disable OCR entirely with:

```bash
matgd extract Figure5.png -o outputs/figure5 --method markers --no-ocr
```

## Axis Labels And Units

OCR also reads axis titles:

- x-axis title is cropped below the plot
- y-axis title is cropped on the left side and rotated before OCR
- units are parsed from parentheses or common scientific-unit patterns

Examples that currently parse correctly on test figures:

- `Pressure (kPa)` -> label `Pressure`, unit `kPa`
- `CO2 uptake (mmol/g)` -> label `CO2 uptake`, unit `mmol/g`
- `Fugacity (bar)` -> label `Fugacity`, unit `bar`
- `CH4 uptake [cm3(STP)/cm3]` -> label `CH4 uptake`, unit `cm3(STP)/cm3`

OCR is imperfect. Always check the JSON axis fields before using extracted data
in downstream workflows.

## CSV Columns

Each series CSV contains:

- `x`: extracted x value. Real plot units if OCR/manual ranges succeeded;
  otherwise normalized `0-1`.
- `y`: extracted y value. Real plot units if OCR/manual ranges succeeded;
  otherwise normalized `0-1`.
- `pixel_x`, `pixel_y`: marker location in the processed image.
- `label`: generated series label, usually based on color, such as
  `red_markers`, `cyan_markers`, or `black_markers`.
- `color_r`, `color_g`, `color_b`: representative RGB color for the series.
- `confidence`: heuristic component confidence, not a guarantee of data
  accuracy.

## JSON Fields

The JSON output contains:

- `source`: input image path
- `bbox`: processed image bounds
- `data_bbox`: detected plot/data region in pixels
- `x_axis`, `y_axis`: axis labels, units, scale type, OCR tick values, and tick
  pixel positions
- `series`: extracted data series with real/normalized points and source pixel
  points
- `warnings`: resizing, OCR, or detection warnings

## Image Resizing

`--max-image-side` is an upper limit, not a fixed resize value.

```bash
matgd extract Figure6.png -o outputs --method markers --max-image-side 1600
```

- Images larger than 1600 on the longest side are resized down.
- Images already 1600 or smaller are unchanged.
- Use `--max-image-side 0` to disable resizing.

Resizing keeps processing fast and makes OCR/marker morphology more stable, but
for very small markers you may want a larger value such as `2400`.

## Legend Handling

The marker extractor has a heuristic for rejecting legend sample markers.

```bash
matgd extract Figure6.png -o outputs --method markers --legend-position auto
```

Options:

- `auto`: infer common upper-left or lower legend placement
- `upper-left`: reject legend markers in the upper-left plot region
- `lower`: reject legend markers in a lower middle/right region
- `both`: reject both common regions
- `none`: do not reject legend regions

You can also keep all legend markers:

```bash
matgd extract Figure6.png -o outputs --method markers --keep-legend-markers
```

Use the debug overlay to decide whether legend rejection helped or removed real
data.

## Known Limitations

- This is not the original MatGD implementation and does not include trained
  MatGD YOLO weights.
- The current best mode is marker extraction; pure line tracing is still less
  reliable.
- Origin-adjacent markers can be missed when they fuse with thick axes.
- Dense curves can sometimes be over-sampled because line fragments are detected
  as marker components.
- OCR can misread tick labels or units, especially with low-resolution images,
  unusual fonts, superscripts, subscripts, or cropped labels.
- Multi-panel figure splitting is not implemented yet; crop to a single plot
  before extraction for best results.
- Log scales are not currently supported.

## Optional YOLO Backend

YOLO support is intentionally split out because it is heavy and requires
trained labels/weights to be useful for MatGD-style objects.

```bash
uv pip install -r requirements-yolo.txt
```

YOLO would be useful later for:

- subfigure detection
- graph vs non-graph classification
- legend/text/inset/arrow detection
- robust masking of non-data objects

It is not required for axis tick OCR, axis label/unit OCR, or the current marker
extraction path.

## Tests

```bash
pytest
```

The tests cover a synthetic line case and a synthetic multi-series marker case.
