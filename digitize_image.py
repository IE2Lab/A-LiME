"""Digitize plot image(s) directly, without going through a paper or PDF.

Wraps the same digitizers the full pipeline uses:

* ``vlm``        - a vision LLM reads each panel (``libs.figure.vlm_digitizer``)
* ``calibrated`` - the VLM readings, refined from tick-calibrated image pixels
* ``ocr``        - MatGD OpenCV + Tesseract, no model calls
                   (``libs.figure.graph_digitizer``)

Examples::

    # Local Ollama vision model
    python digitize_image.py fig.png --vlm-model ollama/qwen3-vl:32b

    # Hosted model, only panels b and c, with the caption for context
    python digitize_image.py fig.png --vlm-model gemini/gemini-2.0-flash \\
        --panels b,c --caption "Fig. 3 (b) Cycling of Li||NMC811 ..."

    # Pixel-refined readings
    python digitize_image.py fig.png --method calibrated --vlm-model openai/gpt-4o

    # No LLM at all
    python digitize_image.py fig.png --method ocr --ocr-method markers

Results go to ``<output-dir>/<image stem>/``: the JSON result plus one CSV per
series (VLM methods) or MatGD's JSON, CSVs and debug overlay (``ocr``).
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_VLM_MODEL = "openai/gpt-4o"


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Digitize plot image(s) with a vision LLM or MatGD OCR.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("images", nargs="+", type=Path, metavar="IMAGE",
                        help="PNG/JPG/TIFF plot image(s).")
    parser.add_argument("-o", "--output-dir", type=Path, default=Path("digitized"),
                        help="Results are written to <output-dir>/<image stem>/.")
    parser.add_argument("--method", choices=["vlm", "calibrated", "ocr"], default="vlm",
                        help="'vlm' reads panels with a vision LLM, 'calibrated' refines those "
                             "readings from image pixels, 'ocr' uses MatGD/Tesseract (no LLM).")

    vlm = parser.add_argument_group("VLM options (vlm / calibrated)")
    vlm.add_argument("--vlm-model", default=None,
                     help="litellm model id with provider prefix, e.g. 'openai/gpt-4o', "
                          "'gemini/gemini-2.0-flash', 'anthropic/<model>', "
                          "'ollama/qwen3-vl:32b' (server from OLLAMA_API_BASE), "
                          "'openrouter/google/gemini-2.5-flash' (OPENROUTER_API_KEY), or "
                          "'claude-code' for the signed-in Claude Code CLI. Defaults to "
                          f"A_LIME_VLM_MODEL, then {DEFAULT_VLM_MODEL}.")
    vlm.add_argument("--caption", default="", help="Figure caption text, used as context.")
    vlm.add_argument("--caption-file", type=Path, help="Read the caption from this file.")
    vlm.add_argument("--context-file", type=Path,
                     help="Paper text (methods, electrolyte recipe, ...) to ground metadata.")
    vlm.add_argument("--panels", default=None,
                     help="Panel letters to extract, e.g. 'a', 'b,c' or 'a-d'. Default: all.")
    vlm.add_argument("--max-points", type=int, default=None,
                     help="Ask for at most this many points per series.")
    vlm.add_argument("--max-image-side", type=int, default=1600,
                     help="Downscale images whose longest side exceeds this.")
    vlm.add_argument("--no-inventory", action="store_true",
                     help="Skip the panel-inventory call (one call fewer, less reliable on "
                          "multi-panel figures). Ignored with --method calibrated.")
    vlm.add_argument("--no-right-axis", action="store_true",
                     help="Do not make the follow-up call for missing right-axis series.")
    vlm.add_argument("--no-crop", action="store_true",
                     help="Send the whole figure instead of per-panel crops.")

    ocr = parser.add_argument_group("OCR options (ocr)")
    ocr.add_argument("--ocr-method", choices=["auto", "markers", "dbscan"], default="auto",
                     help="MatGD extraction strategy.")
    ocr.add_argument("--no-ocr", action="store_true",
                     help="Skip Tesseract axis calibration (values normalized 0-1).")

    parser.add_argument("-v", "--verbose", action="store_true", help="Debug logging.")
    args = parser.parse_args(argv)

    missing = [str(p) for p in args.images if not p.is_file()]
    if missing:
        parser.error("Image(s) not found: " + ", ".join(missing))
    for name in ("caption_file", "context_file"):
        path = getattr(args, name)
        if path and not path.is_file():
            parser.error(f"--{name.replace('_', '-')} not found: {path}")
    if args.panels:
        from libs.figure.vlm_digitizer import parse_panel_labels
        args.target_panels = parse_panel_labels([args.panels])
        if args.target_panels is None:
            parser.error(f"Could not parse --panels {args.panels!r}; use e.g. 'a', 'b,c', 'a-d'.")
    else:
        args.target_panels = None
    if args.method == "ocr" and (args.vlm_model or args.panels):
        parser.error("--vlm-model and --panels apply only to --method vlm/calibrated.")
    return args


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", str(text)).strip("_")[:60] or "series"


def write_vlm_csvs(result: dict, out_dir: Path, stem: str) -> list[Path]:
    """One CSV per series: x, y and any per-point fields the model returned."""
    paths = []
    for i, series in enumerate(result.get("series", [])):
        points = [p if isinstance(p, dict) else {"x": p[0], "y": p[1]}
                  for p in series.get("data_points") or []
                  if isinstance(p, dict) or (isinstance(p, (list, tuple)) and len(p) >= 2)]
        if not points:
            continue
        fields = ["x", "y"] + sorted({k for p in points for k in p} - {"x", "y"})
        name = f"{stem}_{_safe(series.get('panel') or 'main')}_{i}_{_safe(series.get('label') or '')}.csv"
        path = out_dir / name
        with path.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for p in points:
                writer.writerow({k: json.dumps(v) if isinstance(v, (dict, list)) else v
                                 for k, v in p.items()})
        paths.append(path)
    return paths


def run_vlm(image: Path, out_dir: Path, args, caption: str, context: str) -> dict | None:
    from libs.figure.vlm_digitizer import digitize_figure_vlm

    result = digitize_figure_vlm(
        image_path=image,
        output_dir=out_dir,
        vlm_model=args.vlm_model,
        caption_text=caption,
        context_text=context,
        max_image_side=args.max_image_side,
        recover_right_axis=not args.no_right_axis,
        target_panels=args.target_panels,
        max_points=args.max_points,
        panel_inventory=not args.no_inventory,
        calibrated=args.method == "calibrated",
    )
    if result is None:
        return None
    csvs = write_vlm_csvs(result, out_dir, image.stem)
    print(f"  {len(result.get('series', []))} series -> {out_dir / (image.stem + '_vlm.json')}")
    for series in result.get("series", []):
        print(f"    [{series.get('panel') or 'main'}] {series.get('label') or '(unlabelled)'}: "
              f"{len(series.get('data_points') or [])} points")
    if csvs:
        print(f"  {len(csvs)} CSV file(s) in {out_dir}")
    for warning in result.get("warnings", []):
        print(f"  warning: {warning}")
    return result


def run_ocr(image: Path, out_dir: Path, args) -> dict | None:
    from libs.figure.graph_digitizer import digitize_figure

    result = digitize_figure(image, out_dir, method=args.ocr_method,
                             use_ocr=not args.no_ocr, max_image_side=args.max_image_side)
    if result is None:
        return None
    print(f"  {len(result.get('series', []))} series -> {out_dir / (image.stem + '.json')}")
    print(f"  debug overlay: {out_dir / result['debug_image']}")
    for warning in result.get("warnings", []):
        print(f"  warning: {warning}")
    return result


def main(argv=None) -> int:
    load_dotenv()
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")
    if not args.verbose:
        for name in ("LiteLLM", "litellm", "httpx"):
            logging.getLogger(name).setLevel(logging.WARNING)
    if args.method != "ocr":
        args.vlm_model = args.vlm_model or os.getenv("A_LIME_VLM_MODEL") or DEFAULT_VLM_MODEL
        if args.no_crop:
            os.environ["A_LIME_PANEL_CROP"] = "off"

    caption = args.caption_file.read_text() if args.caption_file else args.caption
    context = args.context_file.read_text() if args.context_file else ""

    label = f"{args.method} ({args.vlm_model})" if args.method != "ocr" else f"ocr ({args.ocr_method})"
    failures = 0
    for image in args.images:
        out_dir = args.output_dir / image.stem
        print(f"{image}: {label}")
        result = run_ocr(image, out_dir, args) if args.method == "ocr" else \
            run_vlm(image, out_dir, args, caption, context)
        if result is None:
            failures += 1
            print("  FAILED (see log above)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
