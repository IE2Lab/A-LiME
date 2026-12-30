"""Which conductivity a paper says it measured.

A conductivity a paper calls "electrical" is recorded as
``electrical_conductivity``: not as ionic, whatever a model infers about the
carriers, and not as electronic either. The paper's own wording decides, so
the axis of an Arrhenius plot ("log σ/σ0") is read together with its caption
("Electrical conductivity of Na2.5Fe1.75(SO4)3 ...").

Applied where a new extraction is normalised (figures, tables and in-text
statements), never where a stored one is read back: papers extracted before
this rule keep their labels until they are extracted again.
"""

from __future__ import annotations

import re

from libs.figure.property_names import normalize_property_fom

ELECTRICAL = "electrical_conductivity"
# What a conductivity may have been labelled before the wording is consulted.
_RELABELLED = frozenset({"ionic_conductivity", "electronic_conductivity"})

# str.format template text: no braces.
CONDUCTIVITY_RULES = """\
- Conductivity: follow the paper's own word. "electrical_conductivity" when \
it says "electrical conductivity" in the caption, axis, header or sentence, \
even if the transport is argued to be mainly ionic; "ionic_conductivity" or \
"electronic_conductivity" only when it calls it that, or for the unqualified \
conductivity of an electrolyte.
"""

# "ionic conductivity", "ionic and electrical conductivity", "Li-ion
# conducting", "electrical (dc) conductivity"; not "ionic liquid conductivity".
_BETWEEN = r"(?:[\s/,()\-–]+(?:and|or|dc|ac|bulk|total|thermal|ionic|electronic|electrical|electric))*[\s/,()\-–]+"
_KINDS = {
    ELECTRICAL: re.compile(rf"\belectric(?:al(?:ly)?)?{_BETWEEN}conduct|\belectroconduct", re.I),
    "ionic_conductivity": re.compile(rf"\bion(?:ic(?:ally)?)?{_BETWEEN}conduct", re.I),
    "electronic_conductivity": re.compile(rf"\belectron(?:ic(?:ally)?)?{_BETWEEN}conduct", re.I),
}
_CONDUCTIVITY_AXIS = re.compile(r"conductiv|σ|\bsigma\b", re.I)


def stated_conductivity(*texts) -> str | None:
    """The one kind of conductivity the first decisive text names, else ``None``.

    Texts are given nearest first. One that names no kind, or several
    ("ionic and electrical conductivity"), leaves the question to the next.
    """
    for text in texts:
        if not isinstance(text, str):
            continue
        kinds = [kind for kind, pattern in _KINDS.items() if pattern.search(text)]
        if len(kinds) == 1:
            return kinds[0]
    return None


_PANEL_MARK = re.compile(
    r"\(([A-Za-z](?:\s*(?:,|&|and|-|–)\s*[A-Za-z])*)\)"          # (a), (a, b), (a-c)
    r"|(?:^|(?<=[.;:]\s))([A-Za-z])(?:[).,]\s*|\s+)(?=[A-Z])")   # "a Conductivity of ..."


def _mark_letters(mark: str) -> set[str]:
    letters: set[str] = set()
    for part in re.split(r"\s*(?:,|&|and)\s*", mark.lower()):
        ends = re.split(r"\s*[-–]\s*", part)
        letters.update(chr(c) for c in range(ord(ends[0]), ord(ends[-1]) + 1) if ends[0] and ends[-1])
    return letters


def caption_part(caption, panel) -> tuple[str, str]:
    """``(description of the panel, title shared by all panels)`` of a caption.

    Handles letters before their description ("(a) X and (b) Y") and after it
    ("X (a) and Y (b)"). A caption without panel letters is all title.
    """
    caption = re.sub(r"\s+", " ", str(caption or "")).strip()
    marks = list(_PANEL_MARK.finditer(caption))
    if not marks:
        return "", caption
    letter = str(panel or "").lower().removeprefix("panel ").strip(" ()")
    trailing = not caption[marks[-1].end():].strip(" .;,")
    parts = []
    for i, mark in enumerate(marks):
        if letter not in _mark_letters(mark[1] or mark[2]):
            continue
        if trailing:
            parts.append(caption[marks[i - 1].end() if i else 0:mark.start()])
        else:
            parts.append(caption[mark.end():marks[i + 1].start() if i + 1 < len(marks) else len(caption)])
    return " ".join(parts).strip(), "" if trailing else caption[:marks[0].start()].strip()


def _relabel(properties: list[str], axis, *texts) -> list[str]:
    """``properties`` with a conductivity the texts call electrical named so."""
    candidates = _RELABELLED | ({"other"} if _CONDUCTIVITY_AXIS.search(str(axis or "")) else set())
    if not candidates & set(properties) or stated_conductivity(*texts) != ELECTRICAL:
        return properties
    return list(dict.fromkeys(ELECTRICAL if p in candidates else p for p in properties))


def _axis_labels(panel: dict) -> tuple:
    return panel.get("y_label"), panel.get("y2_label")


def label_figure(panels: dict, series: list[dict], caption) -> None:
    """Apply the caption's wording to a digitized figure's panels and series, in place."""
    for key, panel in panels.items():
        part, title = caption_part(caption, key)
        shared = (part, title, panel.get("description"))
        axes = {stated_conductivity(panel.get(k)) for k in ("y_label", "y2_label")} - {None}
        if len(axes) < 2:   # two axes naming two kinds are both right already
            panel["property_fom"] = _relabel(panel["property_fom"], panel.get("y_label"),
                                             *_axis_labels(panel), *shared)
        for s in series:
            if s.get("panel") != key:
                continue
            axis = (s.get("y_label") if s.get("annotation")
                    else panel.get("y2_label" if s.get("y_axis") == "right" else "y_label"))
            s["property_fom"] = _relabel(s["property_fom"], axis, s.get("label"), axis, *shared)


def label_records(parsed: dict, caption=None, caption_of=None) -> dict:
    """Apply the wording of a table or of sentences to a raw model answer, in place.

    A value's own ``property_as_stated`` decides, then its sentence, then the
    ``caption`` of the table, or of the figure the sentence cites
    (``caption_of(statement)``).
    """
    for row in parsed.get("rows") or []:
        if not isinstance(row, dict):
            continue
        about = caption_of(row.get("statement")) if caption_of else caption
        for m in row.get("measurements") or []:
            if not isinstance(m, dict):
                continue
            stated = m.get("property_as_stated")
            fom, _ = normalize_property_fom(m.get("property_fom"), stated, m.get("unit"))
            if _relabel(fom, stated, stated, row.get("statement"), about) == [ELECTRICAL]:
                m["property_fom"] = ELECTRICAL
    return parsed


__all__ = ["CONDUCTIVITY_RULES", "ELECTRICAL", "caption_part", "label_figure", "label_records",
           "stated_conductivity"]
