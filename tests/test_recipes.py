"""Recipe registry: composed evidence, deterministic basis, no default volume ratio.

The fixture is 10.1016/j.ensm.2025.104733 (Tu et al., Energy Storage Mater.
83, 104733). Its recipes are spread over the main text ("(denoted as TPP)"),
SI Table S1 (unitless "0.75NaPF6:0.62NaODFB:4.5TEP:1.5PC:3.5PhCF3"), the
Fig. S1 caption ("(molar ratio)"), a stated 1.37 mol L-1 total and SI Table
S2 (MD molecule counts). Before the registry every series of it came out
with null salt amounts, and "6TEP-3.5PhCF3" was read by volume (x = 0.553).
"""
from copy import deepcopy
import csv
import json
from unittest.mock import Mock

import pytest

from libs import recipes
from libs.formulations import _label_match, apply_formulations, scan_formulations
from libs.SMILES.registry import HEADERS
from libs.unit import DensityLookup, annotate_molar_composition
from libs.unit.coverage import composition_coverage

DOI = '10.1016/j.ensm.2025.104733'

MAIN = [
    'Balance of safety, wide temperature tolerance and interface compatibility is essential for developing '
    'high-temperature electrolytes for NIBs in practice. Electrolyte with a ternary solvent of '
    '4.5TEP-3.5PhCF3–1.5 PC (denoted as TPP) is designed to address the high-temperature performance of NIBs. '
    'Table S1 and Fig. S1 presents the details of different electrolytes, and dual salts of sodium '
    'hexafluorophosphate (NaPF6) and sodium-difluoro(oxalato)borate (NaODFB) are employed for electrolytes.',
    'Fig. 2h exhibits the coordination environment of Na+ in the electrolytes. In the binary 6TEP-3.5PhCF3 (TP) '
    'electrolyte, TEP solvents exhibiting a dominating coordination number of 2.9 towards Na+ due to the high '
    'solvating capability and the anions show a coordination number of 1.07.',
    'Consequently, at a conventional salt concentration of 1.37 M, the designed electrolyte achieves a wide '
    'electrochemical stability window exceeding 6 V vs. Na/Na+.',
    'High-quality CEI is critical for maintaining structural stability for oxide cathodes and suppressing '
    'electrolyte decomposition during long-term cycling under high temperature.',
]

PREPARATION = (
    'Electrolyte preparation: Battery grade sodium hexafluorophosphate (NaPF6) salt (Shandong Hairong) and '
    'sodium-difluoro(oxalato)borate (NaODFB) salt (SaiWei) were dried at 80 oC for 12 h in an Ar-filled glovebox '
    'before use. Battery-grade dimethyl carbonate (DMC), propylene carbonate (PC), ethylene carbonate (EC), '
    'triethyl phosphate (TEP) (Sigma-Aldrich, 99.8%), trifluorotoluene (PhCF3) (Macklin, 99%) were dried using '
    '4 Å molecular sieves for two days before use in the Ar-filled glovebox. The conventional 1 M NaPF6 in '
    'EC/DMC electrolyte (1:1 by volume) is the baseline carbonate electrolyte. The optimized ternary electrolyte, '
    'formulated as 4.5TEP-1.5PC-3.5PhCF₃, exhibits a concentration of 1.37 mol L-1. Ternay solvent electrolytes '
    'were prepared by dissolving NaPF6 and NaODFB into the solvents.')
FIG_S1 = ('Fig. S1. NFM-HC cell testing of different solvent ratio in TEP-PhCF3-PC ternary system at 55 oC. '
          'The 4.5TEP-1.5PC-3.5PhCF3 (molar ratio) system exhibited the best performance.')
TABLE_S1 = ('Electrolyte details | Abbreviation\n'
            '1 M NaPF6-EC/DMC(V/V) | 1 M NaPF6-EC/DMC\n'
            '0.75NaPF6:0.62NaODFB:6TEP:3.5PhCF3 | NaPF6-NaODFB-TP\n'
            '0.75NaPF6:0.62NaODFB:4.5TEP:1.5PC:3.5PhCF3 | NaPF6-NaODFB-TPP')
