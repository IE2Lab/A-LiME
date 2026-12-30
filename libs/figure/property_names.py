"""Controlled vocabularies for what a panel plots.

``PROPERTY_FOMS`` names the measured quantity / figure of merit on a panel's
y-axis (discharge capacity, Coulombic efficiency, ionic conductivity, ...);
``X_QUANTITIES`` names what it is plotted against (cycle number, C-rate,
temperature, ...). Together they say what a curve *is* without anyone
having to re-read "ΔC / %" or "C / F cm⁻³" from the axis label.

The VLM is asked to choose from these lists directly; ``normalize_*`` then
validates its choice and, when it gives none, infers the concept from the
axis label and unit. Unrecognised values map to ``"other"`` with the
original text kept alongside. This is the ``property_names`` module the
knowledge-graph plan refers to (``alime:measuresProperty`` /
``alime:againstProperty``).
"""

from __future__ import annotations

import re

## originally suggested by Claude, then extended by Ritesh to include more properties and units.
# PROPERTY_FOMS = (
#     "specific_capacity", "discharge_capacity", "charge_capacity",
#     "areal_capacity", "volumetric_capacity", "capacity_retention",
#     "coulombic_efficiency", "energy_efficiency", "voltage_efficiency",
#     "specific_capacitance", "areal_capacitance", "volumetric_capacitance",
#     "capacitance_retention",
#     "energy_density", "power_density",
#     "ionic_conductivity", "electronic_conductivity", "transference_number",
#     "diffusion_coefficient", "viscosity",
#     "voltage", "overpotential", "open_circuit_voltage",
#     "electrochemical_stability_window",
#     "current", "current_density", "impedance", "resistance",
#     "cycle_life", "self_discharge", "leakage_current",
#     "pore_size_distribution", "surface_area", "weight_loss", "heat_flow",
#     "intensity", "absorbance", "transmittance", "contact_angle",
#     "particle_size", "stress", "strain", "thermal_conductivity",
#     "other",
# )

PROPERTY_FOMS = (
    "specific_capacity", "discharge_capacity", "charge_capacity", "capacity",
    "areal_capacity", "volumetric_capacity", "capacity_retention",
    "coulombic_efficiency", "energy_efficiency", "voltage_efficiency",
    "specific_capacitance", "areal_capacitance", "volumetric_capacitance",
    "capacitance_retention",
    "energy_density", "power_density",
    # "electrical_conductivity" is what a paper calls electrical, whichever
    # carriers it is due to. See libs/figure/conductivity.py.
    "ionic_conductivity", "electronic_conductivity", "electrical_conductivity",
    "transference_number",
    # "warburg_coefficient" is the slope read from impedance (S s^1/2, or its
    # inverse in ohm s^-1/2); papers also call it a "Warburg diffusion
    # coefficient", but it is not in cm2/s.
    "diffusion_coefficient", "warburg_coefficient", "viscosity",
    "overpotential", "open_circuit_voltage",
    # "voltage", "overpotential", "open_circuit_voltage", ## removing voltage on 10-21-26 as too many irrelevant figures are being digitized
    "electrochemical_stability_window", "oxidative_stability", "reductive_stability",
    "current", "current_density", "impedance", "resistance",
    "cycle_life", "self_discharge", "leakage_current",
    "pore_size_distribution", "surface_area", "weight_loss", "heat_flow",
    "intensity", "absorbance", "transmittance", "contact_angle",
    "particle_size", "stress", "strain", "thermal_conductivity",
    # Physicochemical properties of solvents, salts and polymer membranes.
    # Comparison tables of candidate electrolyte media are built from these,
    # and a polymer electrolyte paper reports Tg and crystallinity as
    # routinely as it reports conductivity.
    "melting_point", "boiling_point", "flash_point",
    "glass_transition_temperature", "decomposition_temperature",
    "density", "vapor_pressure", "dielectric_constant", "donor_number",
    "molecular_weight", "crystallinity", "porosity", "electrolyte_uptake",
    "activation_energy", "tensile_strength", # "elongation_at_break",
    "youngs_modulus",
    # How much of a salt (or a liquid) dissolves in a solvent or electrolyte:
    # a saturation concentration, or a bound from "dissolves at 2 M / leaves
    # a precipitate at 3 M". See libs/unit/solubility.py for the mole-fraction
    # form every such value is also stored in.
    "solubility",
    "other",
)

