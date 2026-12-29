"""Every reported solubility also as the solute's mole fraction at saturation.

Papers quote how much of a salt (or a liquid) dissolves in a solvent or an
electrolyte in whatever unit was convenient: M, m, g/100 mL, g/100 g, wt%.
To compare them, ``annotate_solubility(final_output)`` gives each
``property_fom == "solubility"`` value the mole fraction of the solute in
the saturated mixture as its ``canonical_value`` (``canonical_unit``
``"mole fraction"``; a salt counts per formula unit, as everywhere else in
this project). The reported value and unit are never changed.

What the number is *per* decides how much has to be assumed:

* per amount of **solvent** (m, g/100 g solvent, g/100 mL solvent): the
  solvent's own mass or density is enough, so the conversion needs no
  solution density at all;
* per volume of **solution** (M, g/L): needs the density of the saturated
  solution. A reported one is used; otherwise ``libs.unit.molar``'s
  ideal-mixing estimate, which is weakest exactly here, at saturation.

``g/100 mL`` and ``g/L`` do not say which they are, and reading one as the
other is a factor-of-two error at high concentration. The basis is taken, in
order, from: the measurement's ``basis`` field; a word in the unit or the
printed text ("per 100 mL of solvent"); the molarity printed beside it for
the same sample, which matches only one reading; and last a convention
(g/100 mL and g/100 g: solvent; g/L: solution) that is recorded as assumed
and flagged for review.

A value that is a bound rather than a saturation concentration ("dissolves
at 2 M", "precipitate at 3 M") converts the same way and keeps its
``qualifier`` ("minimum": at least this soluble; "maximum": less than this).

Each converted measurement gets a ``"solubility"`` block::

    {"status": "ok", "solute": "NaFSI", "basis": "solvent",
     "basis_source": "molarity_cross_check",
     "method": "solvent_density",        # what the conversion relied on
     "electrolyte_density": null, "electrolyte_density_source": null,
     "assumptions": [...], "warnings": [...]}

``method`` is ``reported_mole_fraction``, ``composition_only`` (molecular
weights only), ``solvent_density`` (pure-solvent densities) or
``electrolyte_density:<source>`` (``reported``, ``ideal_mixing``, ...), so
density-dependent values can be filtered out.

Digitized solubility curves get ``canonical_y`` / ``canonical_unit`` on each
point and one ``"solubility"`` block on the series. When the x-axis is the
solvent composition ("Molar % of DME in solvent") the blend of each point is
read from the axis; a curve whose composition varies in a way the axis
label does not pin down is left unconverted rather than guessed.

Needs final SMILES, so it runs after the structure backfill, next to
``annotate_molar_composition``. Running it again replaces its own output.
"""

from __future__ import annotations

import collections
import re
from copy import deepcopy

from libs.unit.density import DensityLookup, parse_reported_density
from libs.unit.molar import CATEGORIES, _local_smiles, convert_electrolyte, molecular_weight
from libs.unit.units import BASES, classify_unit, split_basis

PROPERTY = "solubility"
CANONICAL_UNIT = "mole fraction"

# Kinds a solubility can be stated in; absolute amounts ("2 g") are not one.
_DIRECT = "mole_fraction"
_CONCENTRATIONS = frozenset({
    "molarity", "molality", "mass_concentration", "mass_per_mass", "mass_fraction",
    "mole_fraction", "volume_fraction", "percent",
})
_AMBIGUOUS = frozenset({"mass_concentration", "mass_per_mass"})
# Solver kinds whose rows use a pure component's density.
_VOLUME_KINDS = frozenset({
    "volume_ratio", "volume_fraction", "volume", "moles_per_solvent_volume",
    "mass_per_solvent_volume",
})
_BASIS_IN_TEXT = re.compile(
    r"(?:/|\bper\b|\bin\b)\s*(?:\d+(?:\.\d+)?\s*)?(?:g|kg|mL|L|cm3|cm³|dm3)\s*(?:of\s+)?(?:the\s+)?"
    r"(?:pure\s+|neat\s+)?(solvent|solution|electrolyte)", re.IGNORECASE)
_MATCHES = 0.03    # relative agreement that counts as "the same number"
_CONSISTENT = 0.08  # the two readings of a sample agree this well once converted


def _fraction(value):
    return None if value is None else float(f"{value:.6g}")


def _number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _items(electrolyte):
    for category in CATEGORIES:
        for item in (electrolyte or {}).get(category) or []:
            if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip():
                yield category, item


