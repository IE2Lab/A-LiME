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


# ── Blends written as a mixture, and "..., respectively" recipe lists ───────

MIXTURES = ('The resulting electrolyte, 1.5 M lithium bis(- fluorosulfonyl)imide (LiFSI) in an acetonitrile (AN)-DCM '
            'mixture (1:4, vol) (denoted as FA-DCM electrolyte), is competitive. The 1.5 M LiFSI in an AN-TTE mixture '
            '(1:4, vol) (denoted as FA-TTE electrolyte) is the reference. We also used 1.0 M LiPF6 in an EC-dimethyl '
            'carbonate (DMC) mixture (1:1, vol) (denoted as BE electrolyte).')
LISTED = ('All electrolytes were made by dissolving lithium salts. Specifically, the BE, FA-DCM electrolyte and TA-\nDCM '
          'electrolytes were 1.0 M LiPF6/EC-\nDMC (1:1, vol), 1.5 M LiFSI/AN-DCM\n(1:4, vol) and 1.5 M LiTFSI/AN-DCM '
          '(1:4, vol), respectively. Prior to use, solvents were dried.')


def recipes_of(*texts):
    return [(d['label'], [(s['name'], s['concentration']) for s in d['electrolyte']['salts']],
             [(s['name'], s['amount']) for s in d['electrolyte']['solvents']])
            for d in scan_formulations(list(texts), doi=DOI)['definitions']]


def test_article_before_a_blend_is_not_a_solvent():
    # "an" was read as the solvent and looked up as AN, acetonitrile.
    assert recipes_of(MIXTURES) == [
        ('FA-DCM', [('LiFSI', 1.5)], [('AN', 1), ('DCM', 4)]),
        ('FA-TTE', [('LiFSI', 1.5)], [('AN', 1), ('TTE', 4)]),
        ('BE', [('LiPF6', 1)], [('EC', 1), ('DMC', 1)])]


def test_respectively_list_pairs_labels_with_recipes():
    context = scan_formulations([LISTED], doi=DOI)
    assert recipes_of(LISTED) == [
        ('BE', [('LiPF6', 1)], [('EC', 1), ('DMC', 1)]),
        ('FA-DCM', [('LiFSI', 1.5)], [('AN', 1), ('DCM', 4)]),
        ('TA-DCM', [('LiTFSI', 1.5)], [('AN', 1), ('DCM', 4)])]
    assert all('respectively' in d['evidence']['quote'] for d in context['definitions'])


@pytest.mark.parametrize('text', [
    # one label short, a recipe that cannot be read, values instead of recipes, no solvent amounts
    'The E1 and E2 electrolytes were 1 M LiPF6/EC-DMC (1:1, vol), 1 M LiFSI/DME and 1 M LiTFSI/DME, respectively.',
    'The E1, E2 and E3 electrolytes were 1 M LiPF6/EC-DMC (1:1, vol), a gel and 1 M LiTFSI/DME, respectively.',
    'The CEs of 2 M LiFSI-DME and 2 M LiFSI-DMP electrolytes were 98.8% and 99.0%, respectively.',
    'The E1 and E2 electrolytes were 1 M LiPF6/EC-DMC and 1 M LiFSI/AN-TTE, respectively.',
    'We used 1 M LiPF6 in a mixture of EC and DMC (1:1 by volume), denoted as E1.'])
def test_unreadable_lists_and_blends_define_nothing(text):
    assert recipes_of(text) == []


def labelled(label, salts=(), solvents=()):
    item = lambda n, field, smiles: {'name': n, field: None, 'unit': None, 'SMILES': smiles}
    return {'label': label, 'electrolyte': {'salts': [item(n, 'concentration', s) for n, s in salts],
                                            'solvents': [item(n, 'amount', s) for n, s in solvents]}}