TABLE_S2 = ('System | NaPF6 | NaODFB | TEP | PC | PhCF3\n'
            'TEP | 75 | 62 | 600 | 0 | 350\n'
            'TPP | 75 | 62 | 450 | 150 | 350')
SI = [
    ('block5', PREPARATION),
    ('block16', FIG_S1),
    ('block44', 'Fig. S13. Gas composition in carbonate-based and TPP-based electrolytes.'),
    ('block79', 'Table S1. The specific compositions and abbreviations for different electrolytes studied in this work.'),
    ('block80', TABLE_S1),
    ('block81', 'Table S2. The specific species and number of molecules employed for MD simulations.'),
    ('block82', TABLE_S2),
]

# What a competent model returns; passage IDs are filled from the prompt.
ANSWER = [
    {'labels': ['1 M NaPF6-EC/DMC', '1 M NaPF6-EC/DMC(V/V)'],
     'components': [{'name': 'NaPF6', 'role': 'salt', 'amount': 1, 'unit': 'M'},
                    {'name': 'EC', 'role': 'solvent', 'amount': 1, 'unit': None},
                    {'name': 'DMC', 'role': 'solvent', 'amount': 1, 'unit': None}],
     'evidence': [{'role': 'label', 'quote': '1 M NaPF6-EC/DMC(V/V) | 1 M NaPF6-EC/DMC'},
                  {'role': 'recipe', 'quote': 'The conventional 1 M NaPF6 in EC/DMC electrolyte (1:1 by volume) '
                                              'is the baseline carbonate electrolyte.'}]},
    {'labels': ['NaPF6-NaODFB-TP', 'TP'],
     'components': [{'name': 'NaPF6', 'role': 'salt', 'amount': 0.75, 'unit': None},
                    {'name': 'NaODFB', 'role': 'salt', 'amount': 0.62, 'unit': None},
                    {'name': 'TEP', 'role': 'solvent', 'amount': 6, 'unit': None},
                    {'name': 'PhCF3', 'role': 'solvent', 'amount': 3.5, 'unit': None}],
     'evidence': [{'role': 'recipe', 'quote': '0.75NaPF6:0.62NaODFB:6TEP:3.5PhCF3 | NaPF6-NaODFB-TP'},
                  {'role': 'label', 'quote': 'In the binary 6TEP-3.5PhCF3 (TP) electrolyte'}]},
    {'labels': ['NaPF6-NaODFB-TPP', 'TPP'],
     'components': [{'name': 'NaPF6', 'role': 'salt', 'amount': 0.75, 'unit': None},
                    {'name': 'NaODFB', 'role': 'salt', 'amount': 0.62, 'unit': None},
                    {'name': 'TEP', 'role': 'solvent', 'amount': 4.5, 'unit': None},
                    {'name': 'PC', 'role': 'solvent', 'amount': 1.5, 'unit': None},
                    {'name': 'PhCF3', 'role': 'solvent', 'amount': 3.5, 'unit': None}],
     'evidence': [{'role': 'recipe', 'quote': '0.75NaPF6:0.62NaODFB:4.5TEP:1.5PC:3.5PhCF3 | NaPF6-NaODFB-TPP'},
                  {'role': 'label', 'quote': 'Electrolyte with a ternary solvent of 4.5TEP-3.5PhCF3–1.5 PC '
                                             '(denoted as TPP)'},
                  {'role': 'basis', 'quote': 'The 4.5TEP-1.5PC-3.5PhCF3 (molar ratio) system exhibited the best '
                                             'performance.'}]},
]

SMILES = {'NaPF6': '[Na+].F[P-](F)(F)(F)(F)F', 'NaODFB': '[B-]1(OC(=O)C(=O)O1)(F)F.[Na+]',
          'TEP': 'CCOP(=O)(OCC)OCC', 'PC': 'CC1COC(=O)O1', 'PhCF3': 'FC(F)(F)c1ccccc1',
          'EC': 'O=C1OCCO1', 'DMC': 'COC(=O)OC'}


