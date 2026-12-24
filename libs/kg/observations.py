"""A source-preserving observation view over measurements and digitized curves.

Observation IDs identify evidence, not independent experiments. Similar evidence
is linked as a *candidate* duplicate/conflict; it is never discarded or averaged.
This module does no extraction, model calls, or network access.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import tempfile
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from rdflib import Literal, URIRef
from rdflib.namespace import DCTERMS, PROV, RDF, RDFS, SKOS, XSD

from libs.figure.property_units import CANONICAL_UNITS, canonical_measurement
from libs.kg.metrics import CAPACITY_LIKE, EFFICIENCY_LIKE, SEQUENTIAL_X
from libs.kg.ontology import ALIME, PROP, XQ

VIEW_VERSION = 1
_CONDITIONS = {"temperature": "temperature", "pressure": "pressure",
               "cRate": "C_rate", "currentDensity": "current_density",
               "voltageRange": "voltage_range"}
_AXIS_CONDITIONS = {"temperature": "temperature", "pressure": "pressure",
                    "c_rate": "cRate", "current_density": "currentDensity"}
_DESIGN = ("cellFormat", "cellConfiguration", "anodeThickness", "cathodeLoading",
           "npRatio", "electrolyteAmount")
_COPY = (ALIME.underProtocol, ALIME.hasCellDesign, ALIME.qualifier, ALIME.cycleNumber,
         ALIME.isThisWork, ALIME.citedReference, ALIME.valueAsStated,
         ALIME.propertyAsStated, ALIME.statement, ALIME.rowLabel, ALIME.rowIndex,
         ALIME.fromTable, ALIME.fromFigure, ALIME.fromSeries, ALIME.xCategory,
         ALIME.xIndex, ALIME.unitSource, ALIME.valueOrigin, ALIME.originEvidence,
         ALIME.measurementMethod, ALIME.statistic, ALIME.warning, ALIME.effectiveUnitLabel,
         ALIME.unitRepairEvidence, ALIME.unitRepairStatus)


_CONVERTED_TOL = 0.02  # relative agreement of two model-converted canonical values


def _number(value):
    try:
        return float(value) if value is not None and not isinstance(value, bool) and math.isfinite(float(value)) else None
    except (ValueError, TypeError, OverflowError):
        return None


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _text(g, node, predicate):
    # Shared chemical/material nodes may have several aliases. Choose a
    # deterministic display value; the sample export retains all aliases.
    return min((str(v) for v in g.objects(node, predicate)), default=None) if node is not None else None


def _local(iri):
    return str(iri).rsplit("#", 1)[-1].rsplit("/", 1)[-1] if iri else None


def _canonical(prop, value, unit):
    # Do not turn an absent percentage/temperature unit into a reported unit.
    if unit in {None, ""} and CANONICAL_UNITS.get(prop) != "":
        return None, None
    return canonical_measurement(prop, value, unit)


def _base(g, result, suffix, paper, document, subject, prop, value, unit,
          kind, locator, derivation):
    node = URIRef(f"{result}/observation/{suffix}")
    g.add((node, RDF.type, ALIME.Observation))
    g.add((paper, ALIME.hasObservation, node))
    g.add((node, ALIME.inPaper, paper))
    g.add((node, ALIME.sourceDocument, document))
    g.add((node, ALIME.sourceResult, result))
    g.add((node, PROV.wasDerivedFrom, result))
    g.add((node, ALIME.observationKind, Literal(kind)))
    g.add((node, ALIME.observationSchemaVersion, Literal(VIEW_VERSION)))
    g.add((node, ALIME.sourceLocator, Literal(_json(locator))))
    g.add((node, ALIME.derivation, Literal(_json(derivation))))
    g.add((node, ALIME.measuresProperty, PROP[prop]))
    # Historical extractions can contain valid concepts retired from the
    # current extractor's vocabulary. Preserve and query them as evidence.
    g.add((PROP[prop], RDF.type, SKOS.Concept))
    g.add((PROP[prop], SKOS.notation, Literal(prop)))
    g.add((node, ALIME.value, Literal(value, datatype=XSD.decimal)))
    if unit is not None:
        g.add((node, ALIME.unitLabel, Literal(unit)))
    effective = _text(g, result, ALIME.effectiveUnitLabel)
    canonical, canonical_unit = _canonical(prop, value, effective if effective is not None else unit)
    if canonical is not None:
        g.add((node, ALIME.canonicalValue, Literal(canonical, datatype=XSD.decimal)))
        g.add((node, ALIME.canonicalUnit, Literal(canonical_unit)))
    if subject is not None:
        g.add((node, ALIME.observationSubject, subject))
    for predicate in (PROV.wasGeneratedBy, *_COPY):
        for obj in g.objects(result, predicate):
            g.add((node, predicate, obj))
    g.add((node, ALIME.reviewStatus, Literal(_text(g, result, ALIME.reviewStatus) or "unreviewed")))
    source_kind = _text(g, result, ALIME.extractionSource) or "figure"
    g.add((node, ALIME.extractionSource, Literal(source_kind)))
    label = _text(g, result, RDFS.label) or "result"
    g.add((node, RDFS.label, Literal(f"{label}: {prop} ({kind})")))
    return node


def add_measurement_observation(g, result, paper, document, locator):
    """Wrap a scalar Measurement without conflating it with a curve."""
    value = _number(g.value(result, ALIME.value))
    if value is None:
        return
    properties = list(g.objects(result, ALIME.measuresProperty))
    prop = _local(properties[0]) if len(properties) == 1 else "other"
    subject = g.value(result, ALIME.measurementSubject)
    node = _base(g, result, "reported", paper, document, subject, prop, value,
                 _text(g, result, ALIME.unitLabel),
                 "digitized_point" if _text(g, result, ALIME.extractionSource) == "figure" else "reported",
                 locator, _with_canonical(g, result, {"operation": "reported_value", "input": str(result)}))
    if g.value(node, ALIME.canonicalValue) is None:
        # A canonical form that needed more than the unit (a solubility as a
        # mole fraction needs the solute and solvent) was computed upstream.
        _set_canonical(g, node, g.value(result, ALIME.canonicalValue), _text(g, result, ALIME.canonicalUnit))
    for value in g.objects(result, ALIME.subjectType):
        g.add((node, ALIME.subjectType, value))


def _with_canonical(g, result, derivation):
    """Add how the result's canonical value was derived, when it says so."""
    detail = _text(g, result, ALIME.canonicalDerivation)
    if detail:
        try:
            derivation = {**derivation, "canonical": json.loads(detail)}
        except ValueError:
            pass
    return derivation


