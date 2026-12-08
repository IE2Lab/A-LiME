# Digitize a single image

`digitize_image.py` reads plot images directly, without a paper. Use it to
compare digitization methods or models on one figure, or to digitize a plot
from any source.

```bash
# Local Ollama vision model
uv run python digitize_image.py fig.png --vlm-model ollama/qwen3-vl:32b

# Hosted model, panels b and c only, with the caption as context
uv run python digitize_image.py fig.png --vlm-model gemini/gemini-2.0-flash \
    --panels b,c --caption "Fig. 3 ..."

# Vision readings refined from image pixels
uv run python digitize_image.py fig.png --method calibrated --vlm-model claude-code

# No model at all
uv run python digitize_image.py fig.png --method ocr --ocr-method markers
```

Several images can be passed at once.

## Options

| Option | Meaning |
|---|---|
| `--method` | `vlm` (default), `calibrated` or `ocr` |
| `--vlm-model` | Any litellm id (`openai/…`, `gemini/…`, `anthropic/…`, `ollama/<tag>`, `openrouter/<vendor>/<model>`) or `claude-code`. Defaults to `A_LIME_VLM_MODEL`, then `openai/gpt-4o`. |
| `--caption`, `--caption-file` | Caption text used as context |
| `--context-file` | Paper text (methods, electrolyte recipe) to ground the metadata |
| `--panels` | Panel letters to read, such as `a`, `b,c` or `a-d` |
| `--max-points` | Ask for at most this many points per series |
| `--max-image-side` | Downscale images larger than this (default 1600 px) |
| `--no-inventory` | Skip the panel-inventory call: one call fewer, less reliable on multi-panel figures |
| `--no-right-axis` | Skip the follow-up call for series on a right-hand axis |
| `--no-crop` | Send the whole figure instead of one crop per panel |
| `--ocr-method` | MatGD strategy for `ocr`: `auto`, `markers` or `dbscan` |
| `--no-ocr` | Skip Tesseract axis calibration; values are normalised to 0–1 |
| `-o`, `--output-dir` | Output root (default `digitized/`, which Git ignores) |

## Output

Results go to `<output-dir>/<image stem>/`:

- `vlm` and `calibrated`: `<stem>_vlm.json`, in the same layout the pipeline
  writes for a figure, plus one CSV per series.
- `ocr`: MatGD's JSON, per-series CSVs and a debug overlay PNG.

[extracted_data.json](output_format.md#figures-read-by-a-vision-model) describes both
layouts.
