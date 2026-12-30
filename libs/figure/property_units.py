"""Units for measured properties, and conversion to one unit per property.

``libs.figure.component_names`` normalises *composition* units (M, wt%, v:v)
— the amounts that describe what a cell is made of. This module does the same
job for the units a property is *measured* in, which composition units never
cover: S cm⁻¹, mS cm⁻¹, mAh g⁻¹, mPa·s, cm² s⁻¹, Ω cm².

Two things are needed to make values comparable across papers:

* one spelling per unit — "S cm−1", "S cm-1", "S/cm" and "S·cm⁻¹" are the
  same unit, and ``normalize_property_unit`` maps them all to ``"S/cm"``;
* one unit per property — a conductivity quoted in mS/cm and one quoted in
  S/cm cannot be compared until one is converted, so
  ``canonical_measurement`` rewrites every value into the canonical unit its
  property is normally reported in (S/cm for conductivity, mAh/g for
  capacity, ...).

The reported value and unit are always kept alongside the canonical pair;
nothing is overwritten. A unit this module does not know is returned as-is
and simply has no canonical form.
"""

from __future__ import annotations

import re

# ── Spelling normalisation ────────────────────────────────────────────────

_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")
_MINUS = str.maketrans({"−": "-", "–": "-", "—": "-", "‐": "-", "·": ".", "⋅": "."})


def _key(unit: str) -> str:
    """Fold a unit to a comparison key: "S cm⁻¹", "S/cm", "S·cm-1" -> "s.cm-1".

    Per-unit exponents are rewritten as division so "cm-1" and "/cm" agree,
    and Greek/Latin micro signs are unified.
    """
    text = unit.translate(_SUPERSCRIPTS).translate(_MINUS).strip()
    text = text.replace("μ", "µ").replace("Ω", "ohm").replace("Ω", "ohm")
    text = text.lower()
    text = re.sub(r"\s*/\s*", "/", text)
    # "cm-1" / "g-1" -> "/cm" / "/g"; "cm-2" -> "/cm2"
    text = re.sub(r"([a-zµ%]+)\s*-\s*(\d+)", lambda m: "/" + m.group(1) + ("" if m.group(2) == "1" else m.group(2)), text)
    text = re.sub(r"[\s.*]+", "", text)
    return text


# canonical spelling -> the spellings that mean it. The first entry of each
# list is redundant with the key and kept for readability.
_UNIT_SPELLINGS = {
    # conductivity
    "S/cm": ["s/cm", "scm-1", "siemenspercentimetre", "siemenspercentimeter"],
    "mS/cm": ["ms/cm", "mscm-1", "millisiemenspercentimetre"],
    "µS/cm": ["µs/cm", "us/cm", "µscm-1"],
    "S/m": ["s/m", "sm-1"],
    "mS/m": ["ms/m"],
    # gravimetric / areal / volumetric capacity
    "mAh/g": ["mah/g", "mahg-1", "mahpergram"],
    "Ah/g": ["ah/g"],
    "mAh/cm2": ["mah/cm2", "mahcm-2"],
    "mAh/cm3": ["mah/cm3", "mahcm-3"],
    "mAh": ["mah"], "Ah": ["ah"],
    # capacitance
    "F/g": ["f/g", "fg-1"], "F/cm2": ["f/cm2", "fcm-2"], "F/cm3": ["f/cm3", "fcm-3"],
    "mF/cm2": ["mf/cm2"],
    # energy / power
    "Wh/kg": ["wh/kg", "whkg-1"], "Wh/L": ["wh/l", "whl-1"],
    "W/kg": ["w/kg", "wkg-1"], "W/L": ["w/l", "wl-1"],
    "mWh/cm2": ["mwh/cm2"], "mW/cm2": ["mw/cm2"],
    # transport
    "cm2/s": ["cm2/s", "cm2s-1"], "m2/s": ["m2/s", "m2s-1"],
    # viscosity
    "mPa.s": ["mpa.s", "mpas", "mpa*s", "cp", "centipoise"],
    "Pa.s": ["pa.s", "pas"],
    # impedance / resistance
    "ohm": ["ohm", "ohms"], "kohm": ["kohm"], "mohm": ["mohm"],
    "ohm.cm2": ["ohm.cm2", "ohmcm2"], "ohm.cm": ["ohm.cm", "ohmcm"],
    # electrical
    "V": ["v", "volt", "volts"], "mV": ["mv"],
    "A": ["a"], "mA": ["ma"], "µA": ["µa", "ua"],
    "A/g": ["a/g", "ag-1"], "mA/g": ["ma/g", "mag-1"],
    "mA/cm2": ["ma/cm2", "macm-2"], "A/cm2": ["a/cm2", "acm-2"],
    "µA/cm2": ["µa/cm2", "ua/cm2"],
    # thermal / mechanical / misc
    "W/m/K": ["w/m/k", "wm-1k-1"],
    "MPa": ["mpa"], "GPa": ["gpa"],
    "m2/g": ["m2/g", "m2g-1"], "cm3/g": ["cm3/g", "cm3g-1"],
    "°C": ["°c", "degc", "c", "celsius", "degreecelsius"], "K": ["k", "kelvin"],
    "g/cm3": ["g/cm3", "gcm-3", "g/ml", "gml-1"], "kg/m3": ["kg/m3", "kgm-3"],
    "hPa": ["hpa", "mbar", "millibar"], "kPa": ["kpa"], "Pa": ["pa"], "bar": ["bar"],
    "g/mol": ["g/mol", "gmol-1", "da", "dalton"],
    "kcal/mol": ["kcal/mol", "kcalmol-1"], "kJ/mol": ["kj/mol", "kjmol-1"],
    "eV": ["ev"],
    "nm": ["nm"], "µm": ["µm", "um"], "mm": ["mm"], "cm": ["cm"],
    "%": ["%", "percent"],
    # solubility reported directly as a share of the moles
    "mole fraction": ["mole fraction", "molefraction", "molfraction", "molarfraction"],
    "mol%": ["mol%", "mole%", "molar%", "molpercent", "molepercent"],
    "": ["", "-", "dimensionless", "none", "unitless", "a.u.", "au", "arb.units", "arbitraryunits"],
}