def _named_in(text, name) -> bool:
    return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", text, re.IGNORECASE))


def find_solute(electrolyte, stated=None, texts=()):
    """``(category, name, item)`` of the dissolved species, or ``None``.

    The stated solute wins; then the one salt or additive named in the
    property text ("Solubility of LiNO3"); then the only salt; then, with no
    salt at all, the only additive; and last, for a liquid in a liquid, the
    one of several solvents the property text names. Anything less clear is
    not guessed. ``texts`` are property names, never whole sentences: a
    sentence names the solvent as readily as the solute.
    """
    items = list(_items(electrolyte))
    if isinstance(stated, str) and stated.strip():
        key = stated.strip().casefold()
        for category, item in items:
            if item["name"].strip().casefold() == key:
                return category, item["name"].strip(), item
        return None, stated.strip(), None
    text = " ".join(t for t in texts if isinstance(t, str))
    named = [(c, i) for c, i in items if text and _named_in(text, i["name"].strip())]
    dissolved = [(c, i) for c, i in named if c in ("salts", "additives")]
    if len(dissolved) == 1:
        return dissolved[0][0], dissolved[0][1]["name"].strip(), dissolved[0][1]
    salts = [(c, i) for c, i in items if c == "salts"]
    if len(salts) == 1:
        return "salts", salts[0][1]["name"].strip(), salts[0][1]
    additives = [(c, i) for c, i in items if c == "additives"]
    if not salts and len(additives) == 1:
        return "additives", additives[0][1]["name"].strip(), additives[0][1]
    solvents = [(c, i) for c, i in items if c == "solvents"]
    liquids = [(c, i) for c, i in named if c == "solvents"]
    if not salts and not additives and len(solvents) >= 2 and len(liquids) == 1:
        return "solvents", liquids[0][1]["name"].strip(), liquids[0][1]
    return None


def _stated_basis(measurement, *texts):
    """``(unit without its basis word, basis, source)`` from what was printed."""
    unit, named = split_basis(measurement.get("unit"))
    basis = measurement.get("basis")
    if basis in BASES:
        return unit, basis, "stated"
    if named:
        return unit, named, "stated"
    for text in texts:
        match = _BASIS_IN_TEXT.search(text) if isinstance(text, str) else None
        if match:
            return unit, ("solvent" if match.group(1).lower() == "solvent" else "solution"), "stated"
    return unit, None, None


# A share printed as a bare "%": the property name says of what.
_SHARE_KINDS = (("mol:mol", re.compile(r"\bmol(?:e|ar)?\b|mol\s*%|\bx\s*\(", re.I)),
                ("v:v", re.compile(r"\bvol(?:ume)?\b|vol\s*%|v/v", re.I)),
                ("w:w", re.compile(r"\bwt\b|wt\s*%|\bweight\b|\bmass\b|w/w", re.I)))
_PERCENT_UNITS = {"mol:mol": "mol%", "v:v": "vol%", "w:w": "wt%"}


def _named_percent(unit, spec, text):
    """``unit`` and ``spec``, with a bare "%" replaced by the share ``text`` names.

    "Molar percentage" in "%" is mol%, not the wt% a bare "%" on a solute
    otherwise means. A text naming no share, or more than one, changes nothing.
    """
    if spec is None or spec.kind != "percent" or not isinstance(text, str):
        return unit, spec
    kinds = [ratio for ratio, pattern in _SHARE_KINDS if pattern.search(text)]
    if len(kinds) != 1:
        return unit, spec
    unit = _PERCENT_UNITS[kinds[0]]
    return unit, classify_unit(unit)


def _conversion_electrolyte(electrolyte, solute, value, unit, basis, blend=None):
    """The mixture at saturation: the row's electrolyte with the solute at ``value``.

    The solute is taken out of the solvents (its solubility is *in* the
    others) and never keeps an amount of its own. ``blend`` replaces the
    solvents with the composition of one curve point.
    """
    category, name, item = solute
    out = {c: [] for c in CATEGORIES}
    left_out = []
    for cat, entry in _items(electrolyte):
        if entry is item or entry["name"].strip().casefold() == name.casefold():
            continue
        if cat == "solvents" and blend is not None:
            continue
        copied = {k: deepcopy(entry[k]) for k in
                  ("name", "amount", "concentration", "unit", "SMILES", "smiles", "density", "basis",
                   "unit_repair")
                  if k in entry}
        if cat != "solvents" and copied.get("amount") is None and copied.get("concentration") is None:
            left_out.append(entry["name"].strip())
            continue
        out[cat].append(copied)
    if blend is not None:
        out["solvents"] = deepcopy(blend)
    target = {"name": name, "unit": unit}
    for key in ("SMILES", "smiles", "density"):
        if item and item.get(key) is not None:
            target[key] = deepcopy(item[key])
    if basis:
        target["basis"] = basis
    where = "salts" if category in (None, "salts") else "additives"
    target["concentration" if where == "salts" else "amount"] = value
    out[where].append(target)
    return out, where, left_out