class Model:
    """Answers like a model that quotes correctly; records each prompt."""

    def __init__(self, answer=ANSWER):
        self.answer, self.prompts = answer, []

    def predict(self, prompt):
        self.prompts.append(prompt)
        sent = json.loads(prompt[prompt.index('[{"passage_id"'):])
        out = deepcopy(self.answer)
        for recipe in out:
            for piece in recipe['evidence']:
                quote = recipes._norm(piece['quote'])
                piece['passage_id'] = next((p['passage_id'] for p in sent if quote in recipes._norm(p['text'])), 'R?')
        return json.dumps({'recipes': out})


def si_passages(drop=()):
    return [{'id': f'si:{block}:0', 'asset_id': 'si', 'sha256': 'x', 'location': block, 'text': text}
            for block, text in SI if block not in drop]


def scan(model=None, *, main=MAIN, drop=(), extra=()):
    model = model or Model()
    context = scan_formulations(main + list(extra), doi=DOI, llm=model,
                                supplementary=recipes.excerpts(si_passages(drop)))
    return context, model


def by_label(context):
    return {d['label']: d for d in context['definitions']}


def amounts(definition, category):
    field = 'concentration' if category == 'salts' else 'amount'
    return {i['name']: (i[field], i['unit']) for i in definition['electrolyte'][category]}


@pytest.fixture
def table(tmp_path, monkeypatch):
    path = tmp_path / 'chemicals.csv'
    roles = {'NaPF6': 'salt', 'NaODFB': 'salt'}
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows({'abbr': n, 'category': roles.get(n, 'solvent'), 'smiles': s} for n, s in SMILES.items())
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE', str(path))
    return path


# ── Gate and call budget ───────────────────────────────────────────────────

def test_gate_keeps_recipe_passages_and_tables_whole():
    si = recipes.excerpts(si_passages())
    sources = {e['source']['location']: e for e in si}
    assert set(sources) == {'block5', 'block16', 'block79', 'block80', 'block82'}
    assert sources['block80']['text'] == TABLE_S1          # composition table travels whole
    assert sources['block82']['counts'] and not sources['block80']['counts']
    main = recipes.excerpts(MAIN)
    assert [e['source']['location'] for e in main] == ['paragraph1', 'paragraph2', 'paragraph3']
    assert 'Shandong Hairong' not in sources['block5']['text']  # sentences, not whole paragraphs


def test_one_call_for_main_and_si_and_none_when_already_scanned():
    context, model = scan()
    assert len(model.prompts) == 1 and context['registry']['calls'] == 1
    assert context['registry']['status'] == 'complete' and not context['registry'].get('rejected')
    # The SI document pipeline inherits the main scan: nothing new, no call.
    again = Mock(predict=Mock(side_effect=AssertionError('no call expected')))
    si = scan_formulations([PREPARATION, FIG_S1], doi=DOI, llm=again, asset_id='si:doc',
                           inherited=[context], supplementary=recipes.excerpts(si_passages()))
    again.predict.assert_not_called()
    assert by_label(si).keys() == by_label(context).keys()


def test_call_budget_can_switch_the_registry_off(monkeypatch):
    monkeypatch.setenv('A_LIME_RECIPE_MAX_CALLS', '0')
    context, model = scan()
    assert not model.prompts and context['registry']['status'] == 'disabled'


# ── Grounded recipes for the fixture paper ─────────────────────────────────

def test_baseline_recipe_composes_table_label_with_experimental_sentence():
    baseline = by_label(scan()[0])['1 M NaPF6-EC/DMC']
    assert baseline['aliases'] == ['1 M NaPF6-EC/DMC(V/V)']
    assert amounts(baseline, 'salts') == {'NaPF6': (1.0, 'M')}
    assert amounts(baseline, 'solvents') == {'EC': (1.0, 'v:v'), 'DMC': (1.0, 'v:v')}
    assert baseline['basis'] == 'volume'
    assert {p['location'] for p in baseline['evidence_pieces']} == {'block80', 'block5'}