def resolve(*rows, texts=(MIXTURES, LISTED)):
    output = {'doi': DOI, 'text_measurements': {'rows': list(rows)}}
    apply_formulations(output, scan_formulations(list(texts), doi=DOI), validate_roles=False)
    return [([i['name'] for i in r['electrolyte'].get('salts') or []],
             [i['name'] for i in r['electrolyte'].get('solvents') or []]) for r in output['text_measurements']['rows']]


def test_labels_get_their_own_salt():
    dcm = [('DCM', 'ClCCl')]
    assert resolve(labelled('TA-DCM', solvents=dcm), labelled('FA-DCM', solvents=dcm)) == [
        (['LiTFSI'], ['AN', 'DCM']), (['LiFSI'], ['AN', 'DCM'])]


def test_longer_label_names_its_electrolyte():
    # The label's first half was extracted as a salt, its second half by full name.
    wrong = labelled('graphite||NMC811 full cell with FA-DCM electrolyte', [('FA', None)], [('dichloromethane', 'ClCCl')])
    assert resolve(wrong, labelled('x', solvents=[('DCM', 'ClCCl')]))[0] == (['LiFSI'], ['AN', 'DCM'])


@pytest.mark.parametrize('label,salts,solvents', [
    ('cell with FA-DCM electrolyte', [('NaPF6', None)], []),      # another salt
    ('cell with FA-DCM-2 electrolyte', [], [('DCM', 'ClCCl')]),   # another label
    ('FA-DCM versus BE electrolyte', [], [('DCM', 'ClCCl')])])    # not one electrolyte
def test_longer_label_that_does_not_fit_is_left_alone(label, salts, solvents):
    assert resolve(labelled(label, salts, solvents)) == [([n for n, _ in salts], [n for n, _ in solvents])]


def test_two_recipes_for_one_label_are_flagged():
    other = MIXTURES.replace('EC-dimethyl carbonate (DMC) mixture (1:1', 'EC-dimethyl carbonate (DMC) mixture (1:3')
    output = {'doi': DOI, 'text_measurements': {'rows': [labelled('BE', solvents=[('EC', None)])]}}
    apply_formulations(output, scan_formulations([other, LISTED], doi=DOI))
    assert 'Conflicting' in output['text_measurements']['rows'][0]['electrolyte_validation']['issues'][0]['issue']


def test_names_with_nested_brackets_are_the_same_chemical():
    row_ = labelled('FA-DCM', [('LiFSI (lithium bis(fluorosulfonyl)imide)', None)], [('DCM (dichloromethane)', None)])
    long_ = labelled('FA-DCM', [('lithium bis(fluorosulfonyl)imide (LiFSI)', None)], [('AN', None)])
    assert resolve(row_, long_) == [(['LiFSI'], ['AN', 'DCM'])] * 2


def test_label_listed_as_the_only_solvent_takes_its_recipe():
    alone = labelled('FA-DCM-based pouch cell', [], [('FA-DCM (formulation shorthand; not defined here)', None)])
    mixed = labelled('pouch cell', [('NaPF6', None)], [('FA-DCM (shorthand)', None)])
    assert resolve(alone, mixed) == [(['LiFSI'], ['AN', 'DCM']), (['NaPF6'], ['FA-DCM (shorthand)'])]


def test_older_electrolyte_blocks_keep_their_other_fields():
    block = {'name_electrolyte': 'FA-DCM electrolyte', 'Li_salt': {'material': []}, 'solvent': {'material': []},
             'EA_ratio': {'value': 3, 'unit': 'g/Ah'}}
    output = {'doi': DOI, 'text_extraction': [{'name_cell': 'cell with FA-DCM electrolyte', 'electrolyte': block}]}
    apply_formulations(output, scan_formulations([MIXTURES], doi=DOI), validate_roles=False)
    saved = output['text_extraction'][0]['electrolyte']
    assert saved['EA_ratio'] == {'value': 3, 'unit': 'g/Ah'}
    assert saved['Li_salt']['material'] == ['LiFSI'] and saved['solvent']['material'] == ['AN', 'DCM']


