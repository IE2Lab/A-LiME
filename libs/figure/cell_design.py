"""How the tested cell was built, and what is assumed when a paper is silent.

Two results are only comparable when the cells behind them were built alike:
1000 cycles in a coin cell with a 500 µm Li chip and flooded electrolyte is
not the same claim as 200 cycles in a pouch cell with 20 µm Li, N/P 1.5 and
3 g/Ah electrolyte. ``cell_design`` records those build parameters beside
each figure series and table/text row:

* ``cell_format`` — the housing, from ``CELL_FORMATS`` (coin, pouch, ...),
  with the wording as printed in ``as_stated`` ("CR2032");
* ``cell_configuration`` — what the two electrodes are, from
  ``CELL_CONFIGURATIONS`` (full, half, symmetric, asymmetric, anode_free);
* ``anode_thickness`` (µm), ``cathode_loading`` (mg/cm2 or mAh/cm2),
  ``n_p_ratio`` (dimensionless) and ``electrolyte_amount`` (µL, g, g/Ah,
  µL/mAh or µL/cm2).

Every field is ``{"value": ..., "unit": ...}`` (``unit`` is absent for the two
vocabulary fields) or ``None``. A field the extractor did not read off the
figure/table itself carries ``"source"``: ``"paper_text"`` when it came from
the experimental section through ``scan_cell_design``, ``"inferred"`` when it
was deduced from the electrodes. The same marker, ``"source": "default"``,
flags a temperature filled in by ``apply_condition_defaults``. Nothing filled
in this way is ever confused with a value the paper stated for that result.

The design is deliberately *not* part of ``cell_hash``: a curve and a table
row describing the same electrolyte must stay one ``alime:Cell`` even when
only one of them mentions the Li thickness.
"""

from __future__ import annotations

import re
from typing import Any

from libs.figure.property_names import BULK_PROPERTIES
from libs.figure.property_units import CANONICAL_UNITS

# ── Vocabularies ──────────────────────────────────────────────────────────

CELL_FORMATS = ("coin", "pouch", "swagelok", "cylindrical", "prismatic", "beaker",
                "split", "other")
CELL_CONFIGURATIONS = ("full", "half", "symmetric", "asymmetric", "anode_free", "other")
DESIGN_KEYS = ("cell_format", "cell_configuration", "anode_thickness",
               "cathode_loading", "n_p_ratio", "electrolyte_amount")
_VOCAB_KEYS = ("cell_format", "cell_configuration")
VALUE_SOURCES = ("paper_text", "inferred", "default", "supplementary")

_FORMAT_PATTERNS = (
    ("coin", re.compile(r"\b(?:CR|LIR|SR)\s?-?\d{4}\b|\bR(?:16|20|23|24)\d{2}\b|\b\d{4}[\s-]*type\b|\bcoin\b|\bbutton\b",
                        re.IGNORECASE)),
    ("pouch", re.compile(r"\bpouch\b|\blaminated\s+cell", re.IGNORECASE)),
    ("swagelok", re.compile(r"\bswagelok\b", re.IGNORECASE)),
    ("cylindrical", re.compile(r"\bcylindrical\b|\b(?:18650|21700|26650|4680)\b", re.IGNORECASE)),
    ("prismatic", re.compile(r"\bprismatic\b", re.IGNORECASE)),
    ("beaker", re.compile(r"\bbeaker\b|\bH[\s-]*(?:type\s+)?cell\b", re.IGNORECASE)),
    ("split", re.compile(r"\bsplit\b|\bEL[\s-]?CELL\b|\bPAT[\s-]?cell\b", re.IGNORECASE)),
)
_CONFIGURATION_SYNONYMS = {
    "full": ["full", "fullcell", "battery"],
    "half": ["half", "halfcell"],
    "symmetric": ["symmetric", "symmetrical", "symmetriccell"],
    "asymmetric": ["asymmetric", "asymmetrical", "asymmetriccell", "licu", "nacu", "kcu",
                   "plating", "platingstripping"],
    "anode_free": ["anodefree", "anodeless", "zeroexcess", "anodefreecell"],
}
_CONFIGURATION_LOOKUP = {syn: canon for canon, syns in _CONFIGURATION_SYNONYMS.items()
                         for syn in [*syns, canon]}