def test_molar_basis_from_caption_and_counts_but_conflicting_salt_readings_stay_null():
    tpp = by_label(scan()[0])['NaPF6-NaODFB-TPP']
    assert tpp['aliases'] == ['TPP'] and tpp['basis'] == 'mole'
    assert {e['basis'] for e in tpp['basis_evidence']} == {'mole'}
    assert amounts(tpp, 'solvents') == {'TEP': (4.5, 'mol:mol'), 'PC': (1.5, 'mol:mol'), 'PhCF3': (3.5, 'mol:mol')}
    # 0.75 + 0.62 = 1.37 mol L-1 reads the salts as molarity; MD counts
    # proportional to every component (75:62:450:150:350) read the whole row
    # as mole parts. The readings disagree, so neither is chosen.
    assert tpp['salt_reading'] == 'conflict'
    assert amounts(tpp, 'salts') == {'NaPF6': (None, None), 'NaODFB': (None, None)}
    assert {c['check'] for c in tpp['checks']} == {'salt_sum_matches_total', 'molecule_counts_proportional_to_recipe'}
    assert {u['name']: u['parts'] for u in tpp['unresolved']} == {'NaPF6': 0.75, 'NaODFB': 0.62}
    mole = next(r for r in tpp['alternative_readings'] if r['reading'] == 'mole_parts')
    assert mole['mol_fraction']['TEP'] == pytest.approx(4.5 / 10.87, abs=1e-6)


def test_tp_alias_and_basis_follow_the_shared_table():
    tp = by_label(scan()[0])['NaPF6-NaODFB-TP']
    assert tp['aliases'] == ['TP'] and tp['basis'] == 'mole'
    assert amounts(tp, 'solvents') == {'TEP': (6.0, 'mol:mol'), 'PhCF3': (3.5, 'mol:mol')}
    assert tp['salt_reading'] == 'conflict'  # same table, same convention as TPP


def test_stated_total_alone_reads_salts_as_molarity_for_the_whole_table():
    context, _ = scan(drop=('block81', 'block82'))
    tpp, tp = by_label(context)['NaPF6-NaODFB-TPP'], by_label(context)['NaPF6-NaODFB-TP']
    assert tpp['salt_reading'] == tp['salt_reading'] == 'molarity'
    assert amounts(tp, 'salts') == {'NaPF6': (0.75, 'M'), 'NaODFB': (0.62, 'M')}
    assert all(i['unit_origin'] == 'salt_sum_matches_total' for i in tp['electrolyte']['salts'])
    # TP has no basis evidence of its own; its table row shares TPP's.
    assert tp['basis'] == 'mole' and {'basis': 'mole', 'rule': 'table_convention'} in tp['basis_evidence']


def test_molecule_counts_alone_read_the_whole_row_as_mole_parts():
    context, _ = scan(drop=('block5',), main=MAIN[:2])
    tp = by_label(context)['NaPF6-NaODFB-TP']
    assert tp['salt_reading'] == 'mole_parts'
    assert amounts(tp, 'salts') == {'NaPF6': (0.75, 'mol:mol'), 'NaODFB': (0.62, 'mol:mol')}


def test_no_basis_evidence_leaves_parts_null_instead_of_by_volume():
    context, _ = scan(drop=('block16', 'block81', 'block82'))
    tpp = by_label(context)['NaPF6-NaODFB-TPP']
    assert tpp['basis'] == 'unspecified'
    assert {n: a for n, (a, _) in amounts(tpp, 'solvents').items()} == {'TEP': None, 'PC': None, 'PhCF3': None}
    assert amounts(tpp, 'salts') == {'NaPF6': (0.75, 'M'), 'NaODFB': (0.62, 'M')}


def test_contradicting_basis_phrases_are_a_conflict():
    clash = 'In Fig. S16 the 4.5TEP-1.5PC-3.5PhCF3 blend was mixed by volume.'
    tpp = by_label(scan(extra=[clash])[0])['NaPF6-NaODFB-TPP']
    assert tpp['basis'] == 'conflict'
    assert all(i['amount'] is None for i in tpp['electrolyte']['solvents'])