def _set_canonical(g, node, value, unit):
    value = _number(value)
    if value is None or unit is None:
        return
    g.add((node, ALIME.canonicalValue, Literal(value, datatype=XSD.decimal)))
    g.add((node, ALIME.canonicalUnit, Literal(unit)))


def add_ambiguous_categories(g, result, paper, document, points, unit, locator):
    """Retain categorical values whose property could not be assigned safely."""
    for index, raw in enumerate(points or []):
        if not isinstance(raw, dict):
            continue
        value = _number(raw.get("y"))
        if value is None:
            continue
        point_locator = {**locator, "point_index": index}
        if not locator.get("normalized_layout"):
            point_locator["json_pointer"] += f"/data_points/{index}"
        node = _base(g, result, f"category/{index}", paper, document,
                     g.value(result, ALIME.testedCell), "other", value, unit,
                     "digitized_point", point_locator,
                     {"operation": "digitized_point", "input": str(result), "point_index": index})
        if raw.get("x_category") is not None:
            g.add((node, ALIME.xCategory, Literal(str(raw["x_category"]))))
        if _number(raw.get("x_index")) is not None:
            g.add((node, ALIME.xIndex, Literal(_number(raw["x_index"]), datatype=XSD.decimal)))
        g.add((node, ALIME.warning, Literal("A unique measured property could not be assigned to this categorical value.")))
        g.set((node, ALIME.reviewStatus, Literal("flagged")))