def _weighed_texts(second=None):
    return ['Preparation of 1.5 M LiFSI in DME/TTE:',
            second or '1LiFSI-1.2DME-3TTE: LiFSI (187.0 mg) was dissolved in DME (108.1 mg, 124 μL), then TTE (696.2 mg, 462 μL) was added.']


def _bare_record(**extra):
    return {'subject': {'type': 'cell'}, 'label': 'Cell 1', 'measurements': [], **extra, 'electrolyte': {
        'salts': [{'name': 'LiFSI', 'concentration': 1.5, 'unit': 'M'}],
        'solvents': [{'name': 'DME', 'amount': None, 'unit': None}, {'name': 'TTE', 'amount': None, 'unit': None}],
        'additives': [], 'fillers': []}}


def test_weighed_masses_under_a_recipe_heading_give_the_solvent_ratio():
    context = scan_formulations(_weighed_texts(), doi='10.1/w')
    definition, = context['definitions']
    assert definition['label'] == '1.5 M LiFSI in DME/TTE' and definition['basis'] == 'mass'
    assert [(s['name'], s['amount'], s['unit']) for s in definition['electrolyte']['solvents']] == [
        ('DME', 108.1, 'w:w'), ('TTE', 696.2, 'w:w')]
    # Inherited by the SI scan of the same text, it is still one definition.
    assert len(scan_formulations(_weighed_texts(), doi='10.1/w', inherited=[context])['definitions']) == 1

    # A bare "1.5 M LiFSI in DME/TTE" elsewhere is the same recipe, not a conflicting one.
    bare = deepcopy(definition)
    bare.update(label=None, source='recipe_registry')
    for solvent in bare['electrolyte']['solvents']:
        solvent.update(amount=None, unit=None)
    context['definitions'].insert(0, bare)
    own, cited = _bare_record(), _bare_record(is_this_work=False, cited_reference='[6]')
    same_label = _bare_record(is_this_work=False, cited_reference='[6]') | {'label': '1.5 M LiFSI in DME/TTE'}
    output = {'doi': '10.1/w', 'table_extraction': [{'rows': [own, cited, same_label]}]}
    apply_formulations(output, context)
    assert [s['amount'] for s in own['electrolyte']['solvents']] == [108.1, 696.2]
    assert own['electrolyte']['salts'][0]['concentration'] == 1.5
    # Another paper's electrolyte does not take the masses weighed out here.
    for record in (cited, same_label):
        assert [s['amount'] for s in record['electrolyte']['solvents']] == [None, None]


@pytest.mark.parametrize('text', [
    'LiFSI (187.0 mg) was dissolved in DME, then TTE (696.2 mg) was added.',                     # one not weighed
    'LiFSI (187.0 mg) in DME (108.1 mg), TTE (696.2 mg); or LiFSI (90 mg) in DME (50 mg).',      # weighed twice
])
def test_incompletely_or_repeatedly_weighed_recipes_define_nothing(text):
    assert scan_formulations(_weighed_texts(text), doi='10.1/w')['definitions'] == []


def test_a_defined_salt_without_a_structure_is_not_quarantined(table):
    def record(**extra):
        return {'subject': {'type': 'cell'}, 'label': 'Step 1', 'measurements': [], 'electrolyte': {
            'salts': [{'name': 'MMC', 'concentration': 0.4, 'unit': 'm', 'SMILES': None, **extra}],
            'solvents': [{'name': 'G4', 'amount': 1.0, 'unit': 'v:v', 'SMILES': 'COCCOCCOCCOCCOC'}],
            'additives': [], 'fillers': []}}
    defined = record(full_name='Mg(CB11H12)2', name_evidence={'quote': 'Mg(DME)3(CB11H12)2 (MMC-DME)'})
    unknown = record()
    apply_formulations({'doi': '10.1/w', 'table_extraction': [{'rows': [defined, unknown]}]}, table=table)
    assert defined['electrolyte']['salts'][0]['name'] == 'MMC' and 'electrolyte_validation' not in defined
    assert unknown['electrolyte']['salts'] == [] and unknown['electrolyte_validation']['status'] == 'needs_review'


