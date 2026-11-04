"""Small, dependency-free helpers for verified unit interpretations.

Original quantity fields are immutable. Converters and graph exporters consult
the same effective unit, and a changed original invalidates the interpretation.
"""
from __future__ import annotations

import hashlib
import json

INPUT_FIELDS = ('name', 'amount', 'concentration', 'value', 'unit', 'property_fom',
                'value_as_stated', 'quantity_as_extracted')
AUDIT_KEYS = frozenset({'unit_repair', 'unit_repairs', 'unit_repair_history', 'unit_inspection', 'unit_inspections',
                        'original_electrolyte', 'electrolyte_resolution',
                        'electrolyte_validation', 'unresolved_sample_metadata'})


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    default=str).encode()).hexdigest()


def original_input(item):
    def stable(value):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        if isinstance(value, dict):
            return {k: stable(v) for k, v in value.items()}
        if isinstance(value, list):
            return [stable(v) for v in value]
        return value
    return {k: stable(item.get(k)) for k in INPUT_FIELDS}


def valid_repair(item):
    repair = item.get('unit_repair')
    return (isinstance(repair, dict) and repair.get('status') == 'repaired'
            and repair.get('input_hash') == fingerprint(original_input(item))
            and isinstance(repair.get('effective_unit'), str))


def effective_unit(item):
    return item['unit_repair']['effective_unit'] if valid_repair(item) else item.get('unit')


def preserve_quantity(raw, value_key):
    """Save the model's input before a normalizer supplies units/defaults."""
    if not isinstance(raw, dict):
        return {'value': raw, 'unit': None}
    return raw.get('quantity_as_extracted') or {
        'value': raw.get(value_key), 'unit': raw.get('unit'),
        'unit_source': raw.get('unit_source'),
    }
