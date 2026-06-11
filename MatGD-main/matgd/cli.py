from __future__ import annotations

import argparse
from pathlib import Path

from matgd.export.csv_export import write_series_csvs
from matgd.export.json_export import write_json
from matgd.pipeline import extract_graph


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="matgd",
        description="Extract approximate data series from scientific line-plot images.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    extract = subparsers.add_parser("extract", help="Extract graph data from one image.")
    extract.add_argument("image", type=Path, help="Input JPG/PNG/TIFF image.")
    extract.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=Path("outputs"),
        help="Directory for JSON, CSV, and debug overlay outputs.",
    )
    extract.add_argument(
        "--no-debug",
        action="store_true",
        help="Skip writing a debug overlay image.",
    )
    extract.add_argument(
        "--min-cluster-pixels",
        type=int,
        default=25,
        help="Discard color clusters smaller than this many pixels.",
    )
    extract.add_argument(
        "--max-image-side",
        type=int,
        default=1600,
        help="Resize images with a larger side before processing.",
    )
    extract.add_argument(
        "--max-foreground-pixels",
        type=int,
        default=20000,
        help="Maximum foreground pixels to pass to DBSCAN.",
    )
    extract.add_argument(
        "--x-range",
        nargs=2,
        type=float,
        metavar=("MIN", "MAX"),
        help="Map normalized x coordinates to this axis range.",
    )
    extract.add_argument(
        "--y-range",
        nargs=2,
        type=float,
        metavar=("MIN", "MAX"),
        help="Map normalized y coordinates to this axis range.",
    )
    extract.add_argument(
        "--method",
        choices=("auto", "markers", "dbscan"),
        default="auto",
        help="Extraction strategy. 'markers' is better for plots with circle/square markers.",
    )
    extract.add_argument(
        "--keep-legend-markers",
        action="store_true",
        help="Do not apply the lower-middle/right legend-marker rejection heuristic.",
    )
    extract.add_argument(
        "--legend-position",
        choices=("auto", "upper-left", "lower", "both", "none"),
        default="auto",
        help="Legend marker rejection region for marker extraction.",
    )
    extract.add_argument(
        "--no-ocr",
        action="store_true",
        help="Disable OCR axis calibration.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command == "extract":
        result = extract_graph(
            args.image,
            output_dir=args.output_dir,
            write_debug=not args.no_debug,
            min_cluster_pixels=args.min_cluster_pixels,
            max_image_side=args.max_image_side,
            max_foreground_pixels=args.max_foreground_pixels,
            x_range=tuple(args.x_range) if args.x_range else None,
            y_range=tuple(args.y_range) if args.y_range else None,
            method=args.method,
            reject_legend=not args.keep_legend_markers,
            legend_position=args.legend_position,
            use_ocr=not args.no_ocr,
        )
        args.output_dir.mkdir(parents=True, exist_ok=True)
        stem = args.image.stem
        write_json(result, args.output_dir / f"{stem}.json")
        write_series_csvs(result, args.output_dir, stem)
        print(f"Wrote outputs for {args.image} to {args.output_dir}")


if __name__ == "__main__":
    main()