# Electrodes that are the active metal, and substrates that carry no
# capacity of their own: together they tell the cell configuration apart.
_METAL_ANODES = {"Li", "Na", "K", "Zn", "Mg", "Ca"}
_INERT_ELECTRODES = {"Cu", "stainless-steel", "Ti", "Ni", "Al", "Pt", "Au", "Ag"}


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


# ── Number and unit parsing ───────────────────────────────────────────────

_MINUS = str.maketrans({"−": "-", "–": "-", "—": "-", "‐": "-", "⁻": "-", "¹": "1", "²": "2"})
_NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?")


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, (list, tuple)):
        numbers = [n for n in (_number(v) for v in value) if n is not None]
        return numbers[0] if len(numbers) == 1 else None
    if isinstance(value, str):
        found = _NUMBER_RE.findall(value.translate(_MINUS))
        return float(found[0].replace(",", ".")) if found else None
    return None


def _unwrap(raw):
    """``{"value", "unit"}``, a bare value, or a null-like string -> ``(value, unit)``."""
    if isinstance(raw, dict):
        return raw.get("value"), raw.get("unit")
    if isinstance(raw, str) and raw.strip().lower() in {
            "", "null", "none", "n/a", "na", "not specified", "not stated", "unknown"}:
        return None, None
    return raw, None


def _unit_text(value, unit) -> str:
    """The unit as written, falling back to whatever trails the number."""
    if isinstance(unit, str) and unit.strip():
        return unit.strip()
    if isinstance(value, str):
        return _NUMBER_RE.sub("", value.translate(_MINUS), count=1).strip()
    return ""


def _compact_unit(text: str) -> str:
    """``"mg cm-2"`` / ``"mg/cm²"`` / ``"μL mAh−1"`` -> ``"mg/cm2"`` / ``"µL/mAh"``."""
    text = text.translate(_MINUS).replace("μ", "µ").replace("micro", "µ")
    text = re.sub(r"\s+", " ", text).strip().lower()
    text = re.sub(r"^ul\b", "µl", text)
    text = re.sub(r"\s*([a-zµ]+)\s*-\s*(\d)", r"/\1\2", text)   # "mg cm-2" -> "mg/cm2"
    text = re.sub(r"\s*([a-zµ]+)\s*-1\b", r"/\1", text)
    text = text.replace(" ", "").replace("/1", "")
    text = re.sub(r"/([a-zµ]+)1$", r"/\1", text)
    return text


def parse_length_um(raw) -> dict | None:
    """``"50 µm"`` / ``{"value": 0.05, "unit": "mm"}`` -> ``{"value": 50.0, "unit": "µm"}``."""
    value, unit = _unwrap(raw)
    number = _number(value)
    if number is None:
        return None
    key = _compact_unit(_unit_text(value, unit))
    factor = {"µm": 1.0, "um": 1.0, "micron": 1.0, "microns": 1.0, "mm": 1000.0,
              "nm": 1e-3, "cm": 1e4, "": 1.0}.get(key)
    if factor is None:
        return None
    return {"value": float(f"{number * factor:.6g}"), "unit": "µm"}


def parse_loading(raw) -> dict | None:
    """Cathode mass or capacity loading -> ``mg/cm2`` or ``mAh/cm2``."""
    value, unit = _unwrap(raw)
    number = _number(value)
    if number is None:
        return None
    key = _compact_unit(_unit_text(value, unit))
    if key in {"mg/cm2", "mgcm2"}:
        return {"value": number, "unit": "mg/cm2"}
    if key in {"mah/cm2", "mahcm2"}:
        return {"value": number, "unit": "mAh/cm2"}
    if key in {"g/cm2"}:
        return {"value": number * 1000.0, "unit": "mg/cm2"}
    if key in {"ah/cm2"}:
        return {"value": number * 1000.0, "unit": "mAh/cm2"}
    return None


