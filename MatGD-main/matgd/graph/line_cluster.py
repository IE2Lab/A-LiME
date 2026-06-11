from __future__ import annotations

import cv2
import numpy as np
from sklearn.cluster import DBSCAN

from matgd.models import Series


def _foreground_mask(image_rgb: np.ndarray) -> np.ndarray:
    white = np.all(image_rgb > 245, axis=2)
    gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
    dark_text_like = gray < 35
    saturation = image_rgb.max(axis=2) - image_rgb.min(axis=2)
    colored = saturation > 18
    nonwhite_dark = (~white) & (gray < 210)
    return (colored | nonwhite_dark) & ~dark_text_like


def _trace_points(points_xy: np.ndarray, bbox: tuple[int, int, int, int]) -> list[tuple[int, int]]:
    if len(points_xy) == 0:
        return []
    left, top, _, _ = bbox
    by_x: dict[int, list[int]] = {}
    for x, y in points_xy:
        by_x.setdefault(int(x), []).append(int(y))
    traced = []
    for x in sorted(by_x):
        ys = by_x[x]
        traced.append((left + x, top + int(round(float(np.median(ys))))))
    return traced


def cluster_lines(
    image_rgb: np.ndarray,
    data_bbox: tuple[int, int, int, int],
    min_cluster_pixels: int = 25,
    max_foreground_pixels: int = 20000,
) -> list[Series]:
    left, top, right, bottom = data_bbox
    crop = image_rgb[top:bottom, left:right]
    mask = _foreground_mask(crop)
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return []
    if len(xs) > max_foreground_pixels:
        rng = np.random.default_rng(0)
        keep = rng.choice(len(xs), size=max_foreground_pixels, replace=False)
        xs = xs[keep]
        ys = ys[keep]

    rgb = crop[ys, xs].astype(float)
    xy = np.column_stack([xs, ys]).astype(float)
    h, w = crop.shape[:2]
    spatial = xy / np.array([max(w, 1), max(h, 1)]) * 25.0
    color = rgb / 255.0 * 80.0
    features = np.column_stack([color, spatial])

    eps = 10.0
    min_samples = max(3, min(12, min_cluster_pixels // 3))
    labels = DBSCAN(eps=eps, min_samples=min_samples).fit_predict(features)

    series: list[Series] = []
    for label in sorted(set(labels)):
        if label < 0:
            continue
        idx = np.where(labels == label)[0]
        if len(idx) < min_cluster_pixels:
            continue
        cluster_xy = xy[idx].astype(int)
        cluster_rgb = rgb[idx]
        color_tuple = tuple(int(v) for v in np.median(cluster_rgb, axis=0).round())
        pixel_points = _trace_points(cluster_xy, data_bbox)
        if len(pixel_points) < 2:
            continue
        confidence = min(1.0, len(idx) / max(float(min_cluster_pixels * 8), 1.0))
        series.append(
            Series(
                label=None,
                color=color_tuple,  # type: ignore[arg-type]
                points=[],
                pixel_points=pixel_points,
                confidence=confidence,
            )
        )

    series.sort(key=lambda item: (-len(item.pixel_points), item.color))
    return series
