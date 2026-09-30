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

from libs.unit.density import DensityLookup
from libs.unit.molar import CATEGORIES, MolarComposition, convert_electrolyte, convert_experimental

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
        if isinstance(electrolyte, dict) and any(electrolyte.get(c) for c in CATEGORIES):
            yield "categories", node
        for key, value in node.items():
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
    fields = ("name", "amount", "concentration", "unit", "SMILES", "smiles")
    return json.dumps({cat: [{k: i.get(k) for k in fields} if isinstance(i, dict) else repr(i)
                             for i in electrolyte.get(cat) or []] for cat in CATEGORIES},
                      sort_keys=True, default=str)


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
        if schema == "categories":
            electrolyte = holder["electrolyte"]
            key = _signature(electrolyte)
            if key not in converted:
                converted[key] = convert_electrolyte(electrolyte, densities=densities, **options)
            result = converted[key]
            for c in result.components:
                electrolyte[c.category][c.index]["mol_fraction"] = _fraction(c.mol_fraction)
        else:
            if not (holder.get("Li_salt") or holder.get("solvent")):
                continue
            result = convert_experimental(holder, densities=densities, **options)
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
        counts[result.status] += 1
    return counts
