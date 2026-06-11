from __future__ import annotations

import cv2
import numpy as np

from matgd.models import Series


def _component_centers(
    mask: np.ndarray,
    data_bbox: tuple[int, int, int, int],
    kernel: np.ndarray,
    min_area: int,
    max_area: int,
    legend_position: str,
) -> list[tuple[int, int]]:
    left, top, right, bottom = data_bbox
    width = max(1, right - left)
    height = max(1, bottom - top)

    cleaned = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    cleaned[: max(4, height // 150), :] = 0
    cleaned[-max(4, height // 120) :, :] = 0
    cleaned[:, : max(4, width // 150)] = 0
    cleaned[:, -max(4, width // 150) :] = 0

    count, _, stats, centroids = cv2.connectedComponentsWithStats(cleaned)
    centers: list[tuple[int, int]] = []
    for index in range(1, count):
        x, y, w, h, area = stats[index]
        if not (min_area <= area <= max_area):
            continue
        if not (8 <= w <= 80 and 8 <= h <= 80):
            continue
        aspect = w / max(float(h), 1.0)
        if not (0.45 <= aspect <= 2.0):
            continue

        cx, cy = centroids[index]
        x_norm = cx / width
        y_norm = cy / height

        # Legend keys often sit in the upper-left or lower middle/right of the
        # plot area. Users can disable this heuristic when those regions contain
        # real data markers.
        upper_left_legend = x_norm < 0.28 and y_norm < 0.34
        lower_legend = x_norm > 0.25 and y_norm > 0.52
        if legend_position == "upper-left" and upper_left_legend:
            continue
        if legend_position == "lower" and lower_legend:
            continue
        if legend_position == "both" and (upper_left_legend or lower_legend):
            continue

        centers.append((int(round(left + cx)), int(round(top + cy))))

    centers.sort(key=lambda point: (point[0], point[1]))
    return centers


def _color_name(rgb: tuple[int, int, int]) -> str:
    swatch = np.uint8([[list(rgb)]])
    hue = int(cv2.cvtColor(swatch, cv2.COLOR_RGB2HSV)[0, 0, 0])
    if hue < 10 or hue >= 170:
        return "red"
    if hue < 25:
        return "orange"
    if hue < 42:
        return "yellow"
    if hue < 80:
        return "green"
    if hue < 100:
        return "cyan"
    if hue < 135:
        return "blue"
    return "magenta"


def _colored_series(
    crop: np.ndarray,
    data_bbox: tuple[int, int, int, int],
    legend_position: str,
) -> list[Series]:
    hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
    hue = hsv[:, :, 0]
    saturation = hsv[:, :, 1]
    value = hsv[:, :, 2]
    colored = (saturation > 80) & (value > 95)
    if not np.any(colored):
        return []

    hue_bins = np.floor(hue[colored].astype(float) / 10.0).astype(int)
    series: list[Series] = []
    for hue_bin in sorted(set(int(v) for v in hue_bins)):
        low = hue_bin * 10
        high = low + 10
        color_mask = colored & (hue >= low) & (hue < high)
        if int(np.sum(color_mask)) < 80:
            continue
        mask = color_mask.astype("uint8") * 255
        kernel_points = []
        for kernel_size in (9, 11, 13, 15, 17):
            points = _component_centers(
                mask,
                data_bbox,
                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size)),
                min_area=60,
                max_area=4500,
                legend_position=legend_position,
            )
            kernel_points.append(points)
        points = max(kernel_points, key=len)
        if len(points) < 3:
            continue
        median_color = tuple(int(v) for v in np.median(crop[color_mask], axis=0).round())
        label = f"{_color_name(median_color)}_markers"  # type: ignore[arg-type]
        series.append(
            Series(
                label=label,
                color=median_color,  # type: ignore[arg-type]
                points=[],
                pixel_points=points,
                confidence=min(1.0, len(points) / 8.0),
            )
        )
    return series


def _auto_legend_position(crop: np.ndarray) -> str:
    h, w = crop.shape[:2]
    if h == 0 or w == 0:
        return "none"
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
    foreground = (gray < 160) | ((hsv[:, :, 1] > 80) & (hsv[:, :, 2] > 90))
    upper_left = foreground[: int(h * 0.34), : int(w * 0.28)]
    lower = foreground[int(h * 0.52) :, int(w * 0.25) :]
    upper_left_density = float(np.mean(upper_left)) if upper_left.size else 0.0
    lower_density = float(np.mean(lower)) if lower.size else 0.0
    if upper_left_density > 0.08:
        return "upper-left"
    if lower_density > 0.035:
        return "lower"
    return "none"


def extract_marker_series(
    image_rgb: np.ndarray,
    data_bbox: tuple[int, int, int, int],
    reject_legend: bool = True,
    legend_position: str = "auto",
) -> list[Series]:
    left, top, right, bottom = data_bbox
    crop = image_rgb[top:bottom, left:right]
    if crop.size == 0:
        return []

    resolved_legend_position = "none"
    if reject_legend:
        resolved_legend_position = (
            _auto_legend_position(crop) if legend_position == "auto" else legend_position
        )

    series = _colored_series(crop, data_bbox, resolved_legend_position)

    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    spread = crop.max(axis=2) - crop.min(axis=2)
    black_mask = ((gray < 90) & (spread < 60)).astype("uint8") * 255

    black_candidates = []
    for kernel_size in (9, 11, 13, 15, 17):
        black_candidates.append(
            _component_centers(
                black_mask,
                data_bbox,
                cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_size, kernel_size)),
                min_area=120,
                max_area=3500,
                legend_position=resolved_legend_position,
            )
        )
    black_points = max(black_candidates, key=len)

    if black_points:
        series.append(
            Series(
                label="black_markers",
                color=(20, 20, 20),
                points=[],
                pixel_points=black_points,
                confidence=min(1.0, len(black_points) / 8.0),
            )
        )

    by_label: dict[str, Series] = {}
    for item in series:
        label = item.label or "markers"
        current = by_label.get(label)
        if current is None or len(item.pixel_points) > len(current.pixel_points):
            by_label[label] = item
    series = list(by_label.values())
    series.sort(key=lambda item: (item.color[0] + item.color[1] + item.color[2], item.label or ""))
    return series