@pytest.mark.parametrize('mutate,reason', [
    # A fabricated quote is dropped, so the salts it alone named are ungrounded.
    (lambda r: r['evidence'].__setitem__(0, {'role': 'recipe', 'quote': '0.80NaPF6:0.62NaODFB:6TEP:3.5PhCF3 | NaPF6-NaODFB-TP'}), 'ungrounded_name'),
    (lambda r: r['components'][2].__setitem__('amount', 5), 'unbound_amount'),
    (lambda r: r['components'].append({'name': 'FEC', 'role': 'additive', 'amount': None, 'unit': None}), 'ungrounded_name'),
    (lambda r: r['components'].__delitem__(0) or r['components'].__delitem__(0), 'missing_salt_or_solvent'),
])
def test_model_claims_that_do_not_ground_are_rejected(mutate, reason):
    answer = deepcopy(ANSWER)
    mutate(answer[1])
    context, _ = scan(Model(answer))
    assert 'NaPF6-NaODFB-TP' not in by_label(context)
    assert context['registry']['rejected'] == {reason: 1}


def test_a_label_without_its_ingredients_is_dropped():
    answer = deepcopy(ANSWER)
    answer[2]['labels'].append('designed electrolyte')  # descriptive, not a designation
    answer[2]['labels'].append('NIBs')                   # never shares a quote with the recipe
    tpp = by_label(scan(Model(answer))[0])['NaPF6-NaODFB-TPP']
    assert tpp['aliases'] == ['TPP']


# ── Joining extracted records to the registry ──────────────────────────────

def item(name, amount=None, unit=None, category='solvents'):
    field = 'concentration' if category == 'salts' else 'amount'
    return {'name': name, field: amount, 'unit': unit, 'SMILES': SMILES.get(name.split('(')[-1].strip(')'), None)}


def series(label, solvents, salts, **extra):
    return {'label': label, **extra, 'electrolyte': {'solvents': solvents, 'salts': salts, 'additives': [], 'fillers': []}}


def extracted():
    salts = lambda a=None, b=None: [item('NaPF6', a, None, 'salts'), item('NaODFB', b, None, 'salts')]
    return {'doi': DOI, 'graph_digitization': {'Figure3': {'series': [
        series('NaPF6-NaODFB-6TEP-3.5PhCF3', [item('TEP', 6.0), item('PhCF3', 3.5)], salts()),
        series('NaPF6-NaODFB-TPP', [item('TEP'), item('PhCF3'), item('PC')], salts()),
        series('NaPF6-EC/DMC', [item('EC'), item('DMC')], [item('NaPF6', 1.0, 'M', 'salts')]),
        series('NaPF6-NaODFB-TP — Four-coordination', [item('TEP'), item('PhCF3')], salts()),
        series('1 M NaPF6-EC/DMC (V/V)', [item('EC'), item('DMC')], [item('NaPF6', 1.0, 'M', 'salts')]),
        series('TEP', [item('TEP'), item('PC')], salts(), sample_ref='TP'),
        series('TEP-PC', [item('TEP'), item('PC')], []),
        series('NaPF₆-NaODFB-EC/DMC', [item('EC'), item('DMC')], salts()),
        series('NaPF₆-NaODFB-TPP', [], [{'name': 'NaPF6'}, {'name': 'NaODFB'}]),
    ]}}, 'text_measurements': {'rows': [
        series('conventional 1 M NaPF6-EC/DMC (V/V) carbonate-based electrolyte',
               [item('ethylene carbonate (EC)'), item('dimethyl carbonate (DMC)')],
               [item('sodium hexafluorophosphate (NaPF6)', 1, 'M', 'salts')]),
    ]}}


def resolve(table):
    context, _ = scan()
    output = extracted()
    apply_formulations(output, context, table=table, validate_roles=False)
    apply_formulations(output, context, table=table)
    densities = DensityLookup({'EC': 1.32, 'DMC': 1.07, 'NaPF6': 2.37, 'TEP': 1.07, 'PC': 1.2, 'PhCF3': 1.19},
                              table_path=None, cache_path=None, online=False)
    annotate_molar_composition(output, densities=densities)
    return output, output['graph_digitization']['Figure3']['series']


