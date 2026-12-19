"""Series templates: one stated recipe with placeholders for a whole family of labels.

The fixture is the SI of 10.1016/j.joule.2026.102634: "a precise molar ratio
of LiFSI: primary solvent: diluent was fixed at 1:1.2:3 ... abbreviated as
solvent-diluent (e.g., ... LiFSI, DMEE, and TME is denoted as DMEE-TME)".
Before templates, every DME-/DMEE- series of that paper had no salt amount
and no solvent ratio, and the baseline "dissolving LiPF6 in ... EC and DMC
(1:1 by volume) to achieve a final concentration of 1.0 M" was rejected
because 1.0 M is not printed next to LiPF6.
"""
from copy import deepcopy
import json

import pytest

from libs import recipes
from libs.formulations import apply_formulations, scan_formulations
from libs.unit import DensityLookup, annotate_molar_composition

DOI = '10.1016/j.joule.2026.102634'

PREPARATION = (
    'All electrolyte solutions were prepared inside an argon-filled glovebox where both water and oxygen '
    'concentrations were maintained below 0.01 ppm. The baseline electrolyte (BE) was formulated by dissolving '
    'LiPF6 in a mixture of EC and DMC (1:1 by volume) to achieve a final concentration of 1.0 M. The series of '
    'fluorinated ether-based electrolytes were systematically prepared using LiFSI as the lithium salt. These '
    'formulations consist of three components: the LiFSI salt, a primary glyme solvent (DME or DMEE), and '
    'a fluorinated ether serving as a diluent. For all electrolytes in this series, a precise molar ratio of '
    'LiFSI: primary solvent: diluent was fixed at 1:1.2:3. This fixed-salt formulation was used to isolate the '
    'solvent/diluent molecular charge-topology effect. Hereafter, these electrolytes are abbreviated as '
    'solvent-diluent (e.g., the mixture using LiFSI, DMEE, and TME is denoted as DMEE-TME). In a typical '
    'procedure, the calculated amounts were mixed.')
MAIN = ['The Aurbach CE of DMEE-TME reaches 99.80%, the highest among the twenty electrolytes screened.']

RATIO = 'For all electrolytes in this series, a precise molar ratio of LiFSI: primary solvent: diluent was fixed at 1:1.2:3.'
LABEL = ('Hereafter, these electrolytes are abbreviated as solvent-diluent (e.g., the mixture using LiFSI, DMEE, '
         'and TME is denoted as DMEE-TME).')
CHOICES = ('These formulations consist of three components: the LiFSI salt, a primary glyme solvent (DME or DMEE), '
           'and a fluorinated ether serving as a diluent.')
BASELINE = ('The baseline electrolyte (BE) was formulated by dissolving LiPF6 in a mixture of EC and DMC '
            '(1:1 by volume) to achieve a final concentration of 1.0 M.')

TEMPLATE = {
    'pattern': 'solvent-diluent', 'example': 'DMEE-TME',
    'components': [{'name': 'LiFSI', 'role': 'salt', 'placeholder': False, 'choices': [], 'amount': 1, 'unit': None},
                   {'name': 'primary solvent', 'role': 'solvent', 'placeholder': True, 'choices': ['DME', 'DMEE'],
                    'amount': 1.2, 'unit': None},
                   {'name': 'diluent', 'role': 'solvent', 'placeholder': True, 'choices': [], 'amount': 3,
                    'unit': None}],
    'evidence': [{'role': 'recipe', 'quote': RATIO}, {'role': 'label', 'quote': LABEL},
                 {'role': 'choices', 'quote': CHOICES}]}
RECIPE = {'labels': ['BE', 'baseline electrolyte'],
          'components': [{'name': 'LiPF6', 'role': 'salt', 'amount': 1.0, 'unit': 'M'},
                         {'name': 'EC', 'role': 'solvent', 'amount': 1, 'unit': None},
                         {'name': 'DMC', 'role': 'solvent', 'amount': 1, 'unit': None}],
          'evidence': [{'role': 'recipe', 'quote': BASELINE}]}


class Model:
    def __init__(self, recipes_=(RECIPE,), templates=(TEMPLATE,)):
        self.answer = {'recipes': deepcopy(list(recipes_)), 'templates': deepcopy(list(templates))}
        self.prompts = []

    def predict(self, prompt):
        self.prompts.append(prompt)
        sent = json.loads(prompt[prompt.index('[{"passage_id"'):])
        out = deepcopy(self.answer)
        for item in out['recipes'] + out['templates']:
            for piece in item['evidence']:
                quote = recipes._norm(piece['quote'])
                piece['passage_id'] = next((p['passage_id'] for p in sent if quote in recipes._norm(p['text'])), 'R?')
        return json.dumps(out)


