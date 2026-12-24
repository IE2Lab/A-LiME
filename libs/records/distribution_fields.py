"""Reported electrolyte quantities and protocol settings on extracted records.

Only read explicit quantity fields. Never solve a composition, apply a
condition default or interpret the sampling grid of a curve as a protocol.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from libs.figure.cell_design import DESIGN_PARSERS
from libs.figure.component_names import parse_c_rate, parse_quantity
from libs.figure.property_units import normalize_property_unit
from libs.records.subjects import is_standalone
from libs.unit.units import classify_unit, on_basis

# Category and unit kind determine the panel. In particular, additive
# concentration and conducting salt concentration have different populations.
_RECIPE = {
    "solvents": {
        "volume_ratio": ("volume_ratio", "v:v"),
        "mass_ratio": ("weight_ratio", "w:w"),
        "mole_ratio": ("mole_ratio", "mol:mol"),
        "volume_fraction": ("solvent_vol_pct", "vol%"),
        "mass_fraction": ("solvent_wt_pct", "wt%"),
        "mole_fraction": ("solvent_mol_pct", "mol%"),
    },
    "salts": {
        "molarity": ("molarity", "M"),
        "molality": ("molality", "m"),
        "mass_fraction": ("salt_wt_pct", "wt%"),
        "mole_fraction": ("salt_mol_pct", "mol%"),
        "mass_concentration": ("salt_mass_concentration", "g/L"),
    },
    "additives": {
        "mass_fraction": ("additive_wt_pct", "wt%"),
        "volume_fraction": ("additive_vol_pct", "vol%"),
        "mole_fraction": ("additive_mol_pct", "mol%"),
        "molarity": ("additive_molarity", "M"),
        "molality": ("additive_molality", "m"),
        "mass_concentration": ("additive_mass_concentration", "g/L"),
        "mass": ("additive_mass", "g"),
        "volume": ("additive_volume", "mL"),
        "amount": ("additive_moles", "mol"),
        "ppm": ("additive_ppm", "ppm"),
    },
    "fillers": {"mass_fraction": ("filler_wt_pct", "wt%"), "mass": ("filler_mass", "g")},
}

_CONDITIONS = {
    "temperature": {"°C": "temperature"},
    "current_density": {"mA/cm2": "areal_current_density", "mA/g": "gravimetric_current_density"},
    "C_rate": {"C": "c_rate"},
    "n_p_ratio": {"": "n_p_ratio"},
    "pressure": {"kPa": "pressure"},
    "voltage_range": {"low": "lower_cutoff_voltage", "high": "upper_cutoff_voltage"},
    "cycle_number": {"cycles": "cycle_number"},
    "anode_thickness": {"µm": "anode_thickness"},
    "cathode_loading": {"mg/cm2": "cathode_mass_loading", "mAh/cm2": "cathode_capacity_loading"},
    "electrolyte_amount": {"µL": "electrolyte_volume", "g": "electrolyte_mass",
                           "g/Ah": "electrolyte_mass_per_capacity", "µL/mAh": "electrolyte_volume_per_capacity",
                           "µL/cm2": "electrolyte_volume_per_area", "µL/mg": "electrolyte_volume_per_mass"},
}
RECIPE_UNITS = dict(pair for fields in _RECIPE.values() for pair in fields.values())
CONDITION_UNITS = {prop: "V" if key == "voltage_range" else unit
                   for key, fields in _CONDITIONS.items() for unit, prop in fields.items()}
RECIPE_ALIASES = {"additive_amount": tuple(p for p, _ in _RECIPE["additives"].values()),
                  "mass_ratio": ("weight_ratio",), "molar_ratio": ("mole_ratio",)}
CONDITION_ALIASES = {key.lower(): tuple(fields.values()) for key, fields in _CONDITIONS.items()}
TITLES = {"volume_ratio": "Solvent volume ratio", "weight_ratio": "Solvent weight ratio",
          "mole_ratio": "Solvent mole ratio", "molarity": "Salt molarity", "molality": "Salt molality",
          "c_rate": "C-rate", "n_p_ratio": "N/P ratio", "cycle_number": "Reported cycle number",
          "additive_ppm": "Additive concentration"}
for _prop in RECIPE_UNITS:
    if _prop.endswith("_pct"):
        _role, _basis, _ = _prop.split("_")
        TITLES[_prop] = _role.capitalize() + {"wt": " mass fraction", "vol": " volume fraction",
                                             "mol": " mole fraction"}[_basis]


@dataclass(frozen=True)
class Reading:
    prop: str
    value: float | None
    path: str
    raw: object
    unit: str | None
    component: str = ""
    reason: str = ""
    source: str = ""


def _mapping(obj):
    return obj if isinstance(obj, dict) else {}


def can_inherit_cell(row):
    """Legacy free-text subjects lack the type needed to attach a shared cell."""
    return (not row.get("subject") or isinstance(row["subject"], dict)) and not is_standalone(row)


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _unreported(item):
    for field in ("source", "value_origin", "unit_source", "unit_origin", "component_source", "amount_source",
                  "value_source", "concentration_source"):
        marker = str(item.get(field, "")).lower()
        if re.search(r"default|infer|assum|estimat|calculat|deriv|imput|salt_sum_matches_total|molecule_counts", marker):
            return True
    return item.get("reported") is False or bool(item.get("inferred") or item.get("is_default")
                                                 or item.get("assumed") or item.get("derived"))


def ingredients(row, block, category):
    """Use shared ingredients only when allowed by the extraction schema."""
    items = _mapping(row.get("electrolyte")).get(category)
    if items or row.get("electrolyte_is_complete") or not can_inherit_cell(row):
        return items or [], "electrolyte"
    shared = _mapping(_mapping(block.get("shared")).get("electrolyte"))
    if shared.get(category):
        return shared[category], "shared.electrolyte"
    legacy = _mapping(_mapping(block.get("metadata")).get("electrolyte_details"))
    return legacy.get(category) or [], "metadata.electrolyte_details"


def _recipe_reason(item, spec, amount, count):
    original = _mapping(item.get("quantity_as_extracted"))
    if _unreported(item) or _unreported(original):
        return "inferred or default quantity"
    if original:
        before = original.get("value")
        if before is None:
            return "missing original amount"
        if re.match(r"^\s*[<>≤≥]", str(before)):
            return "inequality"
        if not original.get("unit") and item.get("unit_origin") != "basis_evidence":
            # parse_quantity itself assigns v:v to a bare '1:2' string.
            if not isinstance(before, str) or not re.search("[a-zA-Z%]", before) or _number(before) is not None:
                return "missing original unit"
    if spec and spec.kind in {"volume_ratio", "mass_ratio", "mole_ratio"} and count < 2:
        return "no solvent mixture"
    if _mapping(item.get("unit_inspection")).get("status") == "unresolved":
        return "unresolved unit"
    if amount is None or amount < 0:
        return "invalid amount"
    return ""


def recipe_readings(row, block, selected):
    for category, mapping in _RECIPE.items():
        if not any(prop in selected for prop, _ in mapping.values()):
            continue
        items, prefix = ingredients(row, block, category)
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            raw = item.get("concentration" if category == "salts" else "amount")
            if raw is None:
                raw = item.get("amount" if category == "salts" else "concentration")
            if raw is None:
                continue
            unit = item.get("unit")
            extracted = (raw, unit)
            if isinstance(raw, str) and _number(raw) is None and not re.search(r"[:<>≤≥]", raw):
                raw, unit = parse_quantity(raw, unit)
            spec = on_basis(classify_unit(unit), item.get("basis"))
            kind = "ppm" if unit == "ppm" else spec.kind if spec else None
            path = f"{prefix}.{category}[{i}]"
            name = item.get("name") or ""
            if kind not in mapping:
                if kind in (None, "percent"):
                    yield Reading(category, None, path, raw, unit, name, "missing or ambiguous recipe unit")
                continue
            prop, target = mapping[kind]
            if prop not in selected:
                continue
            amount = _number(raw)
            reason = _recipe_reason(item, spec, amount, len(items))
            if row.get("sample_metadata_status") == "unresolved":
                reason = "unresolved sample"
            scale = spec.scale if spec else 1
            if target.endswith("%"):
                scale *= 100
            value = None if reason else amount * scale
            if value is not None and (not math.isfinite(value) or (target.endswith("%") and value > 100)):
                reason = "invalid amount"
            source = item.get("unit_origin") or item.get("source") or item.get("component_source") or ""
            yield Reading(prop, value, path, *extracted, name, reason, source)


def _convert(key, value, unit):
    """Return the unit and value without crossing between measurement bases."""
    n = _number(value)
    if key == "C_rate" and unit in (None, "", "C", "C-rate"):
        if n is None and re.fullmatch(r"(?:C/\d+(?:\.\d+)?|\d+(?:/\d+|\.\d+)?C)", str(value)):
            try:
                n = _number((parse_c_rate(value) or {}).get("value"))
            except ZeroDivisionError:
                return None
        return ("C", n) if n is not None and n >= 0 else None
    if n is None:
        return None
    if key == "cycle_number":
        return ("cycles", n) if n.is_integer() and n > 0 else None
    if key in DESIGN_PARSERS:
        if key == "n_p_ratio":
            return ("", n) if unit in (None, "", "1", "-", "dimensionless") and n > 0 else None
        if not unit or n < 0:
            return None
        parsed = DESIGN_PARSERS[key]({"value": n, "unit": unit})
        return (parsed["unit"], parsed["value"]) if parsed else None
    u = normalize_property_unit(unit)
    if key == "temperature":
        c = {"°C": n, "K": n - 273.15, "°F": (n - 32) * 5 / 9}.get(u)
        return ("°C", round(c, 10)) if c is not None and c >= -273.15 else None
    if key == "pressure":
        factor = {"Pa": 0.001, "kPa": 1, "MPa": 1000, "bar": 100, "hPa": 0.1}.get(u)
        return ("kPa", n * factor) if factor and n >= 0 else None
    if key == "current_density":
        for target, factors in (("mA/cm2", {"mA/cm2": 1, "A/cm2": 1000, "µA/cm2": 0.001}),
                                ("mA/g", {"mA/g": 1, "A/g": 1000, "µA/mg": 1})):
            if u in factors:
                return target, n * factors[u]
    return None


def _settings(row, block, key):
    """Row and measurement fields can be copies. Shared fields are fallbacks."""
    section = "cell_design" if key in DESIGN_PARSERS else "conditions"

    def setting(obj):
        fields = _mapping(obj.get(section))
        return fields.get(key, fields.get(key.lower()))

    if key == "cycle_number":
        if row.get(key) is not None:
            yield key, row[key]
        for field in ("measurements", "data_points"):
            for i, point in enumerate(row.get(field) or []):
                if isinstance(point, dict) and point.get(key) is not None:
                    yield f"{field}[{i}].{key}", point[key]
        return
    own = setting(row)
    if own is not None:
        yield f"{section}.{key}", own
    elif section == "conditions" or can_inherit_cell(row):
        shared = setting(_mapping(block.get("shared")))
        if shared is not None:
            yield f"shared.{section}.{key}", shared
    for i, m in enumerate(row.get("measurements") or []):
        specific = setting(_mapping(m))
        if specific is not None:
            yield f"measurements[{i}].{section}.{key}", specific


def condition_readings(row, block, selected):
    seen = set()
    for key, mapping in _CONDITIONS.items():
        if not selected.intersection(mapping.values()):
            continue
        for path, obj in _settings(row, block, key):
            field = _mapping(obj)
            unit = field.get("unit")
            raw = field.get("value") if field else obj
            if raw is None:
                continue
            if _unreported(field):
                yield Reading(key, None, path, raw, unit, reason="inferred or default setting")
                continue
            parts = raw if isinstance(raw, list) else [raw]
            if key == "voltage_range":
                u = normalize_property_unit(unit)
                if len(parts) != 2 or u not in ("V", "mV") or any(_number(p) is None for p in parts):
                    yield Reading(key, None, path, raw, unit, reason="incomplete voltage range")
                    continue
                parts = sorted(parts, key=float)
            for i, part in enumerate(parts):
                if key == "voltage_range":
                    result = ("high" if i else "low", float(part) / (1000 if u == "mV" else 1))
                else:
                    result = _convert(key, part, unit)
                if not result or result[0] not in mapping or _number(result[1]) is None:
                    yield Reading(key, None, path, part, unit, reason="invalid setting or incompatible unit")
                    continue
                prop, value = mapping[result[0]], result[1]
                if prop in selected and (prop, value) not in seen:
                    seen.add((prop, value))
                    yield Reading(prop, value, path, part, unit, source=field.get("source") or "")
