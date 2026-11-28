from __future__ import annotations

from dataclasses import dataclass
import re

import cv2
import numpy as np
import pytesseract
from PIL import Image


@dataclass(frozen=True)
class AxisCalibration:
    axis: str
    slope: float
    intercept: float
    tick_values: list[float]
    tick_pixels: list[float]

    def value_at(self, pixel: float) -> float:
        return self.slope * pixel + self.intercept


@dataclass(frozen=True)
class AxisText:
    label: str | None
    unit: str | None
    raw_text: str


_NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")


def _prepare_crop(crop_rgb: np.ndarray) -> Image.Image:
    if crop_rgb.size == 0:
        return Image.fromarray(np.zeros((1, 1), dtype=np.uint8))
    gray = cv2.cvtColor(crop_rgb, cv2.COLOR_RGB2GRAY)
    gray = cv2.resize(gray, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    threshold = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
    return Image.fromarray(threshold)


def _parse_number(text: str) -> float | None:
    cleaned = (
        text.strip()
        .replace(",", ".")
        .replace("−", "-")
        .replace("–", "-")
        .replace("O", "0")
        .replace("o", "0")
    )
    cleaned = re.sub(r"[^0-9.+-]", "", cleaned)
    if not cleaned or not _NUMBER_RE.match(cleaned):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _ocr_text(crop_rgb: np.ndarray) -> str:
    prepared = _prepare_crop(crop_rgb)
    candidates: list[str] = []
    for psm in (7, 6, 11, 12, 13):
        text = pytesseract.image_to_string(prepared, config=f"--psm {psm}")
        cleaned = " ".join(text.split())
        if cleaned:
            candidates.append(cleaned)
    if not candidates:
        return ""

    def score(text: str) -> tuple[int, int, int]:
        alpha = sum(ch.isalpha() for ch in text)
        unit_bonus = 8 if any(ch in text for ch in "()[]") else 0
        noise = sum(ch in "|_=~" for ch in text)
        return (unit_bonus + alpha - noise * 3, -len(text), alpha)

    return max(candidates, key=score)


def _normalize_axis_text(text: str) -> str:
    normalized = text.strip()
    replacements = {
        "CQO»": "CO2",
        "CQO": "CO2",
        "CO»": "CO2",
        "COz": "CO2",
        "CQa": "CO2",
        "CHz4": "CH4",
        "CH 4": "CH4",
        "CH uptake": "CH4 uptake",
        "KPa": "kPa",
        "em?": "cm3",
        "em°": "cm3",
        "em”": "cm3",
        'em"': "cm3",
        "em™": "cm3",
        "fen”": "cm3",
        "fem™": "cm3",
        "fcm3": "cm3",
        "STPY": "STP)/",
    }
    for old, new in replacements.items():
        normalized = normalized.replace(old, new)
    normalized = normalized.replace("{", ")").replace("}", ")")
    normalized = normalized.replace("]", ")")
    normalized = normalized.replace("[", "(")
    normalized = re.sub(r"cm3\s*\(?STP\)?/?\s*cm3", "cm3(STP)/cm3", normalized)
    normalized = re.sub(r"cm3\s*\(?STP\)?/?", "cm3(STP)/", normalized)
    normalized = normalized.replace("STP)/cm3", "STP)/cm3")
    normalized = normalized.replace("STP)/", "STP)/")
    normalized = re.sub(r"^[^A-Za-z0-9]+", "", normalized)
    normalized = re.sub(r"[^A-Za-z0-9)\]]+$", "", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    normalized = normalized.replace("( ", "(").replace(" )", ")")
    return normalized.strip()


def _parse_axis_text(text: str) -> AxisText:
    normalized = _normalize_axis_text(text)
    if not normalized:
        return AxisText(label=None, unit=None, raw_text=text)

    sci_unit = re.search(r"(cm3\(STP\)/cm3)", normalized)
    if sci_unit:
        label = normalized[: sci_unit.start()].strip(" :-([")
        return AxisText(label=label or None, unit=sci_unit.group(1), raw_text=text)

    groups = list(re.finditer(r"\(([^()]*(?:\([^()]*\)[^()]*)*)\)", normalized))
    if groups:
        group = groups[-1]
        label = normalized[: group.start()].strip(" :-")
        unit = group.group(1).strip()
        return AxisText(label=label or None, unit=unit or None, raw_text=text)

    return AxisText(label=normalized, unit=None, raw_text=text)


def _ocr_numeric_boxes(
    crop_rgb: np.ndarray,
    origin_x: int,
    origin_y: int,
    axis: str,
) -> list[tuple[float, float, float, float]]:
    prepared = _prepare_crop(crop_rgb)
    scale = 2.5
    best_boxes: list[tuple[float, float, float, float]] = []
    for psm in (11, 6):
        config = f"--psm {psm} -c tessedit_char_whitelist=0123456789.-"
        data = pytesseract.image_to_data(
            prepared,
            config=config,
            output_type=pytesseract.Output.DICT,
        )
        boxes: list[tuple[float, float, float, float]] = []
        for i, text in enumerate(data.get("text", [])):
            value = _parse_number(text)
            if value is None:
                continue
            try:
                confidence = float(data["conf"][i])
            except ValueError:
                confidence = -1.0
            if confidence >= 0 and confidence < 20:
                continue
            x = origin_x + (data["left"][i] + data["width"][i] / 2) / scale
            y = origin_y + (data["top"][i] + data["height"][i] / 2) / scale
            pixel = x if axis == "x" else y
            boxes.append((pixel, value, x, y))
        if len(boxes) >= 3:
            return boxes
        if len(boxes) > len(best_boxes):
            best_boxes = boxes
    return best_boxes


def _dedupe_ticks(ticks: list[tuple[float, float, float, float]]) -> list[tuple[float, float]]:
    by_value: dict[float, list[float]] = {}
    for pixel, value, _, _ in ticks:
        by_value.setdefault(value, []).append(pixel)
    deduped = [(float(np.median(pixels)), value) for value, pixels in by_value.items()]
    deduped.sort(key=lambda item: item[0])
    return deduped


def _fit_axis(axis: str, ticks: list[tuple[float, float]]) -> AxisCalibration | None:
    if len(ticks) < 2:
        return None
    pixels = np.array([tick[0] for tick in ticks], dtype=float)
    values = np.array([tick[1] for tick in ticks], dtype=float)
    if axis == "x":
        order = np.argsort(pixels)
    else:
        order = np.argsort(pixels)
    pixels = pixels[order]
    values = values[order]
    if len(pixels) >= 3:
        monotonic_keep = np.ones(len(values), dtype=bool)
        if axis == "x":
            for i in range(1, len(values)):
                if values[i] < values[i - 1]:
                    monotonic_keep[i] = False
        else:
            for i in range(1, len(values)):
                if values[i] > values[i - 1]:
                    monotonic_keep[i] = False
        if np.sum(monotonic_keep) >= 2:
            pixels = pixels[monotonic_keep]
            values = values[monotonic_keep]

    # Drop duplicate pixel positions and obvious non-axis fragments.
    keep = np.ones(len(pixels), dtype=bool)
    for i in range(len(pixels)):
        if np.sum(np.abs(pixels - pixels[i]) < 3) > 1:
            group = np.where(np.abs(pixels - pixels[i]) < 3)[0]
            best = group[np.argmax(np.abs(values[group]))]
            keep[group] = False
            keep[best] = True
    pixels = pixels[keep]
    values = values[keep]
    if len(pixels) < 2:
        return None

    if len(pixels) >= 4:
        slope0, intercept0 = np.polyfit(pixels, values, 1)
        predicted0 = slope0 * pixels + intercept0
        residual0 = np.abs(predicted0 - values)
        value_span0 = max(float(np.ptp(values)), 1.0)
        good0 = residual0 <= max(3.0, value_span0 * 0.06)
        if np.sum(good0) >= 3:
            pixels = pixels[good0]
            values = values[good0]

    slope, intercept = np.polyfit(pixels, values, 1)
    predicted = slope * pixels + intercept
    residual = np.abs(predicted - values)
    value_span = max(float(np.ptp(values)), 1.0)
    good = residual <= max(2.0, value_span * 0.08)
    if np.sum(good) >= 2 and np.sum(good) < len(good):
        pixels = pixels[good]
        values = values[good]
        slope, intercept = np.polyfit(pixels, values, 1)

    if axis == "x" and slope <= 0:
        return None
    if axis == "y" and slope >= 0:
        return None

    order = np.argsort(pixels)
    return AxisCalibration(
        axis=axis,
        slope=float(slope),
        intercept=float(intercept),
        tick_values=[float(v) for v in values[order]],
        tick_pixels=[float(p) for p in pixels[order]],
    )


def calibrate_axes_with_ocr(
    image_rgb: np.ndarray,
    data_bbox: tuple[int, int, int, int],
) -> tuple[AxisCalibration | None, AxisCalibration | None, list[str]]:
    left, top, right, bottom = data_bbox
    h, w = image_rgb.shape[:2]
    warnings: list[str] = []

    x_y1 = min(h, bottom + 1)
    x_y2 = min(h, bottom + max(60, int(h * 0.16)))
    x_x1 = max(0, left - 35)
    x_x2 = min(w, right + 35)
    x_crop = image_rgb[x_y1:x_y2, x_x1:x_x2]

    y_x1 = max(0, left - max(90, int(w * 0.12)))
    y_x2 = max(0, left - 2)
    y_y1 = max(0, top - 25)
    y_y2 = min(h, bottom + 25)
    y_crop = image_rgb[y_y1:y_y2, y_x1:y_x2]

    x_ticks = _dedupe_ticks(_ocr_numeric_boxes(x_crop, x_x1, x_y1, "x"))
    y_ticks = _dedupe_ticks(_ocr_numeric_boxes(y_crop, y_x1, y_y1, "y"))

    x_cal = _fit_axis("x", x_ticks)
    y_cal = _fit_axis("y", y_ticks)

    if x_cal is None:
        warnings.append("OCR could not calibrate x-axis ticks.")
    if y_cal is None:
        warnings.append("OCR could not calibrate y-axis ticks.")
    return x_cal, y_cal, warnings


def calibrate_y_ticks(image_rgb, data_bbox, side):
    """Read the tick column at several widths to isolate it from rotated titles."""
    left, top, right, bottom = data_bbox
    h, w = image_rgb.shape[:2]
    y0, y1 = max(0, top - 25), min(h, bottom + 25)
    fits = []
    for width in dict.fromkeys(max(24, int(frac*w)) for frac in (.032, .05, .08, .12)):
        x0, x1 = ((max(0, left-width), left-2) if side == "left"
                  else (right+2, min(w, right+width)))
        if x1 <= x0:
            continue
        boxes = _ocr_numeric_boxes(image_rgb[y0:y1, x0:x1], x0, y0, "y")
        fit = _fit_axis("y", _dedupe_ticks(boxes))
        if fit:
            residual = np.max(np.abs(fit.value_at(np.array(fit.tick_pixels)) - fit.tick_values))
            span = np.ptp(fit.tick_values)
            if span and residual < .025 * span and np.ptp(fit.tick_pixels) >= .25 * (bottom-top):
                fits.append(fit)
    return max(fits, key=lambda f: (len(f.tick_values), np.ptp(f.tick_pixels)), default=None)


def recognize_axis_labels(
    image_rgb: np.ndarray,
    data_bbox: tuple[int, int, int, int],
) -> tuple[AxisText, AxisText, list[str]]:
    left, top, right, bottom = data_bbox
    h, w = image_rgb.shape[:2]
    warnings: list[str] = []

    x_y1 = min(h, bottom + max(65, int(h * 0.055)))
    x_y2 = h
    x_x1 = max(0, left)
    x_x2 = min(w, right)
    x_crop = image_rgb[x_y1:x_y2, x_x1:x_x2]

    y_x1 = 0
    y_x2 = max(1, left - max(45, int(w * 0.035)))
    y_y1 = max(0, top)
    y_y2 = min(h, bottom)
    y_crop = image_rgb[y_y1:y_y2, y_x1:y_x2]
    if y_crop.size:
        # y_crop = cv2.rotate(y_crop, cv2.ROTATE_90_CLOCKWISE)
        # NEW:
        h, w = y_crop.shape[:2]
        center = (w // 2, h // 2)
        rotation_matrix = cv2.getRotationMatrix2D(center, -90, 1.0)
        y_crop = cv2.warpAffine(y_crop, rotation_matrix, (h, w))

    x_text = _parse_axis_text(_ocr_text(x_crop))
    y_text = _parse_axis_text(_ocr_text(y_crop))

    if x_text.label is None:
        warnings.append("OCR could not read x-axis label.")
    if y_text.label is None:
        warnings.append("OCR could not read y-axis label.")
    return x_text, y_text, warnings