def si():
    return recipes.excerpts([{'id': 'si:p2', 'asset_id': 'si', 'sha256': 'x', 'location': 'page2',
                              'text': PREPARATION}])


def scan(model=None):
    return scan_formulations(MAIN, doi=DOI, llm=model or Model(), supplementary=si())


# ── Gate and grounding ─────────────────────────────────────────────────────

def test_gate_keeps_what_the_placeholders_stand_for():
    text = si()[0]['text']
    assert '(DME or DMEE)' in text           # the sentence before a bare ratio travels with it
    assert 'denoted as DMEE-TME' in text


def test_template_is_grounded_with_its_order_choices_and_molar_basis():
    context = scan()
    [template] = context['templates']
    assert template['pattern'] == 'solvent-diluent' and template['separator'] == '-'
    assert template['slot_order'] == ['primary solvent', 'diluent']
    assert template['components'][1]['choices'] == ['DME', 'DMEE']
    assert template['basis'] == 'mole' and template['evidence']['quote'] == RATIO
    assert context['registry']['templates_grounded'] == 1
    assert 'templates' in context and context['fingerprint']


def test_single_salt_binds_to_a_stated_final_concentration():
    [be] = scan()['definitions']
    assert be['label'] == 'BE'
    assert be['electrolyte']['salts'] == [{'name': 'LiPF6', 'concentration': 1.0, 'unit': 'M'}]
    assert {i['name']: (i['amount'], i['unit']) for i in be['electrolyte']['solvents']} == {
        'EC': (1.0, 'v:v'), 'DMC': (1.0, 'v:v')}


def mutated(change):
    template = deepcopy(TEMPLATE)
    change(template)
    return scan(Model(templates=[template]))


@pytest.mark.parametrize('change,reason', [
    (lambda t: t['components'][2].__setitem__('amount', 2), 'unbound_amount'),
    # A fabricated quote is dropped, so the placeholders it alone named are ungrounded.
    (lambda t: t['evidence'].__setitem__(0, {'role': 'recipe', 'quote': 'a precise ratio of LiFSI: primary solvent: diluent'}), 'ungrounded_name'),
    (lambda t: t.__setitem__('pattern', 'glyme-diluent'), 'ungrounded_pattern'),
    (lambda t: t['components'][1].__setitem__('choices', ['DME', 'DEE']), 'ungrounded_choice'),
    (lambda t: t.__setitem__('example', 'TME-DMEE'), 'ungrounded_example'),   # not printed
    (lambda t: t['components'][1].__setitem__('choices', ['DME']), 'bad_example'),  # printed DMEE-TME breaks it
    (lambda t: t['components'][1].__setitem__('placeholder', False), 'bad_pattern'),
    (lambda t: [c.__setitem__('placeholder', False) for c in t['components']], 'no_placeholder'),
])
def test_template_claims_that_do_not_ground_are_rejected(change, reason):
    context = mutated(change)
    assert 'templates' not in context
    assert context['registry']['templates_rejected'] == {reason: 1}


def test_a_volume_ratio_of_salt_and_solvents_is_not_a_template():
    text = PREPARATION.replace('a precise molar ratio of', 'a precise volume ratio of')
    template = deepcopy(TEMPLATE)
    template['evidence'][0]['quote'] = RATIO.replace('molar ratio', 'volume ratio')
    excerpts = recipes.excerpts([{'id': 'si:p2', 'asset_id': 'si', 'sha256': 'x', 'location': 'page2', 'text': text}])
    context = scan_formulations(MAIN, doi=DOI, llm=Model(templates=[template]), supplementary=excerpts)
    assert context['registry']['templates_rejected'] == {'unsupported_basis': 1}


# ── Instantiation ──────────────────────────────────────────────────────────

def test_instantiate_fills_placeholders_in_pattern_order():
    [template] = scan()['templates']
    d = recipes.instantiate(template, 'DME-TTE (low temperature)', known=lambda n, r: n == 'TTE')
    assert d['label'] == 'DME-TTE' and d['template']['fill'] == {'primary solvent': 'DME', 'diluent': 'TTE'}
    assert d['electrolyte']['salts'] == [{'name': 'LiFSI', 'concentration': 1, 'unit': 'mol:mol',
                                          'unit_origin': 'basis_evidence'}]
    assert [(i['name'], i['amount'], i['unit']) for i in d['electrolyte']['solvents']] == [
        ('DME', 1.2, 'mol:mol'), ('TTE', 3, 'mol:mol')]