def test_defined_formula_gives_a_molecular_weight():
    from libs.unit.molar import convert_electrolyte
    result = convert_electrolyte({
        'salts': [{'name': 'MMC', 'full_name': 'Mg(CB11H12)2', 'concentration': 0.4, 'unit': 'm'}],
        'solvents': [{'name': 'G4', 'amount': 1, 'unit': 'v:v', 'SMILES': 'COCCOCCOCCOCCOC'}]}, smiles_resolver=None)
    # 0.4 mol per kg of G4 (222.28 g/mol).
    assert result.status == 'ok'
    assert result.mol_fractions()['MMC'] == pytest.approx(0.4 / (0.4 + 1000 / 222.28), rel=1e-3)


@pytest.mark.parametrize('molarity, status', [(4.0, 'ok'), (10.0, 'unresolved')])
def test_a_salt_filling_most_of_the_solution_gets_no_mole_fraction(molarity, status):
    from libs.unit.molar import convert_electrolyte
    result = convert_electrolyte({
        'salts': [{'name': 'LiFSI', 'concentration': molarity, 'unit': 'M',
                   'SMILES': '[Li+].[N-](S(=O)(=O)F)S(=O)(=O)F'}],
        'solvents': [{'name': 'DMC', 'amount': 1, 'unit': 'v:v', 'SMILES': 'COC(=O)OC'}]},
        densities=DensityLookup(cache_path=None, online=False))
    assert result.status == status
    assert bool(result.mol_fractions()) == (status == 'ok')


def test_an_abbreviation_listed_for_two_roles_follows_the_role(tmp_path, monkeypatch):
    from libs.SMILES.get_smiles import component_roles
    from libs.SMILES.local_lookup import lookup_local_smiles
    path = tmp_path / 'chemicals.csv'
    path.write_text('abbr,name,category,smiles\n'
                    'FSA,bis(fluorosulfonyl)amide,anion,O=S(=O)(F)[N-]S(=O)(=O)F\n'
                    'FSA,"N,N-dimethylsulfamoyl fluoride",solvent,CN(C)S(=O)(=O)F\n')
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE', str(path))
    assert lookup_local_smiles('FSA') == 'O=S(=O)(F)[N-]S(=O)(=O)F'
    assert lookup_local_smiles('FSA', role='solvent') == 'CN(C)S(=O)(=O)F'
    assert lookup_local_smiles('FSA', role='salt') == 'O=S(=O)(F)[N-]S(=O)(=O)F'
    assert component_roles([{'solvents': [{'name': 'FSA'}, {'name': 'X'}], 'salts': [{'name': 'X'}]}]) == {'FSA': 'solvent'}


def test_a_defined_formula_gives_an_abbreviated_salt_its_structure(table):
    with table.open('a') as stream:
        stream.write('Mg,magnesiumion,cation,[Mg+2]\nCB11H12,carba-closo-dodecaborate,anion,B1BBC2BBBB[BH-](B1)BB2\n')
    item = {'name': 'MMC', 'concentration': 0.4, 'unit': 'm', 'full_name': 'Mg(CB11H12)2',
            'name_evidence': {'quote': 'Mg(DME)3(CB11H12)2 (MMC-DME)'}}
    record = {'label': 'x', 'electrolyte': {'salts': [item], 'solvents': [], 'additives': [], 'fillers': []}}
    apply_formulations({'doi': '10.1/w', 'table_extraction': [{'rows': [record]}]}, table=table)
    assert item['SMILES'] == '[Mg+2].B1BBC2BBBB[BH-](B1)BB2.B1BBC2BBBB[BH-](B1)BB2'


