from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class AxisSplit:
    data_bbox: tuple[int, int, int, int]
    x_axis_line: tuple[int, int, int, int] | None
    y_axis_line: tuple[int, int, int, int] | None
    confidence: float


def _line_mask(gray: np.ndarray, orientation: str) -> np.ndarray:
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 8
    )
    h, w = gray.shape
    if orientation == "horizontal":
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(12, w // 12), 1))
    else:
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(12, h // 12)))
    opened = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
    return opened


def _segments(mask: np.ndarray, orientation: str) -> list[tuple[int, int, int, int]]:
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    segments: list[tuple[int, int, int, int]] = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if orientation == "horizontal" and w >= max(20, mask.shape[1] // 8):
            segments.append((x, y + h // 2, x + w, y + h // 2))
        if orientation == "vertical" and h >= max(20, mask.shape[0] // 8):
            segments.append((x + w // 2, y, x + w // 2, y + h))
    return segments


def split_axes(image_rgb: np.ndarray) -> AxisSplit:
    gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    horizontal = _segments(_line_mask(gray, "horizontal"), "horizontal")
    vertical = _segments(_line_mask(gray, "vertical"), "vertical")

    x_candidates = [line for line in horizontal if line[1] > h * 0.35]
    y_candidates = [line for line in vertical if line[0] < w * 0.65]

    x_line = max(x_candidates, key=lambda line: (line[2] - line[0], line[1]), default=None)
    y_line = max(y_candidates, key=lambda line: (line[3] - line[1], -line[0]), default=None)

    warnings_confidence = 1.0
    if x_line is None:
        x_axis_y = int(h * 0.88)
        warnings_confidence *= 0.55
    else:
        x_axis_y = x_line[1]
    if y_line is None:
        y_axis_x = int(w * 0.12)
        warnings_confidence *= 0.55
    else:
        y_axis_x = y_line[0]

    left = max(0, y_axis_x + 1)
    bottom = min(h, x_axis_y)
    right = w
    top = 0

    if x_line is not None:
        right = min(w, max(x_line[2], left + 5))
        left = max(0, min(left, x_line[0]))
    if y_line is not None:
        top = max(0, min(y_line[1], bottom - 5))
        bottom = min(h, max(bottom, y_line[3]))

    if right - left < 20 or bottom - top < 20:
        left, top, right, bottom = int(w * 0.12), int(h * 0.08), int(w * 0.94), int(h * 0.88)
        warnings_confidence *= 0.45

    return AxisSplit(
        data_bbox=(left, top, right, bottom),
        x_axis_line=x_line,
        y_axis_line=y_line,
        confidence=warnings_confidence,
    )