def test_records_join_by_label_alias_qualifier_and_ingredients(table):
    output, figure = resolve(table)
    resolved = [(s['label'], (s.get('electrolyte_resolution') or {}).get('label'),
                 (s.get('electrolyte_resolution') or {}).get('match')) for s in figure]
    assert resolved == [
        ('NaPF6-NaODFB-6TEP-3.5PhCF3', 'NaPF6-NaODFB-TP', 'ingredients'),
        ('NaPF6-NaODFB-TPP', 'NaPF6-NaODFB-TPP', 'label'),
        ('NaPF6-EC/DMC', '1 M NaPF6-EC/DMC', 'ingredients'),
        ('NaPF6-NaODFB-TP — Four-coordination', 'NaPF6-NaODFB-TP', 'label'),
        ('1 M NaPF6-EC/DMC (V/V)', '1 M NaPF6-EC/DMC', 'label'),
        ('TEP', None, None),           # TP plus a PC the recipe lacks: review
        ('TEP-PC', None, None),        # neat solvent blend, never defined
        ('NaPF₆-NaODFB-EC/DMC', None, None),
        ('NaPF₆-NaODFB-TPP', 'NaPF6-NaODFB-TPP', 'label'),
    ]
    assert figure[5]['electrolyte_validation']['issues'][0]['names'] == ['PC']
    row = output['text_measurements']['rows'][0]
    assert row['electrolyte_resolution']['match'] == 'ingredients'
    assert row['electrolyte']['solvents'][0]['SMILES'] == SMILES['EC']  # evidence carried over


def test_tp_mole_fraction_is_molar_not_volume(table):
    _, figure = resolve(table)
    tp = figure[0]
    assert tp['molar_composition']['status'] == 'partial'  # salts await a reading
    fractions = {i['name']: i['mol_fraction'] for i in tp['electrolyte']['solvents']}
    assert fractions == {'TEP': pytest.approx(6 / 9.5, abs=1e-5), 'PhCF3': pytest.approx(3.5 / 9.5, abs=1e-5)}
    assert figure[2]['molar_composition']['status'] == 'ok'  # baseline: 1 M NaPF6, EC/DMC 1:1 v/v


def test_ingredients_a_record_never_listed_borrow_the_papers_identity(table):
    _, figure = resolve(table)
    legend = figure[8]  # the legend named only the salts; no SMILES anywhere on it
    assert {i['name']: i['SMILES'] for i in legend['electrolyte']['solvents']} == {
        'TEP': SMILES['TEP'], 'PC': SMILES['PC'], 'PhCF3': SMILES['PhCF3']}
    fractions = {i['name']: i['mol_fraction'] for i in legend['electrolyte']['solvents']}
    assert fractions['PhCF3'] == pytest.approx(3.5 / 9.5, abs=1e-5)  # not renormalised without it


def test_coverage_counts_resolved_share(table):
    output, _ = resolve(table)
    report = composition_coverage([output, {**output, 'supplementary_context': {'documents': [{}]}}])
    assert report['with_si']['papers'] == 1
    assert report['all']['electrolytes'] == 2 * report['with_si']['electrolytes']
    statuses = report['with_si']['by_status']
    assert statuses == {'ok': 3, 'partial': 4, 'unresolved': 3}


@pytest.mark.parametrize('label,key,expected', [
    ('1 M NaPF6-EC/DMC', '1mnapf6-ec/dmc(v/v)', True),
    ('NaPF6-NaODFB-TP — Five-coordination', 'napf6-naodfb-tp', True),
    ('NaPF6-NaODFB-TPP', 'napf6-naodfb-tp', False),
    ('TP-2', 'tp', False),
])
def test_label_qualifiers_are_symmetric_but_hyphens_are_not(label, key, expected):
    assert _label_match(label, key) is expected


# ── One blend printed on two bases, and short basis phrases ────────────────
# Sentences of 10.1038/s41560-022-01055-0 (Nature Energy 7, 718): "3:7 in vol"
# was read as unspecified, and "1.5:2 in mole ratio or 1.6:8.4 in wt. ratio" as
# a conflict, so both blends lost their amounts and records quoting the wt.
# ratio lost TFP.

