"""Electrolyte unit conversion: every component's amount -> mole fraction.

``convert_electrolyte`` (category-list schema) and ``convert_experimental``
(the experimental miner's ``Li_salt`` / ``solvent`` schema) are the entry
points; ``python -m libs.unit`` runs them over extracted_data.json files.
"""

from libs.unit.annotate import annotate_molar_composition, iter_electrolytes
from libs.unit.density import DensityLookup, parse_density_text, parse_reported_density
from libs.unit.molar import (
    DENSITY_MODELS, Component, MolarComposition, convert_electrolyte, convert_experimental,
    from_experimental, molecular_weight,
)
from libs.unit.solubility import annotate_solubility, convert_solubility
from libs.unit.units import UnitSpec, classify_unit

__all__ = [
    "DENSITY_MODELS", "Component", "DensityLookup", "MolarComposition", "UnitSpec",
    "annotate_molar_composition", "annotate_solubility", "convert_solubility", "iter_electrolytes",
    "classify_unit", "convert_electrolyte", "convert_experimental", "from_experimental",
    "molecular_weight", "parse_density_text", "parse_reported_density",
]
