"""Recover the symbols that PDF text extraction loses.

RSC and Elsevier typeset symbols in "Advent" fonts whose glyphs carry no
Unicode mapping, or a wrong one. Extracted text then reads
``0.053 mS cm(cid:3)1`` for 0.053 mS cm⁻¹, ``(o0 1C)`` for (<0 °C) and
``30 position`` for 3′ position: every exponent sign is lost and no unit or
comparison survives. The glyph *names* inside these fonts are stable
(``C0``, ``C2``, ``o``, ``one``), so the fix is a table from font + glyph
name to the character it draws, applied to both PDF backends:

* pdfminer (used by ChemDataExtractor for the body text) through
  :func:`install_pdfminer_hook`;
* PyMuPDF (used for captions and figure location) through
  :func:`pymupdf_char_maps` and :func:`span_text`.

Only glyphs confirmed from their context in a real paper are listed;
``AdvP4C4E74`` follows TeX's ``cmsy`` layout (glyph ``C<n>`` is cmsy slot n,
and its ``zero`` slot is the prime).

:func:`clean_pdf_text` repairs the other two things that break phrase
matching in PDF text: ligatures (``eﬃciency``) and words hyphenated across a
line break (``Cou-\\nlombic``).
"""

from __future__ import annotations

import re

ADVENT_GLYPHS: dict[str, dict[str, str]] = {
    "AdvP4C4E74": {"C0": "−", "C1": "·", "C2": "×", "C6": "±", "C7": "∓",
                   "zero": "′"},
    "AdvEls-ent4": {"o": "<"},
    "AdvEls-ent5": {"one": "°", "Z": "≥"},
    "AdvEls-ent7": {"E": "≈"},
    "AdvPi1": {"m": "µ"},
}

_BASE_ENCODING_COLUMN = {"StandardEncoding": 1, "MacRomanEncoding": 2,
                         "WinAnsiEncoding": 3, "PDFDocEncoding": 4}

_LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl",
              "ﬅ": "st", "ﬆ": "st"}
_LIGATURE_RE = re.compile("|".join(_LIGATURES))
# "Cou-\nlombic" -> "Coulombic". Only a lowercase letter on both sides, so
# "Li-\nNMC" and "0.5-\n1.0" keep their hyphen.
_LINE_HYPHEN_RE = re.compile(r"(?<=[a-z])-\n(?=[a-z])")


def _base_font(name: str) -> str:
    """``GKOMEB+AdvP4C4E74`` -> ``AdvP4C4E74`` (drop the subset tag)."""
    return name.split("+", 1)[-1]


def _code_to_glyph(encoding_name: str | None, differences) -> dict[int, str]:
    """Glyph name for each character code of a simple (single-byte) font."""
    from pdfminer.latin_enc import ENCODING

    column = _BASE_ENCODING_COLUMN.get(encoding_name or "", 1)
    glyphs = {row[column]: row[0] for row in ENCODING if row[column] is not None}
    code = None
    for item in differences or ():
        if isinstance(item, int):
            code = item
        elif code is not None:
            glyphs[code] = str(item)
            code += 1
    return glyphs


def glyph_overrides(font_name: str, encoding_name: str | None,
                    differences=()) -> dict[int, str]:
    """``{character code: correct character}`` for a known symbol font."""
    table = ADVENT_GLYPHS.get(_base_font(font_name))
    if not table:
        return {}
    return {code: table[glyph]
            for code, glyph in _code_to_glyph(encoding_name, differences).items()
            if glyph in table}


def clean_pdf_text(text: str) -> str:
    """Expand ligatures and re-join words hyphenated across a line break."""
    if not text:
        return text
    text = _LIGATURE_RE.sub(lambda m: _LIGATURES[m.group()], text)
    return _LINE_HYPHEN_RE.sub("", text)


# --------------------------------------------------------------------- pdfminer

_PDFMINER_HOOKED = False


