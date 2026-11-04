"""Stamp mole fractions onto an extracted paper, beside the reported amounts.

``annotate_molar_composition(final_output)`` walks every electrolyte in one
paper's output (figure series and their ``shared`` block, table and in-text
records, the experimental miner's entries) and, leaving every reported
amount and unit as it was:

* gives each solvent/salt/additive/filler entry a ``mol_fraction``
  (``null`` when that entry could not be resolved);
* puts a ``molar_composition`` summary beside the ``electrolyte`` it
  describes: ``status``, the electrolyte density used and where it came
  from, the assumptions made, warnings, and why any entry is unresolved.

The experimental schema stores parallel lists, so its ``Li_salt`` and
``solvent`` blocks get a parallel ``mol_fraction`` list instead.

Molecular weights come from SMILES, so this runs after every SMILES is
final, including the structure backfill. Running it again replaces the
earlier annotation; nothing else changes.
"""

from __future__ import annotations

import collections
import json
import threading

from libs.unit.density import DensityLookup, parse_reported_density
from libs.unit.molar import CATEGORIES, MolarComposition, convert_electrolyte, convert_experimental, from_experimental
from libs.unit.repair_state import AUDIT_KEYS, effective_unit

# Blocks of the experimental schema, keyed by the category they convert to.
_EXPERIMENTAL_BLOCKS = {"salts": "Li_salt", "solvents": "solvent"}

_default_lookup: DensityLookup | None = None
_default_guard = threading.Lock()


def default_densities() -> DensityLookup:
    """One process-wide lookup, so the PubChem cache is read and filled once."""
    global _default_lookup
    with _default_guard:
        if _default_lookup is None:
            _default_lookup = DensityLookup()
        return _default_lookup


def iter_electrolytes(node):
    """Yield ``(schema, holder)`` for every electrolyte under ``node``.

    ``"categories"``: ``holder["electrolyte"]`` is a solvents/salts/... dict.
    ``"experimental"``: ``holder`` is the miner's entry (``Li_salt``, ``solvent``).
    """
    if isinstance(node, dict):
        if "Li_salt" in node:
            yield "experimental", node
        electrolyte = node.get("electrolyte")
        if isinstance(electrolyte, dict) and (any(electrolyte.get(c) for c in CATEGORIES) or node.get('electrolyte_validation')):
            yield "categories", node
        for key, value in node.items():
            if key in AUDIT_KEYS:
                continue  # archived alternatives are not a physical mixture
            if key != "electrolyte" or (isinstance(value, dict) and "Li_salt" in value):
                yield from iter_electrolytes(value)
    elif isinstance(node, list):
        for value in node:
            yield from iter_electrolytes(value)


def summary(result: MolarComposition) -> dict:
    return {
        "status": result.status,
        "electrolyte_density": (round(result.electrolyte_density, 4)
                                if result.electrolyte_density is not None else None),
        "electrolyte_density_source": result.electrolyte_density_source,
        "assumptions": list(result.assumptions),
        "warnings": list(result.warnings),
        "unresolved": [{"category": c.category, "name": c.name, "issue": c.issue}
                       for c in result.components if c.issue],
    }


def _fraction(value):
    return None if value is None else float(f"{value:.6g}")


def _signature(electrolyte: dict) -> str:
    """What conversion reads, so identical electrolytes are converted once
    (a figure's series usually all repeat the shared electrolyte)."""
    fields = ("name", "amount", "concentration", "unit", "SMILES", "smiles", "density")
    return json.dumps({cat: [({**{k: i.get(k) for k in fields}, 'unit': effective_unit(i)}) if isinstance(i, dict) else repr(i)
                             for i in electrolyte.get(cat) or []] for cat in CATEGORIES},
                      sort_keys=True, default=str)


