"""Conservative, versioned identities for solvent and salt registration."""
from functools import lru_cache

STANDARDIZATION = 'rdkit-cleanup-isomeric-v1'


def standardized_smiles(smiles: str) -> str | None:
    """Normalize equivalent encodings without discarding salt fragments.

    Keep charge, stoichiometry, stereochemistry, isotopes and water of hydration.
    Do not apply FragmentParent, Uncharger or tautomer/stereo parent operations.
    Invalid/query structures and unsupported enhanced stereo are not identities.
    RDKit is required: never fall back to comparing unstandardized strings.
    """
    if not isinstance(smiles, str) or not smiles.strip():
        return None
    return _standardized_smiles(smiles.strip())


@lru_cache(maxsize=8192)
def _standardized_smiles(smiles):
    from rdkit import Chem, rdBase
    from rdkit.Chem.MolStandardize import rdMolStandardize

    with rdBase.BlockLogs():
        try:
            params = Chem.SmilesParserParams()
            params.parseName = False
            mol = Chem.MolFromSmiles(smiles.strip(), params)
            if mol is None or not mol.GetNumAtoms() or mol.GetStereoGroups():
                return None
            if any(a.GetAtomicNum() == 0 or a.HasQuery() for a in mol.GetAtoms()):
                return None
            for atom in mol.GetAtoms():
                atom.SetAtomMapNum(0)
            mol = rdMolStandardize.Cleanup(mol)
            return Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)
        except (ValueError, RuntimeError):
            return None