def install_pdfminer_hook() -> None:
    """Make pdfminer decode the Advent symbol glyphs. Safe to call repeatedly."""
    global _PDFMINER_HOOKED
    if _PDFMINER_HOOKED:
        return
    from pdfminer import pdffont
    from pdfminer.pdftypes import list_value, resolve1
    from pdfminer.psparser import literal_name

    original_init = pdffont.PDFType1Font.__init__

    def __init__(self, rsrcmgr, spec):
        original_init(self, rsrcmgr, spec)
        if _base_font(getattr(self, "basefont", "")) not in ADVENT_GLYPHS:
            return
        encoding = resolve1(spec.get("Encoding"))
        if isinstance(encoding, dict):
            name = literal_name(encoding.get("BaseEncoding", "StandardEncoding"))
            differences = [item if isinstance(item, int) else literal_name(item)
                           for item in list_value(encoding.get("Differences", []))]
        else:
            name = literal_name(encoding) if encoding is not None else None
            differences = []
        overrides = glyph_overrides(self.basefont, name, differences)
        if not overrides:
            return
        self.cid2unicode = {**self.cid2unicode, **overrides}
        # The font's own ToUnicode map is consulted first and is what is
        # wrong (it maps the prime glyph to "0"), so drop those entries.
        if self.unicode_map is not None:
            for code in overrides:
                self.unicode_map.cid2unichr.pop(code, None)

    pdffont.PDFType1Font.__init__ = __init__
    _PDFMINER_HOOKED = True


# ---------------------------------------------------------------------- PyMuPDF

_DIFFERENCES_TOKEN_RE = re.compile(r"/([^\s/\[\]]+)|(\d+)")


def pymupdf_char_maps(doc) -> dict[str, dict[str, str]]:
    """``{font name: {extracted char: correct char}}`` for a PyMuPDF document.

    PyMuPDF reports a glyph it cannot map as ``chr(code)`` and a mapped one
    as its (wrong) Unicode value; for the ASCII codes these fonts use the two
    coincide, so keying on ``chr(code)`` covers both.
    """
    maps: dict[str, dict[str, str]] = {}
    seen: set[int] = set()
    for page in doc:
        for xref, _ext, _type, basefont, *_ in page.get_fonts(full=True):
            if xref in seen or _base_font(basefont) not in ADVENT_GLYPHS:
                continue
            seen.add(xref)
            encoding_name, differences = _pymupdf_encoding(doc, xref)
            overrides = glyph_overrides(basefont, encoding_name, differences)
            if overrides:
                maps.setdefault(_base_font(basefont), {}).update(
                    {chr(code): char for code, char in overrides.items() if code < 128})
    return maps


def _pymupdf_encoding(doc, font_xref: int) -> tuple[str | None, list]:
    kind, value = doc.xref_get_key(font_xref, "Encoding")
    if kind == "name":
        return value.lstrip("/"), []
    if kind == "xref":
        value = doc.xref_object(int(value.split()[0]))
    elif kind != "dict":
        return None, []
    base = re.search(r"/BaseEncoding\s*/(\w+)", value)
    diff = re.search(r"/Differences\s*\[(.*?)\]", value, re.DOTALL)
    differences = []
    for glyph, number in _DIFFERENCES_TOKEN_RE.findall(diff.group(1) if diff else ""):
        differences.append(int(number) if number else glyph)
    return (base.group(1) if base else None), differences


def span_text(span: dict, char_maps: dict[str, dict[str, str]]) -> str:
    """A PyMuPDF ``dict``-mode span's text with symbol glyphs decoded."""
    text = span.get("text", "")
    mapping = char_maps.get(_base_font(span.get("font", "")))
    if mapping:
        text = "".join(mapping.get(ch, ch) for ch in text)
    return text


__all__ = ["ADVENT_GLYPHS", "clean_pdf_text", "glyph_overrides",
           "install_pdfminer_hook", "pymupdf_char_maps", "span_text"]
