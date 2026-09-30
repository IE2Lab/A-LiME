import numpy as np
from rdkit import Chem
from rdkit.Chem import rdMolDescriptors, AllChem

def convert_mol_ratio_solvent_ratio(mol_ratio, smiles_list, densities=None):
    """
    mol_ratio: list of mol ratio of each component
    densities: list of densities of each component
    """
    if densities is None:
        densities = [1.0 for i in range(len(mol_ratio))]
    else:
        assert len(mol_ratio) == len(densities) == len(smiles_list)
    mw_list = [rdMolDescriptors.CalcExactMolWt(Chem.MolFromSmiles(smiles)) for smiles in smiles_list]
    mass_list = [mw * mol for mw, mol in zip(mw_list, mol_ratio)]
    volume_list = [mass / density for mass, density in zip(mass_list, densities)]
    volume_ratio = [str(vol) + ':' for vol in volume_list]
    return mw_list, volume_ratio

## testing
print(convert_mol_ratio_solvent_ratio([1,2], ['COC(=O)OC', 'C(C(F)(F)F)OCC(F)(F)F'], densities=[1.069, 1.404])) ## DMC, BTFE

def convert_mass_ratio_solvent_ratio(mass_ratio, densities=None):
    """
    mass_ratio: list of mass ratio of each component
    densities: list of densities of each component
    """
    if densities is None:
        densities = [1.0 for i in range(len(mass_ratio))]
    else:
        assert len(mass_ratio) == len(densities)
    # mw_list = [rdMolDescriptors.CalcExactMolWt(Chem.MolFromSmiles(smiles)) for smiles in smiles_list]
    volume_list = [mass / density for mass, density in zip(mass_ratio, densities)]
    volume_ratio = [str(vol) + ':' for vol in volume_list]
    return volume_ratio

## testing
print(convert_mass_ratio_solvent_ratio([4,6], [1.321, 1.006])) ## EC, EMC


class mixed_molar_ratio(molar_ratio, smiles_list, salt_indices, densities=None):
    """molar_ratio: list of molar ratio of each component
    salt_indices: list of indices of salt components
    densities: list of densities of each component
    """
    self.molar_ratio = molar_ratio
    self.smiles_list = smiles_list
    self.salt_indices = salt_indices
    molar_ratio_component = [(molar_ratio[i] / sum(molar_ratio)) for i in range(len(smiles_list))]
    # for i in range(len(smiles_list)):
    #     molar_ratio_component[i] = molar_ratio[i] / sum(molar_ratio)
    vol_component = [0 for i in range(len(smiles_list))]
    for i in range(len(smiles_list)):
        if i in salt_indices:
            continue
        else:
            vol_component[i] = molar_ratio_component[i] *  rdMolDescriptors.CalcExactMolWt(Chem.MolFromSmiles(smiles_list[i])) / densities[i]
        total_solv_vol = sum(vol_component)
    def get_salt_concentration(self):