TWO_BASES = [
    'To illustrate the electrolyte–SEI solvation capability, we consider three electrolytes: 1 M sodium '
    'hexafluorophosphate (NaPF6)/EC: ethyl methyl carbonate (EMC) (3:7 in vol) as the baseline carbonate '
    'electrolyte (named NaPF6/EC:EMC) and the designed electrolyte (1.5 M NaFSI/DMC:TFP (1.5:2 in mole ratio '
    'or 1.6:8.4 in wt. ratio).',
    'The electrolytes 1 M NaPF6/EC:EMC (3:7 in vol) and 1.5 M NaFSI/DMC:TFP were prepared in a glove box.',
    'NaFSI/DMC:TFP electrolyte (molar ratio of 1:1.5:2, by adding 16 wt% carbonate solvent (DMC) as a '
    'co-solvent) delivers a very good ionic conductivity.',
]


def two_bases_answer(dmc=1.5, tfp=2):
    quote = '1.5 M NaFSI/DMC:TFP (1.5:2 in mole ratio or 1.6:8.4 in wt. ratio)'
    return [
        {'labels': ['NaPF6/EC:EMC'],
         'components': [{'name': 'NaPF6', 'role': 'salt', 'amount': 1, 'unit': 'M'},
                        {'name': 'EC', 'role': 'solvent', 'amount': 3, 'unit': None},
                        {'name': 'EMC', 'role': 'solvent', 'amount': 7, 'unit': None}],
         'evidence': [{'role': 'recipe', 'quote': '1 M NaPF6/EC:EMC (3:7 in vol)'}]},
        {'labels': [],  # as extracted: the model named no label
         'components': [{'name': 'NaFSI', 'role': 'salt', 'amount': 1.5, 'unit': 'M'},
                        {'name': 'DMC', 'role': 'solvent', 'amount': dmc, 'unit': None},
                        {'name': 'TFP', 'role': 'solvent', 'amount': tfp, 'unit': None}],
         'evidence': [{'role': 'recipe', 'quote': quote}, {'role': 'basis', 'quote': quote}]},
    ]


def two_bases(**amounts_):
    context = scan_formulations(TWO_BASES, doi=DOI, llm=Model(two_bases_answer(**amounts_)))
    return {tuple(i['name'] for i in d['electrolyte']['solvents']): d for d in context['definitions']}, context


def test_in_vol_is_a_volume_basis():
    baseline = two_bases()[0]['EC', 'EMC']
    assert baseline['basis'] == 'volume' and 'unresolved' not in baseline
    assert amounts(baseline, 'solvents') == {'EC': (3.0, 'v:v'), 'EMC': (7.0, 'v:v')}


@pytest.mark.parametrize('dmc,tfp,basis,unit,other', [
    (1.5, 2.0, 'mole', 'mol:mol', {'basis': 'mass', 'unit': 'w:w', 'parts': {'DMC': 1.6, 'TFP': 8.4}}),
    (1.6, 8.4, 'mass', 'w:w', {'basis': 'mole', 'unit': 'mol:mol', 'parts': {'DMC': 1.5, 'TFP': 2.0}}),
])
def test_each_basis_belongs_to_the_ratio_beside_it(dmc, tfp, basis, unit, other):
    designed = two_bases(dmc=dmc, tfp=tfp)[0]['DMC', 'TFP']
    assert designed['basis'] == basis and {e['basis'] for e in designed['basis_evidence']} == {basis}
    assert amounts(designed, 'solvents') == {'DMC': (dmc, unit), 'TFP': (tfp, unit)}
    assert [{k: e[k] for k in other} for e in designed['equivalent_ratios']] == [other]


@pytest.mark.parametrize('dmc,tfp,unit,resolved', [
    (1.5, 2.0, 'mol:mol', True), (1.6, 8.4, 'w:w', True),
    (1.6, 8.4, 'v:v', False), (1.0, 1.0, 'w:w', False),
])
def test_a_record_quoting_either_ratio_joins_the_recipe(table, dmc, tfp, unit, resolved):
    context = two_bases()[1]
    # TFP has no known structure, so an unmatched record would be quarantined.
    output = {'doi': DOI, 'graph_digitization': {'Figure2': {'series': [
        series('designed', [item('DMC', dmc, unit), item('TFP', tfp, unit)], [item('NaFSI', 1.5, 'M', 'salts')])]}}}
    apply_formulations(output, context, table=table)
    record = output['graph_digitization']['Figure2']['series'][0]
    assert bool(record.get('electrolyte_resolution')) is resolved
    assert ('electrolyte_validation' in record) is not resolved
    if resolved:
        assert {i['name']: (i['amount'], i['unit']) for i in record['electrolyte']['solvents']} == {
            'DMC': (1.5, 'mol:mol'), 'TFP': (2.0, 'mol:mol')}