# Measured on the electrolyte or solvent itself, not on a battery: how the
# paper's cells were built (housing, cathode loading) says nothing about them.
BULK_PROPERTIES = frozenset({
    "ionic_conductivity", "electrical_conductivity", "viscosity", "density", "solubility", "diffusion_coefficient",
    "dielectric_constant", "donor_number", "thermal_conductivity", "vapor_pressure",
    "melting_point", "boiling_point", "flash_point", "glass_transition_temperature",
    "decomposition_temperature", "molecular_weight",
})

X_QUANTITIES = (
    "cycle_number", "time", "c_rate", "current_density", "current",
    "voltage", "capacity", "temperature", "frequency", "real_impedance",
    "scan_rate", "concentration", "composition", "power_density",
    "pore_width", "wavenumber", "two_theta", "binding_energy", "wavelength",
    "state_of_charge", "depth_of_discharge", "areal_loading", "pressure",
    "porosity", "molecular_weight", "filler_content",
    "category",
    "other",
)

_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺′″", "0123456789-+'\"")


def _key(text) -> str:
    """Lower-case, superscripts to digits, keep letters/digits/%/primes only.

    Unicode letters survive (``Δ``), so "ΔC / %" keys to "δc%"; primes survive
    so Z' (real part, an x-axis) and Z'' (imaginary part, a y-axis) differ.
    """
    text = str(text).translate(_SUPERSCRIPTS).lower()
    return re.sub(r"[^\w%'\"]|_", "", text)


# Short aliases that must match the whole label, not a substring ("ce" is
# inside "cell" and "concentration").
_Y_EXACT = {
    "ce": "coulombic_efficiency", "cr": "capacity_retention", "ic": "ionic_conductivity",
    "ocv": "open_circuit_voltage", "esw": "electrochemical_stability_window",
    "tli": "transference_number", "t+": "transference_number", "σ": "ionic_conductivity",
    "η": "overpotential", "i": "current", "j": "current_density", "e": "voltage", "u": "voltage",
    "c": "specific_capacitance", "q": "specific_capacity", "z": "impedance",
    "tg": "glass_transition_temperature", "td": "decomposition_temperature",
    "tm": "melting_point", "tb": "boiling_point", "ea": "activation_energy",
    "dn": "donor_number", "mw": "molecular_weight", "mn": "molecular_weight",
    "εr": "dielectric_constant", "ε": "dielectric_constant",
    "ρ": "density", "xc": "crystallinity",
}
_X_EXACT = {"t": "time", "n": "cycle_number", "e": "voltage", "u": "voltage", "v": "voltage",
            "i": "current", "j": "current_density", "f": "frequency", "z'": "real_impedance",
            "z": "real_impedance", "c": "concentration", "soc": "state_of_charge", "dod": "depth_of_discharge"}