def parse_ratio(raw) -> dict | None:
    """``2.5`` / ``"N/P = 2.5"`` / ``"2.5:1"`` -> ``{"value": 2.5, "unit": None}``."""
    value, _unit = _unwrap(raw)
    if isinstance(value, str):
        text = value.translate(_MINUS)
        text = re.sub(r"\bN\s*/\s*P\b", " ", text, flags=re.IGNORECASE)
        ratio = re.search(r"(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)", text)
        if ratio and float(ratio.group(2)) > 0:
            return {"value": float(f"{float(ratio.group(1)) / float(ratio.group(2)):.6g}"),
                    "unit": None}
        value = text
    number = _number(value)
    if number is None or number <= 0:
        return None
    return {"value": number, "unit": None}


_ELECTROLYTE_UNITS = {
    "µl": ("µL", 1.0), "ul": ("µL", 1.0), "ml": ("µL", 1000.0),
    "g": ("g", 1.0), "mg": ("g", 0.001),  # mass per cell, usual for pouch cells
    "g/ah": ("g/Ah", 1.0), "gah": ("g/Ah", 1.0), "mg/mah": ("g/Ah", 1.0),
    "µl/mah": ("µL/mAh", 1.0), "ul/mah": ("µL/mAh", 1.0), "ml/ah": ("µL/mAh", 1.0),
    "µl/cm2": ("µL/cm2", 1.0), "ul/cm2": ("µL/cm2", 1.0),
    # Li–S papers state the electrolyte per mass of sulfur (the E/S ratio).
    "µl/mg": ("µL/mg", 1.0), "ul/mg": ("µL/mg", 1.0),
}


def parse_electrolyte_amount(raw) -> dict | None:
    """``"20 µL"`` / ``"3 g Ah-1"`` / ``"5 µL mAh-1"`` / ``"6 µL mg-1"`` (E/S) -> ``{"value", "unit"}``."""
    value, unit = _unwrap(raw)
    number = _number(value)
    if number is None or number <= 0:
        return None
    key = _compact_unit(_unit_text(value, unit))
    match = _ELECTROLYTE_UNITS.get(key)
    if match is None:
        return None
    canonical, factor = match
    return {"value": float(f"{number * factor:.6g}"), "unit": canonical}


def parse_cell_format(raw) -> dict | None:
    """``"CR2032"`` / ``"pouch cell"`` -> ``{"value": "coin", "as_stated": "CR2032"}``."""
    value, _unit = _unwrap(raw)
    if isinstance(raw, dict) and raw.get("as_stated") and value in CELL_FORMATS:
        return {"value": value, "as_stated": str(raw["as_stated"])}
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.lower() in CELL_FORMATS:
        return {"value": text.lower(), "as_stated": text}
    for canonical, pattern in _FORMAT_PATTERNS:
        if pattern.search(text):
            return {"value": canonical, "as_stated": text}
    return {"value": "other", "as_stated": text}


def parse_cell_configuration(raw) -> dict | None:
    """``"Li||Cu"`` / ``"anode-free"`` / ``"symmetric"`` -> ``{"value": ...}``."""
    value, _unit = _unwrap(raw)
    if not isinstance(value, str) or not value.strip():
        return None
    key = _key(value)
    canonical = _CONFIGURATION_LOOKUP.get(key)
    if canonical is None:
        for synonym, name in sorted(_CONFIGURATION_LOOKUP.items(), key=lambda kv: -len(kv[0])):
            if len(synonym) > 3 and synonym in key:
                canonical = name
                break
    return {"value": canonical or "other"}


DESIGN_PARSERS = {
    "cell_format": parse_cell_format,
    "cell_configuration": parse_cell_configuration,
    "anode_thickness": parse_length_um,
    "cathode_loading": parse_loading,
    "n_p_ratio": parse_ratio,
    "electrolyte_amount": parse_electrolyte_amount,
}


# ── Schema ────────────────────────────────────────────────────────────────

def empty_cell_design() -> dict[str, Any]:
    return {key: None for key in DESIGN_KEYS}


