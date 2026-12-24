"""The cycle a retention or efficiency was read at, as a number.

"70.8% retention after 500 cycles" and a "78.9% 200th" printed beside a curve
are only comparable once the cycle count is a field of its own:
``cycle_number`` on the measurement (or on the printed point of a figure). It
comes from the model when it gave one, otherwise from the wording it copied.
Two different counts in the same wording are ambiguous and give ``None``.
"""

from __future__ import annotations

import re

RETENTION_PROPERTIES = frozenset({"capacity_retention", "capacitance_retention"})
CYCLING_PROPERTIES = RETENTION_PROPERTIES | {
    "coulombic_efficiency", "capacity", "specific_capacity", "discharge_capacity",
    "charge_capacity", "areal_capacity"}

_N = r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)"
_COUNT_RE = re.compile(_N + r"\s*(?:st|nd|rd|th)?[\s-]*(?:(?:charge|discharge|stable|full|continuous)[\s/-]*)*cycles?\b",
                       re.IGNORECASE)
_OF_CYCLE_RE = re.compile(r"\bcycles?\s*(?:no\.?|number|#)?\s*(\d+)\b(?![.,]?\d|\s*[%°A-Za-z])", re.IGNORECASE)
_ORDINAL_RE = re.compile(_N + r"\s*(?:st|nd|rd|th)\b", re.IGNORECASE)

# "from 100 to 500 cycles", "the 5th and 500th cycles": two counts, so neither.
_SEVERAL_RE = re.compile(r"\d\s*(?:st|nd|rd|th)?\s*(?:-|–|—|,|/|\bto\b|\band\b|\bor\b)\s*\d+\s*(?:st|nd|rd|th)?[\s-]*cycles?\b",
                         re.IGNORECASE)


def _positive_int(value) -> int | None:
    if isinstance(value, str):
        value = value.replace(",", "").strip()
        value = int(value) if value.isdigit() else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if value > 0 and float(value).is_integer() else None


def parse_cycle_number(text, *, ordinal: bool = False) -> int | None:
    """The one cycle count ``text`` states; ``ordinal`` also reads a bare "200th"."""
    if not isinstance(text, str) or _SEVERAL_RE.search(re.sub(r"(?<=\d),(?=\d{3})", "", text)):
        return None
    found = {_positive_int(m.group(1)) for m in _COUNT_RE.finditer(text)}
    found |= {_positive_int(m.group(1)) for m in _OF_CYCLE_RE.finditer(text)}
    if ordinal and not found:
        found = {_positive_int(m.group(1)) for m in _ORDINAL_RE.finditer(text)}
    found.discard(None)
    return found.pop() if len(found) == 1 else None


def measurement_cycle_number(measurement: dict, statement=None) -> int | None:
    """The cycle count of one measurement record.

    The wording of the value itself is read first. The whole sentence is a
    fallback for a retention only: in "129.9 mAh/g ... 70.8% retention after
    500 cycles" the 500 does not belong to the initial capacity.
    """
    stated = _positive_int(measurement.get("cycle_number"))
    if stated is not None:
        return stated
    prop = measurement.get("property_fom")
    if prop not in CYCLING_PROPERTIES:
        return None
    for field in ("value_as_stated", "property_as_stated"):
        number = parse_cycle_number(measurement.get(field), ordinal=True)
        if number is not None:
            return number
    if prop in RETENTION_PROPERTIES or measurement.get("qualifier") == "after_cycling":
        return parse_cycle_number(statement)
    return None


def annotate_cycle_numbers(extracted: dict) -> int:
    """Set ``cycle_number`` wherever a paper's records state one; return how many were added."""
    added = 0
    for entry in (extracted.get("graph_digitization") or {}).values():
        for series in (entry.get("series") or [] if isinstance(entry, dict) else []):
            if not (isinstance(series, dict) and series.get("annotation")):
                continue
            foms = series.get("property_fom") or []
            foms = foms if isinstance(foms, list) else [foms]
            for point in series.get("data_points") or []:
                if len(foms) != 1 or not isinstance(point, dict) or point.get("cycle_number") is not None:
                    continue
                number = measurement_cycle_number({
                    "property_fom": foms[0], "property_as_stated": series.get("y_label"),
                    "value_as_stated": point.get("value_as_stated")})
                if number is not None:
                    point["cycle_number"] = number
                    added += 1
    text = extracted.get("text_measurements")
    for record_set in [*(extracted.get("table_extraction") or []), text]:
        for row in (record_set.get("rows") or [] if isinstance(record_set, dict) else []):
            for measurement in (row.get("measurements") or [] if isinstance(row, dict) else []):
                if not isinstance(measurement, dict) or measurement.get("cycle_number") is not None:
                    continue
                number = measurement_cycle_number(measurement, row.get("statement"))
                if number is not None:
                    measurement["cycle_number"] = number
                    added += 1
    return added


__all__ = ["CYCLING_PROPERTIES", "RETENTION_PROPERTIES", "annotate_cycle_numbers",
           "measurement_cycle_number", "parse_cycle_number"]
