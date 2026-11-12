"""Classify the unit strings electrolyte extractions carry.

Every amount in an electrolyte record is one of a handful of *kinds*; the
kind, not the spelling, decides how the amount turns into moles
(``libs/unit/molar.py``). ``scale`` brings the number to the kind's base:

==================  =================================================  ==============
kind                what the number states                             base
==================  =================================================  ==============
volume_ratio        parts by volume ("1:1 v/v", "by volume")           parts
mass_ratio          parts by mass ("3:7 w/w")                          parts
mole_ratio          parts by moles ("1:1.2 molar ratio")               parts
volume_fraction     share of the liquid volume (vol%, φ)               fraction
mass_fraction       share of the total mass (wt%)                      fraction
mole_fraction       share of the total moles (mol%, x)                 fraction
percent             bare "%": volume for solvents, mass otherwise      fraction
molarity            per litre of solution (M, mM, mol L-1)             mol/L
molality            per kilogram of solvent (m, mol kg-1)              mol/kg
mass_concentration  mass per litre of solution (g/L, mg/mL, g/100 mL)  g/L
mass_per_mass       mass per mass, basis unstated (g/100 g, g/kg)      g/g
amount              absolute moles (mol, mmol)                         mol
mass                absolute mass (g, mg)                              g
volume              absolute volume (mL, µL, L)                        mL
eo_ratio            polymer repeat units per cation (EO:Li, O/Li)      units/cation
==================  =================================================  ==============

``"M"`` (molar) and ``"m"`` (molal) are told apart by case; everything else
is matched case-insensitively with spaces, dots and exponent spellings
("mol L−1", "mol·L⁻¹", "mol/L") folded together.

Solubilities are often quoted per amount of *solvent* ("204 g per 100 mL of
DME", "g/100 g solvent") instead of per amount of solution. The unit string
is the same either way, so the basis travels separately (``basis`` on the
component) and ``on_basis`` turns the kind read from the string into the
one the number actually states:

========================  ==========================================  ========
kind                      what the number states                      base
========================  ==========================================  ========
moles_per_solvent_volume  moles per litre of solvent                  mol/L
mass_per_solvent_volume   mass per litre of solvent                   g/L
mass_per_solvent_mass     mass per mass of solvent                    g/g
========================  ==========================================  ========
"""

from __future__ import annotations

import re
from dataclasses import dataclass

RATIO_KINDS = ("volume_ratio", "mass_ratio", "mole_ratio")
FRACTION_KINDS = ("volume_fraction", "mass_fraction", "mole_fraction")
# A set of fractions that closes to 1 carries exactly the information of the
# matching ratio, so the solver can treat it as one.
RATIO_OF_FRACTION = dict(zip(FRACTION_KINDS, RATIO_KINDS))


@dataclass(frozen=True)
class UnitSpec:
    kind: str
    scale: float = 1.0
    # eo_ratio only: the cation the ratio counts ("Li" in EO:Li).
    cation: str | None = None


_UNICODE = str.maketrans({
    "−": "-", "–": "-", "—": "-", "‐": "-", "⁻": "-",
    "¹": "1", "²": "2", "³": "3", "µ": "u", "μ": "u", "·": "", "⋅": "", "•": "",
    "∶": ":", "／": "/",
})

# Exact spellings where case is the only difference between two units.
_CASE_SENSITIVE = {
    "M": UnitSpec("molarity"),
    "mM": UnitSpec("molarity", 1e-3),
    "uM": UnitSpec("molarity", 1e-6),
    "m": UnitSpec("molality"),
    "mm": UnitSpec("molarity", 1e-3),  # upstream writes millimolar this way
}