def normalize_cell_design(raw) -> dict[str, Any]:
    """Every design field becomes its ``{"value", ...}`` dict or ``None``.

    A ``source`` marker on the incoming value survives normalisation, so a
    re-normalised result still says which fields the paper did not state.
    """
    design = empty_cell_design()
    if not isinstance(raw, dict):
        return design
    for key in DESIGN_KEYS:
        item = raw.get(key)
        parsed = DESIGN_PARSERS[key](item)
        if parsed is not None and isinstance(item, dict) and item.get("source") in VALUE_SOURCES:
            parsed["source"] = item["source"]
            if item.get("evidence"):
                parsed["evidence"] = item["evidence"]
        design[key] = parsed
    return design


def _component_name(components, role) -> str | None:
    comp = (components or {}).get(role) if isinstance(components, dict) else None
    return comp.get("name") if isinstance(comp, dict) else None


def infer_configuration(components) -> str | None:
    """The configuration the electrodes imply, when it is unambiguous.

    Li||Li is symmetric, Li||Cu asymmetric, Cu||NCM811 anode-free, graphite
    against a Li counter electrode a half cell, and two different active
    electrodes a full cell (a Li-metal anode against a cathode is the full
    cell of a Li-metal battery). Anything less clear gives ``None``.
    """
    anode = _component_name(components, "anode")
    cathode = _component_name(components, "cathode")
    counter = _component_name(components, "counter_or_reference_electrode")
    if cathode is None and anode is not None and counter is not None:
        cathode = counter
    if anode is None or cathode is None:
        return None
    if anode == cathode and anode in _METAL_ANODES:
        return "symmetric"
    pair = {anode, cathode}
    if pair & _METAL_ANODES and pair & _INERT_ELECTRODES:
        return "asymmetric"
    if anode in _INERT_ELECTRODES and cathode not in _INERT_ELECTRODES | _METAL_ANODES:
        return "anode_free"
    if cathode in _METAL_ANODES and anode not in _METAL_ANODES | _INERT_ELECTRODES:
        return "half"
    if anode != cathode and not pair & _INERT_ELECTRODES:
        return "full"
    return None


# ── Paper-level scan of the experimental section ─────────────────────────

# A sentence may open with a number ("... electrolyte. 1 Ah pouch cells were"),
# but "approx. 20 µL", "ca. 4 mg" and "Fig. 3" are not sentence ends.
_SENTENCE_RE = re.compile(r"(?<=[.;])\s+(?=[A-Z(])|(?<=[a-z]{5}[.;])(?<!approx\.)\s+(?=\d+(?:\.\d+)?\s*[A-Za-z])")
_LENGTH = r"(\d+(?:\.\d+)?)\s*(µm|μm|um|mm)"
_METAL = r"(?:Li|lithium|Na|sodium|K|potassium|Zn|zinc)"
_THICKNESS_PATTERNS = (
    # "50 µm thick Li foil", "a 50-µm Li foil", "Li foil (50 µm)"
    re.compile(_LENGTH + r"[\s-]*(?:thick|thickness)?[\s-]*(?:of\s+)?" + _METAL
               + r"(?:\s+metal)?\s+(?:foils?|chips?|discs?|disks?|metal|anodes?|electrodes?|sheets?)",
               re.IGNORECASE),
    re.compile(_METAL + r"(?:\s+metal)?\s+(?:foils?|chips?|discs?|disks?|anodes?|electrodes?|sheets?)"
               r"[^.;]{0,60}?(?:thick(?:ness)?|\()[^.;\d]{0,20}" + _LENGTH, re.IGNORECASE),
)
_NP_RE = re.compile(
    r"\bN\s*/\s*P\s*(?:capacity\s+)?(?:ratio)?\s*(?:\([^)]*\)\s*)?(?:of|=|:|was|is|≈|~|about|"
    r"approximately|ca\.|around|\s)*\s*(\d+(?:\.\d+)?(?:\s*:\s*\d+(?:\.\d+)?)?)", re.IGNORECASE)
