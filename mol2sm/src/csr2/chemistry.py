"""Validation preserves stereochemistry, salts and raw recognition output."""

from rdkit import Chem, rdBase
from rdkit.Chem import rdMolDescriptors


def validate(smiles: str):
    if not isinstance(smiles, str) or not smiles.strip():
        return None, {"valid": False, "canonical_smiles": None, "warnings": ["empty_smiles"]}
    with rdBase.BlockLogs():
        mol = Chem.MolFromSmiles(smiles.strip())
    if mol is None or mol.GetNumAtoms() == 0:
        return None, {"valid": False, "canonical_smiles": None, "warnings": ["invalid_smiles"]}
    warnings = []
    if any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms()):
        warnings.append("wildcard_or_unresolved_group")
    if len(Chem.GetMolFrags(mol)) > 1:
        warnings.append("multiple_fragments")
    if any(atom.GetNumRadicalElectrons() for atom in mol.GetAtoms()):
        warnings.append("radical_atoms")
    fragments = Chem.GetMolFrags(mol, asMols=True, sanitizeFrags=False)
    return mol, {
        "valid": True,
        "canonical_smiles": Chem.MolToSmiles(mol, isomericSmiles=True),
        "formula": rdMolDescriptors.CalcMolFormula(mol),
        # Lets a consumer tell a drawn ion pair (all fragments charged) from a
        # lone ion or a stray neutral fragment picked up from an annotation.
        "formal_charge": Chem.GetFormalCharge(mol),
        "fragment_charges": [Chem.GetFormalCharge(f) for f in fragments],
        "warnings": warnings,
    }
