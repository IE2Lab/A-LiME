"""Solubility evidence that is not a number on an axis or in a table cell.

``libs.solubility.prompt`` holds the extraction rule shared by the table and
in-text prompts; ``libs.solubility.photos`` reads vial photographs through
their captions. The conversion of every solubility to a mole fraction is in
``libs.unit.solubility``.
"""

from libs.solubility.prompt import SOLUBILITY_RULES

__all__ = ["SOLUBILITY_RULES"]
