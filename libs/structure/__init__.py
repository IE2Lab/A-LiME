"""Chemical structure drawings in figures -> SMILES, via the mol2sm worker.

See ``backfill`` for the pipeline step, ``classifier`` for the figure
pre-screen, ``matching`` for pairing drawings with names and ``worker`` for the
separate-environment recognizer.
"""

from .backfill import backfill_structure_smiles, structure_step_enabled, unresolved_names

__all__ = ["backfill_structure_smiles", "structure_step_enabled", "unresolved_names"]