def _method(result):
    if result.electrolyte_density_source:
        return f"electrolyte_density:{result.electrolyte_density_source}"
    kinds = {c.spec.kind for c in result.components if c.spec is not None and c.issue is None}
    return "solvent_density" if kinds & _VOLUME_KINDS else "composition_only"


def _solve(electrolyte, solute, value, unit, basis, densities, reported_density, options, blend=None):
    """Mole fraction of the solute, or the reason there is none."""
    mixture, where, left_out = _conversion_electrolyte(electrolyte, solute, value, unit, basis, blend)
    local = dict(options)
    if reported_density is not None:
        local["electrolyte_density"] = reported_density
    result = convert_electrolyte(mixture, densities=densities, **local)
    component = next(c for c in result.components
                     if c.category == where and c.index == len(mixture[where]) - 1)
    assumptions = list(result.assumptions)
    if left_out:
        assumptions.append("left out for lack of a stated amount: " + ", ".join(left_out))
    out = {"mol_fraction": component.mol_fraction if result.status == "ok" else None,
           "assumptions": assumptions, "warnings": list(result.warnings),
           "electrolyte_density": (round(result.electrolyte_density, 4)
                                   if result.electrolyte_density is not None else None),
           "electrolyte_density_source": result.electrolyte_density_source,
           "result": result}
    if out["mol_fraction"] is None:
        issues = [f"{c.name}: {c.issue}" for c in result.components if c.issue]
        out["issue"] = "; ".join(issues) or f"composition is {result.status}"
    return out


def _cross_check(electrolyte, solute, spec, value, unit, sibling, densities, reported_density, options):
    """Decide solvent vs solution from the molarity printed for the same sample.

    ``sibling`` is ``(molar value in mol/L)``. On a solution basis the mass
    concentration *is* that molarity times the molecular weight. If it is
    not, the solvent reading must reproduce the molarity's mole fraction;
    if neither holds, the two numbers disagree and nothing is concluded.
    """
    if spec.kind != "mass_concentration":
        return None, None
    item = solute[2] or {}
    smiles = item.get("SMILES") or item.get("smiles")
    if not smiles:
        smiles = _local_smiles(solute[1])
    weight = molecular_weight(smiles) if smiles else None
    if not weight:
        return None, None
    grams_per_litre = value * spec.scale
    if abs(grams_per_litre / (sibling * weight) - 1) <= _MATCHES:
        return "solution", "matches_molarity"
    by_molarity = _solve(electrolyte, solute, sibling, "M", "solution", densities, reported_density, options)
    by_solvent = _solve(electrolyte, solute, value, unit, "solvent", densities, reported_density, options)
    a, b = by_molarity["mol_fraction"], by_solvent["mol_fraction"]
    if a and b and abs(a / b - 1) <= _CONSISTENT:
        return "solvent", "molarity_cross_check"
    return None, "conflicts_with_molarity"


