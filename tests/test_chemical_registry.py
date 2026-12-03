"""Persistent chemical registration without duplicate structures or alias loss."""
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from libs.SMILES import local_lookup
from libs.SMILES.registry import (HEADERS, collect_candidates, identities_path,
                             register_extracted, update_registry)
from libs.SMILES.standardize import standardized_smiles as standard


def csv_table(tmp_path, rows=()):
    path = tmp_path / 'chemicals.csv'
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=HEADERS)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return path


def candidate(name='ethanol', smiles='CCO', **extra):
    return dict(name=name, SMILES=smiles, category='solvent', smiles_source='pubchem',
                doi='10.test/new', **extra)


def rows(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


@pytest.mark.parametrize('a,b', [
    ('CCO', 'OCC'), ('c1ccccc1', 'C1=CC=CC=C1'),
    ('[Li]OC', '[Li+].[O-]C'), ('[Li+].[O-]C', 'C[O-].[Li+]'),
    ('[CH3:4][CH2:3][OH:1]', 'CCO')])
def test_equivalent_structures(a,b):
    assert standard(a) == standard(b)


@pytest.mark.parametrize('a,b', [
    ('C[O-].[Li+]', 'C[O-].[Na+]'),
    ('[Li+].[Cl-]', '[Li+].[Cl-].O'),
    ('[Li+].[Cl-]', '[Li+].[Li+].[Cl-]'),
    ('F[C@](Cl)(Br)I','F[C@@](Cl)(Br)I'),
    ('CCO','[13CH3]CO'), ('CC(=O)O','CC(=O)[O-]'),
    ('CC=O','C=CO')])
def test_distinct_chemistry_is_retained(a,b):
    assert standard(a) != standard(b)


@pytest.mark.parametrize('smiles', ['garbage', 'CC(', '*CC', '', None])
def test_invalid_and_generic_structures_are_rejected(smiles):
    assert standard(smiles) is None


def test_preserves_existing_rows_while_deduplicating_incoming_structures(tmp_path,monkeypatch):
    table=csv_table(tmp_path,[
        {'abbr':'EA','name':'ethanol','category':'solvent','smiles':'CCO','density_g_mL':'.789','temperature_C':'20'},
        {'abbr':'EB','name':'ethyl alcohol','category':'solvent','smiles':'OCC','density_g_mL':'.789','temperature_C':'20'}])
    original=table.read_bytes()
    original_rows=rows(table)
    report=update_registry([candidate('ethanol','[CH3:1][CH2:2]O'),candidate('propanol','CCCO'),
                            candidate('propanol','OCCC')],table=table,write=True)
    assert report['duplicates_removed']==0 and report['counts']=={'existing':2,'added':1}
    assert len(rows(table))==3
    assert rows(table)[:2]==original_rows
    assert rows(table)[2]['density_g_mL']==''
    assert table.with_suffix('.csv.pre-registry.bak').read_bytes()==original
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE',str(table))
    assert local_lookup.lookup_local_smiles('EB')=='OCC'
    assert local_lookup.lookup_local_smiles('ethyl alcohol')=='OCC'
    assert local_lookup.lookup_local_smiles('propanol')=='CCCO'
    before=(table.read_bytes(),identities_path(table).read_bytes())
    again=update_registry([candidate('propanol','OCCC')],table=table,write=True)
    assert again['counts']=={'existing':1}
    assert len(rows(table))==3
    # A second observation can add evidence; a byte-identical repeated run cannot.
    second=(table.read_bytes(),identities_path(table).read_bytes())
    update_registry([candidate('propanol','OCCC')],table=table,write=True)
    assert second==(table.read_bytes(),identities_path(table).read_bytes())


def test_empty_update_keeps_existing_duplicate_rows_byte_identical(tmp_path):
    row={'abbr':'EA','name':'ethanol','category':'solvent','smiles':'CCO'}
    table=csv_table(tmp_path,[row,row,dict(row,abbr='EB',name='ethyl alcohol',smiles='OCC')])
    original=table.read_bytes()
    report=update_registry([],table=table,write=True)
    assert report['duplicates_removed']==0
    assert table.read_bytes()==original
    assert not table.with_suffix('.csv.pre-registry.bak').exists()


def test_salt_alias_rows_and_their_density_values_survive_registration(tmp_path,monkeypatch):
    from libs.unit.density import DensityLookup
    smiles='[Li+].[N-](S(=O)(=O)F)S(=O)(=O)F'
    table=csv_table(tmp_path,[
        {'abbr':'LiFSI','category':'salt','smiles':smiles,'density_g_mL':'2.32',
         'temperature_C':'25','ref_density':'FSI reference'},
        {'abbr':'LiFSA','category':'salt','smiles':smiles,'density_g_mL':'2.30',
         'temperature_C':'20','ref_density':'FSA reference'}])
    original_rows=rows(table)
    salt=candidate('LiFSA',smiles);salt['category']='salt'
    report=update_registry([salt,candidate('propanol','CCCO')],table=table,write=True)
    assert report['counts']=={'existing':1,'added':1}
    assert rows(table)[:2]==original_rows
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE',str(table))
    for alias in ('LiFSI','LiFSA'):
        assert standard(local_lookup.lookup_local_smiles(alias))==standard(smiles)
    lookup=DensityLookup(table_path=table,cache_path=None,online=False)
    assert lookup.lookup('LiFSI',None)[0]==2.32
    assert lookup.lookup('LiFSA',None)[0]==2.30


def test_all_alternate_ion_names_still_assemble_salts(tmp_path,monkeypatch):
    table=csv_table(tmp_path,[
        {'abbr':'Li','name':'lithium ion','category':'cation','smiles':'[Li+]'},
        {'abbr':'LA','name':'lithium','category':'cation','smiles':'[Li+]'},
        {'abbr':'Cl','name':'chloride','category':'anion','smiles':'[Cl-]'},
        {'abbr':'CA','name':'chloride ion','category':'anion','smiles':'[Cl-]'}])
    update_registry([],table=table,write=True)
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE',str(table))
    assert standard(local_lookup.lookup_local_smiles('LACA'))==standard('[Li+].[Cl-]')
    salt=candidate('lithium chloride','[Cl-].[Li+]');salt['category']='salt'
    assert update_registry([salt],table=table,write=True)['counts']=={'added':1}
    assert rows(table)[-1]['category']=='salt'


def test_full_name_synonym_saved_without_duplicate_and_scoped_alias_not_global(tmp_path,monkeypatch):
    table=csv_table(tmp_path,[{'name':'ethanol','category':'solvent','smiles':'CCO'}])
    report=update_registry([candidate('S1','OCC',full_name='ethyl alcohol',aliases=['NewS'])],table=table,write=True)
    assert report['counts']=={'existing':1}
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE',str(table))
    assert local_lookup.lookup_local_smiles('ethyl alcohol')=='CCO'
    assert local_lookup.lookup_local_smiles('S1',doi='10.test/new')=='CCO'
    assert local_lookup.lookup_local_smiles('S1',doi='10.test/elsewhere') is None
    assert local_lookup.lookup_local_smiles('NewS') is None


def test_new_unnamed_structure_stores_abbreviation_in_abbr_column(tmp_path,monkeypatch):
    table=csv_table(tmp_path)
    c=candidate('X1','CCO');c['smiles_source']='figure_structure'
    update_registry([c],table=table,write=True)
    assert (rows(table)[0]['abbr'],rows(table)[0]['name'])==('X1','')
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE',str(table))
    assert local_lookup.lookup_local_smiles('X1',doi='10.test/new')=='CCO'


def test_abbreviation_with_full_name_fills_both_columns(tmp_path):
    table=csv_table(tmp_path)
    update_registry([candidate('EA','CCO',full_name='ethanol')],table=table,write=True)
    assert (rows(table)[0]['abbr'],rows(table)[0]['name'])==('EA','ethanol')


def test_full_name_fills_blank_name_of_abbreviation_row(tmp_path):
    table=csv_table(tmp_path)
    update_registry([candidate('X1','CCO')],table=table,write=True)
    update_registry([candidate('ethanol','CCO')],table=table,write=True)
    assert (rows(table)[0]['abbr'],rows(table)[0]['name'])==('X1','ethanol')


def test_conflicting_existing_or_same_batch_names_never_get_added(tmp_path):
    table=csv_table(tmp_path,[{'name':'ethanol','category':'solvent','smiles':'CCO'}])
    report=update_registry([candidate('ethanol','CCCC'),candidate('propanol','CCCO'),
                            candidate('propanol','CC(O)C')],table=table,write=True)
    assert report['counts']=={'conflict':3}
    assert len(rows(table))==1


def test_invalid_and_unattributed_smiles_cannot_poison_registry(tmp_path):
    table=csv_table(tmp_path)
    c=candidate();c.pop('smiles_source')
    report=update_registry([c,candidate(smiles='*CC')],table=table,write=True)
    assert report['counts']=={'skipped':2}
    assert not rows(table)


def test_dry_run_has_no_filesystem_side_effects(tmp_path):
    table=tmp_path/'missing'/'new.csv'
    report=update_registry([candidate()],table=table)
    assert report['counts']=={'added':1}
    assert not table.parent.exists()


def test_live_lookup_reloads_updates_from_another_writer(tmp_path,monkeypatch):
    table=csv_table(tmp_path)
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE',str(table))
    assert local_lookup.lookup_local_smiles('ethanol') is None
    update_registry([candidate()],table=table,write=True)
    assert local_lookup.lookup_local_smiles('ethanol')=='CCO'


def test_stale_or_incomplete_sidecar_cannot_resurrect_removed_structure(tmp_path,monkeypatch):
    table=csv_table(tmp_path)
    update_registry([candidate('X1',full_name='ethyl alcohol')],table=table,write=True)
    csv_table(tmp_path) # CSV empty, sidecar still contains old metadata
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE',str(table))
    assert local_lookup.lookup_local_smiles('ethyl alcohol') is None
    assert local_lookup.lookup_local_smiles('X1',doi='10.test/new') is None


def test_collection_and_automatic_registration_cover_figures_tables_text(tmp_path,monkeypatch):
    table=csv_table(tmp_path)
    chemical={'name':'ethanol','SMILES':'CCO','smiles_source':'pubchem'}
    output={'doi':'10.test/new',
        'graph_digitization':{'Figure1':{'series':[{'electrolyte':{'solvents':[chemical]},
            'unresolved_sample_metadata':{'electrolyte':{'solvents':[dict(chemical,name='archived')]}}}]}},
        'table_extraction':[{'rows':[{'subject':dict(chemical,type='chemical_substance',role='diluent')}]}],
        'text_measurements':{'rows':[{'electrolyte':{'solvents':[chemical]}}]}}
    assert len(list(collect_candidates(output)))==3
    monkeypatch.setenv('A_LIME_UPDATE_CHEMICAL_REGISTRY','1')
    assert register_extracted(output,table=table)['counts']=={'added':1,'existing':2}
    monkeypatch.setenv('A_LIME_UPDATE_CHEMICAL_REGISTRY','0')
    assert register_extracted(output,table=table)=={'status':'disabled'}


def test_concurrent_workers_never_duplicate_one_identity(tmp_path):
    table=csv_table(tmp_path)
    code='from libs.SMILES.registry import update_registry; import sys,json; update_registry(json.loads(sys.argv[2]),table=sys.argv[1],write=True)'
    processes=[subprocess.Popen([sys.executable,'-c',code,str(table),json.dumps([candidate(name,smiles)])])
               for name,smiles in [('ethanol','CCO'),('ethyl alcohol','OCC'),('ethanol','CCO')]]
    assert [p.wait(timeout=30) for p in processes]==[0,0,0]
    assert len(rows(table))==1
    assert len(json.loads(identities_path(table).read_text())['identities'])==1


def test_pubchem_stereo_form_preferred_over_connectivity():
    from libs.SMILES.get_smiles import _first_smiles
    from types import SimpleNamespace
    c=SimpleNamespace(smiles='F[C@](Cl)(Br)I',connectivity_smiles='FC(Cl)(Br)I')
    assert _first_smiles(c)==c.smiles
    c=SimpleNamespace(connectivity_smiles='FC(Cl)(Br)I',record={'props':[
        {'urn':{'label':'SMILES','name':'Absolute'},'value':{'sval':'F[C@](Cl)(Br)I'}}]})
    assert _first_smiles(c)=='F[C@](Cl)(Br)I'


def test_preserved_alias_keeps_name_only_density_lookup(tmp_path):
    from libs.unit.density import DensityLookup
    table=csv_table(tmp_path,[
        {'name':'ethanol','abbr':'EA','category':'solvent','smiles':'CCO','density_g_mL':'.789'},
        {'name':'ethyl alcohol','abbr':'EB','category':'solvent','smiles':'OCC','density_g_mL':'.789'}])
    update_registry([],table=table,write=True)
    lookup=DensityLookup(table_path=table,cache_path=None,online=False)
    assert lookup.lookup('EB',None)[0]==.789
    assert lookup.lookup('ethyl alcohol',None)[0]==.789


def test_full_name_wins_over_same_batch_alias_and_can_upgrade_scoped_name(tmp_path):
    table=csv_table(tmp_path)
    report=update_registry([candidate('X1'),candidate('ethanol')],table=table,write=True)
    assert rows(table)[0]['name']=='ethanol'
    assert len(rows(table))==1
    table=tmp_path / 'second.csv'
    update_registry([candidate('X1')],table=table,write=True)
    update_registry([candidate('ethanol')],table=table,write=True)
    assert rows(table)[0]['name']=='ethanol'
    assert len(rows(table))==1


def test_legacy_doi_scoped_name_is_moved_to_abbr_on_next_write(tmp_path):
    table=csv_table(tmp_path,[{'name':'AMPS [10.1016/j.x.2026.1]','category':'solvent','smiles':'CCO'},
                              {'name':'tri[2]ene','category':'solvent','smiles':'CCC'}])
    update_registry([candidate('propanol','CCCO')],table=table,write=True)
    assert [(r['abbr'],r['name']) for r in rows(table)][:2]==[('AMPS',''),('','tri[2]ene')]