_UNIT_LOOKUP: dict[str, str] = {}
for _canonical, _spellings in _UNIT_SPELLINGS.items():
    _UNIT_LOOKUP.setdefault(_key(_canonical), _canonical)
    for _spelling in _spellings:
        _UNIT_LOOKUP.setdefault(_key(_spelling), _canonical)


def normalize_property_unit(unit) -> str | None:
    """One spelling per measured-property unit; unknown units come back as-is.

    ``"S cm−1"``, ``"S cm-1"`` and ``"S·cm⁻¹"`` all give ``"S/cm"``. Returns
    ``None`` only when there is no unit text at all; a dimensionless
    quantity ("-", "a.u.") gives the empty string.
    """
    if unit is None:
        return None
    if not isinstance(unit, str):
        return None
    text = unit.strip()
    if not text:
        return None
    return _UNIT_LOOKUP.get(_key(text), text)


# ── One unit per property ─────────────────────────────────────────────────
# The unit the field normally reports a property in, plus the multiplier that
# converts each known sibling into it. Only conversions within one physical
# dimension appear here: mAh/g and mAh/cm² measure different things and are
# deliberately not interconvertible.

CANONICAL_UNITS = {
    "ionic_conductivity": "S/cm", "electronic_conductivity": "S/cm",
    "electrical_conductivity": "S/cm",
    "specific_capacity": "mAh/g", "discharge_capacity": "mAh/g", "charge_capacity": "mAh/g",
    "areal_capacity": "mAh/cm2", "volumetric_capacity": "mAh/cm3",
    "specific_capacitance": "F/g", "areal_capacitance": "F/cm2", "volumetric_capacitance": "F/cm3",
    "energy_density": "Wh/kg", "power_density": "W/kg",
    "diffusion_coefficient": "cm2/s", "viscosity": "mPa.s",
    "impedance": "ohm", "resistance": "ohm",
    "voltage": "V", "overpotential": "mV", "open_circuit_voltage": "V",
    "electrochemical_stability_window": "V", "oxidative_stability": "V", "reductive_stability": "V",
    "current": "mA", "current_density": "mA/cm2",
    "capacity_retention": "%", "capacitance_retention": "%",
    "coulombic_efficiency": "%", "energy_efficiency": "%", "voltage_efficiency": "%",
    "transference_number": "", "thermal_conductivity": "W/m/K",
    "surface_area": "m2/g", "stress": "MPa", "particle_size": "nm", "contact_angle": "°",
    "melting_point": "°C", "boiling_point": "°C", "flash_point": "°C",
    "glass_transition_temperature": "°C", "decomposition_temperature": "°C",
    "density": "g/cm3", "vapor_pressure": "hPa", "dielectric_constant": "",
    "donor_number": "kcal/mol", "molecular_weight": "g/mol",
    "crystallinity": "%", "porosity": "%", "electrolyte_uptake": "%",
    "activation_energy": "eV", "tensile_strength": "MPa",
    "elongation_at_break": "%", "youngs_modulus": "MPa",
    # "solubility" is deliberately absent. Its comparable form is the
    # solute's mole fraction, which M, m, g/100 mL or wt% only give once the
    # solute, the solvent and their SMILES are known; libs.unit.solubility
    # fills canonical_value/canonical_unit then. Listing it here would also
    # make every "5 M" look like an unsupported unit to the unit-repair
    # agent and spend model calls on it.
}

