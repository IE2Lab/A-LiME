"""Individual ions from a resolved salt, without guessing bonds or splitting names."""
from __future__ import annotations

from libs.SMILES.standardize import standardized_smiles


# Conventional labels for common ions when starting with a sparse lookup table.
_LABELS = {
    '[NH4+]': ('NH4', 'ammonium'),
    'CC[N+](CC)(CC)CC': ('TEA', 'tetraethylammonium'),
    '[F-]': ('F', 'fluoride'),
    '[Cl-]': ('Cl', 'chloride'),
    '[Br-]': ('Br', 'bromide'),
    '[I-]': ('I', 'iodide'),
    '[OH-]': ('OH', 'hydroxide'),
    'O=[N+]([O-])[O-]': ('NO3', 'nitrate'),
    'O=S(=O)([O-])[O-]': ('SO4', 'sulfate'),
    'F[B-](F)(F)F': ('BF4', 'tetrafluoroborate'),
    'F[P-](F)(F)(F)(F)F': ('PF6', 'hexafluorophosphate'),
}
_ELEMENT_CATIONS = {
    '[Li+]', '[Na+]', '[K+]', '[Rb+]', '[Cs+]', '[Ag+]',
    '[Be+2]', '[Mg+2]', '[Ca+2]', '[Sr+2]', '[Ba+2]', '[Zn+2]', '[Al+3]',
}


def _labels(fragment, smiles, charge):
    from rdkit import Chem
    from rdkit.Chem.rdMolDescriptors import CalcMolFormula

    if smiles in _LABELS:
        return _LABELS[smiles]
    atom = fragment.GetAtomWithIdx(0)
    if (charge > 0 and fragment.GetNumAtoms() == 1
            and not atom.GetTotalNumHs() and not atom.GetIsotope()):
        # A bare symbol would make Fe(II) and Fe(III) indistinguishable.
        if smiles not in _ELEMENT_CATIONS:
            return atom.GetSymbol() + (str(charge) if charge > 1 else '') + '+', ''
        element = Chem.GetPeriodicTable().GetElementName(atom.GetAtomicNum())
        return atom.GetSymbol(), element.lower() + ' ion'
    # A salt's acronym may be paper-specific. Use the charged formula instead.
    return '', CalcMolFormula(fragment, separateIsotopes=True)


def _charged_fragments(smiles):
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles) if smiles else None
    if mol is None:
        return {}
    for atom in mol.GetAtoms():
        atom.SetAtomMapNum(0)
    ions = {}
    for fragment in Chem.GetMolFrags(mol, asMols=True):
        charge = Chem.GetFormalCharge(fragment)
        if charge:
            ions[Chem.MolToSmiles(fragment)] = (fragment, charge)
    return ions


def salt_ions(smiles):
    """Yield distinct ion identities and CSV fields for an accepted salt."""
    # Split before standardizing: metal disconnection can break a complex
    # anion such as [AlCl4]- into Al3+ and four chloride ions.
    ions = _charged_fragments(smiles)
    if not ions:
        # Cleanup can resolve a covalently written salt such as [Li]F.
        ions = _charged_fragments(standardized_smiles(smiles))
    charges = [charge for _, charge in ions.values()]
    if not charges or not (min(charges) < 0 < max(charges)):
        return

    for raw, (fragment, charge) in ions.items():
        key = standardized_smiles(raw)
        if not key:
            continue
        # Keep the connected structure in the CSV even if cleanup broke it.
        structure = raw if '.' in key else key
        abbr, name = _labels(fragment, structure, charge)
        yield key, {'category': 'cation' if charge > 0 else 'anion',
                    'smiles': structure, 'abbr': abbr, 'name': name}