class _ReportedDensities:
    """Per-electrolyte density overrides; never mutate a shared lookup/cache."""
    def __init__(self, electrolyte, fallback):
        self.fallback = fallback
        self.values = {}
        for category in CATEGORIES:
            for item in electrolyte.get(category) or []:
                if not isinstance(item, dict):
                    continue
                density = item.get("density")
                value = parse_reported_density(density)
                if value is not None:
                    source = density.get("source", "reported") if isinstance(density, dict) else "reported"
                    self.values.setdefault(str(item.get("name", "")).casefold(), []).append((value, source))

    def lookup(self, name, smiles=None, *, category=None):
        values = self.values.get(str(name).casefold(), [])
        if values and len({v[0] for v in values}) == 1:
            return values[0]
        return self.fallback.lookup(name, smiles, category=category)


def annotate_molar_composition(final_output, *, densities: DensityLookup | None = None,
                               **options) -> collections.Counter:
    """Annotate in place; return how many electrolytes ended in each status.

    ``options`` go to :func:`libs.unit.molar.convert_electrolyte`
    (``density_model``, ``assume_equal_solvent_volumes``, ...).
    """
    densities = densities if densities is not None else default_densities()
    counts: collections.Counter = collections.Counter()
    converted: dict[str, MolarComposition] = {}
    for schema, holder in list(iter_electrolytes(final_output)):
        if (holder.get('electrolyte_validation') or {}).get('status') == 'needs_review':
            if schema == 'categories':
                for category in CATEGORIES:
                    for item in holder['electrolyte'].get(category) or []:
                        if isinstance(item, dict):
                            item['mol_fraction'] = None
            else:
                for block_name in _EXPERIMENTAL_BLOCKS.values():
                    block = holder.get(block_name)
                    if isinstance(block, dict):
                        block['mol_fraction'] = [None] * len(block.get('material') or [])
            counts['unresolved'] += 1
            continue
        if schema == "categories":
            electrolyte = holder["electrolyte"]
            reported = holder.get("electrolyte_density") or electrolyte.get("density")
            key = _signature(electrolyte) + json.dumps(reported, sort_keys=True)
            if key not in converted:
                local_options = dict(options)
                reported_value = parse_reported_density(reported)
                if reported_value is not None:
                    local_options["electrolyte_density"] = reported_value
                converted[key] = convert_electrolyte(electrolyte, densities=_ReportedDensities(electrolyte, densities), **local_options)
                if reported_value is not None and isinstance(reported, dict) and converted[key].electrolyte_density_source == "reported":
                    converted[key].electrolyte_density_source = reported.get("source", "reported")
            result = converted[key]
            for c in result.components:
                electrolyte[c.category][c.index]["mol_fraction"] = _fraction(c.mol_fraction)
        else:
            if not (holder.get("Li_salt") or holder.get("solvent")):
                continue
            electrolyte, _ = from_experimental(holder)
            reported = holder.get('density')
            result = convert_experimental(holder, densities=_ReportedDensities(electrolyte, densities), **options)
            if isinstance(reported, dict) and result.electrolyte_density_source == 'reported':
                result.electrolyte_density_source = reported.get('source', 'reported')
            for category, block_key in _EXPERIMENTAL_BLOCKS.items():
                block = holder.get(block_key)
                if not isinstance(block, dict):
                    continue
                materials = block.get("material") or []
                materials = [materials] if isinstance(materials, str) else materials
                fractions = [None] * len(materials)
                for c in result.components:
                    if c.category == category and c.index < len(fractions):
                        fractions[c.index] = _fraction(c.mol_fraction)
                block["mol_fraction"] = fractions
        holder["molar_composition"] = summary(result)
        evidence = [item["density"] for category in CATEGORIES for item in electrolyte.get(category) or []
                    if isinstance(item, dict) and isinstance(item.get("density"), dict)]
        if isinstance(reported, dict):
            evidence.append(reported)
        if evidence:
            holder["molar_composition"]["density_evidence"] = evidence
        counts[result.status] += 1
    return counts
