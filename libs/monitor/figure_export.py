"""Embed a small TrueType subset and the offline chart exporter in each report."""
from __future__ import annotations

import base64
import json
from functools import lru_cache
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path


@lru_cache(maxsize=4)
def _font(characters: str) -> dict:
    # Matplotlib ships DejaVu Sans and depends on fontTools. Avoid importing
    # pyplot or initializing a font cache on scheduled workers.
    from fontTools import subset
    from fontTools.ttLib import TTFont

    directory = Path(find_spec("matplotlib").origin).parent / "mpl-data/fonts/ttf"
    font = TTFont(directory / "DejaVuSans.ttf", recalcTimestamp=False)
    options = subset.Options()
    options.drop_tables += ["FFTM"]
    options.layout_features = []
    options.hinting = False
    options.name_IDs += [13, 14]  # retain the font license and URL
    sub = subset.Subsetter(options=options)
    sub.populate(text=characters)
    sub.subset(font)
    buf = BytesIO()
    font.save(buf)
    scale = 1000 / font["head"].unitsPerEm
    return {
        "ttf": base64.b64encode(buf.getvalue()).decode("ascii"),
        "glyphs": {chr(cp): font.getGlyphID(glyph) for cp, glyph in font.getBestCmap().items()},
        "widths": [round(font["hmtx"][g][0] * scale) for g in font.getGlyphOrder()],
        "bounds": [round(getattr(font["head"], k) * scale) for k in ("xMin", "yMin", "xMax", "yMax")],
        "ascent": round(font["hhea"].ascent * scale),
        "descent": round(font["hhea"].descent * scale),
    }


def export_script(labels) -> str:
    characters = set("·") | {chr(i) for i in range(32, 127)}
    for label in labels:
        characters.update(str(label))
    font = json.dumps(_font("".join(sorted(characters))), separators=(",", ":")).replace("<", r"\u003c")
    return Path(__file__).with_suffix(".js").read_text(encoding="utf-8").replace("__FONT__", font)