def convert_solubility(electrolyte, measurement, *, solute=None, sibling_molarity=None,
                       densities=None, reported_density=None, texts=(), blend=None,
                       **options) -> dict:
    """The ``"solubility"`` block for one value, plus ``mol_fraction``.

    ``measurement`` needs ``value`` and ``unit`` (and may carry ``basis``,
    ``solute``, ``property_as_stated``, ``value_as_stated``).
    """
    block = {"status": "unresolved", "solute": None, "basis": None, "basis_source": None,
             "method": None, "electrolyte_density": None, "electrolyte_density_source": None,
             "assumptions": [], "warnings": [], "mol_fraction": None}
    printed = [measurement.get("property_as_stated"), measurement.get("value_as_stated"), *texts]
    found = solute or find_solute(electrolyte, measurement.get("solute"),
                                  (measurement.get("property_as_stated"),))
    if found is None:
        block["issue"] = "the dissolved species could not be told from the other components"
        return block
    block["solute"] = found[1]
    value = _number(measurement.get("value"))
    unit, basis, basis_source = _stated_basis(measurement, *printed)
    unit, spec = _named_percent(unit, classify_unit(unit), measurement.get("property_as_stated"))
    if value is None or spec is None or spec.kind not in _CONCENTRATIONS:
        block["issue"] = (f"unit {measurement.get('unit')!r} is not a concentration"
                          if measurement.get("unit") else "no unit reported")
        return block
    densities = densities if densities is not None else DensityLookup()

    if spec.kind in _AMBIGUOUS and basis is None:
        if sibling_molarity:
            basis, basis_source = _cross_check(electrolyte, found, spec, value, unit, sibling_molarity,
                                               densities, reported_density, options)
        if basis is None:
            conflict = basis_source == "conflicts_with_molarity"
            # Convention when nothing says: tabulated "g per 100" solubilities
            # are per solvent; a plain g/L is per litre of solution.
            basis = "solvent" if spec.kind == "mass_per_mass" or abs(spec.scale - 10.0) < 1e-9 else "solution"
            basis_source = "assumed"
            block["warnings"].append(
                (f"{measurement.get('unit')} matches neither reading of the molarity reported for "
                 "the same sample; " if conflict else
                 f"{measurement.get('unit')} does not say whether it is per amount of solvent or "
                 "of solution; ") + f"read as per {basis}. The other reading changes the mole "
                "fraction substantially at high concentration.")
    elif basis is None:
        basis = {"molarity": "solution", "molality": "solvent"}.get(spec.kind, "solution")
        basis_source = "unit_definition"
    elif spec.kind == "molality" and basis == "solution":
        basis, basis_source = "solvent", "unit_definition"  # mol/kg is per kg of solvent
    block["basis"], block["basis_source"] = basis, basis_source
    if spec.kind == _DIRECT:
        # Already what is wanted; no composition (or molecular weight) needed.
        if not 0.0 <= value * spec.scale <= 1.0:
            block["issue"] = f"{value:g} {measurement.get('unit')} is not a possible mole fraction"
            block["warnings"].append(f"solubility of {block['issue']}; left unconverted.")
            return block
        block.update(status="ok", method="reported_mole_fraction",
                     mol_fraction=_fraction(value * spec.scale))
        return block

    solved = _solve(electrolyte, found, value, unit, basis, densities, reported_density, options, blend)
    block["assumptions"] += solved["assumptions"]
    block["warnings"] += solved["warnings"]
    block["electrolyte_density"] = solved["electrolyte_density"]
    block["electrolyte_density_source"] = solved["electrolyte_density_source"]
    if solved["mol_fraction"] is None:
        block["issue"] = solved["issue"]
        return block
    block["status"] = "ok"
    block["method"] = _method(solved["result"])
    block["mol_fraction"] = _fraction(solved["mol_fraction"])
    return block


# ── Records (tables, in-text statements, photo captions) ──────────────────

def _condition_key(measurement):
    conditions = measurement.get("conditions") or {}
    temperature = conditions.get("temperature") if isinstance(conditions, dict) else None
    temperature = temperature.get("value") if isinstance(temperature, dict) else temperature
    return (str(measurement.get("solute") or "").casefold(), measurement.get("qualifier"),
            repr(temperature))


def _sibling_molarity(measurement, row):
    """mol/L printed for the same solute, bound and temperature in this row."""
    values = set()
    for other in row.get("measurements") or []:
        if other is measurement or not isinstance(other, dict) or other.get("property_fom") != PROPERTY:
            continue
        if _condition_key(other) != _condition_key(measurement):
            continue
        spec = classify_unit(split_basis(other.get("unit"))[0])
        value = _number(other.get("value"))
        if spec is not None and spec.kind == "molarity" and value and other.get("basis") != "solvent":
            values.add(round(value * spec.scale, 9))
    return values.pop() if len(values) == 1 else None


def _apply(measurement, block):
    """Write one conversion onto its measurement, replacing an earlier one."""
    earlier = measurement.get("solubility") if isinstance(measurement.get("solubility"), dict) else {}
    previous = earlier.get("warnings") or []
    kept = [w for w in measurement.get("warnings") or [] if w not in previous]
    fraction = block.pop("mol_fraction", None)
    if fraction is not None:
        measurement["canonical_value"], measurement["canonical_unit"] = fraction, CANONICAL_UNIT
    elif earlier.get("status") == "ok":
        # An earlier run converted it; this one could not (a repaired unit, a
        # recipe sent to review). Do not leave the stale number behind.
        measurement["canonical_value"] = measurement["canonical_unit"] = None
    measurement["warnings"] = kept + [w for w in block["warnings"] if w not in kept]
    measurement["solubility"] = block