def _axis_protocol(g, observation, result, xq, x, unit):
    """A varying axis supersedes a fixed/default condition, including in summaries."""
    field = _AXIS_CONDITIONS.get(xq)
    if field is None:
        return
    original = g.value(result, ALIME.underProtocol)
    protocol = URIRef(f"{observation}/protocol")
    g.remove((observation, ALIME.underProtocol, None))
    if original is not None:
        for pred, obj in g.predicate_objects(original):
            if pred != ALIME[field]:
                g.add((protocol, pred, obj))
    # Reciprocal temperature axes are not literal temperatures. Keep their
    # coordinates, remove any misleading constant temperature, and flag them.
    usable = x is not None and (xq != "temperature" or unit in {"°C", "K"})
    if usable:
        quantity = URIRef(f"{protocol}/{field}")
        g.add((protocol, ALIME[field], quantity))
        g.add((quantity, RDF.type, ALIME.Quantity))
        g.add((quantity, ALIME.value, Literal(x, datatype=XSD.decimal)))
        if unit is not None:
            g.add((quantity, ALIME.unitLabel, Literal(unit)))
        g.add((quantity, ALIME.valueSource, Literal("digitized_axis")))
    elif x is not None:
        g.add((observation, ALIME.warning, Literal("Axis coordinate cannot be used as a literal measurement condition.")))
        g.set((observation, ALIME.reviewStatus, Literal("flagged")))
    if any(pred != RDF.type for pred, _ in g.predicate_objects(protocol)):
        g.add((protocol, RDF.type, ALIME.TestProtocol))
        g.add((observation, ALIME.underProtocol, protocol))


def add_curve_observations(g, result, paper, document, points, properties,
                           x_quantity, unit, x_unit, locator):
    """Every numeric digitized point, plus explicitly derived retention/means.

    Ambiguous multi-property axes remain `other` and flagged. Curve summaries
    require at least two points; retention is final/initial, expressed in %.
    """
    prop = properties[0] if len(properties) == 1 else "other"
    subject = g.value(result, ALIME.testedCell)
    finite = []
    for index, raw in enumerate(points or []):
        if isinstance(raw, dict):
            x, y = _number(raw.get("x")), _number(raw.get("y"))
        elif isinstance(raw, (list, tuple)) and len(raw) >= 2:
            x, y = _number(raw[0]), _number(raw[1])
        else:
            continue
        if x is None or y is None:
            continue
        finite.append((x, y, index))
        point_locator = {**locator, "point_index": index}
        if not locator.get("normalized_layout"):
            point_locator["json_pointer"] = f"{locator['json_pointer']}/data_points/{index}"
        node = _base(g, result, f"point/{index}", paper, document, subject, prop, y, unit,
                     "digitized_point", point_locator,
                     _with_canonical(g, result, {"operation": "digitized_point", "input": str(result),
                                                 "point_index": index}))
        if isinstance(raw, dict) and g.value(node, ALIME.canonicalValue) is None:
            _set_canonical(g, node, raw.get("canonical_y"), raw.get("canonical_unit"))
        g.add((node, ALIME.x, Literal(x, datatype=XSD.decimal)))
        if x_quantity:
            g.add((node, ALIME.againstQuantity, XQ[x_quantity]))
        if x_unit is not None:
            g.add((node, ALIME.xUnit, Literal(x_unit)))
        _axis_protocol(g, node, result, x_quantity, x, x_unit)
        if prop == "other":
            g.add((node, ALIME.warning, Literal("A unique measured property could not be assigned to this curve.")))
            g.set((node, ALIME.reviewStatus, Literal("flagged")))
    if len(finite) < 2 or x_quantity not in SEQUENTIAL_X or prop == "other":
        return
    ordered = sorted(finite)
    derived = []
    # A retention-versus-cycle curve is already a reported percentage: taking
    # its final/initial ratio would silently change the reference baseline.
    if prop in CAPACITY_LIKE - {"capacity_retention", "capacitance_retention"} and ordered[0][1] > 0:
        retention_prop = "capacitance_retention" if "capacitance" in prop else "capacity_retention"
        derived.append(("retention", retention_prop, 100 * ordered[-1][1] / ordered[0][1], "%",
                        "100 * final_y / initial_y"))
    if prop in EFFICIENCY_LIKE:
        derived.append(("mean", prop, sum(p[1] for p in ordered) / len(ordered), unit,
                        "arithmetic mean of digitized y values; not time-weighted"))
    for metric, derived_prop, value, derived_unit, formula in derived:
        if not math.isfinite(value):
            continue
        derivation = {"operation": metric, "formula": formula, "input": str(result),
                      "point_count": len(ordered), "x_start": ordered[0][0], "x_end": ordered[-1][0],
                      "x_quantity": x_quantity, "x_unit": x_unit,
                      "initial_y": ordered[0][1], "final_y": ordered[-1][1], "input_unit": unit}
        node = _base(g, result, metric, paper, document, subject, derived_prop, value, derived_unit,
                     "derived_summary", locator, derivation)
        # The end coordinate identifies the interval endpoint, not an invented
        # scalar measurement at that point. observationKind keeps them apart.
        g.add((node, ALIME.againstQuantity, XQ[x_quantity]))
        g.add((node, ALIME.x, Literal(ordered[-1][0], datatype=XSD.decimal)))
        if x_unit is not None:
            g.add((node, ALIME.xUnit, Literal(x_unit)))


