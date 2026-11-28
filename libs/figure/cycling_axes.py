"""Physical units and axis evidence used by the cycling digitizer and benchmark."""

import re
import unicodedata

CAPACITY_PROPERTIES = frozenset({"capacity", "specific_capacity", "charge_capacity", "discharge_capacity",
                                 "areal_capacity", "volumetric_capacity"})


def unit_key(unit):
    text = unicodedata.normalize("NFKC", str(unit or "")).lower()
    compact = re.sub(r"[\s·∙⋅*^()\[\]]", "", text).replace("−", "-").replace("–", "-")
    return "%" if compact in {"percent", "percentage", "pct"} else compact


def capacity_unit(unit):
    """Return the basis and multiplier to mAh on that basis."""
    match = re.fullmatch(r"(mah|ah)(.*)", unit_key(unit))
    if not match:
        return None
    suffix = match[2]
    bases = {"": "absolute", "/g": "mass", "g-1": "mass", "/kg": "mass", "kg-1": "mass",
             "/cm2": "area", "cm-2": "area", "/cm3": "volume", "cm-3": "volume"}
    if suffix not in bases:
        return None
    factor = 1000 if match[1] == "ah" else 1
    return bases[suffix], factor / (1000 if "kg" in suffix else 1)


def printed_unit(unit, label):
    if unit:
        return str(unit)
    text = unicodedata.normalize("NFKC", str(label or ""))
    if "%" in text:
        return "%"
    for candidate in re.findall(r"[(\[]([^()\[\]]+)[)\]]", text) + re.findall(r"\s/\s*(.+)$", text):
        if capacity_unit(candidate) or unit_key(candidate) in {"v", "mv", "ma", "a", "wh/kg"}:
            return candidate.strip()
    return None


def compatible_axis(family, label, unit):
    text = str(label or "").lower()
    if re.search(r"voltage|potential|capacitance|energy efficiency|voltaic efficiency", text):
        return False
    key = unit_key(unit)
    if key in {"v", "mv", "ma", "a", "w", "wh", "ma/g", "mag-1", "wh/kg", "whkg-1"}:
        return False
    if family == "capacity":
        return key != "%" and "efficien" not in text and "retention" not in text
    if family in {"retention", "efficiency"}:
        if family == "efficiency" and ("retention" in text or ("capacity" in text and "efficien" not in text)):
            return False
        if family == "retention" and "efficien" in text:
            return False
        return capacity_unit(unit) is None
    return True


def capacity_description(label, unit, legend=""):
    """Use a specific legend's direction before a shared axis title."""
    direction = None
    for evidence in (legend, label):
        words = set(re.findall(r"discharge|(?<!dis)charge", str(evidence or "").lower()))
        if len(words) == 1:
            direction = words.pop()
            break
    physical_unit = capacity_unit(unit)
    basis = physical_unit[0] if physical_unit else None
    if not basis:
        for word, kind in (("specific", "mass"), ("areal", "area"), ("volumetric", "volume")):
            if word in str(label or "").lower():
                basis = kind
                break
    prop = (direction + "_capacity" if direction else
            {"area": "areal_capacity", "volume": "volumetric_capacity", "mass": "specific_capacity"}.get(basis, "capacity"))
    return {"capacity_direction": direction, "capacity_basis": basis, "property": prop}


def attribute_capacity(result):
    for series in result.get("series", []):
        foms = series.get("property_fom") or []
        if len(foms) != 1 or foms[0] not in CAPACITY_PROPERTIES:
            continue
        panel = result.get("panels", {}).get(series.get("panel"), {})
        prefix = "y2" if series.get("y_axis") == "right" else "y"
        label = panel.get(prefix + "_label")
        unit = printed_unit(panel.get(prefix + "_unit"), label)
        if not compatible_axis("capacity", label, unit):
            continue
        fields = capacity_description(label, unit, series.get("label"))
        if label or unit:
            series.setdefault("property_fom_as_reported", list(foms))
            series["property_fom"] = [fields.pop("property")]
            series.update(fields, y_unit=unit)
