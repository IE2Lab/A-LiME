"""Decide from structure alone that something extracted as a salt is not one.

An extraction sometimes files a neutral additive or an ionic liquid under
``salts``. ``not_a_salt`` recognises both so the registry does not add them to
the lookup table with that role. It is deliberately narrow: a structure it does
not recognise is left to the extraction.
"""
from __future__ import annotations

from functools import lru_cache

NEUTRAL = 'Neutral molecule extracted as a salt'
IONIC_LIQUID = 'Ionic liquid extracted as a salt'

_NONMETALS = {1, 2, 5, 6, 7, 8, 9, 10, 14, 15, 16, 17, 18, 32, 33, 34, 35, 36, 51, 52, 53, 54, 85, 86}
_HALIDES = {9, 17, 35, 53}

# Fully substituted imidazolium: a liquid or low-melting salt with most anions.
_IMIDAZOLIUM = '[#6][n+]1cn([#6])cc1'
# These are ionic liquids with molecular anions; their halides are ordinary
# solids (cetylpyridinium chloride, the MEP-Br of zinc-bromine cells). A
# nitrogen in two rings is a spiro salt such as SBP-BF4, not a liquid.
_RING_CATIONS = (
    '[CX4][N+;R1;H0]1([CX4])CCCC1',     # pyrrolidinium
    '[CX4][N+;R1;H0]1([CX4])CCCCC1',    # piperidinium
    '[CX4][N+;R1;H0]1([CX4])CCOCC1',    # morpholinium
    '[CX4][n+]1ccccc1',                 # pyridinium
)
# Open-chain onium cations are ionic liquids only when unsymmetrical (or
# sulfonium) and paired with a sulfonylimide: TEA-BF4, TEMA-BF4 and TBA-TFSI
# are supporting salts, N1114-TFSI is a liquid.
_OPEN_ONIUM = '[N+,P+;!R;X4;H0]([CX4])([CX4])([CX4])[CX4]'
_SULFONIUM = '[S+;!R;X3]([CX4])([CX4])[CX4]'
_SULFONYLIMIDE = '[N-](S(=O)(=O))S(=O)(=O)'


@lru_cache(maxsize=None)
def _query(smarts):
    from rdkit import Chem
    return Chem.MolFromSmarts(smarts)


def _has(mol, smarts):
    return mol.HasSubstructMatch(_query(smarts))


def _unsymmetrical(cation):
    """True when the four groups on the onium centre are not all the same."""
    from rdkit import Chem
    centre = cation.GetSubstructMatch(_query(_OPEN_ONIUM))[0]
    ranks = list(Chem.CanonicalRankAtoms(cation, breakTies=False))
    return len({ranks[n.GetIdx()] for n in cation.GetAtomWithIdx(centre).GetNeighbors()}) > 1


def _is_ionic_liquid(cations, anions):
    if not cations or not anions:
        return False
    molecular_anions = not any(a.GetNumAtoms() == 1 and a.GetAtomWithIdx(0).GetAtomicNum() in _HALIDES
                               for a in anions)
    imide = all(_has(a, _SULFONYLIMIDE) for a in anions)

    def liquid(cation):
        if _has(cation, _IMIDAZOLIUM):
            return True
        if molecular_anions and any(_has(cation, ring) for ring in _RING_CATIONS):
            return True
        return imide and (_has(cation, _SULFONIUM)
                          or (_has(cation, _OPEN_ONIUM) and _unsymmetrical(cation)))
    return all(liquid(c) for c in cations)


def not_a_salt(smiles) -> str | None:
    """Why ``smiles`` cannot be a plain salt, or ``None`` when it may be one.

    Compounds containing a metal are never flagged: salts are also written
    covalently (``[Li]F``, a Grignard reagent). Nor are two different neutral
    molecules together, which is how PubChem writes a hydrochloride.
    """
    from rdkit import Chem
    mol = Chem.MolFromSmiles(smiles) if smiles else None
    if mol is None or any(a.GetAtomicNum() not in _NONMETALS for a in mol.GetAtoms()):
        return None
    fragments = Chem.GetMolFrags(mol, asMols=True)
    charges = [Chem.GetFormalCharge(f) for f in fragments]
    if not any(charges):
        # Water of hydration does not make a molecule a salt.
        distinct = {Chem.MolToSmiles(f) for f in fragments} - {'O'}
        return NEUTRAL if len(distinct) <= 1 else None
    if _is_ionic_liquid([f for f, q in zip(fragments, charges) if q > 0],
                        [f for f, q in zip(fragments, charges) if q < 0]):
        return IONIC_LIQUID
    return None
