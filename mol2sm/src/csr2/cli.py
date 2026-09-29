from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from .pipeline import extract


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Local molecular image/PDF to SMILES with visual review"
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", required=True, type=Path, help="New or empty output directory")
    parser.add_argument("--page", type=int, default=1, help="One-based PDF page")
    parser.add_argument("--dpi", type=int, default=450)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--regions", type=Path, help="JSON crop manifest")
    selection.add_argument(
        "--region",
        nargs=4,
        type=float,
        metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"),
        help="Normalized subfigure box (0..1)",
    )
    parser.add_argument("--mode", choices=["single", "auto", "heuristic"], default="single",
                        help="single: one structure (default); auto: MolDetv2 tiled detection; "
                             "heuristic: legacy ink grouping")
    parser.add_argument("--detector-model", type=Path, help="Tested MolDetv2 ONNX weights; otherwise cached/downloaded")
    parser.add_argument("--detector-threshold", type=float, default=.5)
    parser.add_argument("--tile-size", type=int, default=768)
    parser.add_argument("--no-tiles", action="store_true", help="Run detector once on the whole image")
    parser.add_argument("--crop-margin", type=int, default=0, help="Extra source pixels around each detected box (default 0)")
    parser.add_argument("--backend", choices=["decimer", "none"], default="decimer")
    parser.add_argument(
        "--join", type=int, default=12, help="Ink grouping distance at working resolution"
    )
    parser.add_argument("--min-area", type=int, default=150)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        manifest = json.loads(args.regions.read_text()) if args.regions else None
        report = extract(
            args.source,
            args.output,
            page=args.page,
            dpi=args.dpi,
            regions=manifest,
            region=args.region,
            mode=args.mode,
            backend=args.backend,
            join=args.join,
            min_area=args.min_area,
            detector_model=args.detector_model,
            detector_threshold=args.detector_threshold,
            tile_size=args.tile_size,
            tiled=not args.no_tiles,
            crop_margin=args.crop_margin,
        )
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        parser.exit(2, f"csr2: {exc}\n")
    results = report["results"]
    print(
        f"{len(results)} regions; {sum(r['valid'] is True for r in results)} valid SMILES. "
        f"Review: {args.output.resolve() / 'review.html'}"
    )
    if not results or any(r["status"] in {"error", "invalid"} for r in results):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
