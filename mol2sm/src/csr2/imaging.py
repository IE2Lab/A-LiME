"""Rasterization and candidate regions; all boxes use top-left coordinates."""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps


def load_image(path: Path, page: int = 1, dpi: int = 450) -> Image.Image:
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        raise ValueError("page must be a positive one-based integer")
    if not 72 <= dpi <= 1200:
        raise ValueError("dpi must be between 72 and 1200")
    if path.suffix.lower() == ".pdf":
        import pypdfium2 as pdfium

        with pdfium.PdfDocument(path) as doc:
            if not 1 <= page <= len(doc):
                raise ValueError(f"page must be between 1 and {len(doc)} (one-based)")
            pdf_page = doc[page - 1]
            try:
                bitmap = pdf_page.render(scale=dpi / 72)
                try:
                    image = bitmap.to_pil().convert("RGB").copy()
                finally:
                    bitmap.close()
            finally:
                pdf_page.close()
        return image
    if page != 1:
        raise ValueError("page applies only to PDF inputs")
    with Image.open(path) as source:
        rgba = ImageOps.exif_transpose(source).convert("RGBA")
        background = Image.new("RGBA", rgba.size, "white")
        return Image.alpha_composite(background, rgba).convert("RGB")


def pixel_box(box, size, units="normalized") -> tuple[int, int, int, int]:
    if len(box) != 4 or not all(math.isfinite(float(v)) for v in box):
        raise ValueError("a box must contain four finite numbers: left, top, right, bottom")
    x0, y0, x1, y1 = map(float, box)
    w, h = size
    if units == "normalized":
        x0, x1, y0, y1 = x0 * w, x1 * w, y0 * h, y1 * h
    elif units != "pixels":
        raise ValueError("units must be 'normalized' or 'pixels'")
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise ValueError(f"box must be inside the {w} x {h} image with positive area")
    return math.floor(x0), math.floor(y0), math.ceil(x1), math.ceil(y1)


def candidate_boxes(image: Image.Image, join: int = 12, min_area: int = 150):
    """Heuristic ink grouping, NOT a trained chemical structure detector.

    Work at fixed scale so behavior is approximately independent of PDF DPI.
    Text, charts and arrows can be returned. Use reviewed regions for dense figures.
    """
    if join < 1 or min_area < 1:
        raise ValueError("join and min_area must be positive")
    scale = min(1.0, 1600 / max(image.size))
    small = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))))
    gray = np.asarray(small.convert("L"))
    mask = (gray < 185).astype(np.uint8) * 255
    connected = cv2.dilate(mask, np.ones((join, join), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(connected)
    boxes = []
    for x, y, w, h, area in stats[1:count]:
        if area < min_area or w < 18 or h < 10:
            continue
        pad = 3
        boxes.append(
            (
                max(0, math.floor((x - pad) / scale)),
                max(0, math.floor((y - pad) / scale)),
                min(image.width, math.ceil((x + w + pad) / scale)),
                min(image.height, math.ceil((y + h + pad) / scale)),
            )
        )
    return sorted(boxes, key=lambda b: (b[1], b[0]))


def black_ink_only(image: Image.Image) -> Image.Image:
    """Opt-in removal of colored annotations. Never use for colored atom labels."""
    pixels = np.asarray(image.convert("RGB")).copy()
    chroma = pixels.max(axis=2).astype(int) - pixels.min(axis=2).astype(int)
    pixels[chroma > 25] = 255
    return Image.fromarray(pixels)