def _reported_density(holder):
    electrolyte = holder.get("electrolyte") if isinstance(holder.get("electrolyte"), dict) else {}
    return parse_reported_density(holder.get("electrolyte_density") or electrolyte.get("density"))


def annotate_rows(rows, densities, options) -> collections.Counter:
    counts: collections.Counter = collections.Counter()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        for measurement in row.get("measurements") or []:
            if not isinstance(measurement, dict) or measurement.get("property_fom") != PROPERTY:
                continue
            if (row.get("electrolyte_validation") or {}).get("status") == "needs_review":
                block = {"status": "unresolved", "issue": "electrolyte composition needs review",
                         "solute": measurement.get("solute"), "warnings": [], "assumptions": []}
            else:
                block = convert_solubility(
                    row.get("electrolyte"), measurement,
                    sibling_molarity=_sibling_molarity(measurement, row), densities=densities,
                    reported_density=_reported_density(row),
                    texts=(row.get("statement"),), **options)
            counts[block["status"]] += 1
            _apply(measurement, block)
    return counts


# ── Digitized curves ──────────────────────────────────────────────────────

# x-axes along which the mixture itself changes.
_VARIES_COMPOSITION = frozenset({"composition", "concentration", "filler_content"})


def blend_from_axis(panel, solvents):
    """``x -> solvents`` for an axis that is the share of one of two solvents.

    "Molar % of DME in solvent" with solvents DME and ACN gives, at x = 36,
    DME 36 : ACN 64 by moles. Returns ``None`` unless the label names exactly
    one of exactly two solvents and says what kind of share it is.
    """
    if len(solvents) != 2:
        return None
    label = str(panel.get("x_label") or "")
    unit = str(panel.get("x_unit") or "")
    named = [s for s in solvents if _named_in(label, s["name"].strip())]
    if len(named) != 1:
        return None
    text = f"{label} {unit}"
    kinds = [ratio for ratio, pattern in _SHARE_KINDS if pattern.search(text)]
    if len(kinds) != 1:
        return None
    percent = "%" in text or "percent" in text.lower()
    varied = named[0]
    other = next(s for s in solvents if s is not varied)

    def blend(x):
        share = x / 100.0 if percent else x
        if not 0.0 <= share <= 1.0:
            return None
        parts = []
        for solvent, amount in ((varied, share), (other, 1.0 - share)):
            if amount > 1e-9:
                entry = {k: deepcopy(solvent[k]) for k in ("name", "SMILES", "smiles", "density")
                         if k in solvent}
                entry.update(amount=float(f"{amount:.9g}"), unit=kinds[0])
                parts.append(entry)
        return parts
    return blend


def _series_solute(series, electrolyte, texts):
    """``(solute, issue)`` for one curve, or one segment of a stacked bar.

    A legend entry that is itself a component ("LiFSI") says what the values
    are the amount of. If the panel is about the solubility of another
    component, they are that co-solute's share, not a solubility. An entry
    that is a known compound but not in this sample (the empty LiBETI segment
    of a LiFSI-only bar) belongs to nothing here.
    """
    label = str(series.get("source_series_label") or series.get("label") or "").strip()
    own = next(((c, i["name"].strip(), i) for c, i in _items(electrolyte)
                if c in ("salts", "additives") and i["name"].strip().casefold() == label.casefold()), None)
    if own is None:
        if series.get("source_series_label") and label and _local_smiles(label) and not any(
                _named_in(label, i["name"].strip()) for _, i in _items(electrolyte)):
            return None, f"{label} is not a component of this sample"
        return find_solute(electrolyte, None, texts), None
    subjects = [i["name"].strip() for c, i in _items(electrolyte) if c in ("salts", "additives")
                and any(isinstance(t, str) and _named_in(t, i["name"].strip()) for t in texts[:2])]
    if subjects and own[1] not in subjects:
        return None, f"the values are the amount of {own[1]}, not the solubility of {', '.join(subjects)}"
    return own, None