@pytest.mark.parametrize('quote,expected', [
    ('EC:EMC (3:7 in vol)', {'volume'}),
    ('EC:EMC (3:7 in mole)', {'mole'}),
    ('EC:EMC (3:7 in wt.)', {'mass'}),
    ('EC:EMC with a volume ratio of 3:7 (weight ratio of 1:2)', {'volume'}),
    ('EC:EMC (3:7 by volume) or EC:DMC (1:1 by weight)', {'volume'}),
    ('EC:EMC 3:7 by volume and by weight', {'volume', 'mass'}),  # one ratio, two bases: a conflict
    ('EC:EMC (3:7) with LiPF6 at 1.2 in mol L-1', set()),
    ('EC:EMC (3:7), filled in vol', set()),
    ('EC:EMC (3:7 v/v)', {'volume'}),
    ('EC:EMC (3:7 v:v)', {'volume'}),
    ('EC:EMC (3:7 v:v, 5 wt% FEC was added)', {'volume'}),
    ('EC:EMC = 3:7 (vol:vol)', {'volume'}),
    ('EC:EMC (3:7 w:w)', {'mass'}),
    ('EC:EMC (3:7 wt:wt)', {'mass'}),
    ('EC:EMC=3:7(mol:mol)', {'mole'}),
    ('EC:EMC (3:7 v:v) or EC:DMC (1:1 w:w)', {'volume'}),
    ('EC:EMC (3:7) at 4.2 V: very stable', set()),
])
def test_basis_of_a_ratio(quote, expected):
    assert recipes._bases(quote, [('EC', 3.0), ('EMC', 7.0)]) == expected


@pytest.mark.parametrize('quote', [
    'EC:EMC (3:7 by volume) or EC:DMC (1:1 by weight)',      # another blend
    'EC:EMC (3:7 by volume or 1:2)',                         # no basis of its own
    'EC:EMC (3:7 by volume and 1:2 by weight)',              # not stated as the same blend
    'EC:EMC (3:7 by volume or 1:2:1 by weight)',             # another number of parts
])
def test_only_a_restatement_is_an_equivalent_ratio(quote):
    assert recipes._equivalents(quote, [('EC', 3.0), ('EMC', 7.0)]) == []


# Sentence of 10.1149/1945-7111/abf8d9 (J. Electrochem. Soc. 168, 040538): only
# "1:1 v/v" was a stated basis, "1:1 v:v" was not, so the amounts were withheld
# and the text records the recipe matched lost the ratio they had quoted.

def test_a_basis_printed_with_a_colon_keeps_the_amounts(table):
    quote = '1.5 M NaPF6 in EC:DEC (1:1 v:v)'
    answer = [{'labels': ['1.5 M NaPF6'],
               'components': [{'name': 'NaPF6', 'role': 'salt', 'amount': 1.5, 'unit': 'M'},
                              {'name': 'EC', 'role': 'solvent', 'amount': 1, 'unit': None},
                              {'name': 'DEC', 'role': 'solvent', 'amount': 1, 'unit': None}],
               'evidence': [{'role': 'recipe', 'quote': quote}]}]
    context = scan_formulations([f'The procedure is shown with an exemplary data set for {quote}.'],
                                doi=DOI, llm=Model(answer))
    definition, = context['definitions']
    assert definition['basis'] == 'volume' and 'unresolved' not in definition
    output = {'doi': DOI, 'graph_digitization': {'Figure1': {'series': [
        series('1.5 M NaPF6', [item('EC', 1.0, 'v:v'), item('DEC', 1.0, 'v:v')],
               [item('NaPF6', 1.5, 'M', 'salts')])]}}}
    apply_formulations(output, context, table=table)
    record = output['graph_digitization']['Figure1']['series'][0]
    assert {i['name']: (i['amount'], i['unit']) for i in record['electrolyte']['solvents']} == {
        'EC': (1.0, 'v:v'), 'DEC': (1.0, 'v:v')}
