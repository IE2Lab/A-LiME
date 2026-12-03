"""Paper-local recipe resolution; no shorthand-derived chemical roles."""
from copy import deepcopy
import csv
import json
from unittest.mock import Mock

import pytest

from libs.formulations import scan_formulations, apply_formulations, prompt_context
from libs.unit import DensityLookup, annotate_molar_composition
from libs.SMILES.registry import HEADERS, update_registry, identities_path, remember_density

DOI = '10.test/recipes'
TEXT = ('We developed an electrolyte consisting of 1 M KFSI in TMP/TFTS (3:7 by volume), '
        'hereafter denoted as 1 M MFS. For comparison, 1 M KFSI in pure TMP was used as '
        'the reference electrolyte and denoted as 1 M TMP.')
TMP = 'COP(=O)(OC)OC'
KFSI = '[K+].[N-](S(=O)(=O)F)S(=O)(=O)F'


@pytest.fixture
def table(tmp_path, monkeypatch):
    path = tmp_path/'chemicals.csv'
    with path.open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=HEADERS);writer.writeheader()
        writer.writerows([{'abbr':'TMP','name':'Trimethyl phosphate','category':'solvent','smiles':TMP},
                         {'abbr':'KFSI','category':'salt','smiles':KFSI}])
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE',str(path))
    return path


def doc(name='MFS', label=None, concentration=1):
    row={'label':label or f'{concentration:g}M {name}',
         'electrolyte':{'salts':[{'name':name,'concentration':concentration,'unit':'M'}],
                       'solvents':[]}, 'measurements':[{'property_fom':'discharge_capacity','value':150,'unit':'mAh/g'}]}
    return {'doi':DOI,'text_measurements':{'rows':[row]}}


def row(output):
    return output['text_measurements']['rows'][0]


def test_standard_definitions_are_extracted_without_model_call():
    model=Mock(side_effect=AssertionError('deterministic convention'))
    context=scan_formulations([TEXT],doi=DOI,llm=model)
    assert [d['label'] for d in context['definitions']]==['1 M MFS','1 M TMP']
    assert context['definitions'][0]['electrolyte']['solvents'][1]['amount']==7
    assert context['definitions'][0]['evidence']['quote'] in TEXT
    model.assert_not_called()
    assert '1 M MFS' in prompt_context(context)


@pytest.mark.parametrize('name,parts',[('MFS',[3,7]),('TMP',[1])])
def test_molarity_is_assigned_to_real_salt_and_solvents_get_parts(name,parts,table):
    output=doc(name); original=deepcopy(row(output)['electrolyte'])
    context=scan_formulations([TEXT],doi=DOI)
    assert apply_formulations(output,context,table=table)=={'resolved':1}
    e=row(output)['electrolyte']
    assert e['salts'][0]['name']=='KFSI' and e['salts'][0]['concentration']==1
    assert [s['amount'] for s in e['solvents']]==parts
    assert all(s['unit']=='v:v' for s in e['solvents'])
    assert row(output)['electrolyte_resolution']['original_electrolyte']==original
    assert row(output)['electrolyte_resolution']['evidence']['asset_id']=='main'
    saved=deepcopy(output);apply_formulations(output,context,table=table)
    assert output==saved


def test_definition_scope_and_concentrations_are_not_transferred(table):
    context=scan_formulations([TEXT],doi='10.test/other')
    output=doc('TMP')
    apply_formulations(output,context,table=table)
    assert 'electrolyte_resolution' not in row(output)
    assert row(output)['electrolyte_validation']['status']=='needs_review'
    output=doc('TMP',concentration=3.3)
    apply_formulations(output,scan_formulations([TEXT],doi=DOI),table=table)
    assert 'electrolyte_resolution' not in row(output)
    assert row(output)['electrolyte']['salts']==[]


def test_main_definitions_are_inherited_by_si_without_global_alias(table):
    main=scan_formulations([TEXT],doi=DOI)
    si=scan_formulations(['Rate performance in 1 M MFS electrolyte.'],doi=DOI,
                         asset_id='si:test',inherited=[main])
    output=doc();apply_formulations(output,si,table=table)
    assert row(output)['electrolyte']['salts'][0]['name']=='KFSI'
    assert 'MFS' not in table.read_text()


