"""Locate the panels of a composite figure so each can be read on its own.

A vision model sees a figure at a bounded size, so a panel that fills a sixth
of it arrives with a sixth of the detail. This module finds where a panel is,
from the pixels alone and without any model call:

1. ``find_labels`` reads the panel letters ("a", "(b)", "C)") with Tesseract.
2. ``split_panels`` cuts the figure between them along empty strips, so a cut
   does not run through a curve or an axis, and lets neighbouring regions
   overlap a little, because an axis title is often level with the next
   panel's letter.

Nothing is guessed. A panel whose letter is not found, or that no empty strip
separates from its neighbours, is returned together with them or not at all,
and the caller then uses the larger region or the whole figure.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

Box = tuple[int, int, int, int]  # x0, y0, x1, y1

_INK = 200                 # grey level below which a pixel is not background
_DARK = 120                # ... and below which it can belong to a letter
_LABEL_HEIGHT = (0.006, 0.035)   # of the figure's longer side
_MAX_CANDIDATES = 400
_LABEL_OFFSET = 2.5        # label heights between a panel's edge and its label
# Label heights by which regions overlap: how far the one before reaches past
# the next label's edge, and how far that label's region reaches back. Indexed
# by direction (0: columns, 1: rows).
_OVERLAP = ((1.0, 1.0), (1.3, 2.5))
# A frame line cut by a panel box: the share of the box it fills up to the edge,
# how far it goes on beyond, the most of the edge such lines can take up, and
# the margin kept after the line's end for tick labels and the axis title.
_FRAME_INSIDE, _FRAME_BEYOND, _FRAME_MAX_SHARE, _FRAME_MARGIN = 0.3, 0.05, 0.03, 0.12
# Tesseract reads a letter whose cases look alike as both at once ("Cc").
_LABEL_RE = re.compile(r"[\(\[]?([A-Za-z])\1?[\)\]\.]?", re.IGNORECASE)


def caption_letters(caption: str) -> list[str]:
    """Panel letters a caption describes: the longest run a, b, c ... in it.

    All in one case, so "1 C corresponds to ..." is not read as a panel c.
    """
    tokens = [(m.start(), m.group(1) or m.group(2)) for m in re.finditer(
        r"\(([A-Za-z])(?:[,\-–][^)]*)?\)|(?<![\w\-–])([A-Za-z])(?=[\s,)–\-])", caption or "")]
    longest: list[str] = []
    for start in ("a", "A"):
        letters, position = [], -1
        for code in range(ord(start), ord(start) + 26):
            found = next((p for p, letter in tokens if letter == chr(code) and p > position), None)
            if found is None:
                break
            letters.append(chr(code).lower())
            position = found
        if len(letters) > len(longest):
            longest = letters
    return longest


def _candidates(gray) -> list[Box]:
    """Isolated dark marks of panel-letter size, brackets joined to their letter."""
    import cv2
    import numpy as np

    height, width = gray.shape
    side = max(height, width)
    dark = (gray < _DARK).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    marks = sorted((int(x), int(y), int(x + w), int(y + h)) for x, y, w, h, area in stats[1:]
                   if _LABEL_HEIGHT[0] * side <= h <= _LABEL_HEIGHT[1] * side
                   and 0.15 * h <= w <= 1.5 * h and area > 0.15 * w * h)
    joined, used = [], set()
    for i, (x0, y0, x1, y1) in enumerate(marks):
        if i in used:
            continue
        for j in range(i + 1, len(marks)):
            a0, b0, a1, b1 = marks[j]
            if a0 - x1 > 0.45 * (y1 - y0):
                break
            if j not in used and min(y1, b1) - max(y0, b0) > 0.4 * min(y1 - y0, b1 - b0):
                used.add(j)
                x1, y0, y1 = max(x1, a1), min(y0, b0), max(y1, b1)
        joined.append((x0, y0, x1, y1))
    isolated = []
    for x0, y0, x1, y1 in joined:
        h = y1 - y0
        if x1 - x0 > 2.6 * h:
            continue
        margin = int(0.45 * h)
        ring = dark[max(0, y0 - margin):y1 + margin, max(0, x0 - margin):x1 + margin].sum()
        if int(ring) - int(dark[y0:y1, x0:x1].sum()) <= 0.02 * (x1 - x0) * h:
            isolated.append((x0, y0, x1, y1))
    return isolated


def _read_letter(gray, box: Box, letters: str) -> str | None:
    import cv2
    import pytesseract

    x0, y0, x1, y1 = box
    crop = gray[max(0, y0 - 2):y1 + 2, max(0, x0 - 2):x1 + 2]
    scale = 64 / (y1 - y0)
    crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    crop = cv2.copyMakeBorder(crop, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=255)
    text = pytesseract.image_to_string(crop, config="--psm 8").strip()
    match = _LABEL_RE.fullmatch(text)
    letter = match.group(1).lower() if match else None
    return letter if letter and letter in letters else None


def find_labels(gray, letters: list[str]) -> dict[str, Box]:
    """Where each of ``letters`` is printed as a panel label.

    A letter is kept only when it is unambiguous: labels of one figure share a
    size, and read left to right and top to bottom in alphabetical order.
    """
    allowed = "".join(letters)
    found: dict[str, list[Box]] = {}
    candidates = _candidates(gray)
    if len(candidates) > _MAX_CANDIDATES:
        return {}
    for box in candidates:
        letter = _read_letter(gray, box, allowed)
        if letter:
            found.setdefault(letter, []).append(box)
    return _consistent(found, letters)


def _consistent(found: dict[str, list[Box]], letters: list[str]) -> dict[str, Box]:
    """The largest in-order choice of one mark per letter."""
    # "b" and "d" are taller than "a" and "c"; widths vary as well.
    def same_style(p: Box, q: Box) -> bool:
        a, b = sorted((p[3] - p[1], q[3] - q[1]))
        return b <= 1.7 * a

    def after(p: Box, q: Box) -> bool:
        """``q`` follows ``p`` in reading order (next row, or right in the same one)."""
        tall = max(p[3] - p[1], q[3] - q[1])
        if abs(q[3] - p[3]) <= 1.5 * tall:
            return q[0] > p[2]
        return q[1] > p[3] or q[0] > p[2]

    best: list[tuple[str, Box]] = []
    # Beam over letters; a letter may be skipped when none of its marks fit.
    states: list[list[tuple[str, Box]]] = [[]]
    for letter in letters:
        grown = []
        for state in states:
            for box in found.get(letter, []):
                if all(same_style(b, box) and after(b, box) for _, b in state):
                    grown.append(state + [(letter, box)])
            grown.append(state)
        grown.sort(key=lambda s: -len(s))
        states = grown[:200]
    if states:
        top = [s for s in states if len(s) == len(states[0])]
        best = top[0]
        # Letters that differ between equally good choices are ambiguous.
        agreed = set(best)
        for state in top[1:]:
            agreed &= set(state)
        best = [item for item in best if item in agreed]
    return dict(best)


def split_panels(gray, labels: dict[str, Box]) -> dict[str, Box]:
    """The region of each label, cut along empty strips.

    Labels that no empty strip separates share one region.
    """
    import numpy as np

    ink = gray < _INK
    height, width = gray.shape
    regions: dict[str, Box] = {}

    def strips(profile, origin) -> list[tuple[int, int]]:
        blank = np.flatnonzero(~profile)
        if not len(blank):
            return []
        runs = np.split(blank, np.flatnonzero(np.diff(blank) > 1) + 1)
        return [(int(r[0]) + origin, int(r[-1]) + 1 + origin) for r in runs if len(r) >= 2]

    def cut(box: Box, inside: dict[str, Box]):
        """The widest usable cut: ``(width, lo, strip, end, size, first, second)``."""
        x0, y0, x1, y1 = box
        area = ink[y0:y1, x0:x1]
        best = None
        for lo in (1, 0):                        # 1: between rows, 0: between columns
            blank = strips(area.any(axis=lo), box[lo])
            ordered = sorted(inside.items(), key=lambda item: item[1][lo])
            for k in range(1, len(ordered)):
                first, second = dict(ordered[:k]), dict(ordered[k:])
                start = max(b[lo + 2] for b in first.values())
                end = min(b[lo] for b in second.values())
                between = [g for g in blank if g[0] >= start and g[1] <= end + 1]
                if not between:
                    continue
                # A label is the first thing in its panel, give or take an
                # axis title, so the panel starts right after a strip. When
                # it does not, the label sits inside the axes or the label
                # of a panel in between was missed.
                size = max(b[3] - b[1] for b in second.values())
                strip = between[-1]
                if end - strip[1] > _LABEL_OFFSET * size:
                    continue
                if best is None or strip[1] - strip[0] > best[0]:
                    best = (strip[1] - strip[0], lo, strip, end, size, first, second)
        return best

    def recurse(box: Box, crop: Box, inside: dict[str, Box]) -> None:
        found = cut(box, inside) if len(inside) > 1 else None
        if found is None:
            for letter in inside:
                regions[letter] = crop
            return
        _, lo, (at, flush), end, size, first, second = found
        limits = (width, height)
        for part, side, edge, core in (
                (first, lo + 2, min(crop[lo + 2], limits[lo], int(end + _OVERLAP[lo][0] * size)), at),
                (second, lo, max(crop[lo], 0, int(flush - _OVERLAP[lo][1] * size)), at)):
            part_box, part_crop = list(box), list(crop)
            part_box[side], part_crop[side] = core, edge
            recurse(tuple(part_box), tuple(part_crop), part)

    if labels:
        whole = (0, 0, width, height)
        recurse(whole, whole, labels)
    return regions


def grow_past_frame(gray, box: Box) -> Box:
    """``box`` with a top or bottom edge that cuts through a plot moved past it.

    A model's panel box can stop halfway down a plot, which loses the x-axis
    and every reading below the cut. The frame gives it away: a thin vertical
    line that fills the box up to the edge and carries on beyond it. The edge
    moves to the end of that line, plus a margin for the tick labels and axis
    title that follow. Left and right edges are not checked: a horizontal line
    crossing one is as often the neighbouring panel's.
    """
    import numpy as np

    left, top, right, bottom = box

    def grown(area, low: int, high: int) -> int:
        size = high - low
        beyond = max(3, int(_FRAME_BEYOND * size))
        if size <= 0 or high + beyond > len(area):
            return high
        strip = area[high - int(_FRAME_INSIDE * size):high + beyond]
        lines = np.flatnonzero(strip.all(axis=0))
        # Many solid columns are a photo or a filled area, not a frame.
        if not len(lines) or len(lines) > _FRAME_MAX_SHARE * strip.shape[1]:
            return high
        end = high + max(int(np.argmin(line)) if not line.all() else len(line)
                         for line in area[high:, lines].T)
        return min(len(area), end + int(_FRAME_MARGIN * (end - low)))

    ink = gray[:, left:right] < _INK
    height = len(ink)
    new_top = height - grown(ink[::-1], height - bottom, height - top)
    return left, new_top, right, grown(ink, top, bottom)


def locate_panels(image_path: str | Path, caption: str, wanted: list[str]) -> dict[str, Box]:
    """Pixel regions of the ``wanted`` panels that could be located.

    Empty when Tesseract or OpenCV is missing, when the caption names fewer
    than two panels, or when nothing smaller than the figure was found.
    """
    letters = caption_letters(caption)
    if len(letters) < 2:
        return {}
    try:
        import cv2
        import numpy as np

        # imdecode copes with non-ASCII paths, which imread does not everywhere.
        data = np.fromfile(str(image_path), dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
        if image is None:
            return {}
        labels = find_labels(image, letters)
        regions = split_panels(image, labels)
    except Exception as exc:
        logger.warning("Panel location failed for %s: %s", image_path, exc)
        return {}
    height, width = image.shape
    return {letter: regions[letter] for letter in wanted
            if letter in regions and regions[letter] != (0, 0, width, height)}