@pytest.mark.parametrize('label', ['TTE-DME', 'DEE-TTE', 'DME-XYZ', 'DMEE-TME 01', 'DME', 'DME-TTE-OTE',
                                   'DME-DME', 'DME-LiFSI'])
def test_labels_outside_the_rule_get_no_recipe(label):
    [template] = scan()['templates']
    known = lambda n, r: n in ('TTE', 'TME', 'OTE', 'DME', 'LiFSI')
    assert recipes.instantiate(template, label, known) is None


# ── Joining extracted records ──────────────────────────────────────────────

SMILES = {'LiFSI': '[Li+].[N-](S(=O)(=O)F)S(=O)(=O)F', 'DMEE': 'CCOCCOC', 'TME': 'COC(C(F)F)(F)F',
          'DME': 'COCCOC', 'TTE': 'FC(F)C(F)(F)COC(F)(F)C(F)F'}


def comp(name, category='solvents'):
    return {'name': name, ('concentration' if category == 'salts' else 'amount'): None, 'unit': None,
            **({'SMILES': SMILES[name]} if name in SMILES else {})}


def record(label, solvents, salts=('LiFSI',)):
    return {'label': label, 'electrolyte': {'salts': [comp(s, 'salts') for s in salts],
                                            'solvents': [comp(s) for s in solvents], 'additives': [], 'fillers': []}}


def test_series_labels_resolve_through_the_template():
    context = scan()
    output = {'doi': DOI, 'graph_digitization': {'Figure2': {'series': [
        record('DMEE-TME', ['DMEE', 'TME']),
        record('DME-BTFEE', ['DME', 'BTFEE']),     # an open slot accepts a chemical the record names
        record('DME-TTE', ['DME', 'TTE'], salts=()),  # the legend omitted the salt
        record('DME-QQQ', ['DME']),                # nothing in this paper names QQQ
        record('BE', ['EC', 'DMC'], salts=('LiPF6',)),
    ]}}}
    apply_formulations(output, context, table=None, validate_roles=False)
    series = output['graph_digitization']['Figure2']['series']
    res = [(s['label'], (s.get('electrolyte_resolution') or {}).get('match')) for s in series]
    assert res == [('DMEE-TME', 'template'), ('DME-BTFEE', 'template'), ('DME-TTE', 'template'),
                   ('DME-QQQ', None), ('BE', 'label')]
    tme = series[0]
    assert tme['electrolyte_resolution']['template']['fill'] == {'primary solvent': 'DMEE', 'diluent': 'TME'}
    assert tme['electrolyte_resolution']['evidence']['quote'] == RATIO
    assert series[2]['electrolyte']['salts'][0]['name'] == 'LiFSI'

    densities = DensityLookup({}, table_path=None, cache_path=None, online=False)
    annotate_molar_composition(output, densities=densities)
    fractions = {i['name']: i['mol_fraction'] for cat in ('salts', 'solvents') for i in tme['electrolyte'][cat]}
    assert fractions == {'LiFSI': pytest.approx(1 / 5.2, abs=1e-5), 'DMEE': pytest.approx(1.2 / 5.2, abs=1e-5),
                         'TME': pytest.approx(3 / 5.2, abs=1e-5)}


def test_si_document_scan_inherits_templates():
    main = scan()
    child = scan_formulations(['Fig. S4. Aurbach CE of DME-OTE.'], doi=DOI, inherited=[main])
    assert child['templates'] == main['templates']
    assert child['fingerprint'] != scan_formulations([], doi=DOI)['fingerprint']
    other = scan_formulations([], doi='10.1/other', inherited=[main])
    assert 'templates' not in other


def test_a_label_with_no_listed_ingredients_still_resolves():
    context = scan()
    empty = lambda label: {'label': label, 'electrolyte': {'salts': [], 'solvents': []}}
    output = {'doi': DOI, 'graph_digitization': {'Figure4': {'series': [
        empty('DMEE-TME'), empty('BE'), empty('Ref.20'), {'label': 'DMEE-TME 01', 'electrolyte': {}}]}},
        'text_measurements': {'rows': [record('DME-TME', ['DME', 'TME'])]}}  # identifies TME for the open slot
    apply_formulations(output, context, table=None, validate_roles=False)
    apply_formulations(output, context, table=None)
    series = output['graph_digitization']['Figure4']['series']
    assert [(s.get('electrolyte_resolution') or {}).get('match') for s in series] == ['template', 'label', None, 'template_replicate']
    assert [i['name'] for i in series[0]['electrolyte']['solvents']] == ['DMEE', 'TME']
    assert series[1]['electrolyte']['salts'][0]['name'] == 'LiPF6'
    assert 'electrolyte_validation' not in series[2]  # Ref.20: no recipe, nothing to review


