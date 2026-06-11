from __future__ import annotations

from pathlib import Path

import cv2

from matgd.debug import draw_debug_overlay
from matgd.graph.axis_split import split_axes
from matgd.graph.cleanup import normalize_background, remove_grid_like_lines
from matgd.graph.line_cluster import cluster_lines
from matgd.graph.marker_extract import extract_marker_series
from matgd.graph.scaling import apply_normalized_scaling
from matgd.io.images import read_image, write_image
from matgd.models import GraphResult
from matgd.ocr.axis_ocr import calibrate_axes_with_ocr, recognize_axis_labels


def extract_graph(
    image_path: Path | str,
    output_dir: Path | str | None = None,
    write_debug: bool = False,
    min_cluster_pixels: int = 25,
    max_image_side: int = 1600,
    max_foreground_pixels: int = 20000,
    x_range: tuple[float, float] | None = None,
    y_range: tuple[float, float] | None = None,
    method: str = "auto",
    reject_legend: bool = True,
    legend_position: str = "auto",
    use_ocr: bool = True,
) -> GraphResult:
    path = Path(image_path)
    image = read_image(path)
    original_h, original_w = image.shape[:2]
    resized = False
    largest_side = max(original_h, original_w)
    if max_image_side > 0 and largest_side > max_image_side:
        scale = max_image_side / largest_side
        new_size = (max(1, int(original_w * scale)), max(1, int(original_h * scale)))
        image = cv2.resize(image, new_size, interpolation=cv2.INTER_AREA)
        resized = True
    h, w = image.shape[:2]

    split = split_axes(image)
    cleaned = normalize_background(image)
    cleaned = remove_grid_like_lines(cleaned)
    if method not in {"auto", "markers", "dbscan"}:
        raise ValueError(f"Unsupported extraction method: {method}")

    marker_series = []
    if method in {"auto", "markers"}:
        marker_series = extract_marker_series(
            cleaned,
            split.data_bbox,
            reject_legend=reject_legend,
            legend_position=legend_position,
        )

    if method == "markers" or (method == "auto" and sum(len(s.pixel_points) for s in marker_series) >= 4):
        series = marker_series
    else:
        series = cluster_lines(
            cleaned,
            split.data_bbox,
            min_cluster_pixels=min_cluster_pixels,
            max_foreground_pixels=max_foreground_pixels,
        )
    ocr_warnings: list[str] = []
    x_calibration = None
    y_calibration = None
    x_text = None
    y_text = None
    if use_ocr and (x_range is None or y_range is None):
        x_calibration, y_calibration, ocr_warnings = calibrate_axes_with_ocr(image, split.data_bbox)
        if x_range is not None:
            x_calibration = None
        if y_range is not None:
            y_calibration = None
    if use_ocr:
        x_text, y_text, label_warnings = recognize_axis_labels(image, split.data_bbox)
        ocr_warnings.extend(label_warnings)
    x_axis, y_axis, series = apply_normalized_scaling(
        series,
        split.data_bbox,
        x_range=x_range,
        y_range=y_range,
        x_calibration=x_calibration,
        y_calibration=y_calibration,
    )
    if x_text is not None:
        x_axis.label = x_text.label
        x_axis.unit = x_text.unit
    if y_text is not None:
        y_axis.label = y_text.label
        y_axis.unit = y_text.unit

    warnings: list[str] = []
    if resized:
        warnings.append(
            f"Image was resized from {original_w}x{original_h} to {w}x{h} before processing."
        )
    if split.confidence < 0.9:
        warnings.append("Axis detection was low confidence; normalized data may be approximate.")
    if not series:
        warnings.append("No data series were detected.")
    if method == "auto" and marker_series:
        warnings.append("Used marker extraction path.")
    warnings.extend(ocr_warnings)

    result = GraphResult(
        source=str(path),
        bbox=(0, 0, w, h),
        data_bbox=split.data_bbox,
        x_axis=x_axis,
        y_axis=y_axis,
        series=series,
        warnings=warnings,
    )

    if write_debug and output_dir is not None:
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        debug = draw_debug_overlay(image, result)
        write_image(out / f"{path.stem}_debug.png", debug)

    return result
