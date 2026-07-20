from __future__ import annotations

import cv2
import numpy as np


def normalize_background(image_rgb: np.ndarray, threshold: int = 245) -> np.ndarray:
    cleaned = image_rgb.copy()
    background = np.all(cleaned >= threshold, axis=2)
    cleaned[background] = (255, 255, 255)
    return cleaned


def remove_grid_like_lines(image_rgb: np.ndarray) -> np.ndarray:
    cleaned = image_rgb.copy()
    gray = cv2.cvtColor(cleaned, cv2.COLOR_RGB2GRAY)
    binary = cv2.threshold(gray, 235, 255, cv2.THRESH_BINARY_INV)[1]
    h, w = gray.shape

    horizontal_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(16, w // 8), 1))
    vertical_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(16, h // 8)))
    horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN, horizontal_kernel)
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, vertical_kernel)
    line_mask = cv2.bitwise_or(horizontal, vertical)

    # Only remove pale grid lines. Dark axes and data traces are handled elsewhere.
    pale = np.all(cleaned > 150, axis=2)
    cleaned[(line_mask > 0) & pale] = (255, 255, 255)
    return cleaned