_EC_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(g\s*A\s?h\s*(?:-|−|⁻)\s*1|g\s*/\s*Ah|g\s*Ah⁻¹|"
    r"[µμu]L\s*mAh\s*(?:-|−|⁻)\s*1|[µμu]L\s*/\s*mAh|[µμu]L\s*mAh⁻¹|"
    r"[µμu]L\s*cm\s*(?:-|−|⁻)\s*2|[µμu]L\s*/\s*cm2|[µμu]L\s*cm⁻²|"
    r"[µμu]L\s*mg\s*(?:-|−|⁻)\s*1|[µμu]L\s*/\s*mg|[µμu]L\s*mg⁻¹)", re.IGNORECASE)
# A bare volume, not one followed by a per-something unit ("µL mg-1", "mL/min").
_VOLUME_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*([µμu]L|mL)\b(?!\s*(?:/|per\b|mAh|cm|mg|g\b|min|h\b|s\b))",
    re.IGNORECASE)
# "activated with 7.5 g electrolyte": a mass counts only right beside the word.
_MASS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(m?g)\s+(?:of\s+)?(?:the\s+)?electrolyte\b", re.IGNORECASE)
# A sentence about one figure ("... a loading of 9.72 mg cm-2 (Figure 7f)")
# describes that experiment, not every cell of the paper.
_FIGURE_REF_RE = re.compile(r"\bFig(?:ure)?s?\.?\s*S?\d", re.IGNORECASE)
_LOADING_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(mg\s*cm\s*(?:-|−|⁻)\s*2|mg\s*/\s*cm2|mg\s*cm⁻²|mg\s*/\s*cm²|"
    r"mAh\s*cm\s*(?:-|−|⁻)\s*2|mAh\s*/\s*cm2|mAh\s*cm⁻²|mAh\s*/\s*cm²)", re.IGNORECASE)


# "a sandwich configuration similar to a coin cell" compares the cell to one
# housing; it does not say the cell is one.
_COMPARISON_RE = re.compile(
    r"\b(?:similar|analogous|akin|comparable|equivalent)\s+to\s+(?:that\s+of\s+)?(?:an?\s+|the\s+)?"
    r"(?:[\w-]+\s+){1,3}?(?:cells?|batter(?:y|ies))\b", re.IGNORECASE)


def _sentences(texts) -> list[str]:
    if isinstance(texts, str):
        texts = [texts]
    out = []
    for text in texts or []:
        if isinstance(text, str) and text.strip():
            out.extend(s.strip() for s in _SENTENCE_RE.split(text) if s.strip())
    return out


def _candidates_in(sentence: str) -> dict[str, list[dict]]:
    found: dict[str, list[dict]] = {key: [] for key in DESIGN_KEYS}
    lowered = sentence.lower()
    if re.search(r"\bcells?\b|\bbatter(?:y|ies)\b|\bassembled\b", lowered):
        housing = _COMPARISON_RE.sub(" ", sentence)
        for canonical, pattern in _FORMAT_PATTERNS:
            match = pattern.search(housing)
            if match and not (canonical == "split" and "cell" not in lowered):
                found["cell_format"].append({"value": canonical, "as_stated": match.group(0)})
    for pattern in _THICKNESS_PATTERNS:
        for match in pattern.finditer(sentence):
            parsed = parse_length_um(f"{match.group(1)} {match.group(2)}")
            # A 1-mm-thick Li chip is real; a 0.1 µm "thickness" is a coating.
            if parsed and 1.0 <= parsed["value"] <= 2000.0:
                found["anode_thickness"].append(parsed)
    for match in _NP_RE.finditer(sentence):
        parsed = parse_ratio(match.group(1))
        if parsed and 0.0 < parsed["value"] <= 50.0:
            found["n_p_ratio"].append(parsed)
    for match in _EC_RE.finditer(sentence):
        parsed = parse_electrolyte_amount(f"{match.group(1)} {match.group(2)}")
        if parsed:
            found["electrolyte_amount"].append(parsed)
    # "1 M LiFSI dissolved in 1 mL DME" is how the solution was made, not how
    # much went into a cell.
    preparing = re.search(r"\bdissolv|\bprepar|\bmix(?:ed|ing)\b|\bstirr", lowered)
    if "electrolyte" in lowered and not found["electrolyte_amount"] and not preparing:
        for match in _VOLUME_RE.finditer(sentence):
            parsed = parse_electrolyte_amount(f"{match.group(1)} {match.group(2)}")
            # The electrolyte added to one cell, not the volume a solution was made up in.
            if parsed and parsed["value"] <= 1000.0:
                found["electrolyte_amount"].append(parsed)
        for match in _MASS_RE.finditer(sentence):
            parsed = parse_electrolyte_amount(f"{match.group(1)} {match.group(2)}")
            if parsed:
                found["electrolyte_amount"].append(parsed)
    if "loading" in lowered:
        for match in _LOADING_RE.finditer(sentence):
            parsed = parse_loading(f"{match.group(1)} {match.group(2)}")
            if parsed:
                found["cathode_loading"].append(parsed)
    return found