# canonical unit -> {other unit: factor, or (factor, offset)}. The offset
# exists for one case — kelvin to celsius — but writing it generally keeps
# the table honest about what a conversion is.
_CONVERSIONS = {
    "°C": {"°C": 1.0, "K": (1.0, -273.15)},
    "g/cm3": {"g/cm3": 1.0, "kg/m3": 1e-3},
    "hPa": {"hPa": 1.0, "kPa": 10.0, "Pa": 0.01, "bar": 1000.0},
    "g/mol": {"g/mol": 1.0},
    "kcal/mol": {"kcal/mol": 1.0, "kJ/mol": 0.239006},
    "eV": {"eV": 1.0, "kJ/mol": 0.0103643, "kcal/mol": 0.0433641},
    "S/cm": {"S/cm": 1.0, "mS/cm": 1e-3, "µS/cm": 1e-6, "S/m": 1e-2, "mS/m": 1e-5},
    "mAh/g": {"mAh/g": 1.0, "Ah/g": 1e3},
    "mAh/cm2": {"mAh/cm2": 1.0},
    "mAh/cm3": {"mAh/cm3": 1.0},
    "F/g": {"F/g": 1.0},
    "F/cm2": {"F/cm2": 1.0, "mF/cm2": 1e-3},
    "F/cm3": {"F/cm3": 1.0},
    "Wh/kg": {"Wh/kg": 1.0},
    "W/kg": {"W/kg": 1.0},
    "cm2/s": {"cm2/s": 1.0, "m2/s": 1e4},
    "mPa.s": {"mPa.s": 1.0, "Pa.s": 1e3},
    "ohm": {"ohm": 1.0, "kohm": 1e3, "mohm": 1e-3},
    "V": {"V": 1.0, "mV": 1e-3},
    "mV": {"mV": 1.0, "V": 1e3},
    "mA": {"mA": 1.0, "A": 1e3, "µA": 1e-3},
    "mA/cm2": {"mA/cm2": 1.0, "A/cm2": 1e3, "µA/cm2": 1e-3},
    "%": {"%": 1.0},
    "": {"": 1.0},
    "W/m/K": {"W/m/K": 1.0},
    "m2/g": {"m2/g": 1.0},
    "MPa": {"MPa": 1.0, "GPa": 1e3, "kPa": 1e-3},
    "nm": {"nm": 1.0, "µm": 1e3, "mm": 1e6},
    "°": {"°": 1.0},
}


def canonical_measurement(property_fom, value, unit) -> tuple[float | None, str | None]:
    """``("ionic_conductivity", 1.9, "mS/cm")`` -> ``(0.0019, "S/cm")``.

    Returns ``(None, None)`` when the property has no canonical unit, the
    value is not a number, or the unit is not a known sibling of the
    canonical one — the reported value and unit are always kept separately,
    so an unconvertible measurement loses nothing but comparability.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, None
    target = CANONICAL_UNITS.get(property_fom)
    if target is None:
        return None, None
    factors = _CONVERSIONS.get(target)
    if not factors:
        return None, None
    normalised = normalize_property_unit(unit)
    if normalised is None:
        # A property whose canonical unit is dimensionless or a percentage
        # is unambiguous without a stated unit (a transference number, a
        # retention in %), so the reported number is already canonical.
        if target in {"", "%", "°C"}:
            return float(value), target
        return None, None
    factor = factors.get(normalised)
    if factor is None:
        return None, None
    offset = 0.0
    if isinstance(factor, tuple):
        factor, offset = factor
    converted = float(value) * factor + offset
    # Keep the decimal representation short; conversions are powers of ten,
    # so rounding to 12 significant digits only removes binary-float noise.
    return float(f"{converted:.12g}"), target


__all__ = ["CANONICAL_UNITS", "canonical_measurement", "normalize_property_unit"]
