"""Neutral molecules and ionic liquids must not enter the lookup table as salts."""
import csv
from pathlib import Path

import pytest

from libs.SMILES.registry import HEADERS, remember_density, update_registry
from libs.SMILES.salt_check import IONIC_LIQUID, NEUTRAL, not_a_salt
from libs.SMILES.standardize import standardized_smiles

ANTHRANILAMIDE = 'NC(=O)c1ccccc1N'
EMIMBF4 = 'CCn1cc[n+](C)c1.F[B-](F)(F)F'
TEABF4 = 'CC[N+](CC)(CC)CC.F[B-](F)(F)F'
BF4 = '.F[B-](F)(F)F'
TFSI = '.O=S(=O)([N-]S(=O)(=O)C(F)(F)F)C(F)(F)F'


@pytest.mark.parametrize('smiles', [
    ANTHRANILAMIDE,
    'O=C1OCC(F)O1',                # FEC
    '[NH3+]CC(=O)[O-]',            # glycine zwitterion: charged atoms, neutral molecule
    'O=[N+]([O-])c1ccccc1',        # nitro group
    'O.NCC(=O)O',                  # hydrate
])
def test_neutral_molecules_are_recognised(smiles):
    assert not_a_salt(standardized_smiles(smiles)) == NEUTRAL


@pytest.mark.parametrize('smiles', [
    EMIMBF4,
    'CCCCn1cc[n+](C)c1.[Cl-]',          # BMIM-Cl
    'C[n+]1ccn(CCO)c1' + TFSI,          # HO-EMIM-TFSI
    'CCCC[N+]1(C)CCCC1' + TFSI,         # Pyr14-TFSI
    'C[N+]1(C)CCCC1' + BF4,             # DMP-BF4
    'CCC[N+]1(C)CCCCC1' + TFSI,         # PP13-TFSI
    'CCCC[n+]1ccccc1' + BF4,            # butylpyridinium-BF4
    'CCCC[N+](C)(C)C' + TFSI,           # N1114-TFSI
    'CC[S+](CC)CC' + TFSI,              # S222-TFSI
])
def test_ionic_liquids_are_recognised(smiles):
    assert not_a_salt(standardized_smiles(smiles)) == IONIC_LIQUID


@pytest.mark.parametrize('smiles', [
    '[Li+].[Cl-]', '[Li]F', '[K+].[OH-]', '[Zn+2].[O-]S(=O)(=O)[O-]',
    'CCC[CH2][Mg][CH2]CCC',                       # covalently written metal compounds
    '[Cl][Mg][c]1ccccc1',
    '[NH4+].[Cl-]',
    TEABF4,
    'CC[N+](C)(CC)CC' + BF4,                      # TEMA-BF4
    'C1CC[N+]2(C1)CCCC2' + BF4,                   # SBP-BF4, a spiro supporting salt
    'CCCC[N+](CCCC)(CCCC)CCCC' + TFSI,            # TBA-TFSI
    'CC[N+]1(C)CCCC1.[Br-]',                      # MEP-Br, zinc-bromine complexing agent
    'CCCCCCCCCCCCCCCC[n+]1ccccc1.[Cl-]',          # cetylpyridinium chloride
    'CCCCCCCCCCCC[N+](C)(C)C.[Cl-]',              # DTAC
    'NCC(=O)O.Cl',                                # hydrochloride as PubChem writes it
    'CCn1cc[n+](C)c1.[Li+]' + BF4 + BF4,          # lithium salt in an ionic liquid
])
def test_salts_are_left_alone(smiles):
    assert not_a_salt(standardized_smiles(smiles)) is None


def test_no_plain_salt_already_in_the_table_would_be_blocked():
    table = Path(__file__).resolve().parents[1] / 'data/solvent_salt_list.csv'
    with table.open(newline='', encoding='utf-8-sig') as stream:
        salts = [r for r in csv.DictReader(stream) if r['category'] == 'salt']
    assert len(salts) > 100
    assert [r['name'] or r['abbr'] for r in salts if not_a_salt(standardized_smiles(r['smiles']))] == []


# ── In the registry ──────────────────────────────────────────────────────

def make_table(tmp_path, *entries):
    path = tmp_path / 'chemicals.csv'
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(entries)
    return path


def salt(name, smiles, **extra):
    return dict(name=name, SMILES=smiles, smiles_source='pubchem', doi='10.test/new',
                **{'category': 'salt', **extra})


def rows(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def test_registry_blocks_both_cases_and_still_adds_salts(tmp_path):
    table = make_table(tmp_path)
    report = update_registry([salt('anthranilamide', ANTHRANILAMIDE), salt('EMIMBF4', EMIMBF4),
                              salt('TEABF4', TEABF4)], table=table, write=True)
    assert [(d['status'], d.get('reason')) for d in report['decisions']] == [
        ('blocked', NEUTRAL), ('blocked', IONIC_LIQUID), ('added', None)]
    assert [(r['abbr'], r['category']) for r in rows(table)] == [
        ('TEABF4', 'salt'), ('TEA', 'cation'), ('BF4', 'anion')]


def test_same_structures_are_still_added_as_solvents(tmp_path):
    table = make_table(tmp_path)
    report = update_registry([salt('anthranilamide', ANTHRANILAMIDE, category='solvent'),
                              salt('EMIMBF4', EMIMBF4, category='solvent')], table=table, write=True)
    assert report['counts'] == {'added': 2}


def test_both_roles_in_one_batch_remain_a_conflict(tmp_path):
    table = make_table(tmp_path)
    report = update_registry([salt('EMIMBF4', EMIMBF4), salt('EMIMBF4', EMIMBF4, category='solvent')],
                             table=table, write=True)
    assert report['counts'] == {'conflict': 2}
    assert rows(table) == []


@pytest.mark.parametrize('category,status', [('salt', 'existing'), ('solvent', 'conflict')])
def test_existing_rows_stay_untouched(tmp_path, category, status):
    table = make_table(tmp_path, dict(abbr='EMIMBF4', name='EMIM tetrafluoroborate', category=category,
                                      smiles=EMIMBF4))
    before = table.read_bytes()
    report = update_registry([salt('EMIMBF4', EMIMBF4)], table=table, write=True)
    assert report['counts'] == {status: 1}
    assert table.read_bytes() == before


def test_density_lookup_cannot_add_them_as_salts_either(tmp_path):
    table = make_table(tmp_path)
    before = table.read_bytes()
    assert not remember_density('EMIMBF4', EMIMBF4, 'salt', 1.29, 'pubchem', table=table)
    assert not remember_density('anthranilamide', ANTHRANILAMIDE, 'salt', 1.2, 'pubchem', table=table)
    assert table.read_bytes() == before
    assert remember_density('lithium chloride', '[Li+].[Cl-]', 'salt', 2.07, 'pubchem', table=table)
    assert [(r['category'], r['smiles'], r['density_g_mL']) for r in rows(table)] == [
        ('salt', '[Cl-].[Li+]', '2.07'), ('cation', '[Li+]', ''), ('anion', '[Cl-]', '')]


def test_density_still_fills_an_existing_row(tmp_path):
    table = make_table(tmp_path, dict(name='EMIM tetrafluoroborate', category='salt', smiles=EMIMBF4))
    assert remember_density('EMIM tetrafluoroborate', EMIMBF4, 'salt', 1.29, 'pubchem', table=table)
    assert rows(table)[0]['density_g_mL'] == '1.29'
