# Install and configure

A-LiME runs on Python 3.10. The project is managed with
[uv](https://docs.astral.sh/uv/), which installs the pinned dependencies and
the bundled MatGD graph digitizer in one step.

## Install

From the repository root:

```bash
uv sync
```

This creates `.venv/` with every dependency in `uv.lock`, including
`MatGD-main/` as an editable package. Run scripts with `uv run python …`,
or activate the environment with `source .venv/bin/activate`.

### Optional components

| Component | Needed for | Install |
|---|---|---|
| Tesseract OCR | OCR digitization (`--digitization-method ocr`) and finding panel letters for per-panel crops | `brew install tesseract` (macOS) or `apt-get install tesseract-ocr` (Linux) |
| Knowledge-graph extras | SHACL validation (`pyshacl`) and the persistent Oxigraph store (`oxrdflib`) | `uv sync --extra kg` |
| mol2sm | Reading SMILES from structure drawings in figures | See below |

**mol2sm** needs TensorFlow, which cannot share A-LiME's Python 3.10
environment. It runs as a separate worker with its own environment:

```bash
uv venv mol2sm/.venv --python 3.12
uv pip install --python mol2sm/.venv/bin/python -e './mol2sm[decimer,detection]'
```

If `mol2sm/.venv` is missing, the structure step is skipped. To use another
interpreter that has mol2sm installed, set `A_LIME_MOL2SM_PYTHON`. See
[Chemical names and structures](chemical_identity.md#smiles-from-structure-drawings).

## Configure

Settings are read from a `.env` file in the repository root. Copy the template
and fill in only what you use:

```bash
cp .env.example .env
```

`.env` is ignored by Git. Keep it private.

### Publisher credentials

| Variable | Publisher | Notes |
|---|---|---|
| `ELSEVIER_API_KEY` | Elsevier (ScienceDirect) | Full-text XML and figure images |
| `SPRINGER_API_KEY` | Springer Nature | JATS XML through the TDM API |
| `TDM_API_KEY` | Wiley | TDM token (a UUID); returns PDF |
| `OPENALEX_API_KEY` | OpenAlex | Optional; raises the daily quota for search and open-access lookups |

Papers without a configured key, or that the publisher refuses, fall back to
open-access copies found through OpenAlex. See [Download papers without
extracting](download_only.md) for the full acquisition order.

### Model backend

Every model call (text mining, figure and table reading, repairs) goes through
one configured backend. Pick one in [Choose a model backend](model_backends.md).
The [configuration reference](configuration.md) lists every other setting.

## Check the install

```bash
uv run python download_and_extract.py --help
```

This prints every extraction option without calling a model. To run the test
suite, see the [developer guide](development.md).
