"""Convert an electrolyte's reported amounts into mole fractions.

Papers state each component in whatever unit suits it: solvents as volume
or mass ratios, salts as molarity or molality, additives as wt% or mM,
polymer electrolytes as EO:Li. To compare electrolytes, every component is
brought to one basis here: its mole fraction of the whole electrolyte.
Salts count per formula unit (1 mol LiPF6, not 2 mol of ions) and polymers
per repeat unit (the SMILES they carry, or C2H4O for an EO ratio).

Method
------
Component i gets one unknown, n_i: its moles in some arbitrary quantity of
electrolyte. With molecular weights M (from SMILES) and densities ρ fixed,
every stated amount is a *linear* equation in those unknowns::

    DMC:BTFE = 1:2 v:v   n_DMC·M_DMC/ρ_DMC · 2 − n_BTFE·M_BTFE/ρ_BTFE · 1 = 0
    1 M LiPF6            n_LiPF6 − (1/1000) · V            V = Σ_j n_j·M_j / ρ_e  (mL)
    1 m LiTFSI           n_LiTFSI − (1/1000) · Σ_solvents n_j·M_j
    2 wt% LiNO3          n_LiNO3·M_LiNO3 − 0.02 · Σ_j n_j·M_j
    5 vol% FEC           n_FEC·M_FEC/ρ_FEC − 0.05 · (liquid volume)
    EO:Li = 20           n_EO − 20 · n_Li
    267 mg LiFSI         n_LiFSI·M_LiFSI − 0.267 · s       (s: scale, only with absolute amounts)
    204 g/100 mL solvent n_NaFSI·M_NaFSI − 2.04 · Σ_solvents n_j·M_j/ρ_j   (``basis: "solvent"``)

A composition is only defined up to scale, so the system is homogeneous and
its SVD null space holds every composition consistent with the paper:

* one dimension: the composition is fixed; mole fractions follow;
* several: information is missing. Components whose null-space rows are
  parallel still have fixed ratios to each other, so the largest such group
  is reported and the rest are marked unresolved;
* none: the stated numbers contradict each other (e.g. a 6 M salt in a
  solvent whose density leaves no room for it).

Solving the equations together, rather than converting in a fixed order,
lets any mix of units work, including ones that depend on each other (a
molar salt and a wt% additive both depend on the total mass).

Electrolyte density
-------------------
Only molarity and g/L rows need the solution density ρ_e. A reported value
is used as is; otherwise ``density_model`` decides:

``"ideal_mixing"`` (default)
    The solution volume is the sum of every component's own volume,
    n_i·M_i/ρ_i, salts included (ρ_salt: the salt's density from the
    paper/SI, data/solvent_salt_list.csv or PubChem). This stays linear in
    the unknowns, and ρ_e = Σ n_i·M_i / Σ n_i·M_i/ρ_i follows from the
    solution. A salt or additive with no density borrows the volume-weighted
    density of the solvent blend (recorded in ``assumptions``).
``"major_solvent"``
    ρ_e = density of the solvent present in the largest volume (ties: their
    volume-weighted mean).
``"solvent_mixture"``
    ρ_e = ideal-mixing density of the whole solvent blend.
``"solvent_volume"``
    No ρ_e: the solution volume is taken to equal the solvent volume
    ("1 M" read as 1 mol per litre of solvent).

Assuming ρ_e is a solvent's density ignores the mass the salt adds, so
``major_solvent`` and ``solvent_mixture`` *overestimate* the salt share,
badly at high concentration (4 M LiFSI in DME leaves room for barely a third
of the true DME); ``solvent_volume`` errs the other way. ``ideal_mixing``
gives the salt its own volume, leaving only the (smaller) non-ideal volume
change on dissolution. Results with more than 20 wt% dissolved salt carry a
warning when ρ_e rests on a solvent density.

Solvent-basis amounts
---------------------
A component may carry ``"basis": "solvent"`` (or name it in the unit, "g/100
mL solvent"): its M, g/L or g/100 g is then per amount of *solvent*, the way
solubilities are usually tabulated. Those rows use only the solvents' own
masses and densities, so they never need ρ_e. ``"basis": "solution"`` reads
g/100 g as a mass fraction. A g/g amount with no basis is left unresolved.

Conventions
-----------
* Percent and fraction units on solvents describe the solvent blend
  ("EC 30 vol%, DMC 70 vol%"); on salts/additives/fillers they describe the
  whole electrolyte (wt%: of total mass; vol%: of the liquid volume; mol%:
  of total moles). If every stated share of one kind adds up to 100 %
  across all categories ("PEO 70 wt%, LiTFSI 30 wt%"), they are read as one
  ratio instead.
* Ratio units (v:v, w:w, mol:mol) of the same kind form one group across
  categories, so "LiFSI:DME = 1:1.2 (mol)" and "EC:DMC:FEC = 45:45:10 (v)"
  work whichever category each entry landed in.
* A bare "%" is vol% for a solvent and wt% otherwise; a salt with a number
  but no unit is read as M. Both are recorded in ``assumptions``.
* A solvent with no stated amount is still an unknown: it is "the rest",
  pinned by the salts' molarity/molality. Two such solvents are not
  resolvable unless ``assume_equal_solvent_volumes`` is set.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Callable

import numpy as np

from libs.figure.component_names import parse_quantity
from libs.unit.density import DensityLookup, parse_reported_density
from libs.unit.units import (
    BASES, RATIO_KINDS, RATIO_OF_FRACTION, UnitSpec, classify_unit, on_basis, split_basis,
)
from libs.unit.repair_state import effective_unit, valid_repair

CATEGORIES = ("solvents", "salts", "additives", "fillers")
_QUANTITY_FIELD = {"solvents": "amount", "salts": "concentration", "additives": "amount",
                   "fillers": "amount"}
DENSITY_MODELS = ("ideal_mixing", "major_solvent", "solvent_mixture", "solvent_volume")
DEFAULT_DENSITY_MODEL = "ideal_mixing"
EO_UNIT_MW = 44.053  # -CH2CH2O-
_EO_POLYMER = re.compile(r"\bP?EO\b|\bPEG|poly\s*\(?\s*ethylene\s*(?:oxide|glycol)", re.I)
_CLOSES_TO_ONE = 0.015
_RANK_TOL = 1e-9
_PARALLEL_TOL = 1e-7
_CONCENTRATED = 0.20  # dissolved-salt mass fraction that triggers the ρ_e warning
# A dissolved salt that would fill more than half of the solution was not
# measured out per litre of solution: "10 M LiFSI in DMC" is 10 mol per litre of
# solvent (about 1:1.1), and read per litre of solution would be 81 mol% salt.
_MAX_SOLUTE_VOLUME = 0.50
_SOLUTION_KINDS = ("molarity", "mass_concentration")


@dataclass(eq=False)  # identity: the solver keys amounts by component
class Component:
    category: str
    name: str
    value: Any
    unit: str | None
    smiles: str | None = None
    index: int | None = None         # position in its category's list in the source
    basis: str | None = None         # "solvent" | "solution": what a concentration is per
    formula: str | None = None       # the paper's full name, when it is a formula
    mw: float | None = None
    density: float | None = None
    density_source: str | None = None
    spec: UnitSpec | None = None
    x: float | None = None           # value in the spec's base (parts, fraction, mol/L, ...)
    role: str | None = None          # "parts" (ratio group) | "own" (own equation) | "free"
    mol_fraction: float | None = None
    issue: str | None = None         # why it is unresolved

    def to_dict(self) -> dict:
        return {"category": self.category, "name": self.name, "value": self.value,
                "unit": self.unit, "SMILES": self.smiles,
                "mw": round(self.mw, 4) if self.mw else None,
                "density": self.density, "density_source": self.density_source,
                "read_as": self.spec.kind if self.spec else None,
                "mol_fraction": self.mol_fraction, "issue": self.issue}


@dataclass
class MolarComposition:
    """``status``: ok | partial | unresolved | inconsistent | empty.

    ``partial``: mole fractions are normalised over the resolved components
    only; the others carry an ``issue``.
    """
    status: str
    components: list[Component]
    electrolyte_density: float | None = None
    electrolyte_density_source: str | None = None
    assumptions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def mol_fractions(self) -> dict[str, float]:
        return {c.name: c.mol_fraction for c in self.components if c.mol_fraction is not None}

    def to_dict(self) -> dict:
        return {"status": self.status,
                "electrolyte_density": self.electrolyte_density,
                "electrolyte_density_source": self.electrolyte_density_source,
                "assumptions": self.assumptions, "warnings": self.warnings,
                "components": [c.to_dict() for c in self.components]}


# ── Molecular weight ───────────────────────────────────────────────────────

@lru_cache(maxsize=4096)
def molecular_weight(smiles: str) -> float | None:
    """Average molecular weight of a SMILES (a salt's SMILES is one formula unit)."""
    try:
        from rdkit import Chem, RDLogger
        from rdkit.Chem import Descriptors
        RDLogger.DisableLog("rdApp.*")
        mol = Chem.MolFromSmiles(smiles)
        return Descriptors.MolWt(mol) if mol is not None else None
    except Exception:
        return None


@lru_cache(maxsize=1024)
def formula_weight(name: str) -> float | None:
    """Average molecular weight of a name that is a formula ("Mg(CB11H12)2"), else ``None``."""
    from libs.SMILES.name_class import FORMULA, classify_name, formula_counts
    counts = formula_counts(name) if classify_name(name) == FORMULA else None
    if not counts:
        return None
    try:
        from rdkit import Chem
        table = Chem.GetPeriodicTable()
        return sum(table.GetAtomicWeight(element) * n for element, n in counts.items())
    except Exception:
        return None


@lru_cache(maxsize=1024)
def _atom_count(smiles: str, symbol: str) -> int:
    try:
        from rdkit import Chem
        mol = Chem.MolFromSmiles(smiles)
        return sum(a.GetSymbol() == symbol for a in mol.GetAtoms()) if mol else 0
    except Exception:
        return 0


def _local_smiles(name: str) -> str | None:
    try:
        from libs.SMILES.local_lookup import lookup_local_smiles
    except Exception:
        return None
    return lookup_local_smiles(name)


# ── Input ──────────────────────────────────────────────────────────────────

def _as_number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def collect_components(electrolyte: dict) -> list[Component]:
    """Category-list electrolyte -> components, amounts parsed from strings."""
    components = []
    for category in CATEGORIES:
        for index, item in enumerate((electrolyte or {}).get(category) or []):
            if isinstance(item, str):
                item = {"name": item}
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            raw = item.get(_QUANTITY_FIELD[category])
            if raw is None:
                raw = item.get("concentration" if category != "salts" else "amount")
            value, unit = parse_quantity(raw, item.get("unit"))
            if valid_repair(item):
                unit = effective_unit(item)
            basis = item.get("basis")
            components.append(Component(category=category, name=item["name"].strip(),
                                        value=value, unit=unit, index=index,
                                        basis=basis if basis in BASES else None,
                                        smiles=item.get("SMILES") or item.get("smiles"),
                                        formula=item.get("full_name") or item["name"]))
    return components


def from_experimental(entry: dict) -> tuple[dict, float | None]:
    """The experimental miner's electrolyte -> (category-list electrolyte, reported ρ_e).

    ``{"Li_salt": {"material": [...], "concentration": [...], "unit": [...]},
    "solvent": {"material": [...], "solvent_volume_ratio": [...], "unit": [...]},
    "density": {"value", "unit"}}``. Solvent units "v"/"v%"/"wt%" keep their
    meaning; additive salts sit in ``Li_salt`` with their own unit.
    """
    def rows(block, value_key):
        if not isinstance(block, dict):
            return []
        names = block.get("material") or []
        names = [names] if isinstance(names, str) else names
        values = block.get(value_key) or []
        units = block.get("unit") or []
        values = values if isinstance(values, list) else [values] * len(names)
        units = units if isinstance(units, list) else [units] * len(names)
        return [(n, values[i] if i < len(values) else None, units[i] if i < len(units) else None)
                for i, n in enumerate(names)]

    electrolyte = {
        "salts": [{"name": n, "concentration": v, "unit": u}
                  for n, v, u in rows(entry.get("Li_salt"), "concentration")],
        "solvents": [{"name": n, "amount": v, "unit": u}
                     for n, v, u in rows(entry.get("solvent"), "solvent_volume_ratio")],
        "additives": [], "fillers": [],
    }
    for category, key in (("salts", "Li_salt"), ("solvents", "solvent")):
        block = entry.get(key) or {}
        for index, item in enumerate(electrolyte[category]):
            for field in ("SMILES", "density", "mol_fraction"):
                values = block.get(field) or []
                if isinstance(values, list) and index < len(values):
                    item[field] = values[index]
            repair = (block.get('unit_repairs') or {}).get(str(index))
            if repair:
                item['unit_repair'] = repair
            inspection = (block.get('unit_inspections') or {}).get(str(index))
            if inspection:
                item['unit_inspection'] = inspection
    return electrolyte, parse_reported_density(entry.get("density"))


# ── Conversion ─────────────────────────────────────────────────────────────

class _Missing(Exception):
    """A row needs something (a density) that component ``comp`` lacks."""

    def __init__(self, comp: Component, reason: str):
        super().__init__(reason)
        self.comp, self.reason = comp, reason


def convert_electrolyte(electrolyte: dict, *, densities: DensityLookup | None = None,
                        electrolyte_density: float | None = None,
                        density_model: str = DEFAULT_DENSITY_MODEL,
                        assume_equal_solvent_volumes: bool = False,
                        smiles_resolver: Callable[[str], str | None] | None = _local_smiles,
                        ) -> MolarComposition:
    """Mole fractions for one category-list electrolyte (see module docstring)."""
    if density_model not in DENSITY_MODELS:
        raise ValueError(f"density_model must be one of {DENSITY_MODELS}")
    components = collect_components(electrolyte)
    result = MolarComposition("empty", components)
    if not components:
        return result
    densities = densities if densities is not None else DensityLookup()

    _read_units(components, result, assume_equal_solvent_volumes)
    _resolve_weights(components, result, smiles_resolver)
    active = [c for c in components if c.issue is None]
    for kind in RATIO_OF_FRACTION:
        shares = [c for c in active if c.role == "own" and c.spec.kind == kind]
        if shares and len(shares) < len(active) and sum(c.x for c in shares) >= 1 - 1e-9:
            # Shares of the whole that already fill it leave nothing for the
            # rest; the null space alone cannot see this (it allows negatives).
            result.status = "inconsistent"
            result.warnings.append(f"{kind.replace('_', ' ')}s of {', '.join(c.name for c in shares)} "
                                   "add up to 100 % or more with other components present")
            return result

    active, rho_e, source, rows, uses_scale = _equations(active, densities, electrolyte_density,
                                                         density_model)
    amounts, inconsistent = _solve(active, rows, uses_scale)
    if inconsistent and source not in (None, "reported", "solvent_volume"):
        # A salt heavier per litre than the approximated solution (8 M LiFSI
        # in DME at 0.87 g/mL), or bulkier than a litre at its own density,
        # has no solution; the solvent-volume reading always has one.
        retry = _equations(active, densities, None, "solvent_volume")
        retry_amounts, retry_inconsistent = _solve(retry[0], retry[3], retry[4])
        if not retry_inconsistent:
            why = (f"electrolyte density {rho_e:.3f} g/mL ({source})" if source != "ideal_mixing"
                   else "the summed component volumes (ideal_mixing)")
            result.warnings.append(
                f"no composition fits {why}: the dissolved salt outweighs it; "
                "fell back to solution volume = solvent volume")
            active, rho_e, source, rows, uses_scale = retry
            amounts, inconsistent = retry_amounts, retry_inconsistent
    blend = None
    if source == "ideal_mixing":
        # rho_e was only the blend density lent to components without one.
        blend, rho_e = rho_e, (None if inconsistent else _mixture_density(amounts, rho_e))
    result.electrolyte_density, result.electrolyte_density_source = rho_e, source
    _finish(result, active, amounts, inconsistent, rho_e, source, blend)
    for comp in components:
        if comp.density_source and comp.density_source.startswith('empirical:'):
            result.assumptions.append(
                f'{comp.name}: liquid density {comp.density:.6g} g/mL estimated by {comp.density_source}')
    return result


def _equations(active, densities, reported, model):
    """``(active, ρ_e, source, rows, uses_scale)``, dropping components whose
    rows need something they lack (their ``issue`` says what) and retrying."""
    while True:
        try:
            rho_e, source = _electrolyte_density(active, densities, reported, model)
            rows, uses_scale = _build_rows(active, densities, rho_e, model, source)
            return active, rho_e, source, rows, uses_scale
        except _Missing as missing:
            missing.comp.issue = missing.reason
            active = [c for c in active if c is not missing.comp]


def convert_experimental(entry: dict, **kwargs) -> MolarComposition:
    """:func:`convert_electrolyte` for the experimental miner's schema."""
    electrolyte, reported = from_experimental(entry)
    if reported is not None and kwargs.get("electrolyte_density") is None:
        kwargs["electrolyte_density"] = reported
    return convert_electrolyte(electrolyte, **kwargs)


def _read_units(components, result, assume_equal_solvent_volumes):
    """Give every component a UnitSpec, a base value ``x`` and a ``role``."""
    for c in components:
        number = _as_number(c.value)
        if c.value is not None and number is None:
            c.issue = f"amount {c.value!r} could not be read as a number"
            continue
        spec = classify_unit(c.unit)
        if spec is None:
            # "g/100 mL solvent": the trailing word is the basis, not the unit.
            bare, named = split_basis(c.unit)
            spec = classify_unit(bare) if named else None
            if spec is not None and c.basis is None:
                c.basis = named
        spec = on_basis(spec, c.basis)
        if number is None:
            if c.category == "solvents":
                c.role = "free"  # "the rest": pinned by other rows
            else:
                c.issue = "no amount reported"
            continue
        if spec is None and c.unit is None and c.category == "salts":
            spec = UnitSpec("molarity")
            result.assumptions.append(f"{c.name}: no unit, read as M")
        if spec is None and c.unit is None and c.category == "solvents":
            sibling = {s for s in (classify_unit(o.unit) for o in components
                                   if o.category == "solvents" and o is not c) if s}
            spec = sibling.pop() if len(sibling) == 1 else UnitSpec("volume_ratio")
            result.assumptions.append(f"{c.name}: no unit, read as {spec.kind.replace('_', ' ')}")
        if spec is None:
            c.issue = f"unit {c.unit!r} not understood" if c.unit else "no unit reported"
            continue
        if spec.kind == "mass_per_mass":
            c.issue = (f"{c.unit!r} does not say whether it is per mass of solvent or of "
                       "solution")
            continue
        if spec.kind == "percent":
            kind = "volume_fraction" if c.category == "solvents" else "mass_fraction"
            spec = UnitSpec(kind, spec.scale)
            result.assumptions.append(f"{c.name}: bare % read as {'vol%' if kind[0] == 'v' else 'wt%'}")
        c.spec, c.x = spec, number * spec.scale

    # Shares: a solvent's share is of the blend -> parts. Everything else is
    # a share of the whole, unless the stated shares close to 1 across all
    # categories, in which case they are one ratio.
    for kind, ratio_kind in RATIO_OF_FRACTION.items():
        members = [c for c in components if c.issue is None and c.spec and c.spec.kind == kind]
        solvents = [c for c in members if c.category == "solvents"]
        others = [c for c in members if c.category != "solvents"]
        closes = lambda group: len(group) >= 2 and abs(sum(c.x for c in group) - 1) <= _CLOSES_TO_ONE
        if others and not closes(solvents) and closes(members):
            solvents, others = members, []
        for c in solvents:
            c.spec, c.role = UnitSpec(ratio_kind), "parts"
        for c in others:
            c.role = "own"
    for c in components:
        if c.issue is None and c.spec and c.spec.kind in RATIO_KINDS:
            c.role = "parts"
        elif c.issue is None and c.spec and c.role is None:
            c.role = "own"

    free = [c for c in components if c.issue is None and c.role == "free"]
    if assume_equal_solvent_volumes and len(free) >= 2:
        for c in free:
            c.spec, c.x, c.role = UnitSpec("volume_ratio"), 1.0, "parts"
        result.assumptions.append(
            "solvents without a ratio assumed equal by volume: " + ", ".join(c.name for c in free))


def _resolve_weights(components, result, smiles_resolver):
    eo_rows = [c for c in components if c.issue is None and c.spec and c.spec.kind == "eo_ratio"]
    polymers = [c for c in components if c.category in ("solvents", "fillers", "additives")
                and _EO_POLYMER.search(c.name)]
    for c in eo_rows:
        if len(polymers) != 1:
            c.issue = f"{c.spec.cation} ratio given but {len(polymers)} EO polymers found"
    if any(c.issue is None for c in eo_rows):
        polymer = polymers[0]
        polymer.mw = EO_UNIT_MW
        if polymer.issue == "no amount reported":
            polymer.issue, polymer.role = None, "free"
        result.assumptions.append(f"{polymer.name}: counted per EO repeat unit (44.05 g/mol)")

    for c in components:
        if c.mw is not None:
            continue
        if not c.smiles and smiles_resolver is not None and c.issue is None:
            c.smiles = smiles_resolver(c.name)
        # A defined composition is enough for a molecular weight, without a structure.
        c.mw = molecular_weight(c.smiles) if c.smiles else formula_weight(str(c.formula or c.name))
        if c.mw is None and c.issue is None:
            c.issue = "no molecular weight (SMILES missing or invalid)"


def _own_density(comp: Component, densities: DensityLookup, why: str) -> float:
    if comp.density is None:
        comp.density, comp.density_source = densities.lookup(comp.name, comp.smiles, category=comp.category)
    if comp.density is None:
        raise _Missing(comp, f"density of {comp.name} unknown (needed for {why})")
    return comp.density


def _known_density(comp: Component, densities: DensityLookup) -> float | None:
    """Like :func:`_own_density`, but a miss is an answer, not a gap."""
    if comp.density is None:
        comp.density, comp.density_source = densities.lookup(comp.name, comp.smiles, category=comp.category)
    return comp.density


def _mixture_density(amounts, blend):
    """Σ mass / Σ volume over the solved amounts (ideal mixing)."""
    mass = sum(n * c.mw for c, n in amounts.items())
    volume = sum(n * c.mw / (c.density if c.density is not None else blend)
                 for c, n in amounts.items())
    return mass / volume if volume > 0 else None


def _electrolyte_density(active, densities, reported, model):
    """ρ_e (g/mL) and its source, or ``(None, None)`` when no row needs it.

    For ``ideal_mixing`` the value returned is the solvent-blend density lent
    to components without a density of their own (``None`` if none lacks one).
    """
    needs = [c for c in active if c.spec and c.spec.kind in _SOLUTION_KINDS]
    if not needs:
        return None, None
    if reported is not None:
        return reported, "reported"
    if model == "solvent_volume":
        return None, "solvent_volume"
    if model == "ideal_mixing":
        lacking = [c for c in active
                   if c.category != "solvents" and _known_density(c, densities) is None]
        if not lacking:
            return None, "ideal_mixing"
        try:
            rho, _ = _solvent_blend_density(active, needs, densities, "solvent_mixture")
        except _Missing as missing:
            raise _Missing(lacking[0], f"density of {lacking[0].name} unknown and no solvent "
                                       f"blend density to stand in ({missing.reason})")
        return rho, "ideal_mixing"
    return _solvent_blend_density(active, needs, densities, model)


def _solvent_blend_density(active, needs, densities, model):
    """ρ of the major solvent(s) or of the whole blend, from the solvent proportions."""
    # Solvent proportions without the rows that need ρ_e.
    first_pass = [c for c in active if c not in needs]
    solvents = [c for c in first_pass if c.category == "solvents"]
    if not solvents:
        raise _Missing(needs[0], "electrolyte density unknown and no solvent to approximate it")
    for s in solvents:
        try:
            _own_density(s, densities, "the electrolyte density")
        except _Missing as missing:
            raise _Missing(needs[0], missing.reason)
    rows, uses_scale = _build_rows(first_pass, densities, None, model)
    amounts, inconsistent = _solve(first_pass, rows, uses_scale)
    if inconsistent or any(s not in amounts for s in solvents):
        raise _Missing(needs[0], "electrolyte density unknown: solvent proportions not resolved")
    volume = {s: amounts[s] * s.mw / s.density for s in solvents}
    if model == "major_solvent":
        top = max(volume.values())
        chosen = [s for s in solvents if volume[s] >= top * (1 - 1e-6)]
        label = "major_solvent:" + "+".join(s.name for s in chosen)
    else:
        chosen, label = solvents, "solvent_mixture"
    rho = sum(amounts[s] * s.mw for s in chosen) / sum(volume[s] for s in chosen)
    return rho, label


def _build_rows(active, densities, rho_e, model, source=None):
    """Equations as coefficient vectors over ``active`` (+ a trailing scale column)."""
    index = {id(c): k for k, c in enumerate(active)}
    solvents = [c for c in active if c.category == "solvents"]
    rows, absolute = [], []

    def moles(c):
        return {index[id(c)]: 1.0}

    def mass(c):
        return {index[id(c)]: c.mw}

    def volume(c, why):
        return {index[id(c)]: c.mw / _own_density(c, densities, why)}

    def total(term, members):
        out = {}
        for m in members:
            for k, v in term(m).items():
                out[k] = out.get(k, 0.0) + v
        return out

    def equation(left, factor, right, scale=0.0):
        coeffs = dict(left)
        for k, v in right.items():
            coeffs[k] = coeffs.get(k, 0.0) - factor * v
        rows.append((coeffs, scale))

    def on_behalf_of(c, build):
        """Build a term for ``c``; a density it borrows from others is ``c``'s gap."""
        try:
            return build()
        except _Missing as missing:
            raise _Missing(c, missing.reason) from None

    liquids = solvents + [c for c in active if c.role == "own" and c.spec.kind == "volume_fraction"]

    def liquid_volume(c):
        return on_behalf_of(c, lambda: total(
            lambda m: volume(m, f"the liquid volume behind {c.name}'s vol%"), liquids))

    def component_volume(m, why):
        if m.category != "solvents" and m.density is None:
            if rho_e is None:
                raise _Missing(m, f"density of {m.name} unknown (needed for {why})")
            return {index[id(m)]: m.mw / rho_e}  # the solvent blend stands in
        return volume(m, why)

    def solution_volume(c):
        if source == "ideal_mixing":
            return on_behalf_of(c, lambda: total(
                lambda m: component_volume(m, f"the solution volume of {c.name}"), active))
        if model == "solvent_volume" and rho_e is None:
            return on_behalf_of(c, lambda: total(
                lambda s: volume(s, f"the solution volume of {c.name}"), solvents))
        if rho_e is None:
            raise _Missing(c, "electrolyte density unknown")
        return {k: v / rho_e for k, v in total(mass, active).items()}

    # Ratio groups: one per kind, across categories.
    for kind in RATIO_KINDS:
        members = [c for c in active if c.role == "parts" and c.spec.kind == kind]
        ref = next((c for c in members if c.x > 0), None)
        if ref is None:
            continue
        per_part = {"volume_ratio": lambda c: volume(c, "a volume ratio"),
                    "mass_ratio": mass, "mole_ratio": moles}[kind]
        ref_term = per_part(ref)
        for c in members:
            if c is not ref:
                equation({k: v * ref.x for k, v in per_part(c).items()}, c.x, ref_term)

    for c in active:
        if c.role != "own":
            continue
        kind, x = c.spec.kind, c.x
        if kind == "mass_fraction":
            equation(mass(c), x, total(mass, active))
        elif kind == "mole_fraction":
            equation(moles(c), x, total(moles, active))
        elif kind == "volume_fraction":
            equation(volume(c, "a vol%"), x, liquid_volume(c))
        elif kind == "molarity":
            equation(moles(c), x / 1000.0, solution_volume(c))
        elif kind == "mass_concentration":
            equation(mass(c), x / 1000.0, solution_volume(c))
        elif kind == "molality":
            if not solvents:
                raise _Missing(c, "molality given but no solvent")
            equation(moles(c), x / 1000.0, total(mass, solvents))
        elif kind in ("moles_per_solvent_volume", "mass_per_solvent_volume",
                      "mass_per_solvent_mass"):
            others = [s for s in solvents if s is not c]
            if not others:
                raise _Missing(c, "amount is per amount of solvent but no solvent is listed")
            if kind == "mass_per_solvent_mass":
                equation(mass(c), x, total(mass, others))
            else:
                per_volume = on_behalf_of(c, lambda: total(
                    lambda s: volume(s, f"the solvent volume behind {c.name}"), others))
                equation(moles(c) if kind == "moles_per_solvent_volume" else mass(c),
                         x / 1000.0, per_volume)
        elif kind == "amount":
            absolute.append((moles(c), x))
        elif kind == "mass":
            absolute.append((mass(c), x))
        elif kind == "volume":
            absolute.append((volume(c, "an absolute volume"), x))
        elif kind == "eo_ratio":
            polymer = next((p for p in active if p.mw == EO_UNIT_MW and _EO_POLYMER.search(p.name)),
                           None)
            if polymer is None:
                raise _Missing(c, "EO polymer for the EO ratio is unresolved")
            # Cations per formula unit: EO:Li counts Li, so Li2S carries 2.
            per_formula = (_atom_count(c.smiles, c.spec.cation) if c.smiles else 0) or 1
            equation(moles(polymer), x * per_formula, moles(c))
    for coeffs, x in absolute:
        rows.append((coeffs, -x))
    return rows, bool(absolute)


def _solve(active, rows, uses_scale):
    """``({component: moles}, inconsistent)`` for the best-determined group."""
    n = len(active)
    if n == 0:
        return {}, False
    width = n + (1 if uses_scale else 0)
    A = np.zeros((max(len(rows), 1), width))
    for r, (coeffs, scale) in enumerate(rows):
        for k, v in coeffs.items():
            A[r, k] += v
        if uses_scale:
            A[r, n] = scale
    norms = np.linalg.norm(A, axis=1)
    A[norms > 0] /= norms[norms > 0, None]

    _, sigma, vh = np.linalg.svd(A, full_matrices=True)
    top = sigma.max() if sigma.size and sigma.max() > 0 else 1.0
    rank = int((sigma > _RANK_TOL * top).sum())
    if rank == width:  # only the zero composition fits: contradictory inputs
        best = vh[-1][:n]
        best = best if best.sum() >= 0 else -best
        return {c: float(v) for c, v in zip(active, best)}, True

    null = vh[rank:].T[:n]  # component rows of the null-space basis
    lengths = np.linalg.norm(null, axis=1)
    scale = lengths.max()
    groups: list[tuple[np.ndarray, list[int]]] = []
    zeros = []
    for i in range(n):
        if lengths[i] <= 1e-12 * scale:
            zeros.append(i)
            continue
        u = null[i] / lengths[i]
        for direction, members in groups:
            if abs(float(direction @ u)) > 1 - _PARALLEL_TOL:
                members.append(i)
                break
        else:
            groups.append((u, [i]))
    if not groups:
        return {}, True
    solvent_count = lambda members: sum(active[i].category == "solvents" for i in members)
    direction, members = max(groups, key=lambda g: (len(g[1]), solvent_count(g[1])))
    values = np.array([float(null[i] @ direction) for i in members])
    if values.sum() < 0:
        values = -values
    if (values < -1e-9 * np.abs(values).max()).any():
        return {active[i]: float(v) for i, v in zip(members, values)}, True
    amounts = {active[i]: max(float(v), 0.0) for i, v in zip(members, values)}
    amounts.update({active[i]: 0.0 for i in zeros})
    return amounts, False


def _finish(result, active, amounts, inconsistent, rho_e, source, blend=None):
    components = result.components
    for c in active:
        if c not in amounts and c.issue is None:
            c.issue = "amount not fixed relative to the other components"
    if inconsistent and len(active) == 1 and active[0].role == "own":
        # A lone "2.5 % ASA": its share is of components nobody extracted.
        active[0].issue = "only component with an amount; its share refers to unlisted components"
        result.status = "unresolved"
        return
    if inconsistent:
        result.status = "inconsistent"
        negative = [c.name for c, v in amounts.items() if v < 0]
        result.warnings.append(
            "stated amounts contradict each other" +
            (f" (negative amount implied for {', '.join(negative)}"
             f"{'; electrolyte density too low for the dissolved salt?' if rho_e else ''})"
             if negative else ""))
        for c in components:
            c.mol_fraction = None
        return
    resolved = [c for c in components if c in amounts]
    total = sum(amounts[c] for c in resolved)
    if len(resolved) < min(2, len(components)) or total <= 0:
        result.status = "unresolved"
        return
    for c in resolved:
        c.mol_fraction = amounts[c] / total
    result.status = "ok" if len(resolved) == len(components) else "partial"

    if source == "ideal_mixing":
        volumes = {c: amounts[c] * c.mw / (c.density if c.density is not None else blend) for c in resolved}
        dissolved = [c for c in resolved if c.spec and c.spec.kind in _SOLUTION_KINDS and c.density is not None]
        share = sum(volumes[c] for c in dissolved) / sum(volumes.values())
        if share > _MAX_SOLUTE_VOLUME:
            names = ", ".join(c.name for c in dissolved)
            result.status = "unresolved"
            result.electrolyte_density = result.electrolyte_density_source = None
            result.warnings.append(
                f"{names} alone would fill {100 * share:.0f} % of the solution at the stated concentration, "
                "which is therefore probably not per litre of solution; mole fractions withheld")
            for c in components:
                c.mol_fraction = None
            for c in dissolved:
                c.issue = "stated concentration is not plausible per litre of solution"
            return
    solutes = [c for c in resolved if c.spec and c.spec.kind in _SOLUTION_KINDS]
    all_mass = sum(amounts[c] * c.mw for c in resolved)
    salt_mass = sum(amounts[c] * c.mw for c in solutes)
    concentrated = all_mass and salt_mass / all_mass > _CONCENTRATED
    if source == "ideal_mixing":
        borrowed = [c for c in resolved if c.category != "solvents" and c.density is None]
        result.assumptions.append(
            "solution volume taken as the sum of the component volumes (ideal mixing)"
            + (f": electrolyte density {rho_e:.4g} g/mL" if rho_e else ""))
        for c in borrowed:
            result.assumptions.append(f"no density for {c.name}: its volume taken at the solvent "
                                      f"blend density ({blend:.4g} g/mL)")
        if concentrated and any(c in borrowed for c in solutes):
            result.warnings.append(
                f"{100 * salt_mass / all_mass:.0f} wt% dissolved solute without a density of its "
                "own: the salt share is likely overestimated; add the salt's density to "
                "data/solvent_salt_list.csv")
        return
    if rho_e is not None and source != "reported":
        if concentrated:
            result.warnings.append(
                f"electrolyte density approximated ({source}, {rho_e:.3f} g/mL) with "
                f"{100 * salt_mass / all_mass:.0f} wt% dissolved solute: the salt share is "
                "likely overestimated; a reported density or density_model='ideal_mixing' "
                "is more reliable here")
        result.assumptions.append(f"electrolyte density taken as {rho_e:.4g} g/mL ({source})")
    elif source == "solvent_volume":
        result.assumptions.append("solution volume taken as the solvent volume")