# Ordered (phrase, canonical): most specific first, matched as substrings of
# the alphanumeric key of the label. "dischargecapacity" must precede
# "capacity", "capacitanceretention" must precede "capacitance", etc.
_Y_LABEL_PHRASES = [
    ("dischargecapacity", "discharge_capacity"), ("chargecapacity", "charge_capacity"),
    ("capacitanceretention", "capacitance_retention"), ("δc", "capacitance_retention"), ("deltac", "capacitance_retention"),
    ("capacityretention", "capacity_retention"), ("retention", "capacity_retention"),
    ("arealcapacity", "areal_capacity"), ("volumetriccapacity", "volumetric_capacity"),
    ("specificcapacity", "specific_capacity"), ("capacity", "specific_capacity"),
    ("coulombicefficiency", "coulombic_efficiency"), ("columbicefficiency", "coulombic_efficiency"),
    ("energyefficiency", "energy_efficiency"), ("voltageefficiency", "voltage_efficiency"),
    ("efficiency", "coulombic_efficiency"),
    ("arealcapacitance", "areal_capacitance"), ("volumetriccapacitance", "volumetric_capacitance"),
    ("specificcapacitance", "specific_capacitance"), ("capacitance", "specific_capacitance"),
    ("energydensity", "energy_density"), ("specificenergy", "energy_density"),
    ("powerdensity", "power_density"), ("specificpower", "power_density"),
    ("ionicconductivity", "ionic_conductivity"), ("electronicconductivity", "electronic_conductivity"),
    ("electricalconductivity", "electrical_conductivity"), ("electricconductivity", "electrical_conductivity"),
    ("thermalconductivity", "thermal_conductivity"), ("conductivity", "ionic_conductivity"),
    ("transferencenumber", "transference_number"), ("transportnumber", "transference_number"),
    ("diffusioncoefficient", "diffusion_coefficient"), ("diffusivity", "diffusion_coefficient"),
    ("viscosity", "viscosity"),
    ("solubility", "solubility"), ("solubilitylimit", "solubility"),
    ("saturationconcentration", "solubility"), ("saturatedconcentration", "solubility"),
    ("opencircuitvoltage", "open_circuit_voltage"), ("ocv", "open_circuit_voltage"),
    ("stabilitywindow", "electrochemical_stability_window"), ("esw", "electrochemical_stability_window"),
    ("overpotential", "overpotential"), ("polarization", "overpotential"), ("polarisation", "overpotential"),
    ("voltage", "voltage"), ("potential", "voltage"), ("ewe", "voltage"),
    ("currentdensity", "current_density"), ("current", "current"),
    ("chargetransferresistance", "resistance"), ("resistance", "resistance"),
    ("impedance", "impedance"), ("z''", "impedance"), ('z"', "impedance"), ("zim", "impedance"), ("zimag", "impedance"),
    ("warburg", "warburg_coefficient"),   # after "diffusioncoefficient" and "impedance"
    ("cyclelife", "cycle_life"), ("selfdischarge", "self_discharge"), ("leakagecurrent", "leakage_current"),
    ("dvdlog", "pore_size_distribution"), ("poresize", "pore_size_distribution"),
    ("porevolume", "pore_size_distribution"), ("porewidth", "pore_size_distribution"),
    ("surfacearea", "surface_area"), ("weightloss", "weight_loss"), ("massloss", "weight_loss"),
    ("weight%", "weight_loss"), ("heatflow", "heat_flow"), ("intensity", "intensity"),
    ("absorbance", "absorbance"), ("transmittance", "transmittance"),
    ("contactangle", "contact_angle"), ("particlesize", "particle_size"),
    ("stress", "stress"), ("strain", "strain"),
    ("meltingpoint", "melting_point"), ("meltingtemperature", "melting_point"),
    ("boilingpoint", "boiling_point"), ("boilingtemperature", "boiling_point"),
    ("flashpoint", "flash_point"),
    ("glasstransition", "glass_transition_temperature"),
    ("decompositiontemperature", "decomposition_temperature"),
    ("thermalstability", "decomposition_temperature"),
    ("vaporpressure", "vapor_pressure"), ("vapourpressure", "vapor_pressure"),
    ("dielectricconstant", "dielectric_constant"), ("permittivity", "dielectric_constant"),
    ("donornumber", "donor_number"),
    ("molecularweight", "molecular_weight"), ("molarmass", "molecular_weight"),
    ("crystallinity", "crystallinity"),
    ("porosity", "porosity"),
    ("electrolyteuptake", "electrolyte_uptake"), ("uptake", "electrolyte_uptake"),
    ("activationenergy", "activation_energy"),
    ("tensilestrength", "tensile_strength"),
    ("elongationatbreak", "elongation_at_break"), ("elongation", "elongation_at_break"),
    ("youngsmodulus", "youngs_modulus"), ("elasticmodulus", "youngs_modulus"),
    ("tensilemodulus", "youngs_modulus"), ("modulus", "youngs_modulus"),
    # Last: "energy density", "current density" and friends are matched above.
    ("density", "density"),
]