def _quantity(g, node):
    result = {}
    # A rate test holds one value per tested rate; ``g.value`` would pick one
    # of them at random. The graph keeps no order, so they are sorted.
    values = sorted({v for v in map(_number, g.objects(node, ALIME.value)) if v is not None})
    if values:
        result["value"] = values if len(values) > 1 else values[0]
    for pred, key in ((ALIME.minValue, "min"), (ALIME.maxValue, "max")):
        value = _number(g.value(node, pred))
        if value is not None:
            result[key] = value
    for pred, key in ((ALIME.unitLabel, "unit"), (ALIME.valueSource, "source"), (ALIME.asStated, "as_stated"),
                      (ALIME.effectiveUnitLabel, 'effective_unit'), (ALIME.unitRepairEvidence, 'unit_repair_evidence')):
        value = _text(g, node, pred)
        if value is not None:
            result[key] = value
    return result


def _conditions(g, observation):
    protocol = g.value(observation, ALIME.underProtocol)
    return {key: _quantity(g, q) for name, key in _CONDITIONS.items()
            for q in g.objects(protocol, ALIME[name])} if protocol else {}


def _design(g, observation):
    design = g.value(observation, ALIME.hasCellDesign)
    if design is None:
        return {}
    result = {}
    for field in _DESIGN:
        node = g.value(design, ALIME[field])
        if node is None:
            continue
        if field in {"cellFormat", "cellConfiguration"}:
            result[field] = {"value": _local(node), "source": _text(g, design, ALIME[field + "Source"])}
        else:
            result[field] = _quantity(g, node)
    return result


def refresh_observations(g, reviews=None):
    """Refresh source reviews and conservative candidate links after a merge.

    Candidates mean equal *extracted descriptions*, never verified experiment
    identity. No links cross papers, citations, coordinates, or context. Missing
    units/subjects, ambiguous properties and derived summaries do not participate.
    """
    groups = defaultdict(list)
    for pred in (ALIME.possibleDuplicateOf, ALIME.possibleConflictWith, ALIME.comparisonKey):
        g.remove((None, pred, None))
    for node in sorted(g.subjects(RDF.type, ALIME.Observation), key=str):
        result = g.value(node, ALIME.sourceResult)
        if str(node) not in (reviews or {}) and not g.value(node, ALIME.observationReviewOverride):
            # Observation-specific ambiguity warnings must survive a source review.
            status = _text(g, result, ALIME.reviewStatus) or "unreviewed"
            own_warnings = set(g.objects(node, ALIME.warning)) - set(g.objects(result, ALIME.warning))
            if own_warnings and status != "rejected":
                status = "flagged"
            g.set((node, ALIME.reviewStatus, Literal(status)))
        subject = g.value(node, ALIME.observationSubject)
        prop = g.value(node, ALIME.measuresProperty)
        value = _number(g.value(node, ALIME.canonicalValue))
        unit = _text(g, node, ALIME.canonicalUnit)
        if subject is None or prop == PROP.other or value is None or unit is None:
            continue
        if _text(g, node, ALIME.observationKind) == "derived_summary":
            continue
        subject_type = _text(g, node, ALIME.subjectType)
        if subject_type == "unknown":
            continue
        if (subject, RDF.type, ALIME.Cell) in g and not any(g.objects(subject, ALIME.hasElectrolyte)):
            continue
        context = {"paper": _text(g, node, ALIME.inPaper), "subject": str(subject), "property": str(prop),
                   "conditions": _conditions(g, node), "design": _design(g, node),
                   "x": _number(g.value(node, ALIME.x)), "x_quantity": _text(g, node, ALIME.againstQuantity),
                   "x_unit": _text(g, node, ALIME.xUnit), "category": _text(g, node, ALIME.xCategory),
                   "qualifier": _text(g, node, ALIME.qualifier), "canonical_unit": unit,
                   "citation": _text(g, node, ALIME.citedReference), "ownership": _text(g, node, ALIME.isThisWork)}
        # Retention at cycle 200 and at cycle 500 are two results, not a conflict.
        cycle_number = _number(g.value(node, ALIME.cycleNumber))
        if cycle_number is not None:
            context["cycle_number"] = cycle_number
        # Unknown context is allowed only as a candidate; it is preserved in
        # the key and never interpreted as proof that conditions are equivalent.
        key = hashlib.sha256(_json(context).encode()).hexdigest()
        g.add((node, ALIME.comparisonKey, Literal(key)))
        groups[key].append((node, result, value))
    for group in groups.values():
        for (left, left_result, a), (right, right_result, b) in combinations(group, 2):
            if left_result == right_result:
                continue
            # A canonical value reached through a composition model (a
            # solubility in M and in g/100 mL, both as mole fractions) is the
            # same number only to within that model, not to nine digits.
            modelled = (g.value(left_result, ALIME.canonicalDerivation) is not None
                        and g.value(right_result, ALIME.canonicalDerivation) is not None)
            same = math.isclose(a, b, rel_tol=_CONVERTED_TOL if modelled else 1e-9, abs_tol=0)
            pred = ALIME.possibleDuplicateOf if same else ALIME.possibleConflictWith
            g.add((left, pred, right))
            g.add((right, pred, left))


