"""Decide whether a chemical name is safe to send to PubChem's name search.

Electrolyte papers name chemicals three ways, and they are not equally safe to
look up:

* **Full names** ("fluoroethylene carbonate", "lithium
  bis(fluorosulfonyl)imide") identify a compound; PubChem's name search is
  the right tool.
* **Formulas** ("LiPF6", "MnSO4·H2O", "Fe2(SO4)3") identify a composition.
  PubChem may be searched, but its hit is only kept when its molecular
  formula has exactly the composition written (``composition_matches``), so a
  fuzzy match (a hydrate for the anhydrous salt, hafnium for "HF") is
  rejected.
* **Abbreviations** ("FEC", "G2", "TFETHF", "LiTFSI", "PS") are chosen by
  each paper's authors and often mean different molecules in different
  papers: "PS" is propane sultone in one and polystyrene in another. PubChem
  is *not* searched for these; they resolve only through the curated local
  table or a full name the paper itself gives (see ``libs.repair``).

A digit-free, all-capital string made only of one-letter element symbols
("PC", "VC", "BPY", "KSCN") parses as a formula but is far more often an
acronym, so it is classed as an abbreviation. Genuine formulas of that shape
(KOH, HF, KF) belong in ``data/solvent_salt_list.csv``.
"""

from __future__ import annotations

import re
from collections import Counter

ELEMENTS = frozenset({
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne", "Na", "Mg", "Al", "Si", "P", "S", "Cl",
    "Ar", "K", "Ca", "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "Ga", "Ge", "As",
    "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr", "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd", "In",
    "Sn", "Sb", "Te", "I", "Xe", "Cs", "Ba", "La", "Ce", "Pr", "Nd", "Sm", "Eu", "Gd", "Tb", "Dy",
    "Ho", "Er", "Tm", "Yb", "Lu", "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg", "Tl", "Pb",
    "Bi", "Th", "U",
})

FULL_NAME = "full_name"
FORMULA = "formula"
ABBREVIATION = "abbreviation"
EMPTY = "empty"

_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
# Leading concentration such as "1 M ", "1.5m ", "0.8 mol/L ".
_CONC_PREFIX = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:[mM]|mol\s*/?\s*(?:L|kg)|mol\s*kg-1)\s+")
# Trailing acronym in parentheses: "fluoroethylene carbonate (FEC)".
_TRAILING_ABBR = re.compile(r"\s*\(\s*[A-Za-z0-9+\-]{1,15}\s*\)\s*$")
# A run of four lowercase letters is a word; acronyms and formulas never
# contain one ("LiTFSI", "Zn(OTf)2", "Pyr14FSI", "MeOH").
_WORD = re.compile(r"[a-z]{4,}")
_HYDRATE_SPLIT = re.compile(r"\s*[·•∙⋅*]\s*|\.(?=\d*\s*H2O\b)")
_TOKEN = re.compile(r"([A-Z][a-z]?)|(\d+(?:\.\d+)?)|(\()|(\))")


def normalize(name: str) -> str:
    """Unicode subscripts to digits and surrounding whitespace removed."""
    return name.translate(_SUBSCRIPTS).strip()


def pubchem_query(name: str) -> str:
    """The part of ``name`` worth sending to PubChem.

    Drops a leading concentration ("1 M LiPF6") and a trailing parenthesised
    acronym ("fluoroethylene carbonate (FEC)"). Parentheses attached to a
    formula or acronym are part of the name: "Li(BETI-FSI)" is a lithium salt,
    and searching for the "Li" before them finds lithium metal.
    """
    text = _CONC_PREFIX.sub("", normalize(name))
    match = _TRAILING_ABBR.search(text)
    if not match:
        return text
    stem = text[:match.start()]
    if match.group(0)[0] == "(" and not _WORD.search(stem):
        return text
    return stem.strip() or text


def _parse_group(text: str, pos: int, depth: int = 0) -> tuple[Counter, int] | None:
    """Parse element/count tokens until a closing parenthesis or the end."""
    counts: Counter = Counter()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            return None
        element, number, opening, closing = m.groups()
        if closing:
            return (counts, m.end()) if depth else None
        if opening:
            inner = _parse_group(text, m.end(), depth + 1)
            if inner is None:
                return None
            sub, pos = inner
            n = re.match(r"\d+(?:\.\d+)?", text[pos:])
            factor = float(n.group(0)) if n else 1.0
            pos += n.end() if n else 0
            for el, c in sub.items():
                counts[el] += c * factor
            continue
        if number:  # a bare number must follow an element (handled below)
            return None
        if element not in ELEMENTS:
            return None
        pos = m.end()
        n = re.match(r"\d+(?:\.\d+)?", text[pos:])
        counts[element] += float(n.group(0)) if n else 1.0
        pos += n.end() if n else 0
    return (counts, pos) if not depth else None


def formula_counts(text: str) -> dict[str, float] | None:
    """Element counts if ``text`` reads entirely as a formula, else ``None``.

    Handles parentheses ("Fe2(SO4)3") and hydrates ("MnSO4·H2O",
    "Na4P2O7·10H2O"). Fractional stoichiometry is kept as floats.
    """
    if not isinstance(text, str):
        return None
    text = normalize(text).replace(" ", "")
    if not text or not text[0].isupper() and not text[0].isdigit() and text[0] != "(":
        return None
    total: Counter = Counter()
    for part in _HYDRATE_SPLIT.split(text):
        if not part:
            return None
        m = re.match(r"(\d+(?:\.\d+)?)(?=[A-Z(])", part)
        factor = float(m.group(1)) if m else 1.0
        parsed = _parse_group(part[m.end():] if m else part, 0)
        if parsed is None or not parsed[0]:
            return None
        for el, c in parsed[0].items():
            total[el] += c * factor
    return dict(total) or None


def _ambiguous_formula(text: str) -> bool:
    """True for "PC", "VC", "BPY", "KSCN": one-letter symbols, no digits."""
    return bool(re.fullmatch(r"[A-Z]+", text))


def classify_name(name) -> str:
    """``full_name``, ``formula``, ``abbreviation`` or ``empty`` (see module doc)."""
    if not isinstance(name, str) or not name.strip():
        return EMPTY
    query = pubchem_query(name)
    if _WORD.search(query):
        return FULL_NAME
    compact = query.replace(" ", "")
    if formula_counts(compact) is not None and not _ambiguous_formula(compact):
        return FORMULA
    return ABBREVIATION


def pubchem_allowed(name) -> bool:
    """Whether PubChem's name search may be used for ``name`` at all."""
    return classify_name(name) in (FULL_NAME, FORMULA)


def composition_matches(name: str, molecular_formula) -> bool:
    """True when PubChem's formula has exactly the composition of ``name``.

    PubChem writes salts and hydrates as one formula ("F6LiP", "H2MnO5S"), so
    element counts are compared after summing the query's ions and waters.
    """
    wanted = formula_counts(pubchem_query(name).replace(" ", ""))
    found = formula_counts(str(molecular_formula or ""))
    if not wanted or not found:
        return False
    if set(wanted) != set(found):
        return False
    return all(abs(wanted[el] - found[el]) < 1e-6 for el in wanted)


__all__ = ["ABBREVIATION", "EMPTY", "FORMULA", "FULL_NAME", "classify_name", "composition_matches",
           "formula_counts", "normalize", "pubchem_allowed", "pubchem_query"]