def annotate_series(series, panel, densities, options) -> dict | None:
    """Mole fractions for one digitized solubility curve; ``None`` if it is not one."""
    if series.get("property_fom") != [PROPERTY]:
        return None
    axis = "y2" if series.get("y_axis") == "right" else "y"
    unit = panel.get(f"{axis}_unit")
    texts = (panel.get(f"{axis}_label"), panel.get("description"), series.get("label"))
    electrolyte = series.get("electrolyte") or {}
    points = [p for p in series.get("data_points") or [] if isinstance(p, dict)]
    for point in points:
        point.pop("canonical_y", None)
        point.pop("canonical_unit", None)
    summary = {"status": "unresolved", "solute": None, "basis": None, "basis_source": None,
               "method": None, "canonical_unit": CANONICAL_UNIT, "assumptions": [], "warnings": [],
               "points_converted": 0}
    series["solubility"] = summary
    if (series.get("electrolyte_validation") or {}).get("status") == "needs_review":
        summary["issue"] = "electrolyte composition needs review"
        return summary
    solute, issue = _series_solute(series, electrolyte, texts)
    if solute is None or solute[2] is None:
        summary["issue"] = issue or "the dissolved species could not be told from the other components"
        return summary
    summary["solute"] = solute[1]

    x_quantity = series.get("x_quantity") or panel.get("x_quantity")
    blend = None
    if x_quantity in _VARIES_COMPOSITION:
        solvents = [i for c, i in _items(electrolyte) if c == "solvents" and i is not solute[2]]
        blend = blend_from_axis(panel, solvents)
        if blend is None:
            summary["issue"] = ("the mixture changes along the x-axis and its label does not "
                                "give the solvent composition of each point")
            return summary
        summary["assumptions"].append(
            f"solvent composition of each point read from the x-axis ({panel.get('x_label')})")

    issues = []
    for point in points:
        y = _number(point.get("y"))
        if y is None:
            continue
        mixture = None
        if blend is not None:
            x = _number(point.get("x"))
            mixture = blend(x) if x is not None else None
            if mixture is None:
                issues.append("a point lies outside the 0-100 % composition range")
                continue
        block = convert_solubility(
            electrolyte, {"value": y, "unit": unit, "property_as_stated": panel.get(f"{axis}_label")},
            solute=solute, densities=densities, reported_density=_reported_density(series),
            blend=mixture, **options)
        for key in ("basis", "basis_source"):
            summary[key] = block[key]
        for key in ("assumptions", "warnings"):
            summary[key] += [text for text in block[key] if text not in summary[key]
                             and "electrolyte density" not in text]
        if block["status"] != "ok":
            issues.append(block.get("issue") or "not converted")
            continue
        summary["method"] = block["method"]
        point["canonical_y"], point["canonical_unit"] = block["mol_fraction"], CANONICAL_UNIT
        summary["points_converted"] += 1
    if summary["points_converted"]:
        summary["status"] = "ok" if not issues else "partial"
        if summary["method"] and summary["method"].startswith("electrolyte_density:ideal"):
            summary["assumptions"].append(
                "solution volume of each point taken as the sum of its component volumes "
                "(ideal mixing)")
    if issues:
        summary["issue"] = "; ".join(dict.fromkeys(issues))
    return summary


# ── A whole paper ─────────────────────────────────────────────────────────

def annotate_solubility(final_output, *, densities: DensityLookup | None = None,
                        **options) -> collections.Counter:
    """Annotate every solubility of one paper in place; count the outcomes.

    ``options`` go to :func:`libs.unit.molar.convert_electrolyte`.
    """
    counts: collections.Counter = collections.Counter()
    if not isinstance(final_output, dict):
        return counts
    if densities is None:
        from libs.unit.annotate import default_densities
        densities = default_densities()
    record_sets = [r for r in final_output.get("table_extraction") or [] if isinstance(r, dict)]
    if isinstance(final_output.get("text_measurements"), dict):
        record_sets.append(final_output["text_measurements"])
    for record_set in record_sets:
        counts.update(annotate_rows(record_set.get("rows"), densities, options))
    for entry in (final_output.get("graph_digitization") or {}).values():
        if not isinstance(entry, dict):
            continue
        panels = entry.get("panels") if isinstance(entry.get("panels"), dict) else {}
        for series in entry.get("series") or []:
            if not isinstance(series, dict):
                continue
            panel = panels.get(series.get("panel"))
            summary = annotate_series(series, panel if isinstance(panel, dict) else {}, densities, options)
            if summary is not None:
                counts[summary["status"]] += 1
    return counts


__all__ = ["CANONICAL_UNIT", "PROPERTY", "annotate_rows", "annotate_series", "annotate_solubility",
           "blend_from_axis", "convert_solubility", "find_solute"]
