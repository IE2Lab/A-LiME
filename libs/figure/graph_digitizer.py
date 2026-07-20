"""
Graph digitizer wrapper around MatGD's extract_graph pipeline.

Provides a single entry-point ``digitize_figure`` that:
1. Runs MatGD marker/DBSCAN extraction + OCR on a figure image.
2. Writes debug overlay, per-series CSVs, and a JSON summary.
3. Returns the digitized data as a plain dict for embedding in the
   A-LiME output JSON.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def digitize_figure(
    image_path: str | Path,
    output_dir: str | Path,
    method: str = "auto",
    use_ocr: bool = True,
    max_image_side: int = 1600,
) -> dict[str, Any] | None:
    """Run MatGD on a single figure image and return extracted data.

    Parameters
    ----------
    image_path : str or Path
        Path to the PNG figure image.
    output_dir : str or Path
        Directory where CSVs, JSON and debug overlay will be written.
    method : str
        Extraction method – ``"auto"``, ``"markers"``, or ``"dbscan"``.
    use_ocr : bool
        Whether to use Tesseract OCR for axis calibration.
    max_image_side : int
        Resize images with a side larger than this before processing.

    Returns
    -------
    dict or None
        The digitized graph data (axes, series, warnings) as a plain
        dict, or ``None`` if MatGD is not installed or extraction fails.
    """
    image_path = Path(image_path)
    output_dir = Path(output_dir)

    if not image_path.exists():
        logger.warning("Image file does not exist: %s", image_path)
        return None

    try:
        from matgd.pipeline import extract_graph
        from matgd.export.json_export import write_json
        from matgd.export.csv_export import write_series_csvs
    except ImportError:
        logger.error(
            "matgd package is not installed. "
            "Run: pip install -e ./MatGD-main"
        )
        return None

    try:
        result = extract_graph(
            image_path,
            output_dir=output_dir,
            write_debug=True,
            method=method,
            use_ocr=use_ocr,
            max_image_side=max_image_side,
        )
    except Exception as exc:
        # If OCR fails because Tesseract binary is missing, retry without OCR
        if use_ocr and "tesseract" in str(exc).lower():
            logger.warning(
                "Tesseract not available; retrying %s without OCR "
                "(axis values will be normalized 0-1).", image_path
            )
            try:
                result = extract_graph(
                    image_path,
                    output_dir=output_dir,
                    write_debug=True,
                    method=method,
                    use_ocr=False,
                    max_image_side=max_image_side,
                )
            except Exception as exc2:
                logger.error("MatGD extraction failed for %s: %s", image_path, exc2)
                return None
        else:
            logger.error("MatGD extraction failed for %s: %s", image_path, exc)
            return None

    output_dir.mkdir(parents=True, exist_ok=True)
    stem = image_path.stem

    # Write JSON summary
    write_json(result, output_dir / f"{stem}.json")

    # Write per-series CSVs
    write_series_csvs(result, output_dir, stem)

    # Build a summary dict for embedding in the A-LiME output
    result_dict = result.to_dict()

    # Add list of generated CSV filenames for reference
    csv_files = [f"{stem}_series_{i}.csv" for i in range(len(result.series))]
    result_dict["csv_files"] = csv_files
    result_dict["debug_image"] = f"{stem}_debug.png"

    return result_dict
