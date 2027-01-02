"""Solvent-only empirical fallback, density precedence and CSV persistence."""
import csv
import json
import subprocess
import sys
from unittest.mock import Mock

import pytest

from libs.SMILES.registry import EMPIRICAL_DENSITY_SOURCE, HEADERS, remember_density
from libs.unit import DensityLookup, annotate_molar_composition, convert_electrolyte
from libs.unit.density import _inchikey
from libs.unit.ie6b03809_si_002 import predict_density

ETHANOL = 'CCO'


def table_file(tmp_path, rows=()):
    path = tmp_path / 'chemicals.csv'
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def read_rows(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def ethanol(**extra):
    return dict(name='ethanol', category='solvent', smiles=ETHANOL, **extra)


def pubchem_hit(value=.789, temperature=20):
    return dict(cid=702, density=value, temperature_c=temperature,
                texts=[f'{value} g/mL at {temperature} °C'])


def lookup_for(table, **options):
    return DensityLookup(table_path=table, cache_path=None, **options)


@pytest.mark.parametrize('smiles,expected', [(ETHANOL,.7948), ('COCCOC',.8594), ('O=C1OCC(F)O1',1.4048)])
def test_callable_reproduces_original_si_cli_values(smiles, expected):
    assert round(predict_density(smiles), 4) == expected


@pytest.mark.parametrize('smiles', [None, '', 'invalid', 'O', '[Li+].[Cl-]',
    'CCO.O', 'C[N+](C)(C)C', '[O-]C=O', 'C[Na]', '*CC'])
def test_unsupported_ionic_and_nonorganic_inputs_are_not_predicted(smiles):
    assert predict_density(smiles) is None


def test_model_import_does_not_run_cli():
    result = subprocess.run([sys.executable, '-c',
        'from libs.unit.ie6b03809_si_002 import predict_density; print("imported")'],
        check=True, capture_output=True, text=True)
    assert result.stdout.strip() == 'imported'


def test_curated_density_beats_pubchem_and_empirical(tmp_path, monkeypatch):
    table = table_file(tmp_path, [ethanol(density_g_mL='.80', ref_density='curated')])
    lookup = lookup_for(table)
    fetch = Mock(side_effect=AssertionError('PubChem must not run'))
    monkeypatch.setattr(lookup, '_fetch_pubchem', fetch)
    value, source = lookup.lookup('ethanol', ETHANOL, category='solvent')
    assert value == .8 and source.startswith('table:')
    fetch.assert_not_called()


def test_reported_density_beats_all_fallbacks(tmp_path, monkeypatch):
    table = table_file(tmp_path, [ethanol(density_g_mL='.80')])
    lookup = lookup_for(table, online=False)
    entry = {'name':'ethanol', 'SMILES':ETHANOL, 'amount':1, 'unit':'mL',
             'density':{'value':.82,'unit':'g/cc','source':'paper'}}
    doc = {'text_measurements':{'rows':[{'electrolyte':{'solvents':[entry]}}]}}
    monkeypatch.setattr(lookup, 'lookup', Mock(side_effect=AssertionError('Paper value should win')))
    annotate_molar_composition(doc, densities=lookup)
    assert doc['text_measurements']['rows'][0]['molar_composition']['status'] == 'ok'
    assert read_rows(table)[0]['density_g_mL'] == '.80'


def test_pubchem_result_is_added_with_reference_and_temperature(tmp_path, monkeypatch):
    table = table_file(tmp_path)
    lookup = lookup_for(table, write_back=True)
    fetch = Mock(return_value=pubchem_hit())
    monkeypatch.setattr(lookup, '_fetch_pubchem', fetch)
    assert lookup.lookup('ethanol', ETHANOL, category='solvent') == (.789,'pubchem:702')
    row = read_rows(table)[0]
    assert row['category'] == 'solvent' and row['smiles'] == ETHANOL
    assert float(row['density_g_mL']) == .789 and row['temperature_C'] == '20'
    assert 'PubChem CID 702' in row['ref_density'] and '/compound/702/' in row['ref_density']
    lookup.lookup('ethyl alcohol', 'OCC', category='solvent')
    assert len(read_rows(table)) == 1 and fetch.call_count == 1


def test_cached_pubchem_density_is_also_written_to_csv(tmp_path):
    table = table_file(tmp_path, [ethanol()])
    cache = tmp_path / 'cache.json'
    cache.write_text(json.dumps({_inchikey(ETHANOL):pubchem_hit()}))
    lookup = DensityLookup(table_path=table,cache_path=cache,online=False,write_back=True)
    assert lookup.lookup('ethanol', ETHANOL, category='solvent') == (.789,'pubchem:702')
    assert len(read_rows(table)) == 1 and float(read_rows(table)[0]['density_g_mL']) == .789


@pytest.mark.parametrize('hit', [None, {'cid':702,'density':None,'texts':[]}])
def test_pubchem_failure_or_no_density_uses_model_then_stores_reference(tmp_path, monkeypatch, hit):
    table = table_file(tmp_path)
    lookup = lookup_for(table, write_back=True)
    monkeypatch.setattr(lookup, '_fetch_pubchem', Mock(return_value=hit))
    value, source = lookup.lookup('ethanol', ETHANOL, category='solvent')
    assert value == pytest.approx(predict_density(ETHANOL)) and source == EMPIRICAL_DENSITY_SOURCE
    row = read_rows(table)[0]
    assert row['ref_density'].startswith(EMPIRICAL_DENSITY_SOURCE)
    assert row['temperature_C'] == ''  # No invented measurement temperature.
    lookup.lookup('ethanol', 'OCC', category='solvent')
    assert len(read_rows(table)) == 1


@pytest.mark.parametrize('category', ['salt','salts','additives','fillers',None])
def test_only_explicit_solvent_roles_allow_prediction(category, tmp_path, monkeypatch):
    lookup = lookup_for(table_file(tmp_path), online=False)
    # Even neutral organic SMILES must not enable the model for a salt role.
    model = Mock(side_effect=AssertionError('not a solvent'))
    monkeypatch.setattr('libs.unit.ie6b03809_si_002.predict_density', model)
    assert lookup.lookup('ethanol', ETHANOL, category=category) == (None,None)
    model.assert_not_called()


def test_persisted_prediction_stays_below_pubchem_and_is_upgraded(tmp_path, monkeypatch):
    table = table_file(tmp_path, [ethanol(density_g_mL='.7948', ref_density=EMPIRICAL_DENSITY_SOURCE)])
    lookup = lookup_for(table, write_back=True)
    fetch = Mock(return_value=pubchem_hit())
    monkeypatch.setattr(lookup, '_fetch_pubchem', fetch)
    assert lookup.lookup('ethanol', ETHANOL, category='solvent') == (.789,'pubchem:702')
    row = read_rows(table)[0]
    assert len(read_rows(table)) == 1 and float(row['density_g_mL']) == .789
    assert row['ref_density'].startswith('PubChem')
    fetch.assert_called_once()


def test_saved_model_density_cannot_leak_into_salt_lookup(tmp_path):
    table = table_file(tmp_path, [ethanol(density_g_mL='.7948', ref_density=EMPIRICAL_DENSITY_SOURCE)])
    lookup = lookup_for(table, online=False)
    assert lookup.lookup('ethanol', ETHANOL, category='salt') == (None,None)
    assert lookup.lookup('ethanol', ETHANOL, category='solvent') == (.7948, EMPIRICAL_DENSITY_SOURCE)


def test_existing_aliases_and_curated_properties_are_never_rewritten(tmp_path):
    table = table_file(tmp_path, [ethanol(abbr='EA', density_g_mL='.789', temperature_C='20'),
        dict(name='ethyl alcohol', abbr='EB', category='solvent', smiles='OCC', density_g_mL='.79')])
    original = table.read_bytes()
    assert not remember_density('ethanol',ETHANOL,'solvent',.81,EMPIRICAL_DENSITY_SOURCE,table=table)
    assert table.read_bytes() == original
    assert remember_density('propanol','CCCO','solvent',.8,'PubChem CID 1',table=table)
    assert len(read_rows(table)) == 3
    assert [r['abbr'] for r in read_rows(table)[:2]] == ['EA','EB']


def test_missing_density_is_filled_without_duplicate_and_disable_is_respected(tmp_path):
    table = table_file(tmp_path, [ethanol()])
    lookup = lookup_for(table, online=False, write_back=True)
    lookup.lookup('ethanol',ETHANOL,category='solvent')
    assert len(read_rows(table)) == 1 and read_rows(table)[0]['density_g_mL']
    blank = table_file(tmp_path, [ethanol()])
    original = blank.read_bytes()
    lookup_for(blank,online=False,write_back=False).lookup('ethanol',ETHANOL,category='solvent')
    assert blank.read_bytes() == original


def test_molar_conversion_passes_role_and_labels_prediction(tmp_path):
    lookup = lookup_for(table_file(tmp_path),online=False)
    result = convert_electrolyte({'solvents':[{'name':'ethanol','SMILES':ETHANOL,
        'amount':1,'unit':'mL'}]}, densities=lookup)
    assert result.status == 'ok'
    assert result.components[0].density_source == EMPIRICAL_DENSITY_SOURCE
    assert any('estimated' in item and 'ethanol' in item for item in result.assumptions)


VDE = 'C=CP(=O)(OC)OC'


def vde(**extra):
    return {**dict(name='VDE', category='solvent', smiles=VDE, density_g_mL='1.088',
                   ref_density=EMPIRICAL_DENSITY_SOURCE), **extra}


@pytest.mark.parametrize('category', ['additive', 'additives'])
def test_additive_uses_the_saved_estimate_of_a_listed_solvent(category, tmp_path):
    table = table_file(tmp_path, [vde()])
    original = table.read_bytes()
    lookup = lookup_for(table, online=False, write_back=True)
    assert lookup.lookup('VDE', 'COP(=O)(C=C)OC', category=category) == (1.088, EMPIRICAL_DENSITY_SOURCE)
    assert table.read_bytes() == original


@pytest.mark.parametrize('row,smiles,category', [
    (vde(), VDE, 'salt'), (vde(), VDE, 'fillers'), (vde(), VDE, None),   # other roles
    (vde(category='salt'), VDE, 'additive'), (vde(category=''), VDE, 'additive'),  # not listed as a solvent
    (vde(density_g_mL='', ref_density=''), VDE, 'additive'),             # no saved estimate
    (vde(), ETHANOL, 'additive'), (vde(), None, 'additive'),             # only the name matches
])
def test_additive_estimate_needs_the_same_structure_listed_as_solvent(row, smiles, category, tmp_path):
    lookup = lookup_for(table_file(tmp_path, [row]), online=False)
    assert lookup.lookup('VDE', smiles, category=category) == (None, None)


def test_additive_estimate_ranks_below_pubchem_and_can_be_disabled(tmp_path, monkeypatch):
    table = table_file(tmp_path, [vde()])
    assert lookup_for(table, online=False, empirical=False).lookup('VDE', VDE, category='additive') == (None, None)
    lookup = lookup_for(table)
    monkeypatch.setattr(lookup, '_fetch_pubchem', Mock(return_value=pubchem_hit(1.1, 25)))
    assert lookup.lookup('VDE', VDE, category='additive') == (1.1, 'pubchem:702')


def test_vol_percent_additive_with_estimated_density_resolves(tmp_path):
    table = table_file(tmp_path, [vde(),
        dict(name='EC', category='solvent', smiles='O=C1OCCO1', density_g_mL='1.321'),
        dict(name='DEC', category='solvent', smiles='CCOC(=O)OCC', density_g_mL='0.975')])
    result = convert_electrolyte(
        {'solvents': [{'name': 'EC', 'amount': 1, 'unit': 'v:v', 'SMILES': 'O=C1OCCO1'},
                      {'name': 'DEC', 'amount': 1, 'unit': 'v:v', 'SMILES': 'CCOC(=O)OCC'}],
         'additives': [{'name': 'VDE', 'amount': 10, 'unit': 'vol%', 'SMILES': VDE}]},
        densities=lookup_for(table, online=False))
    fractions = {c.name: c.mol_fraction for c in result.components}
    moles = {'EC': 45 * 1.321 / 88.062, 'DEC': 45 * .975 / 118.132, 'VDE': 10 * 1.088 / 136.087}
    assert result.status == 'ok'
    assert fractions == pytest.approx({k: v / sum(moles.values()) for k, v in moles.items()}, rel=1e-3)
    assert any('VDE' in a and 'estimated' in a for a in result.assumptions)


def test_disabled_predictor_returns_missing_density(tmp_path):
    lookup = lookup_for(table_file(tmp_path),online=False,empirical=False)
    assert lookup.lookup('ethanol',ETHANOL,category='solvent') == (None,None)


def test_density_writer_rejects_conflicting_name_and_never_predicts_salt(tmp_path):
    table = table_file(tmp_path, [ethanol()])
    original = table.read_bytes()
    assert not remember_density('ethanol','CCCO','solvent',.8,'PubChem CID 1',table=table)
    assert not remember_density('salt',ETHANOL,'salt',.8,EMPIRICAL_DENSITY_SOURCE,table=table)
    assert table.read_bytes() == original


TFEMS, TMP = 'CS(=O)(=O)OCC(F)(F)F', 'COP(=O)(OC)OC'
LITFSI = '[Li+].FC(F)(F)S(=O)(=O)[N-]S(=O)(=O)C(F)(F)F'


@pytest.mark.parametrize('reference', ['https://example.org', EMPIRICAL_DENSITY_SOURCE])
def test_abbreviation_of_another_compound_does_not_lend_its_density(tmp_path, reference):
    """A paper's "TM" is trifluoroethyl methanesulfonate; the table's is trimethyl phosphate."""
    table = table_file(tmp_path, [dict(name='trimethylphosphate', abbr='TM', category='solvent', smiles=TMP,
                                       density_g_mL='1.197', ref_density=reference),
                                  dict(name='trifluoroethyl mesylate', category='solvent', smiles=TFEMS)])
    lookup = lookup_for(table, online=False, write_back=False)
    assert lookup.lookup('TM', TFEMS, category='solvent')[0] != 1.197
    assert lookup_for(table, online=False, empirical=False).lookup('TM', TFEMS, category='solvent') == (None, None)
    assert lookup.lookup('TM', TMP, category='solvent')[0] == 1.197


def test_name_still_decides_where_a_structure_is_missing(tmp_path):
    table = table_file(tmp_path, [dict(name='mystery', category='solvent', density_g_mL='1.1'),
                                  dict(name='TM', category='solvent', smiles=TMP, density_g_mL='1.197')])
    lookup = lookup_for(table, online=False, empirical=False)
    assert lookup.lookup('mystery', ETHANOL)[0] == 1.1
    assert lookup.lookup('TM')[0] == lookup.lookup('TM', 'not a smiles')[0] == 1.197


@pytest.mark.parametrize('name,row,query', [
    ('LiTFSI', LITFSI, '[Li].C(F)(F)(F)S(=O)(=O)NS(=O)(=O)C(F)(F)F'),   # charges not drawn
    ('PC', 'CC1COC(=O)O1', 'C[C@H]1COC(=O)O1'),                         # stereo drawn
])
def test_same_compound_drawn_differently_keeps_its_density(tmp_path, name, row, query):
    table = table_file(tmp_path, [dict(name=name, category='solvent', smiles=row, density_g_mL='1.5')])
    assert _inchikey(row) != _inchikey(query)
    assert lookup_for(table, online=False, empirical=False).lookup(name, query)[0] == 1.5


@pytest.mark.parametrize('query', ['[Na+].FC(F)(F)S(=O)(=O)[N-]S(=O)(=O)C(F)(F)F',
                                   'FC(F)(F)S(=O)(=O)NS(=O)(=O)C(F)(F)F'])
def test_another_salt_or_the_acid_is_not_the_same_compound(tmp_path, query):
    table = table_file(tmp_path, [dict(name='TFSI', category='salt', smiles=LITFSI, density_g_mL='1.33')])
    assert lookup_for(table, online=False).lookup('TFSI', query) == (None, None)