def _sample(g, subject):
    if subject is None:
        return {}
    sample = {"label": _text(g, subject, RDFS.label), "chemistry": sorted(_local(c) for c in g.objects(subject, ALIME.batteryChemistry)),
              "components": [], "electrolyte": {}}
    for component in sorted(g.objects(subject, ALIME.hasComponent), key=str):
        material = g.value(component, ALIME.material)
        sample["components"].append({"role": _text(g, component, ALIME.role), "material_id": str(material) if material else None,
                                     "name": _text(g, material, RDFS.label), "form": _local(g.value(component, ALIME.form))})
    electrolyte = g.value(subject, ALIME.hasElectrolyte)
    if electrolyte is None and (subject, RDF.type, ALIME.Electrolyte) in g:
        electrolyte = subject
    if electrolyte is not None:
        for name, field in (("hasSolvent", "solvents"), ("hasSalt", "salts"), ("hasAdditive", "additives"), ("hasFiller", "fillers")):
            entries = []
            for component in sorted(g.objects(electrolyte, ALIME[name]), key=str):
                chemical = g.value(component, ALIME.chemical)
                amount, fraction = g.value(component, ALIME.amount), g.value(component, ALIME.molFraction)
                entries.append({"chemical_id": str(chemical) if chemical else None,
                                "names": sorted(str(v) for v in g.objects(chemical, RDFS.label)) if chemical else [],
                                "amount": _quantity(g, amount) if amount else None,
                                "mol_fraction": _quantity(g, fraction) if fraction else None})
            sample["electrolyte"][field] = entries
    return sample


