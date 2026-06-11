from __future__ import annotations

import cv2
import numpy as np

from matgd.models import GraphResult


def draw_debug_overlay(image_rgb: np.ndarray, result: GraphResult) -> np.ndarray:
    overlay = image_rgb.copy()
    left, top, right, bottom = result.data_bbox
    cv2.rectangle(overlay, (left, top), (right, bottom), (40, 180, 80), 2)

    for index, series in enumerate(result.series):
        color = tuple(int(v) for v in series.color)
        points = series.pixel_points
        for start, end in zip(points, points[1:]):
            cv2.line(overlay, start, end, color, 2)
        if points:
            cv2.putText(
                overlay,
                str(index),
                points[0],
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                color,
                2,
                cv2.LINE_AA,
            )
    return overlay