def test_conflicting_definitions_require_review_and_no_salt_label(table):
    context=scan_formulations([TEXT,'We used 1 M KFSI in pure TMP, hereafter denoted as 1 M MFS.'],doi=DOI)
    output=doc();apply_formulations(output,context,table=table)
    assert row(output)['electrolyte_validation']['status']=='needs_review'
    assert row(output)['electrolyte']['salts']==[]
    assert row(output)['molar_composition']['status']=='unresolved'


def test_known_solvent_in_salts_is_quarantined_not_blindly_moved(table):
    output=doc('TMP');row(output)['electrolyte']['solvents']=[{'name':'ethanol','SMILES':'CCO','amount':1,'unit':'v:v'}]
    apply_formulations(output,table=table)
    e=row(output)['electrolyte']
    assert not e['salts'] and [s['name'] for s in e['solvents']]==['ethanol']
    annotate_molar_composition(output,densities=DensityLookup({'ethanol':.789},table_path=None,cache_path=None,online=False))
    assert e['solvents'][0]['mol_fraction'] is None
    assert row(output)['molar_composition']['status']=='unresolved'


def test_extra_ingredients_are_not_dropped_when_label_is_ambiguous(table):
    output=doc('TMP',label='1M TMP/TTE')
    row(output)['electrolyte']['solvents']=[{'name':'TTE','SMILES':'FC(F)C(F)(F)COC(F)(F)C(F)F','amount':1,'unit':'v:v'}]
    apply_formulations(output,scan_formulations([TEXT],doi=DOI),table=table)
    assert 'electrolyte_resolution' not in row(output)
    assert row(output)['electrolyte_validation']['status']=='needs_review'
    assert row(output)['electrolyte']['solvents'][0]['name']=='TTE'


def test_unknown_abbreviation_is_not_promoted_to_salt(table):
    output=doc();apply_formulations(output,table=table)
    assert row(output)['electrolyte']['salts']==[]
    assert row(output)['electrolyte_validation']['status']=='needs_review'


def test_registry_blocks_role_conflicts_without_polluting_sidecar(table):
    report=update_registry([{'name':'TMP','SMILES':TMP,'category':'salt','smiles_source':'local','doi':DOI}],table=table,write=True)
    assert report['counts']=={'conflict':1}
    if identities_path(table).exists():
        assert not any(o.get('category')=='salt' for entry in json.loads(identities_path(table).read_text())['identities'].values()
                       for o in entry['observations'] if o.get('name')=='TMP')
    assert not remember_density('TMP',TMP,'salt',1.2,'PubChem CID 1',table=table)


E1_TEXT='The electrolyte named E1 comprises 1 M KFSI in pure TMP.'


def e1_recipe(**change):
    raw={'labels':['E1'],'components':[{'name':'KFSI','role':'salt','amount':1,'unit':'M'},
                                       {'name':'TMP','role':'solvent','amount':None,'unit':None}],
         'evidence':[{'role':'label','passage_id':'R1','quote':E1_TEXT}]}
    return {**raw,**change}


def test_unusual_convention_can_use_grounded_model_result(table):
    model=Mock(predict=Mock(return_value=json.dumps({'recipes':[e1_recipe()]})))
    context=scan_formulations([E1_TEXT],doi=DOI,llm=model)
    assert len(context['definitions'])==1 and model.predict.call_count==1
    output=doc('E1',label='E1');apply_formulations(output,context,table=table)
    assert row(output)['electrolyte']['salts'][0]['name']=='KFSI'
    assert [(s['name'],s['amount'],s['unit']) for s in row(output)['electrolyte']['solvents']]==[('TMP',1.0,'v:v')]


@pytest.mark.parametrize('change',[{'evidence':[{'role':'label','passage_id':'R1','quote':'Invented 1 M KFSI in TMP, labeled E1.'}]},
                                  {'components':[{'name':'KFSI','role':'salt','amount':1,'unit':'M'},
                                                 {'name':'DME','role':'solvent','amount':None,'unit':None}]},
                                  {'components':[{'name':'KFSI','role':'salt','amount':2,'unit':'M'},
                                                 {'name':'TMP','role':'solvent','amount':None,'unit':None}]}])
def test_model_cannot_invent_evidence_ingredients_or_amounts(change):
    model=Mock(predict=Mock(return_value=json.dumps({'recipes':[e1_recipe(**change)]})))
    context=scan_formulations([E1_TEXT],doi=DOI,llm=model)
    assert model.predict.call_count==1 and not context['definitions']
    assert sum(context['registry']['rejected'].values())==1