def test_the_listed_carborane_anion_has_the_right_composition():
    from rdkit import Chem
    from rdkit.Chem.rdMolDescriptors import CalcMolFormula
    from libs.SMILES.local_lookup import lookup_local_smiles
    from libs.unit.molar import formula_weight, molecular_weight
    smiles = lookup_local_smiles('Mg(CB11H12)2')
    assert smiles and molecular_weight(smiles) == pytest.approx(formula_weight('Mg(CB11H12)2'))
    # Two-centre bonds cannot draw all 30 cage contacts; every vertex still carries one H.
    anion = Chem.MolFromSmiles(lookup_local_smiles('CB11H12'))
    assert CalcMolFormula(anion) == 'CH12B11-' and {a.GetTotalNumHs() for a in anion.GetAtoms()} == {1}


BU2MG, ETALCL2 = 'CCC[CH2][Mg][CH2]CCC', '[Al+3].[CH2-]C.[Cl-].[Cl-]'
PHMGCL, ALCL3 = '[Cl][Mg][c]1ccccc1', '[Al+3].[Cl-].[Cl-].[Cl-]'
THF = 'C1CCOC1'


def _complex(name, *salts, **amounts):
    return {'subject': {'type': 'electrolyte_formulation', 'name': name}, 'label': 'x', 'electrolyte': {
        'solvents': [{'name': 'THF', 'amount': 1.0, 'unit': 'v:v', 'SMILES': THF}],
        'salts': [{'name': n, 'SMILES': s, 'concentration': amounts.get(n), 'unit': None} for n, s in salts],
        'additives': [], 'fillers': []}}


def _salts(record):
    return [(s['name'], s['concentration'], s['unit']) for s in record['electrolyte']['salts']]


def test_precursor_ratio_of_an_electrolyte_name_fills_the_salts(table):
    dcc = _complex('DCC (1:2 Bu2Mg/EtAlCl2 in THF)', ('Bu2Mg', BU2MG), ('EtAlCl2', ETALCL2))
    # One Mg per complex: per mole of complex and per mole of Mg are the same.
    molar = _complex('0.25 M DCC (1:2 Bu2Mg/EtAlCl2 in THF)', ('Bu2Mg', BU2MG), ('EtAlCl2', ETALCL2))
    # Two Mg per complex: 0.4 M is ambiguous, so only the ratio is certain. The salts are listed in the other order.
    apc = _complex('0.4 M APC (2:1 PhMgCl/AlCl3 in THF)', ('AlCl3', ALCL3), ('PhMgCl', PHMGCL))
    after = _complex('Mg(TFSI)2/MgCl2 (2:1) in DME', ('Mg(TFSI)2', '[Mg+2]'), ('MgCl2', '[Cl-].[Cl-].[Mg+2]'))
    output = {'doi': '10.1/w', 'table_extraction': [{'rows': [dcc, molar, apc, after]}]}
    apply_formulations(output, table=table)
    apply_formulations(output, table=table)  # unchanged by a second pass
    assert _salts(dcc) == [('Bu2Mg', 1, 'mol:mol'), ('EtAlCl2', 2, 'mol:mol')]
    assert _salts(molar) == [('Bu2Mg', 0.25, 'M'), ('EtAlCl2', 0.5, 'M')]
    assert _salts(apc) == [('AlCl3', 1, 'mol:mol'), ('PhMgCl', 2, 'mol:mol')]
    assert _salts(after) == [('Mg(TFSI)2', 2, 'mol:mol'), ('MgCl2', 1, 'mol:mol')]
    assert apc['precursor_ratio']['molarity']['readings'] == [
        {'per': 'complex', 'concentrations': {'AlCl3': 0.4, 'PhMgCl': 0.8}},
        {'per': 'Mg', 'concentrations': {'AlCl3': 0.2, 'PhMgCl': 0.4}}]
    annotate_molar_composition(output, densities=DensityLookup(cache_path=None, online=False))
    assert dcc['molar_composition']['status'] == 'partial'  # the THF share is not stated
    assert [s['mol_fraction'] for s in dcc['electrolyte']['salts']] == pytest.approx([1 / 3, 2 / 3], rel=1e-4)
    assert molar['molar_composition']['status'] == 'ok'
    bu, et = (s['mol_fraction'] for s in molar['electrolyte']['salts'])
    assert et == pytest.approx(2 * bu, rel=1e-4)