_Y_UNIT_MAP = [
    ("mahg", "specific_capacity"), ("mahcm2", "areal_capacity"), ("mahcm3", "volumetric_capacity"),
    ("mahl", "volumetric_capacity"), ("mah", "specific_capacity"),
    ("fg", "specific_capacitance"), ("fcm2", "areal_capacitance"), ("fcm3", "volumetric_capacitance"),
    ("whkg", "energy_density"), ("whl", "energy_density"), ("wkg", "power_density"), ("wl", "power_density"),
    ("mscm", "ionic_conductivity"), ("scm", "ionic_conductivity"),
    ("ohm", "impedance"), ("ω", "impedance"), ("kohm", "impedance"),
    ("ag", "current_density"), ("mag", "current_density"), ("macm2", "current_density"), ("acm2", "current_density"),
    ("ma", "current"), ("µa", "current"), ("ua", "current"),
    ("mv", "voltage"), ("v", "voltage"),
    ("cm3g", "pore_size_distribution"), ("mpa", "stress"), ("gpa", "stress"), ("m2g", "surface_area"),
    ("mpas", "viscosity"), ("cp", "viscosity"), ("cm2s", "diffusion_coefficient"),
    ("ss12", "warburg_coefficient"), ("ss05", "warburg_coefficient"),
    ("ωs12", "warburg_coefficient"), ("ohms12", "warburg_coefficient"), ("ωs05", "warburg_coefficient"),
    ("°", "contact_angle"),
    ("gcm3", "density"), ("gml", "density"), ("kgm3", "density"),
    ("hpa", "vapor_pressure"), ("mbar", "vapor_pressure"),
    ("gmol", "molecular_weight"), ("kcalmol", "donor_number"),
]

_X_LABEL_PHRASES = [
    ("cyclenumber", "cycle_number"), ("cycleindex", "cycle_number"), ("cycles", "cycle_number"), ("cycle", "cycle_number"),
    ("crate", "c_rate"), ("rate", "c_rate"),
    ("currentdensity", "current_density"), ("current", "current"),
    ("stateofcharge", "state_of_charge"), ("soc", "state_of_charge"),
    ("depthofdischarge", "depth_of_discharge"), ("dod", "depth_of_discharge"),
    ("scanrate", "scan_rate"),
    ("voltage", "voltage"), ("potential", "voltage"), ("ewe", "voltage"),
    ("capacity", "capacity"),
    ("temperature", "temperature"),
    ("frequency", "frequency"),
    ("z'", "real_impedance"), ("zre", "real_impedance"), ("zreal", "real_impedance"), ("realimpedance", "real_impedance"),
    ("concentration", "concentration"), ("molality", "concentration"), ("molarity", "concentration"),
    ("composition", "composition"), ("ratio", "composition"), ("content", "composition"), ("fraction", "composition"),
    ("powerdensity", "power_density"),
    ("porewidth", "pore_width"), ("poresize", "pore_width"), ("porediameter", "pore_width"),
    ("wavenumber", "wavenumber"), ("2theta", "two_theta"), ("2θ", "two_theta"),
    ("bindingenergy", "binding_energy"), ("wavelength", "wavelength"),
    ("loading", "areal_loading"), ("pressure", "pressure"),
    ("porosity", "porosity"), ("molecularweight", "molecular_weight"),
    ("fillercontent", "filler_content"), ("fillerloading", "filler_content"),
    ("time", "time"), ("t/", "time"),
    ("sample", "category"),
]