def test_legacy_parallel_schema_is_also_resolved(table):
    legacy={'name_electrolyte':'1 M TMP','Li_salt':{'material':['TMP'],'concentration':[1],'unit':['M']},
            'solvent':{'material':[],'solvent_volume_ratio':[],'unit':[]}}
    output={'doi':DOI,'text_extraction':[{'electrolyte':legacy}]}
    apply_formulations(output,scan_formulations([TEXT],doi=DOI),table=table)
    assert legacy['Li_salt']['material']==['KFSI']
    assert legacy['solvent']['material']==['TMP'] and legacy['solvent']['unit']==['v:v']


def test_main_recipe_context_reaches_supplementary_extraction(monkeypatch):
    import download_and_extract as pipeline
    context=scan_formulations([TEXT],doi=DOI)
    monkeypatch.setattr(pipeline,'_extract_one',Mock(return_value={
        'doi':DOI,'provider':'wiley','status':'extracted','output_path':None,
        'formulation_context':context}))
    monkeypatch.setattr('libs.supplementary.collect_optional',Mock(return_value={'manifest_path':'unused'}))
    monkeypatch.setattr('libs.supplementary.context.build_context',Mock(return_value={}))
    supplementary=Mock(return_value=({'status':'complete'},[]))
    monkeypatch.setattr(pipeline,'run_supplementary_extraction',supplementary)
    pipeline.run_download_and_extraction(DOI,{},supplementary='extract',build_kg=False)
    assert supplementary.call_args.args[4]['formulation_context']==context


def test_same_batch_role_conflict_does_not_create_identity(tmp_path):
    table=tmp_path/'new.csv'
    candidates=[{'name':'ethanol','SMILES':'CCO','smiles_source':'pubchem','doi':DOI,'category':role}
                for role in ['salt','solvent']]
    assert update_registry(candidates,table=table,write=True)['counts']=={'conflict':2}
    assert not table.exists()  # Rejected candidates must not create a CSV identity.


def test_grounding_rejects_dropping_explicit_additives():
    text='We used 1 M KFSI in pure TMP with 2 wt% LiNO3, hereafter denoted as 1 M A1.'
    assert not scan_formulations([text],doi=DOI)['definitions']


def test_legacy_validation_retains_unrelated_metadata(table):
    legacy={'name_electrolyte':'1 M TMP','Li_salt':{'material':['TMP'],'concentration':[1],'unit':['M']},
            'solvent':{'material':[],'solvent_volume_ratio':[],'unit':[]},'EA_ratio':5,
            'density':{'value':1.3,'unit':'g/mL'}}
    output={'doi':DOI,'text_extraction':[{'electrolyte':legacy}]}
    apply_formulations(output,scan_formulations([TEXT],doi=DOI),table=table)
    assert legacy['EA_ratio']==5 and legacy['density']['value']==1.3


def test_role_checks_wait_until_structure_repair_has_had_a_chance(table):
    output=doc('NewSalt')
    assert not apply_formulations(output,table=table,validate_roles=False)
    assert row(output)['electrolyte']['salts'][0]['name']=='NewSalt'
    # A subsequently verified ionic structure must not be discarded because its
    # original abbreviation was unknown when extraction began.
    row(output)['electrolyte']['salts'][0].update(SMILES=KFSI,smiles_source='repair')
    apply_formulations(output,table=table,resolve=False)
    assert 'electrolyte_validation' not in row(output)
    assert row(output)['electrolyte']['salts'][0]['name']=='NewSalt'


def test_recipe_resolution_preserves_density_evidence_without_moving_salt_amount(table):
    output=doc('TMP')
    original=row(output)['electrolyte']['salts'][0]
    original.update(SMILES=TMP,density={'value':1.23,'unit':'g/mL','source':'paper'})
    apply_formulations(output,scan_formulations([TEXT],doi=DOI),table=table)
    e=row(output)['electrolyte']
    assert e['solvents'][0]['density']['value']==1.23
    assert e['solvents'][0]['amount']==1 and e['solvents'][0]['unit']=='v:v'
    assert not e['salts'][0].get('density')


def test_unresolved_sample_label_is_not_assumed_to_be_a_solvent(table):
    output=doc();row(output)['electrolyte']={'salts':[],'solvents':[{'name':'MFS','amount':1,'unit':'v:v'}]}
    apply_formulations(output,table=table)
    assert not row(output)['electrolyte']['solvents']
    assert row(output)['electrolyte_validation']['status']=='needs_review'
