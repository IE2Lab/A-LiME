# ChemSchematicResolver Modern

A new local image-to-SMILES pipeline in a separate package (`csr2`). The original
2019 package remains unchanged. This is an inference workflow, not a newly trained
recognition model or a drop-in replacement for the old API.

The pipeline renders PDF pages, extracts molecular regions, recognizes each with
[DECIMER](https://github.com/Kohulan/DECIMER-Image_Transformer), validates and
canonicalizes with RDKit, and writes a visual review report. Images are processed
locally; no paper upload or API key is required.

On the supplied Ma et al. Figure 2f, all **10/10** reviewed crops produced valid
SMILES and matched a separate provisional manual transcription. See
[the validation record](VALIDATION.md) for methods and limitations. This result
uses manually selected regions, not automatic detection of the ten molecules.

On the supplied complete Kumar figure screenshot, the automatic tiled detector
found all 22 fully visible depictions plus one partly obscured depiction. DECIMER
produced 23 valid SMILES, with **17/21 exact matches** to scorable provisional
manual references; two cases were excluded for occlusion/ambiguous silicon state.
See [validation details and remaining errors](VALIDATION.md). Valid SMILES alone
do not establish correct recognition.

## Use inside A-LiME

A-LiME (Python 3.10, NumPy 1, PyTorch/transformers) cannot import this package's
TensorFlow/DECIMER stack, so this directory keeps its **own** virtualenv and
A-LiME talks to it through a long-lived worker process (`csr2-worker`, or
`python -m csr2.worker`) that reads one JSON request per line on stdin and
answers on stdout; see `src/csr2/worker.py`. From the A-LiME root:

```bash
uv venv mol2sm/.venv --python 3.12
uv pip install --python mol2sm/.venv/bin/python -e './mol2sm[decimer,detection,dev]' \
    -c mol2sm/constraints-macos-py312.txt
```

A-LiME starts the worker from `mol2sm/.venv/bin/python` (override with
`A_LIME_MOL2SM_PYTHON`) and caches weights in `mol2sm/.cache/` unless
`PYSTOW_HOME` / `CSR2_MODEL_CACHE` are set. Figure classification, matching
drawings to chemical names and the SMILES backfill live on the A-LiME side in
`libs/structure/`. Local changes for that integration: the worker, and
`formal_charge` / `fragment_charges` in every validated result.

## Install

From the repository root, with Python 3.11 or 3.12 (3.12 tested):

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e './mol2sm[decimer,detection,dev]'
export PYSTOW_HOME="$PWD/.cache/models"
export CSR2_MODEL_CACHE="$PWD/.cache/moldetv2"
```

The modern project uses `pyproject.toml`; **do not install the repository root's
legacy `setup.py`**. DECIMER 2.8.0 is pinned. The core uses current Pillow, NumPy,
OpenCV, PDFium and RDKit wheels, with no OSRA, Tesseract or ChemDataExtractor build.
Python 3.13 is allowed by metadata but has not been tested here; Python 3.14 is not
supported by the selected recognition stack. TensorFlow GPU availability depends
on the platform; CPU inference works on macOS and Linux.

The first recognition run downloads upstream model weights from Zenodo. DECIMER
currently loads both printed and handwritten models even when recognizing printed
structures, so allow several GB of disk space and RAM. Subsequent runs use cached
weights. Set `PYSTOW_HOME` consistently to reuse them. Install only `./mol2sm[dev]`
for crop preparation and tests without neural dependencies. `--backend none`
never imports DECIMER or downloads recognition models. Automatic detection still
needs the separate MolDetv2 weights and `detection` extra.

## Run on the sample paper

```bash
csr2 '/path/to/Ma et al. - 2025 - Active learning accelerates electrolyte solvent screening for anode-free lithium metal batteries.pdf' \
  --regions mol2sm/examples/ma2025-figure2f.json \
  --dpi 600 --output output/ma2025-run
```

The supplied manifest selects **ten structures in Figure 2f on PDF page 5**.
Coordinates and compound labels were manually transcribed from this specific PDF;
SMILES are predicted from image pixels, not looked up using those labels.
The manifest is not automatic detection or an independent accuracy benchmark.
Do not apply it to another paper or PDF layout. The PDF and model weights are not
redistributed in the source tree.

## Other inputs

One tightly cropped molecular image:

```bash
csr2 molecule.png --output output/molecule
```

One structure in a PDF (box is left, top, right, bottom as fractions of the page):

```bash
csr2 paper.pdf --page 3 --region 0.2 0.3 0.6 0.5 --output output/region
```

Detect molecules and convert a complete multi-panel figure to SMILES:

```bash
csr2 figure.png --mode auto --output output/figure-smiles
```

Detect/crop without loading the recognition model:

```bash
csr2 figure.png --mode auto --backend none --output output/candidates
```

`auto` uses **MolDetv2**, running the 640-pixel general ONNX model on overlapping
768-pixel source tiles. Detections clipped by internal tile edges are discarded;
global nonmaximum suppression removes overlapping duplicates. Defaults: detector
threshold 0.5, NMS IoU 0.45, crop margin 0 source pixels. Colored atoms are retained.
Use `--detector-threshold`, `--tile-size`, `--crop-margin`, or `--no-tiles` to adjust.
Large molecules spanning tile seams can be missed; increase `--tile-size` or use
`--no-tiles` for those inputs. Margin expansion may include neighboring annotations.

The first auto run downloads approximately 10 MB of weights from Hugging Face to
`CSR2_MODEL_CACHE` (default `~/.cache/csr2`). Downloads and cached weights are
checked against the tested SHA-256. `--detector-model /path/to/model.onnx` uses an
existing copy of those exact weights without downloading. ONNX Runtime runs on CPU;
PyTorch and Ultralytics are not installed. The model card specifies **CC-BY-NC-SA-4.0**
for the weights; exported model metadata also contains an Ultralytics AGPL-3.0 notice.
See the [upstream model card](https://huggingface.co/UniParser/MolDetv2) for terms.

The old grouping method is available as `--mode heuristic`, with `--join` and
`--min-area`. It needs no detector model but can return text, plots and arrows.
Use `--region` to restrict either detector to a subfigure. Default `single` still
treats the entire input as one molecule. A PDF run handles only `--page` (default 1),
not every page; use `--mode auto` explicitly for detection on the selected page.
The new real integration check used the complete screenshot, not a PDF page.

A custom manifest:

```json
{
  "schema_version": 1,
  "page": 3,
  "units": "normalized",
  "regions": [
    {"label": "1a", "box": [0.10, 0.20, 0.45, 0.35]},
    {"label": "1b", "box": [0.50, 0.20, 0.85, 0.35]}
  ]
}
```

Page numbering is one-based. Normalized boxes use a top-left origin and refer to
the full rendered page/image, independent of DPI; `pixels` is also supported but
then boxes depend on the chosen DPI. Manifest page overrides `--page`.
An output directory must be new or empty to prevent mixing stale results.

## Output and review

- `results.json`: raw and canonical SMILES, labels, boxes, source SHA-256, package
  versions, detector weights/settings, original detection boxes, expanded crop boxes,
  per-token scores, errors and warnings.
- `results.csv`: one row per region, including failed predictions.
- `structures.sdf`: RDKit-valid molecules, retaining stereochemistry and fragments.
- `review.html`: source crops beside RDKit drawings; opens locally in a browser.
- `regions.png`, `crops/`, `predictions/`: visual audit artifacts.

All predictions have `needs_review: true`. RDKit validity checks chemical syntax
and valence; it does **not** prove correspondence to the image. Confirm chain
lengths, atom labels, fluorination, rings and stereochemistry before using SMILES
in a screening dataset. Confidence is the minimum DECIMER token score, not a
calibrated probability of molecular correctness. `detector_confidence` measures
localization separately and does not establish chemical correctness or completeness.
Wildcards, radicals, multiple
fragments, scores below 0.8, and possible decoder-length-limit outputs are flagged,
not silently removed. Automatic detection does not remove numerical annotations or
recover atoms hidden by overlays. No automatic
R-group table expansion, label OCR, HTML/XML downloading, reaction interpretation,
or extraction of chemical records from article prose is implemented.

Exit status: 0 for completed predictions/crop-only runs, 1 for zero candidates or
any invalid/failed predictions, 2 for configuration or initialization errors.
Model initialization failures stop the run; per-crop failures remain in reports.

## Python API

```python
import json
from pathlib import Path
from csr2 import extract

report = extract(
    "paper.pdf",
    "output/run",
    dpi=600,
    regions=json.loads(Path("mol2sm/examples/ma2025-figure2f.json").read_text()),
)
for result in report["results"]:
    print(result["label"], result["canonical_smiles"], result["status"])
```

To add another local recognizer, implement `name` and `predict(image: Path) ->
csr2.backends.Prediction`, then pass `recognizer=your_backend` to `extract`.

## Tests

```bash
python -m pytest mol2sm/tests -q
python -m pip check
```

Unit tests use explicit test doubles for recognition, not fake predictions
presented as model results. They cover PDF page selection and scaling, input
validation, transparency, grouping, provenance, stereo/fragment preservation,
invalid SMILES, per-crop errors, HTML escaping and output protection. The real
paper run is a separate integration check, since it requires weights and the
user-provided PDF. Historical tests under the root `tests/` target the old package
and are not part of the modern test suite.

## Credits and licensing

Original ChemSchematicResolver: Edward Beard (MIT; see root LICENSE).
DECIMER code/model use and scientific attribution follow the upstream project and
its [model record](https://zenodo.org/records/8300489). RDKit is BSD-licensed;
PDFium is bundled by pypdfium2 with its third-party notices. No original paper or
trained model weights are included in this package.

The example uses explicit `exclude_polygons` in a few regions to whiten leader
lines and adjacent annotations. Points use the manifest's coordinate units and
refer to the full page, just like boxes. These masks are manually defined;
unmodified crops are also retained and linked in the report. Check masks when
adapting a manifest so that chemical bonds or labels are not erased.

A provisional manual transcription is supplied separately from recognition input.
Compare a real run against it with:

```bash
python mol2sm/scripts/evaluate.py output/ma2025-run/results.json \
  mol2sm/examples/ma2025-figure2f-reference.json
```

This reference is not author-verified ground truth. No reference SMILES are read
by the extraction pipeline.

`constraints-macos-py312.txt` records the exact installed dependency versions from
the development run (Apple Silicon, Python 3.12). To reproduce those package
versions on a compatible machine, add
`-c mol2sm/constraints-macos-py312.txt` to the install command. It is a constraints
snapshot, not a portable wheel lock or a guarantee for other operating systems.

## Select crops visually for another paper

```bash
csr2-prepare paper.pdf --page 5 --output output/crop-editor
```

Open `output/crop-editor/cropper.html` in your browser, draw rectangles around the
molecules, give them optional compound labels, and download `regions.json`.
Then run `csr2 paper.pdf --regions /path/to/regions.json --dpi 600 --output output/run`.
The editor works offline and keeps page/image coordinates independent of zoom.
It creates rectangular boxes; edit the manifest manually if annotation exclusion
polygons are needed. The image and HTML file must stay in the same directory.

The Figure 2f manifest also opts into `remove_colored_ink` because the molecular
bonds/atoms in that panel are black while nearby labels and markers are colored.
This whitens pixels whose RGB channel spread exceeds 25. **Leave this option off
for diagrams with colored chemical atoms or bonds.** It defaults to off and the
original crop is always saved when it is used.