@pytest.mark.parametrize('name, amounts', [
    ('LiFSI/LiTFSI electrolyte', {}),                       # no ratio
    ('LiFSI/LiTFSI (1:1 by weight) in DME', {}),            # not moles
    ('1:1 w/w LiFSI/LiTFSI in DME', {}),
    ('LiFSI/LiTFSI (1:1:1) in DME', {}),                    # parts do not fit
    ('LiFSI/LiTFSI (2:1) in DME', {'LiFSI': 1.0}),          # an amount is already stated
    ('LiFSI/LiTFSI in DME/DOL (1:1)', {}),                  # the ratio of the solvents
])
def test_a_ratio_that_is_not_the_salts_molar_ratio_is_not_used(table, name, amounts):
    record = _complex(name, ('LiFSI', '[Li+].[N-](S(=O)(=O)F)S(=O)(=O)F'), ('LiTFSI', '[Li+]'), **amounts)
    before = deepcopy(record)
    apply_formulations({'doi': '10.1/w', 'table_extraction': [{'rows': [record]}]}, table=table)
    assert record == before


# ── "v:v" and figure series that vary the electrolyte along x ─────────────

@pytest.mark.parametrize('basis', ['v/v', 'v:v', 'v : v', 'vol:vol', 'vol/vol'])
def test_a_volume_basis_is_read_with_a_colon_or_a_slash(basis):
    assert recipes_of(f'We used 1 M LiPF6 in EC/DEC (3:7 {basis}), denoted as E1.') == [
        ('E1', [('LiPF6', 1)], [('EC', 3), ('DEC', 7)])]
    assert recipes_of(f'The E1 and E2 electrolytes were 1 M LiPF6/EC-DMC (1:1 {basis}) and 1 M LiFSI/AN-TTE '
                      f'(1:4{basis}), respectively.') == [
        ('E1', [('LiPF6', 1)], [('EC', 1), ('DMC', 1)]), ('E2', [('LiFSI', 1)], [('AN', 1), ('TTE', 4)])]


@pytest.mark.parametrize('basis', ['w:w', 'mol:mol', 'at 4.2 V: very stable'])
def test_another_basis_is_not_a_volume_basis(basis):
    assert recipes_of(f'We used 1.5 M LiFSI in an AN-TTE mixture (1:4 {basis}) (denoted as E1).') == []


def recipe(label, molarity, parts=(1.0, 1.0), **more):
    salts = [{'name': 'NaPF6', 'concentration': molarity, 'unit': 'M'}]
    return {'label': label, 'evidence': {'quote': label}, 'electrolyte': {
        'salts': salts, 'additives': [], 'fillers': [], **more,
        'solvents': [{'name': n, 'amount': a, 'unit': 'v:v'} for n, a in zip(('EC', 'DEC'), parts)]}}


def curve(label, x_quantity, *, salt=None, parts=(1.0, 1.0), definitions, roles=False, **more):
    """One figure series after its recipe was applied: salts, solvents and the whole record."""
    series = {'label': label, 'x_quantity': x_quantity, 'electrolyte': {
        'salts': [{'name': 'NaPF6', 'concentration': salt, 'unit': salt and 'M'}], 'additives': [], 'fillers': [], **more,
        'solvents': [{'name': n, 'amount': a, 'unit': a and 'v:v'} for n, a in zip(('EC', 'DEC'), parts)]}}
    output = {'doi': DOI, 'graph_digitization': {'Figure1': {'series': [series]}}}
    context = {'doi': DOI, 'definitions': definitions}
    apply_formulations(output, context, validate_roles=roles)
    once = deepcopy(series)
    apply_formulations(output, context, validate_roles=roles)
    assert series == once
    electrolyte = series['electrolyte']
    return ([s['concentration'] for s in electrolyte['salts']], [s['amount'] for s in electrolyte['solvents']], series)


