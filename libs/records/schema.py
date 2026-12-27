"""The measurement-record schema shared by the table and text extractors.

A record is one typed subject plus its reported values. A subject can be a
chemical substance, electrolyte formulation, cell, material or unknown entity.
Legacy records without a subject retain their cell interpretation. Tables and
in-text statements produce records; categorical figures also expose this view
through ``libs.records.figures``. Numeric curves retain the per-series schema
in ``libs.figure.vlm_digitizer``.

The cell description is deliberately the *same* structure the figure path
uses, normalised by the *same* functions. That is what lets
``libs.kg.ontology.cell_hash`` give a table row and a digitized curve
describing the same electrolyte one identity, so the knowledge graph merges
them rather than recording two unrelated cells.

Pure substances carry names, aliases and CAS identifiers without a fabricated
cell or recipe. Unstated conditions remain unknown for these subjects.
Each record carries, per measurement:

* ``property_fom`` from the controlled vocabulary, with the wording as
  printed in ``property_as_stated``;
* ``value`` and ``unit`` exactly as reported, and ``canonical_value`` /
  ``canonical_unit`` converted into the one unit that property is normally
  reported in, so mS/cm and S/cm become comparable;
* ``cycle_number`` for a value read at a stated cycle ("after 500 cycles");
* ``qualifier`` for a value that is a bound or a baseline rather than the
  headline number;
* ``statistic`` (``average`` or ``median``) for a value aggregated over
  cycles or cells, and ``method`` for how it was measured (e.g. ``modified
  Aurbach method``), each present only when stated;
* ``warnings`` from the plausibility check.

And, per row, ``cited_reference`` / ``is_this_work``: a review's comparison
table reports other groups' results, and attributing them to the review
would be wrong.
"""

from __future__ import annotations

import logging
import os
import re
from copy import deepcopy
from typing import Any

from libs.figure.cell_design import (
    apply_condition_defaults, empty_cell_design, normalize_cell_design, resolve_cell_design,
)
from libs.figure.component_names import (
    normalize_chemistry, normalize_component, parse_quantity, parse_scientific,
    reconcile_chemistry_with_anode,
)
from libs.figure.property_names import method_of, normalize_property_fom, statistic_of
from libs.figure.property_units import canonical_measurement, normalize_property_unit
# Reaching into the digitizer's own normalisers is deliberate, not a
# shortcut: a table row and a figure series must be normalised by the *same*
# code or ``cell_hash`` will not give them the same identity, and the two
# sources will never merge. Keep this import if these move or are renamed.
from libs.figure.vlm_digitizer import (
    ELECTROLYTE_CATEGORIES, _apply_single_solvent_rule, _clean_value,
    _normalize_components, _normalize_conditions, _normalize_electrolyte,
    _resolve_against_shared, empty_components, empty_conditions, empty_electrolyte,
)
from libs.records.cycles import measurement_cycle_number
from libs.records.validate import validate_measurement
from libs.records.subjects import is_standalone, normalize_subject

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 4
QUALIFIERS = ("initial", "maximum", "minimum", "after_cycling")
_BOUND_RE = re.compile(r"^\s*([<>≤≥⩽⩾])")
_CITATION_RE = re.compile(r"\[\s*\d+[a-z]?(?:\s*[,–-]\s*\d+[a-z]?)*\s*\]")