def _same(a: dict, b: dict) -> bool:
    return a.get("value") == b.get("value") and a.get("unit") == b.get("unit")


def scan_cell_design(texts) -> dict[str, Any]:
    """Cell-build parameters stated in the experimental section.

    Returns ``{"fields": {key: {"value", "unit"?, "as_stated"?, "evidence"}},
    "ambiguous": {key: [values ...]}}``. A field lands in ``fields`` only when
    the paper states exactly one value for it; a paper that builds both coin
    and pouch cells, or uses 50 µm and 450 µm Li, lists the values under
    ``ambiguous`` and fills nothing — the per-result value then has to come
    from the figure or table itself.

    ``by_format`` (present only when a paper builds more than one kind of
    cell) holds the values stated in a sentence about one housing:
    ``{"coin": {"electrolyte_amount": 250 µL}, "pouch": {... 7.5 g}}``.
    """
    candidates: dict[str, list[tuple[dict, str]]] = {key: [] for key in DESIGN_KEYS}
    per_format: dict[str, dict[str, list[tuple[dict, str]]]] = {}
    for sentence in _sentences(texts):
        if _FIGURE_REF_RE.search(sentence):
            continue
        found_here = _candidates_in(sentence)
        formats = {item["value"] for item in found_here["cell_format"]}
        for key, values in found_here.items():
            for value in values:
                candidates[key].append((value, sentence))
                if len(formats) == 1 and key not in _VOCAB_KEYS:
                    per_format.setdefault(next(iter(formats)), {}).setdefault(key, []).append((value, sentence))
    fields, ambiguous = {}, {}
    for key, found in candidates.items():
        distinct: list[dict] = []
        for value, _sentence in found:
            if not any(_same(value, d) for d in distinct):
                distinct.append(value)
        if len(distinct) == 1:
            value, sentence = found[0]
            fields[key] = dict(value, evidence=sentence[:400])
        elif len(distinct) > 1:
            ambiguous[key] = [d.get("value") if d.get("unit") is None
                              else f"{d['value']:g} {d['unit']}" for d in distinct]
    scan = {"fields": fields, "ambiguous": ambiguous}
    if "cell_format" in ambiguous:
        by_format = {}
        for cell_format, keys in per_format.items():
            single = {key: dict(found[0][0], evidence=found[0][1][:400]) for key, found in keys.items()
                      if all(_same(value, found[0][0]) for value, _sentence in found)}
            if single:
                by_format[cell_format] = single
        if by_format:
            scan["by_format"] = by_format
    return scan


def cell_design_statements(scan: dict, limit: int = 8) -> list[str]:
    """The sentences ``scan_cell_design`` found, for an extractor's prompt."""
    seen: list[str] = []
    fields = list((scan or {}).get("fields", {}).values())
    for scoped in ((scan or {}).get("by_format") or {}).values():
        fields.extend(scoped.values())
    for field in fields:
        sentence = field.get("evidence")
        if sentence and sentence not in seen:
            seen.append(sentence)
    return seen[:limit]


# ── Filling a result's design from the paper ─────────────────────────────