def test_empty_records_are_left_alone_without_definitions():
    output = {'doi': DOI, 'graph_digitization': {'F': {'series': [{'label': 'X', 'electrolyte': {}}]}}}
    assert apply_formulations(output, {'doi': DOI, 'definitions': []}, table=None) == {}
    assert output['graph_digitization']['F']['series'][0] == {'label': 'X', 'electrolyte': {}}


def test_an_open_slot_accepts_a_name_another_record_of_the_paper_lists():
    context = scan()
    output = {'doi': DOI, 'graph_digitization': {'Figure2': {'series': [
        record('DME-BTFEE', ['DME']),               # the conductivity legend dropped BTFEE
        record('DMEE-BTFEE', ['DMEE', 'BTFEE'])]}}}  # the CE legend names it
    apply_formulations(output, context, table=None, validate_roles=False)
    first = output['graph_digitization']['Figure2']['series'][0]
    assert first['electrolyte_resolution']['template']['fill'] == {'primary solvent': 'DME', 'diluent': 'BTFEE'}


def test_the_same_rule_quoted_twice_is_kept_once():
    main = scan()
    again = deepcopy(main)
    again['templates'][0]['evidence']['quote'] = 'a precise molar ratio of LiFSI: primary solvent: diluent was fixed at 1:1.2:3'
    child = scan_formulations([], doi=DOI, inherited=[main, again])
    assert len(child['templates']) == 1


# ── Numbered cells ─────────────────────────────────────────────────────────

@pytest.mark.parametrize('label,expected', [
    ('DMEE-TME 01', ('DMEE-TME', '01')),
    ('DMEE-TME 02 (discharge capacity)', ('DMEE-TME (discharge capacity)', '02')),
    ('DMEE-TME 01 Coulombic efficiency', ('DMEE-TME (Coulombic efficiency)', '01')),
    ('E1 #2', ('E1', '2')),
    ('E1 cell 3', ('E1', '3')),
    ('DME-TTE 50', (None, None)),             # may be 50 °C: a bare number is not a cell
    ('LiFSI 4', (None, None)),                # may be 4 M
    ('Percentile (DMEE-TME 01)', (None, None)),
    ('DMEE-TME', (None, None)),
])
def test_cell_numbers_are_recognised_only_when_padded_or_marked(label, expected):
    from libs.formulations import _replicate
    assert _replicate(label) == expected


def test_numbered_cells_take_their_electrolytes_recipe():
    context = scan()
    empty = lambda label: {'label': label, 'electrolyte': {}}
    output = {'doi': DOI, 'graph_digitization': {'Figure5': {'series': [
        empty('DMEE-TME 01 (discharge capacity)'), empty('DMEE-TME 02'), empty('BE #1'),
        empty('Percentile (DMEE-TME 01)'), empty('DMEE-TME 50'), empty('DMEE-TME 02 specific energy density')]}},
        'text_measurements': {'rows': [record('DMEE-TME', ['DMEE', 'TME'])]}}
    apply_formulations(output, context, table=None, validate_roles=False)
    series = output['graph_digitization']['Figure5']['series']
    got = [((s.get('electrolyte_resolution') or {}).get('match'), (s.get('electrolyte_resolution') or {}).get('replicate'))
           for s in series]
    assert got == [('template_replicate', ['01']), ('template_replicate', ['02']), ('label_replicate', ['1']),
                   (None, None), (None, None), ('template_replicate', ['02'])]
    assert series[0]['electrolyte_resolution']['label'] == 'DMEE-TME'
    assert [i['name'] for i in series[1]['electrolyte']['solvents']] == ['DMEE', 'TME']


def test_a_label_that_matches_as_written_is_not_read_as_a_numbered_cell():
    context = scan()
    context['definitions'].append({**deepcopy(context['definitions'][0]), 'label': 'BE 01', 'aliases': [],
                                   'electrolyte': {'salts': [{'name': 'LiPF6', 'concentration': 2.0, 'unit': 'M'}],
                                                   'solvents': [{'name': 'EC', 'amount': 1.0, 'unit': 'v:v'}],
                                                   'additives': [], 'fillers': []}})
    output = {'doi': DOI, 'graph_digitization': {'F': {'series': [{'label': 'BE 01', 'electrolyte': {}}]}}}
    apply_formulations(output, context, table=None, validate_roles=False)
    resolution = output['graph_digitization']['F']['series'][0]['electrolyte_resolution']
    assert resolution['match'] == 'label' and 'replicate' not in resolution
    assert resolution['label'] == 'BE 01'