def test_a_concentration_sweep_gets_no_fixed_concentration():
    # 10.1149/1945-7111/abf8d9, Fig. 1a: conductivity against c was given the
    # 1.5 M of the one sample the text describes.
    definitions = [recipe('1.5 M NaPF6', 1.5)]
    salts, solvents, series = curve('NaPF6', 'concentration', definitions=definitions)
    assert (salts, solvents) == ([None], [1.0, 1.0])
    assert series['electrolyte']['salts'][0]['unit'] is None
    assert series['electrolyte_resolution']['swept'] == ['NaPF6']
    for axis in ('temperature', 'cycle_number', None):  # a single sample still gets it
        salts, _, series = curve('NaPF6', axis, definitions=definitions)
        assert salts == [1.5] and 'swept' not in series['electrolyte_resolution']


def test_recipes_differing_only_in_the_swept_amount_do_not_conflict():
    definitions = [recipe('0.5 M NaPF6', 0.5), recipe('1.5 M NaPF6', 1.5)]
    salts, solvents, series = curve('NaPF6', 'concentration', definitions=definitions, roles=True)
    assert (salts, solvents) == ([None], [1.0, 1.0]) and 'electrolyte_validation' not in series
    assert 'electrolyte_validation' in curve('NaPF6', 'temperature', definitions=definitions, roles=True)[2]


def test_an_amount_the_record_states_is_held_constant():
    fec = lambda amount: {'additives': [{'name': 'FEC', 'amount': amount, 'unit': amount and 'wt%'}]}
    definitions = [recipe('E1', 1.0, **fec(5.0))]
    for label, salt in (('E1', 1.0), ('E1', None)):
        salts, _, series = curve(label, 'concentration', salt=salt, definitions=definitions, **fec(None))
        assert salts == [salt] and series['electrolyte']['additives'][0]['amount'] is None
    # printed in the label only
    salts, _, series = curve('1 M NaPF6', 'concentration', definitions=[recipe('1 M NaPF6', 1.0, **fec(5.0))], **fec(None))
    assert salts == [1.0] and series['electrolyte_resolution']['swept'] == ['FEC']


def test_the_molarity_of_a_shorthand_is_a_stated_amount(table):
    output = doc()
    row(output)['x_quantity'] = 'concentration'
    apply_formulations(output, scan_formulations([TEXT], doi=DOI), table=table)
    assert [(s['name'], s['concentration']) for s in row(output)['electrolyte']['salts']] == [('KFSI', 1)]


def test_a_solvent_ratio_sweep_gets_no_fixed_ratio():
    # 10.1016/j.joule.2024.101811, Fig. 1: conductivity against "THF ratio (%)"
    # was given the 4:1 of the optimized blend.
    definitions = [recipe('NaPF6-EC/DEC', 1.0, (4.0, 1.0))]
    sweep = dict(salt=1.0, parts=(None, None), definitions=definitions)
    salts, solvents, series = curve('NaPF6-EC/DEC', 'composition', **sweep)
    assert (salts, solvents) == ([1.0], [None, None]) and series['electrolyte_resolution']['swept'] == ['DEC', 'EC']
    assert curve('NaPF6-EC/DEC', 'temperature', **sweep)[1] == [4.0, 1.0]
    named = dict(sweep, definitions=[recipe('NaPF6-EC/DEC 4:1', 1.0, (4.0, 1.0))])
    assert curve('NaPF6-EC/DEC 4:1', 'composition', **named)[1] == [4.0, 1.0]