_ALIASES: dict[UnitSpec, tuple[str, ...]] = {
    UnitSpec("volume_ratio"): ("v", "vol", "byvolume", "volumeratio", "volratio", "vv",
                               "involume", "ratioinvolume"),
    UnitSpec("mass_ratio"): ("w", "wt", "byweight", "bymass", "weightratio", "massratio",
                             "wtratio", "ww", "inweight", "inmass"),
    UnitSpec("mole_ratio"): ("molarratio", "moleratio", "molratio", "bymole", "bymol",
                             "bymoles", "nn"),
    UnitSpec("volume_fraction", 0.01): ("vol%", "v%", "volume%", "%v", "%vol", "%v/v",
                                        "v/v%", "vol/vol%", "volpercent", "volpct", "%(v/v)"),
    UnitSpec("volume_fraction"): ("volumefraction", "volfraction", "φ"),
    UnitSpec("mass_fraction", 0.01): ("wt%", "w%", "weight%", "mass%", "%w", "%wt", "%w/w",
                                      "w/w%", "wt/wt%", "wtpercent", "wtpct", "%(w/w)",
                                      "weightpercent", "masspercent"),
    UnitSpec("mass_fraction"): ("massfraction", "weightfraction", "wtfraction"),
    UnitSpec("mole_fraction", 0.01): ("mol%", "mole%", "molar%", "%mol", "molpercent",
                                      "molepercent", "at%"),
    UnitSpec("mole_fraction"): ("molarfraction", "molefraction", "molfraction", "x"),
    UnitSpec("percent", 0.01): ("%", "percent", "pct"),
    UnitSpec("molarity"): ("mol/l", "moll-1", "moll", "mol/dm3", "moldm-3", "moldm3",
                           "molar", "molarity", "mol/litre", "mol/liter"),
    UnitSpec("molarity", 1e-3): ("mmol/l", "mmoll-1", "millimolar", "mmol/dm3", "mmoldm-3"),
    UnitSpec("molarity", 1e-6): ("umol/l", "umoll-1", "micromolar"),
    UnitSpec("molality"): ("mol/kg", "molkg-1", "molkg", "molal", "molality"),
    UnitSpec("molality", 1e-3): ("mmol/kg", "mmolkg-1", "millimolal"),
    UnitSpec("mass_concentration"): ("g/l", "gl-1", "mg/ml", "mgml-1"),
    UnitSpec("mass_concentration", 1e-3): ("mg/l", "mgl-1", "ug/ml", "ugml-1"),
    UnitSpec("mass_concentration", 1e3): ("g/ml", "gml-1"),
    UnitSpec("mass_concentration", 10.0): ("g/100ml", "g100ml-1", "g/dl", "gdl-1", "g/100cm3",
                                           "g/100cc"),
    UnitSpec("mass_concentration", 1e-2): ("mg/100ml", "mg/dl"),
    UnitSpec("mass_per_mass", 1e-2): ("g/100g", "g100g-1"),
    UnitSpec("mass_per_mass", 1e-3): ("g/kg", "gkg-1", "mg/g", "mgg-1"),
    UnitSpec("mass_per_mass"): ("g/g", "gg-1"),
    UnitSpec("amount"): ("mol", "mole", "moles"),
    UnitSpec("amount", 1e-3): ("mmol", "mmole", "mmoles", "millimole"),
    UnitSpec("amount", 1e-6): ("umol", "umole", "micromole"),
    UnitSpec("mass"): ("g", "gram", "grams"),
    UnitSpec("mass", 1e-3): ("mg", "milligram", "milligrams"),
    UnitSpec("mass", 1e-6): ("ug", "microgram"),
    UnitSpec("mass", 1e3): ("kg",),
    UnitSpec("volume"): ("ml", "cm3", "cc", "millilitre", "milliliter"),
    UnitSpec("volume", 1e-3): ("ul", "microlitre", "microliter", "mm3"),
    UnitSpec("volume", 1e3): ("l", "litre", "liter", "dm3"),
}
_LOOKUP = {alias: spec for spec, aliases in _ALIASES.items() for alias in aliases}

# "v:v", "v/v/v", "vol:vol" ... — one letter group per component.
_RATIO_PATTERNS = (
    (re.compile(r"^(?:v|vol)(?:[:/](?:v|vol))+$"), UnitSpec("volume_ratio")),
    (re.compile(r"^(?:w|wt|m|mass)(?:[:/](?:w|wt|m|mass))+$"), UnitSpec("mass_ratio")),
    (re.compile(r"^(?:n|mol|mole)(?:[:/](?:n|mol|mole))+$"), UnitSpec("mole_ratio")),
)
# EO:Li, O/Li, [EO]:[Li+], EO/Na ...
_EO_RATIO = re.compile(r"^\[?e?o\]?[:/]\[?(li|na|k|mg|zn|ca|al)\+*\]?$")


BASES = ("solvent", "solution")
# kind read from the unit string -> the kind it is on a solvent basis.
_ON_SOLVENT = {"molarity": "moles_per_solvent_volume",
               "mass_concentration": "mass_per_solvent_volume",
               "mass_per_mass": "mass_per_solvent_mass"}


def _key(unit: str) -> str:
    text = unit.strip().translate(_UNICODE)
    text = re.sub(r"\s+|\.|\^|\*", "", text)
    # Brackets around the whole unit ("(v/v)") carry nothing.
    return re.sub(r"^\((.*)\)$", r"\1", text)


def split_basis(unit) -> tuple[str | None, str | None]:
    """``"g/100 mL solvent"`` -> ``("g/100 mL", "solvent")``; no basis word -> ``(unit, None)``."""
    if not isinstance(unit, str) or not unit.strip():
        return None, None
    text = unit.strip()
    match = re.search(r"[\s(]*(?:of\s+|per\s+)?(?:the\s+)?(solvents?|solutions?|electrolytes?)\s*\)?\s*$",
                      text, re.IGNORECASE)
    if not match or not text[:match.start()].strip():
        return text, None
    word = match.group(1).lower()
    return text[:match.start()].strip(), "solvent" if word.startswith("solvent") else "solution"


def on_basis(spec: UnitSpec | None, basis) -> UnitSpec | None:
    """The kind a concentration states once its basis is known.

    A solvent basis turns M, g/L and g/g into their per-solvent kinds. On a
    solution basis g/g is a mass fraction; M and g/L already are per litre
    of solution. Kinds with no basis ambiguity come back unchanged.
    """
    if spec is None:
        return None
    if basis == "solvent" and spec.kind in _ON_SOLVENT:
        return UnitSpec(_ON_SOLVENT[spec.kind], spec.scale, spec.cation)
    if basis == "solution" and spec.kind == "mass_per_mass":
        return UnitSpec("mass_fraction", spec.scale, spec.cation)
    return spec


def classify_unit(unit) -> UnitSpec | None:
    """``"mol L−1"`` -> ``UnitSpec("molarity")``; ``None`` for no unit or an unknown one."""
    if not isinstance(unit, str) or not unit.strip():
        return None
    key = _key(unit)
    if key in _CASE_SENSITIVE:
        return _CASE_SENSITIVE[key]
    key = key.lower()
    if key in _LOOKUP:
        return _LOOKUP[key]
    spelled = key.replace("per", "/")  # "g per 100 mL"
    if spelled != key and spelled in _LOOKUP:
        return _LOOKUP[spelled]
    for pattern, spec in _RATIO_PATTERNS:
        if pattern.match(key):
            return spec
    eo = _EO_RATIO.match(key)
    if eo:
        return UnitSpec("eo_ratio", cation=eo.group(1).capitalize())
    return None