_X_UNIT_MAP = [
    ("h", "time"), ("hour", "time"), ("min", "time"), ("s", "time"), ("day", "time"), ("days", "time"),
    ("c", "c_rate"),
    ("ag", "current_density"), ("mag", "current_density"), ("macm2", "current_density"),
    ("ma", "current"),
    ("mv", "voltage"), ("v", "voltage"),
    ("mahg", "capacity"), ("mahcm2", "capacity"), ("mah", "capacity"),
    ("°c", "temperature"), ("c°", "temperature"), ("k", "temperature"),
    ("hz", "frequency"), ("khz", "frequency"),
    ("ohm", "real_impedance"), ("ω", "real_impedance"),
    ("mvs", "scan_rate"), ("mvs1", "scan_rate"),
    ("m", "concentration"), ("molkg", "concentration"), ("moll", "concentration"), ("wt%", "composition"), ("vol%", "composition"),
    ("wkg", "power_density"),
    ("nm", "pore_width"), ("cm1", "wavenumber"), ("degree", "two_theta"), ("ev", "binding_energy"),
    ("mgcm2", "areal_loading"), ("mpa", "pressure"), ("bar", "pressure"),
]


def _match(key: str, phrases) -> str | None:
    for phrase, canonical in phrases:
        if phrase in key:
            return canonical
    return None


def _from_unit(unit, table) -> str | None:
    """Exact match of a unit against ``table`` after normalising its spelling.

    "mAh g⁻¹", "mAh g-1", "mAh/g" and "mAh g−1" all key to "mahg"; "F cm⁻³"
    keys to "fcm3".
    """
    text = str(unit).replace("−", "-").replace("℃", "°C").replace("º", "°")
    key = _key(text).replace("-", "").replace("'", "").replace('"', "")
    key = re.sub(r"(?<=[a-z])1(?=[a-z]|$)", "", key)   # per-unit exponents: g1 -> g
    # ``_key`` drops the degree sign, which is the only thing separating a
    # temperature axis (°C) from a C-rate axis (C) and a bare "°" (contact
    # angle) from nothing at all; put it back in front.
    if "°" in text:
        key = "°" + key
    if not key:
        return None
    for unit_key, canonical in table:
        if key == unit_key:
            return canonical
    return None


# A valid but coarse choice is sharpened when the unit is unambiguous about the
# specific sibling: the model says "current" for an A/g axis, "specific
# capacitance" for F cm-3, "specific capacity" for mAh cm-2, "diffusion
# coefficient" for a Warburg coefficient in S s^1/2.
_REFINEMENTS = {
    "current": {"current_density"},
    "specific_capacity": {"areal_capacity", "volumetric_capacity"},
    "specific_capacitance": {"areal_capacitance", "volumetric_capacitance"},
    "diffusion_coefficient": {"warburg_coefficient"},
}


def _refine_by_unit(concept: str, y_unit) -> str:
    finer = _REFINEMENTS.get(concept)
    if not finer or not y_unit:
        return concept
    by_unit = _from_unit(y_unit, _Y_UNIT_MAP)
    return by_unit if by_unit in finer else concept