def _applies(key: str, components, configuration: str | None) -> bool:
    """Whether a paper-level value can describe a cell with these electrodes."""
    anode = _component_name(components, "anode")
    cathode = _component_name(components, "cathode")
    if key == "anode_thickness":
        # A metal-foil thickness says nothing about a graphite or Cu anode.
        return anode is None or anode in _METAL_ANODES
    if key == "cathode_loading":
        return configuration not in {"symmetric", "asymmetric"} and (
            cathode is None or cathode not in _METAL_ANODES | _INERT_ELECTRODES)
    if key == "n_p_ratio":
        return configuration not in {"symmetric", "asymmetric", "anode_free", "half"}
    return True


def resolve_cell_design(design, components=None, paper_scan=None) -> list[str]:
    """Complete ``design`` in place; return the fields filled.

    The configuration is inferred from the electrodes when the extractor gave
    none; every other empty field takes the paper's single stated value when
    there is one and it fits this cell. Filled fields carry ``source``.
    A value the paper gives for one housing never fills a cell of another:
    the 250 µL of a coin cell is not the electrolyte of a pouch cell.
    """
    filled: list[str] = []
    if not isinstance(design, dict):
        return filled
    for key in DESIGN_KEYS:
        design.setdefault(key, None)
    if design["cell_configuration"] is None:
        inferred = infer_configuration(components)
        if inferred:
            design["cell_configuration"] = {"value": inferred, "source": "inferred"}
            filled.append("cell_configuration")
    configuration = (design.get("cell_configuration") or {}).get("value")
    fields = (paper_scan or {}).get("fields") or {}
    by_format = (paper_scan or {}).get("by_format") or {}
    for key in DESIGN_KEYS:
        if design[key] is not None:
            continue
        stated = fields.get(key)
        cell_format = (design.get("cell_format") or {}).get("value")
        if key not in _VOCAB_KEYS and cell_format and any(key in scoped for scoped in by_format.values()):
            stated = (by_format.get(cell_format) or {}).get(key)
        if stated is None:
            continue
        if not _applies(key, components, configuration):
            continue
        value = {k: v for k, v in stated.items() if k != "evidence"}
        value["source"] = "paper_text"
        design[key] = value
        filled.append(key)
    return filled


# A diffusion coefficient plotted against these was measured on an electrode
# while its cell cycled (GITT, EIS), not on the electrolyte.
_CYCLING_AXES = {"voltage", "capacity", "cycle_number", "state_of_charge", "depth_of_discharge"}


def is_bulk_measurement(block: dict, property_fom, x_quantity=None) -> bool:
    """A property of the electrolyte itself, in a result that names no electrode."""
    properties = [property_fom] if isinstance(property_fom, str) else list(property_fom or [])
    components = block.get("cell_components") or {}
    return (bool(properties) and all(p in BULK_PROPERTIES for p in properties)
            and x_quantity not in _CYCLING_AXES
            and not any(components.get(role) for role in
                        ("cathode", "anode", "counter_or_reference_electrode")))


def drop_borrowed_design(block: dict) -> list[str]:
    """Clear the fields filled from the paper's battery build; return their names.

    Values the figure, table or sentence stated itself carry no
    ``"paper_text"`` marker and stay.
    """
    design = block.get("cell_design")
    if not isinstance(design, dict):
        return []
    dropped = [key for key, value in design.items()
               if isinstance(value, dict) and value.get("source") == "paper_text"]
    for key in dropped:
        design[key] = None
    return dropped


# ── Prompt fragments ──────────────────────────────────────────────────────
# Shared by the figure, table and text prompts, which are all ``str.format``
# templates: braces are doubled.

