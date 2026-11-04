"""Structured unit diagnostics; no solver, alias table, or model duplication."""
from __future__ import annotations

from libs.figure.component_names import parse_quantity
from libs.figure.property_units import CANONICAL_UNITS, canonical_measurement
from libs.unit.units import classify_unit
from libs.unit.repair_state import effective_unit, valid_repair


def inspect_quantity(item, category=None):
    if valid_repair(item):
        return []
    raw = item.get('quantity_as_extracted') or {}
    unit = raw.get('unit', item.get('unit'))
    value = item.get('concentration' if category == 'salts' else 'amount') if category else item.get('value')
    if category and value is None:
        value = item.get('amount' if category == 'salts' else 'concentration')
    if value is None:
        return ['missing_amount'] if category != 'solvents' else []
    # An explicit unit in a value string is evidence of extraction, even if
    # the separate unit field is absent. A bare ratio parser default is not.
    raw_value = raw.get('value', value)
    parsed_unit = parse_quantity(raw_value, unit)[1]
    if not unit and isinstance(raw_value, str) and ':' not in raw_value:
        unit = parsed_unit
    if category:
        spec = classify_unit(unit)
        if not unit:
            return [{'salts': 'assumed_molarity', 'solvents': 'assumed_ratio_basis'}.get(category, 'missing_unit')]
        if spec is None:
            return ['unknown_unit']
        if spec.kind == 'percent':
            return ['ambiguous_percentage_basis']
        if raw.get('unit_source') in {'default', 'inferred'} or item.get('unit_source') in {'default', 'inferred'}:
            return ['inferred_unit']
        return []
    prop = item.get('property_fom')
    if prop not in CANONICAL_UNITS:
        return ['unsupported_property']
    if not unit and CANONICAL_UNITS[prop] != '':
        return ['missing_unit']
    if canonical_measurement(prop, item.get('value'), effective_unit(item))[0] is None:
        return ['unsupported_unit']
    return []


REPAIRABLE = frozenset({'missing_unit', 'unknown_unit', 'unsupported_unit',
                      'assumed_molarity', 'assumed_ratio_basis', 'ambiguous_percentage_basis',
                      'inferred_unit', 'source_unit_conflict'})