def normalize_property_fom(values, y_label=None, y_unit=None) -> tuple[list[str], list[str]]:
    """Map the model's choice, else the axis label/unit, onto ``PROPERTY_FOMS``.

    Returns ``(canonical, as_stated)``. ``as_stated`` holds the model's own
    strings when it gave any, otherwise the axis label the concept was
    inferred from. Percent units are disambiguated by the label ("retention"
    vs "efficiency"); the string ``"other"`` is only produced when a label or
    unit was present but recognised by nothing.
    """
    if isinstance(values, str):
        values = [values]
    canonical: list[str] = []
    as_stated: list[str] = []
    for value in values or []:
        if not isinstance(value, str) or not value.strip():
            continue
        raw = value.strip()
        as_stated.append(raw)
        key = _key(raw)
        mapped = raw.strip().lower().replace(" ", "_").replace("-", "_")
        if mapped not in PROPERTY_FOMS:
            mapped = _Y_EXACT.get(key) or _match(key, _Y_LABEL_PHRASES) or "other"
        if mapped not in canonical:
            canonical.append(mapped)
    if canonical and canonical != ["other"]:
        return [_refine_by_unit(c, y_unit) for c in canonical], as_stated

    inferred = None
    if y_label:
        label_key = _key(y_label)
        inferred = _Y_EXACT.get(label_key) or _match(label_key, _Y_LABEL_PHRASES)
        if inferred is None and "%" in str(y_unit or "") + str(y_label):
            inferred = "capacity_retention" if "retent" in y_label.lower() else None
    if inferred is None and y_unit:
        inferred = _from_unit(y_unit, _Y_UNIT_MAP)
        if inferred is None and "%" in str(y_unit) and y_label:
            lowered = y_label.lower()
            inferred = ("coulombic_efficiency" if "effic" in lowered
                        else "capacitance_retention" if "capacitan" in lowered
                        else "capacity_retention" if "retent" in lowered or "capac" in lowered
                        else None)
    if inferred:
        if not as_stated and y_label:
            as_stated.append(str(y_label))
        return ([c for c in canonical if c != "other"] or []) + [inferred], as_stated
    if canonical or y_label or y_unit:
        return ["other"], as_stated or ([str(y_label)] if y_label else [])
    return [], []


def normalize_x_quantity(value, x_label=None, x_unit=None) -> str | None:
    """Map the model's choice, else the axis label/unit, onto ``X_QUANTITIES``."""
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, str) and value.strip():
        mapped = value.strip().lower().replace(" ", "_").replace("-", "_")
        if mapped in X_QUANTITIES and mapped != "other":
            return mapped
        value_key = _key(value)
        matched = _X_EXACT.get(value_key) or _match(value_key, _X_LABEL_PHRASES)
        if matched:
            return matched
    if x_label:
        label_key = _key(x_label)
        matched = _X_EXACT.get(label_key) or _match(label_key, _X_LABEL_PHRASES)
        if matched:
            return matched
    if x_unit:
        matched = _from_unit(x_unit, _X_UNIT_MAP)
        if matched:
            return matched
    if value or x_label or x_unit:
        return "other"
    return None


# ── How a value was obtained ──────────────────────────────────────────────

STATISTICS = ("average", "median")
_AVERAGE_RE = re.compile(r"\b(?:average[ds]?|averaged|mean|avg)\b", re.IGNORECASE)
_MEDIAN_RE = re.compile(r"\bmedian\b", re.IGNORECASE)
_AURBACH_RE = re.compile(r"\baurbach\b", re.IGNORECASE)


def statistic_of(raw, *stated) -> str | None:
    """``average`` / ``median`` as given, or as the stated wording says, else ``None``."""
    if isinstance(raw, str):
        key = raw.strip().lower()
        if key in ("mean", "avg", "averaged"):
            key = "average"
        if key in STATISTICS:
            return key
    text = " ".join(s for s in stated if isinstance(s, str))
    if _MEDIAN_RE.search(text):
        return "median"
    return "average" if _AVERAGE_RE.search(text) else None


def method_of(raw, *stated) -> str | None:
    """The stated measurement method; an Aurbach Li CE is recognised from its wording."""
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    text = " ".join(s for s in stated if isinstance(s, str))
    if _AURBACH_RE.search(text):
        return "modified Aurbach method" if re.search(r"\bmodified\b", text, re.I) else "Aurbach method"
    return None