CELL_DESIGN_RULES = """\
**How the cell was built — "cell_design"** (read it from the experimental \
section and the "Cell build statements" block; null for anything not stated):
- "cell_format": {{"value": <one of: """ + ", ".join(CELL_FORMATS) + """>, \
"as_stated": "<as printed, e.g. CR2032>"}}. A cell built for operando or in situ \
spectroscopy, diffraction or imaging describes only those measurements; cycling \
data comes from the cells of the battery-testing section.
- "cell_configuration": {{"value": <one of: """ + ", ".join(CELL_CONFIGURATIONS) + """>}}. \
symmetric = the same metal on both sides (Li||Li); asymmetric = a metal against \
a bare substrate (Li||Cu, Li||SS) for plating/stripping; anode_free = a bare \
current collector against a cathode (Cu||NCM811); half = an electrode tested \
against a Li/Na/K metal counter electrode (graphite||Li); full = two active \
electrodes, including a Li-metal anode against a cathode (Li||NCM811).
- "anode_thickness": {{"value": 50, "unit": "µm"}} — thickness of the metal \
anode foil.
- "cathode_loading": {{"value": 12, "unit": "mg/cm2"}} or {{"value": 3, \
"unit": "mAh/cm2"}} — mass or areal-capacity loading of the cathode. The \
capacity plated in a Li||Cu test is a test condition, not a loading.
- "n_p_ratio": {{"value": 2.5, "unit": null}}.
- "electrolyte_amount": {{"value": 40, "unit": "µL"}} or {{"value": 7.5, "unit": "g"}} \
added per cell (of this cell format: a coin-cell volume does not describe a pouch cell), or a \
lean-electrolyte ratio {{"value": 3, "unit": "g/Ah"}} / {{"value": 5, "unit": "µL/mAh"}} \
/ for Li–S the E/S ratio {{"value": 6, "unit": "µL/mg"}}.
- Values identical for everything in the figure/table go in "shared", like \
the other fields.
"""

CELL_DESIGN_JSON = (
    '"cell_design": {{"cell_format": {{"value": "<vocabulary entry>", "as_stated": "<string>"}} or null, '
    '"cell_configuration": {{"value": "<vocabulary entry>"}} or null, '
    '"anode_thickness": {{"value": <number>, "unit": "µm"}} or null, '
    '"cathode_loading": {{"value": <number>, "unit": "<mg/cm2 or mAh/cm2>"}} or null, '
    '"n_p_ratio": {{"value": <number>, "unit": null}} or null, '
    '"electrolyte_amount": {{"value": <number>, "unit": "<µL, g, g/Ah, µL/mAh or µL/mg>"}} or null}}'
)


# ── Condition defaults ────────────────────────────────────────────────────

DEFAULT_TEMPERATURE = {"value": 25.0, "unit": "°C"}
# Properties that *are* a temperature ("measured at 25 °C" is meaningless for a
# melting point) or come from a fit over a range of them (an activation energy)
# never get the default.
_TEMPERATURE_PROPERTIES = frozenset(p for p, u in CANONICAL_UNITS.items() if u == "°C") | {"activation_energy"}


def apply_condition_defaults(conditions, property_fom=None, x_quantity=None) -> list[str]:
    """Fill the conventional defaults into ``conditions`` in place.

    An unstated temperature is assigned the pipeline's room-temperature
    assumption, 25 °C with ``"source": "default"``; this is not evidence of
    the actual measurement temperature. Skipped
    for a curve plotted *against* temperature and for a property that is
    itself a temperature or an activation energy. Returns the keys filled.
    """
    if not isinstance(conditions, dict) or conditions.get("temperature") is not None:
        return []
    if x_quantity == "temperature":
        return []
    foms = property_fom if isinstance(property_fom, (list, tuple)) else [property_fom]
    if any(f in _TEMPERATURE_PROPERTIES for f in foms if isinstance(f, str)):
        return []
    conditions["temperature"] = dict(DEFAULT_TEMPERATURE, source="default")
    return ["temperature"]


__all__ = [
    "CELL_CONFIGURATIONS", "CELL_DESIGN_JSON", "CELL_DESIGN_RULES", "CELL_FORMATS",
    "DEFAULT_TEMPERATURE", "DESIGN_KEYS",
    "DESIGN_PARSERS", "VALUE_SOURCES", "apply_condition_defaults", "cell_design_statements", "drop_borrowed_design",
    "empty_cell_design", "infer_configuration", "is_bulk_measurement", "normalize_cell_design",
    "resolve_cell_design", "scan_cell_design",
]