def _as_number(value):
    """A JSON number, or a number parsed out of whatever string arrived."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return None
    scientific = parse_scientific(value)
    if scientific is not None:
        return scientific[0]
    parsed, _unit = parse_quantity(value)
    return parsed if isinstance(parsed, float) else None


def _citation_text(raw) -> str | None:
    """A citation marker as a plain string: ``"21"``, ``"[104]"``, else ``None``."""
    value = _clean_value(raw)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(int(value))
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def _qualifier(raw, value_as_stated) -> str | None:
    """The stated qualifier, or one implied by a ``>``/``<`` bound."""
    if isinstance(raw, str) and raw.strip().lower() in QUALIFIERS:
        return raw.strip().lower()
    bound = _BOUND_RE.match(str(value_as_stated or ""))
    if bound:
        return "minimum" if bound.group(1) in "≥⩾>" else "maximum"
    return None


def _record_conditions(raw):
    conditions = _normalize_conditions(raw)
    if isinstance(raw, dict) and "pressure" in raw:
        pressure = raw["pressure"]
        value, unit = (parse_quantity(pressure.get("value"), pressure.get("unit"))
                       if isinstance(pressure, dict) else parse_quantity(pressure))
        conditions["pressure"] = {"value": value, "unit": unit} if value is not None else None
        if conditions["pressure"] and isinstance(pressure, dict) and pressure.get("source"):
            conditions["pressure"]["source"] = pressure["source"]
    return conditions


def normalize_measurement(raw, row_conditions=None) -> dict | None:
    """One measured value -> property, number, reported unit, canonical unit.

    Returns ``None`` when no number could be recovered, which is how a "—"
    or a prose cell is dropped. Conditions default to the row's.
    """
    if not isinstance(raw, dict):
        return None
    value = _as_number(_clean_value(raw.get("value")))
    as_stated = _clean_value(raw.get("value_as_stated"))
    unit = normalize_property_unit(_clean_value(raw.get("unit")))
    value_warnings: list[str] = []
    if value is None:
        # Some models leave the number only in the as-stated text.
        value = _as_number(as_stated)
    else:
        value, arithmetic_warning = _verify_against_stated(value, as_stated, unit)
        if arithmetic_warning:
            value_warnings.append(arithmetic_warning)
    if value is None:
        return None

    stated_property = _clean_value(raw.get("property_as_stated"))
    fom, fom_as_stated = normalize_property_fom(
        raw.get("property_fom"), stated_property, unit
    )
    property_fom = fom[0] if fom else "other"
    canonical_value, canonical_unit = canonical_measurement(property_fom, value, unit)

    conditions = _record_conditions(raw.get("conditions"))
    for key, condition in (row_conditions or {}).items():
        if conditions.get(key) is None and condition is not None:
            conditions[key] = condition

    measurement = {
        "property_fom": property_fom,
        "property_as_stated": stated_property or (fom_as_stated[0] if fom_as_stated else None),
        "value": value,
        "unit": unit,
        "canonical_value": canonical_value,
        "canonical_unit": canonical_unit,
        "value_as_stated": as_stated,
        "qualifier": _qualifier(raw.get("qualifier"), as_stated),
        # A value can carry its own citation even when the row does not: in a
        # comparison table each cell may be taken from a different paper.
        "cited_reference": _citation_text(raw.get("cited_reference")),
        "conditions": conditions,
    }
    cycle_number = measurement_cycle_number({**measurement, "cycle_number": raw.get("cycle_number")})
    if cycle_number is not None:
        measurement["cycle_number"] = cycle_number
    measurement["warnings"] = value_warnings + validate_measurement(measurement)
    if (os.getenv('A_LIME_UNIT_REPAIR', 'off') != 'off' and not raw.get('unit_repair')) or raw.get('quantity_as_extracted'):
        from libs.unit.repair_state import preserve_quantity
        measurement['quantity_as_extracted'] = preserve_quantity(raw, 'value')
    if raw.get('unit_repair'):
        from libs.unit.repair_state import valid_repair, effective_unit
        measurement['unit_repair'] = deepcopy(raw['unit_repair'])
        if valid_repair(measurement):
            effective = {**measurement, 'unit': effective_unit(measurement)}
            measurement['canonical_value'], measurement['canonical_unit'] = canonical_measurement(
                property_fom, value, effective['unit'])
            effective.update(canonical_value=measurement['canonical_value'], canonical_unit=measurement['canonical_unit'])
            measurement['warnings'] = value_warnings + validate_measurement(effective)
    for key in ("value_origin", "origin_evidence", "unit_source", "unit_inspection"):
        if raw.get(key) is not None:
            measurement[key] = deepcopy(raw[key])
    method = method_of(raw.get("method"), stated_property)
    if method:
        measurement["method"] = method
    statistic = statistic_of(raw.get("statistic"), stated_property)
    if statistic:
        measurement["statistic"] = statistic
    if property_fom == "solubility":
        # What dissolved, and whether the amount is per solvent or per
        # solution: libs.unit.solubility needs both for the mole fraction.
        solute = _clean_value(raw.get("solute"))
        measurement["solute"] = solute.strip() if isinstance(solute, str) and solute.strip() else None
        basis = _clean_value(raw.get("basis"))
        basis = basis.strip().lower() if isinstance(basis, str) else None
        measurement["basis"] = basis if basis in ("solvent", "solution") else None
        for key in ("observation", "panel"):
            if isinstance(raw.get(key), str) and raw[key].strip():
                measurement[key] = raw[key].strip()
    return measurement


_PLAIN_VALUE_WITH_UNIT_RE = re.compile(
    r"^\s*[<>≈~∼≥≤]?\s*(\d+(?:\.\d+)?)\s*((?:[A-Za-zµμΩ%°][^\s,;)]*\s*){1,3})$")


def _verify_against_stated(value: float, as_stated, unit: str | None = None
                           ) -> tuple[float, str | None]:
    """Trust the printed cell over the model's arithmetic when they disagree.

    ``value_as_stated`` is copied from the table or sentence verbatim;
    ``value`` is the model's own conversion of it, and models do slip an
    exponent ("7.2 × 10⁻⁵" reported as 7.2e-06) or convert a prefix without
    changing the unit ("0.053 mS cm−1" reported as 5.3e-05 mS/cm). When the
    stated text carries its own exponent it is complete, ``parse_scientific``
    reads it exactly, and it wins. So does a plain number printed with its
    unit, when that unit is the one reported. A bare number ("2.1" under a
    "×10⁻⁴" header) is left to the model, because the header multiplier is
    not in the cell.
    """
    if not isinstance(as_stated, str):
        return value, None
    scientific = parse_scientific(as_stated)
    if scientific is None:
        plain = _PLAIN_VALUE_WITH_UNIT_RE.match(as_stated)
        if not (plain and unit and normalize_property_unit(plain.group(2).strip()) == unit):
            return value, None
        scientific = (float(plain.group(1)), unit)
    stated_value = scientific[0]
    if stated_value == 0 or value == 0:
        return value, None
    if abs(value - stated_value) <= 1e-9 * max(abs(value), abs(stated_value)) \
            or abs(value / stated_value - 1) < 0.02:
        return value, None
    return stated_value, (
        f"value {value:g} did not match the cell as printed ({as_stated!r} = "
        f"{stated_value:g}); the printed value was used."
    )


def empty_block() -> dict[str, Any]:
    return {
        "battery_chemistry": [], "battery_chemistry_as_stated": [],
        "cell_components": empty_components(), "electrolyte": empty_electrolyte(),
        "conditions": empty_conditions(), "cell_design": empty_cell_design(),
    }


def normalize_block(raw) -> dict[str, Any]:
    """The cell description of one row, or of the shared block."""
    raw = raw if isinstance(raw, dict) else {}
    chemistry, chemistry_as_stated = normalize_chemistry(raw.get("battery_chemistry"))
    block = {
        "battery_chemistry": chemistry,
        "battery_chemistry_as_stated": chemistry_as_stated,
        "cell_components": _normalize_components(raw.get("cell_components")),
        "electrolyte": _normalize_electrolyte(raw.get("electrolyte")),
        "conditions": _record_conditions(raw.get("conditions")),
        "cell_design": normalize_cell_design(raw.get("cell_design")),
    }
    _apply_single_solvent_rule(block["electrolyte"])
    return block


def _describes_a_cell(block: dict) -> bool:
    """True if anything in the block actually identifies a material."""
    if block.get("battery_chemistry"):
        return True
    components = block.get("cell_components") or {}
    if any(components.get(key) for key in components):
        return True
    electrolyte = block.get("electrolyte") or {}
    return any(electrolyte.get(category) for category in electrolyte)


def _ensure_cell_identity(row: dict) -> bool:
    """Fall back to the row's own label as its material. Returns whether it did.

    A model sometimes returns a row as a bare label plus numbers, leaving the
    cell description empty — common for a table of physicochemical properties
    whose rows *are* the substances. Every such row would then hash to the
    same ``alime:Cell`` and five unrelated solvents would merge into one
    meaningless node. Treating the label as an unidentified material keeps
    them apart and is the truthful reading: the row is about a thing with
    that name.
    """
    if _describes_a_cell(row):
        return False
    component = normalize_component(row.get("label"))
    if component is None:
        return False
    row["cell_components"]["other"] = [component]
    return True


def _citation(raw_row) -> tuple[str | None, bool | None]:
    """``(cited_reference, is_this_work)`` for one row.

    A row of a review's comparison table reports another group's result. When
    a model gives a citation but forgets the flag (or the reverse), the two
    are reconciled here instead of being left contradicting each other.
    """
    cited = _clean_value(raw_row.get("cited_reference"))
    cited = cited.strip() if isinstance(cited, str) and cited.strip() else None
    is_this_work = raw_row.get("is_this_work")
    if not isinstance(is_this_work, bool):
        is_this_work = None
    if cited and is_this_work is not False:
        is_this_work = False
    if is_this_work is False and not cited:
        # Flagged as someone else's work without saying whose: look for a
        # bracketed citation in the row's own text.
        haystack = f"{raw_row.get('label') or ''} {raw_row.get('statement') or ''}"
        match = _CITATION_RE.search(haystack)
        cited = match.group(0) if match else None
    return cited, is_this_work


def normalize_records(parsed: dict, provenance: dict, method: str,
                      model: str | None = None) -> dict[str, Any]:
    """Coerce a raw model response into the measurement-record schema.

    Rows inherit from ``shared`` exactly as figure series do, so a row naming
    only its filler still carries the polymer host and salt that the table
    header or caption established once.
    """
    parsed = parsed if isinstance(parsed, dict) else {}
    shared = normalize_block(parsed.get("shared"))
    corrections = reconcile_chemistry_with_anode(shared)

    rows_out = []
    for index, raw in enumerate(parsed.get("rows") or []):
        if not isinstance(raw, dict):
            continue
        label = _clean_value(raw.get("label"))
        label = label.strip() if isinstance(label, str) else ""
        subject = normalize_subject(raw.get("subject"), label)
        standalone = is_standalone({"subject": subject})
        row = empty_block() if standalone else normalize_block(raw)
        row["subject"] = subject
        row["label"] = label or subject["name"]
        row["row_index"] = index
        if standalone:
            # Shared cell recipes and electrode metadata never apply to a
            # pure compound. Only explicitly shared measurement conditions do.
            row["conditions"] = _record_conditions(raw.get("conditions"))
            for key, value in shared["conditions"].items():
                if row["conditions"].get(key) is None and value is not None:
                    row["conditions"][key] = deepcopy(value)
            row["inherited"] = []
            row["cell_from_label"] = False
        else:
            row["inherited"] = _resolve_against_shared(row, shared)
            corrections += reconcile_chemistry_with_anode(row)
            row["cell_from_label"] = _ensure_cell_identity(row)
            if row["conditions"].get("pressure") is None and shared["conditions"].get("pressure") is not None:
                row["conditions"]["pressure"] = deepcopy(shared["conditions"]["pressure"])
        cited, is_this_work = _citation(raw)
        row["cited_reference"] = cited
        row["is_this_work"] = is_this_work
        statement = _clean_value(raw.get("statement"))
        if isinstance(statement, str) and statement.strip():
            row["statement"] = statement.strip()

        measurements = [
            m for m in (normalize_measurement(item, row["conditions"])
                        for item in raw.get("measurements") or [])
            if m is not None
        ]
        if not measurements:
            continue                   # a row with no readable number is not a record
        for measurement in measurements:
            measurement["warnings"].extend(subject.get("warnings") or [])
            if standalone and measurement["unit"] is None and measurement["canonical_unit"] == "°C":
                # A temperature-valued property can be printed in K or °F.
                # The legacy unit helper assumes °C; standalone substances
                # must not turn an unstated unit into a reported one.
                measurement["canonical_value"] = None
                measurement["canonical_unit"] = None
        # Unstated temperatures become 25 °C per value, after the row's own
        # conditions were merged in; the row's design is completed from its
        # electrodes (the paper-level fill happens once the paper is read).
        if not standalone:
            for measurement in measurements:
                apply_condition_defaults(measurement["conditions"], measurement["property_fom"])
            if subject["type"] == "cell":
                resolve_cell_design(row["cell_design"], row["cell_components"])
        row["measurements"] = measurements

        # A row whose values each cite a reference is quoting other work even
        # if the table has no reference column of its own.
        cited_values = [m["cited_reference"] for m in measurements if m["cited_reference"]]
        if cited_values and row["is_this_work"] is not False:
            row["is_this_work"] = False
        if cited_values and not row["cited_reference"]:
            row["cited_reference"] = ", ".join(dict.fromkeys(cited_values))

        rows_out.append(row)

    warnings = parsed.get("warnings") or []
    if not isinstance(warnings, list):
        warnings = [str(warnings)]
    warnings = [str(w) for w in warnings]
    warnings.extend(str(w) for w in (provenance.get("warnings") or []))
    warnings.extend(dict.fromkeys(corrections))

    quoted = sum(1 for row in rows_out if row["is_this_work"] is False)
    if quoted:
        warnings.append(
            f"{quoted} of {len(rows_out)} record(s) report values credited to "
            "other papers; they carry alime:citedReference and are not "
            "attributed to this paper's own work."
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "source": {k: v for k, v in provenance.items() if k != "warnings"},
        "method": method,
        "model": model,
        "shared": shared,
        "rows": rows_out,
        "warnings": warnings,
    }


# ── SMILES ────────────────────────────────────────────────────────────────

def _iter_electrolyte_items(result: dict):
    for block in [result["shared"], *result["rows"]]:
        subject = block.get("subject") or {}
        if subject.get("type") == "chemical_substance" and subject.get("name"):
            yield subject
        for category in ELECTROLYTE_CATEGORIES:
            yield from block["electrolyte"][category]


def annotate_smiles(result: dict, label: str) -> None:
    """Resolve each distinct chemical name once and stamp SMILES onto its entries.

    The same step the figure path runs, and deliberately so: a salt must get
    the same ``alime:Chemical`` node whether it was read off a curve legend
    or out of a table cell.
    """
    names: list[str] = []
    for item in _iter_electrolyte_items(result):
        if item["name"] not in names:
            names.append(item["name"])
    if not names:
        return
    try:
        from libs.SMILES.get_smiles import Get_smiles, component_roles

        helper = Get_smiles(names, roles=component_roles(
            block["electrolyte"] for block in [result["shared"], *result["rows"]]))
        cids = getattr(helper, "cid_dict", {}) or {}
        for item in _iter_electrolyte_items(result):
            item["SMILES"] = helper.smiles_dict.get(item["name"])
            if cids.get(item["name"]) is not None:
                item["pubchem_cid"] = cids[item["name"]]
            if getattr(helper, "source_dict", {}).get(item["name"]):
                item["smiles_source"] = helper.source_dict[item["name"]]
    except Exception as e:
        logger.warning("Could not fetch SMILES for %s: %s", label, e)


def count_measurements(result) -> int:
    """Total measurements across every row of one record set."""
    if not isinstance(result, dict):
        return 0
    return sum(len(row.get("measurements") or []) for row in result.get("rows") or [])


__all__ = ["SCHEMA_VERSION", "annotate_smiles", "count_measurements", "empty_block",
           "normalize_block", "normalize_measurement", "normalize_records"]