def observation_rows(g, *, usable_only=False):
    """Return deterministic, JSON-compatible rows, retaining unknowns as null.

    `usable_only` excludes flagged/rejected observations and rejected papers;
    unreviewed rows remain unreviewed, not implicitly accepted. It does not
    deduplicate candidates or imply experimental comparability.
    """
    rows, samples = [], {}
    for node in sorted(g.subjects(RDF.type, ALIME.Observation), key=str):
        paper = g.value(node, ALIME.inPaper)
        status = _text(g, node, ALIME.reviewStatus)
        paper_status = _text(g, paper, ALIME.reviewStatus)
        if usable_only and (status in {"flagged", "rejected"} or paper_status == "rejected"):
            continue
        subject, document = g.value(node, ALIME.observationSubject), g.value(node, ALIME.sourceDocument)
        if subject not in samples:
            samples[subject] = _sample(g, subject)
        source_result = g.value(node, ALIME.sourceResult)
        ownership = g.value(node, ALIME.isThisWork)
        rows.append({
            "schema_version": VIEW_VERSION, "observation_id": str(node),
            "doi": _text(g, paper, DCTERMS.identifier), "publication_year": _number(g.value(paper, ALIME.publicationYear)),
            "sample_id": str(subject) if subject else None, "experiment_id": None,
            "identity_status": "extracted_description" if subject else "unknown", "sample": samples[subject],
            "subject_type": _text(g, node, ALIME.subjectType) or ("cell" if subject and (subject, RDF.type, ALIME.Cell) in g else "unknown"),
            "property_fom": _local(g.value(node, ALIME.measuresProperty)),
            "value": _number(g.value(node, ALIME.value)), "unit": _text(g, node, ALIME.unitLabel),
            "canonical_value": _number(g.value(node, ALIME.canonicalValue)), "canonical_unit": _text(g, node, ALIME.canonicalUnit),
            "value_as_stated": _text(g, node, ALIME.valueAsStated), "qualifier": _text(g, node, ALIME.qualifier),
            "cycle_number": _number(g.value(node, ALIME.cycleNumber)),
            "property_as_stated": _text(g, node, ALIME.propertyAsStated), "statement": _text(g, node, ALIME.statement),
            "unit_source": _text(g, node, ALIME.unitSource), "value_origin": _text(g, node, ALIME.valueOrigin),
            "origin_evidence": _text(g, node, ALIME.originEvidence),
            "x": _number(g.value(node, ALIME.x)), "x_quantity": _local(g.value(node, ALIME.againstQuantity)),
            "x_unit": _text(g, node, ALIME.xUnit), "x_category": _text(g, node, ALIME.xCategory),
            "x_index": _number(g.value(node, ALIME.xIndex)),
            "conditions": _conditions(g, node), "cell_design": _design(g, node),
            "observation_kind": _text(g, node, ALIME.observationKind),
            "source": {"kind": _text(g, node, ALIME.extractionSource), "document_id": str(document) if document else None,
                       "document_role": _text(g, document, DCTERMS.type), "file": _text(g, document, ALIME.sourceFile),
                       "extracted_file": _text(g, document, ALIME.extractedDataFile),
                       "sha256": _text(g, document, DCTERMS.identifier), "result_id": str(source_result) if source_result else None,
                       "locator": json.loads(_text(g, node, ALIME.sourceLocator) or "{}")},
            "derivation": json.loads(_text(g, node, ALIME.derivation) or "{}"),
            "review_status": status, "paper_review_status": paper_status,
            "review_note": _text(g, node, ALIME.reviewNote) or _text(g, source_result, ALIME.reviewNote),
            "extraction": [{"run_id": str(run), "method": _text(g, run, ALIME.method),
                            "model": _text(g, run, ALIME.model), "schema_version": _number(g.value(run, ALIME.schemaVersion))}
                           for run in sorted(g.objects(node, PROV.wasGeneratedBy), key=str)],
            "warnings": sorted(str(w) for w in g.objects(node, ALIME.warning)),
            "is_this_work": ownership.toPython() if ownership is not None else None,
            "cited_reference": _text(g, node, ALIME.citedReference),
            "comparison_key": _text(g, node, ALIME.comparisonKey),
            "possible_duplicates": sorted(str(o) for o in g.objects(node, ALIME.possibleDuplicateOf)),
            "possible_conflicts": sorted(str(o) for o in g.objects(node, ALIME.possibleConflictWith)),
        })
        if _text(g, node, ALIME.unitRepairStatus):
            rows[-1].update(effective_unit=_text(g, node, ALIME.effectiveUnitLabel),
                            unit_repair=json.loads(_text(g, node, ALIME.unitRepairEvidence) or '{}'))
    return rows


def write_observations(g, path, *, usable_only=False):
    """Export JSONL or CSV (nested cells are JSON); suffix chooses the format."""
    path = Path(path)
    if path.suffix.lower() not in {".jsonl", ".csv"}:
        raise ValueError("Observation export needs a .jsonl or .csv path")
    rows = observation_rows(g, usable_only=usable_only)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent,
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            if path.suffix.lower() == ".jsonl":
                for row in rows:
                    handle.write(_json(row) + "\n")
            else:
                writer = csv.DictWriter(handle, fieldnames=list(_EMPTY_FIELDS))
                writer.writeheader()
                for row in rows:
                    writer.writerow({key: _json(value) if isinstance(value, (dict, list)) else value for key, value in row.items()})
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {"path": str(path), "observations": len(rows), "schema_version": VIEW_VERSION}


_EMPTY_FIELDS = ("schema_version", "observation_id", "doi", "publication_year", "sample_id", "experiment_id",
                 "identity_status", "sample", "subject_type", "property_fom", "value", "unit", "canonical_value",
                 "canonical_unit", "value_as_stated", "qualifier", "cycle_number", "x", "x_quantity", "x_unit", "x_category", "x_index",
                 "property_as_stated", "statement", "unit_source", "value_origin", "origin_evidence",
                 "conditions", "cell_design", "observation_kind", "source", "derivation", "review_status", "paper_review_status",
                 "review_note", "extraction",
                 "warnings", "is_this_work", "cited_reference", "comparison_key", "possible_duplicates", "possible_conflicts")
