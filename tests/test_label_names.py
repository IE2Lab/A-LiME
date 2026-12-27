"""The article's own definition of an abbreviation beats the table's structure (libs.repair.label_names)."""
import pytest

from libs.repair.corpus import Passage, PaperCorpus, normalize_text
from libs.repair.definitions import find_definitions
from libs.repair.label_names import align_definitions, apply_text_definitions, article_corpus

DEE, GLYCOL = 'CCOCC', 'CCOCCOCC'
NAMES = {'1,2-diethoxyethane': GLYCOL, 'dimethyl ether': 'COC', 'dichloroethane': 'CC(Cl)Cl',
         'diethyl ether': DEE, 'malic acid': 'OC(CC(O)=O)C(O)=O', 'ether': DEE,
         'lithium bis(pentafluoroethanesulfonyl)imide': None,
         'bis(trifluoromethanesulfonyl)imide': 'O=S(=O)([N-]S(=O)(=O)C(F)(F)F)C(F)(F)F'}


@pytest.fixture(autouse=True)
def table(tmp_path, monkeypatch):
    path = tmp_path / 'table.csv'
    path.write_text('abbr,name,category,smiles\nDEE,Diethyl ether,solvent,CCOCC\n')
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE', str(path))


def corpus_of(*texts):
    return PaperCorpus(doi='10.1/x', passages=[Passage('main', normalize_text(t)) for t in texts])


def output_of(name='DEE', smiles=DEE, source='local', **extra):
    item = {'name': name, 'SMILES': smiles, 'smiles_source': source, **extra}
    return {'doi': '10.1/x', 'graph_digitization': {'Figure1': {'series': [{'electrolyte': {'solvents': [item]}}]}}}, item


def run(output, *texts):
    return apply_text_definitions(output, corpus_of(*texts), resolve=NAMES.get)


@pytest.mark.parametrize('text', [
    'weakly solvating solvents such as 1,2-diethoxyethane (DEE, 98%), dimethyl sulfoxide',
    'Abbreviations: PES, prop-1-ene-1,3-sulfone; DEE, 1,2-diethoxyethane; DMTMSA, N,N-dimethyltrifluoromethanesulfonamide;',
    '1-ethoxy-2-methoxypropane EMP, 1,2- diethoxyethane DEE, 1,2-diethoxypropane DEP) and cyclic ethers',
])
def test_the_definition_replaces_the_table_structure(text):
    output, item = output_of(pubchem_cid=3283)
    assert set(run(output, text)) == {'DEE'}
    assert (item['SMILES'], item['smiles_source']) == (GLYCOL, 'main_text_name')
    assert item['replaced_smiles'] == {'SMILES': DEE, 'smiles_source': 'local'}
    assert 'DEE' in item['smiles_evidence']['quote'] and 'pubchem_cid' not in item


@pytest.mark.parametrize('name, smiles, text', [
    ('DEE', DEE, 'diethyl ether (DEE) was used'),                              # agrees
    ('DEE', DEE, 'diethyl ether (DEE) was used. 1,2-diethoxyethane (DEE) too'),  # contradictory
    ('DEE', DEE, 'cells with DEE were cycled'),                                # undefined
    ('DEE', DEE, 'mixed in DEE, 1,2-diethoxyethane; then stirred'),            # not a list of abbreviations
    ('DME', 'COCCOC', 'acetonitrile (ACN), dimethyl ether (DME)'),             # misnomer
    ('DCE', 'ClCCCl', 'we identify dichloroethane (DCE) as a moderator'),      # which isomer?
    ('TTE', 'FC(F)C(F)(F)COC(F)(F)C(F)F', 'ether (TTE) was added'),            # tail of a name
    ('TFSI', '[Li+].O=S(=O)([N-]S(=O)(=O)C(F)(F)F)C(F)(F)F', 'bis(trifluoromethanesulfonyl)imide (TFSI)'),
])
def test_unclear_definitions_change_nothing(name, smiles, text):
    output, item = output_of(name, smiles)
    before = dict(item)
    assert run(output, text) == {} and item == before


@pytest.mark.parametrize('source', ['repair', 'figure_structure', 'paper_resolution', 'supplementary_name'])
def test_structures_established_for_this_paper_are_kept(source):
    output, item = output_of(source=source)
    assert run(output, '1,2-diethoxyethane (DEE)') == {} and item['SMILES'] == DEE


def test_a_name_that_spells_the_abbreviation_needs_no_chemical_first_word():
    output, item = output_of('MA', 'COC(C)=O')
    run(output, 'Herein, malic acid (MA) is employed as an electrolyte additive')
    assert item['full_name'] == 'malic acid' and item['SMILES'] == NAMES['malic acid']


def test_the_older_parallel_lists_are_corrected_and_audit_copies_are_not():
    block = {'material': ['PC', 'DEE'], 'SMILES': ['CC1COC(=O)O1', None]}
    audit = {'name': 'DEE', 'SMILES': DEE, 'smiles_source': 'local'}
    output, _ = output_of()
    output['text_extraction'] = [{'Li_salt': {'material': []}, 'solvent': block}]
    output['graph_digitization']['Figure1']['series'][0]['electrolyte_resolution'] = {
        'original_electrolyte': {'solvents': [audit]}}
    run(output, '1,2-diethoxyethane (DEE)')
    assert block['SMILES'] == ['CC1COC(=O)O1', GLYCOL] and audit['SMILES'] == DEE


def test_explicit_definitions_are_preferred_to_looser_shapes():
    text = 'diethyl ether (DEE). PES, propene sulfone; DEE, 1,2-diethoxyethane; DOL, 1,3-dioxolane;'
    assert [d.shape for d in find_definitions('DEE', corpus_of(text))] == ['long_paren']


def test_text_is_read_only_when_there_is_a_label_to_check():
    output, _ = output_of('diethyl ether')
    assert apply_text_definitions(output, load=lambda: pytest.fail('read the paper')) == {}


def test_an_si_document_uses_the_definitions_of_its_article(tmp_path):
    article, si = tmp_path / 'article.xml', tmp_path / 'si.xml'
    article.write_text('<p>1,2-diethoxyethane (DEE) was used</p>')
    si.write_text('<p>Cycling in DEE</p>')
    corpus = article_corpus('10.1/x', si, None, article)
    assert [p.source for p in corpus.passages] == ['main', 'supplementary']
    output, item = output_of()
    apply_text_definitions(output, corpus, resolve=NAMES.get)
    assert item['SMILES'] == GLYCOL


def test_the_corrected_name_is_registered_for_its_paper_only():
    import os
    from libs.SMILES.local_lookup import lookup_local_smiles
    from libs.SMILES.registry import register_extracted
    path = os.environ['A_LIME_CHEMICAL_TABLE']
    with open(path, 'a') as stream:
        stream.write('DEE,"1,2-Diethoxyethane",solvent,CCOCCOCC\n')
    output, _ = output_of()
    run(output, '1,2-diethoxyethane (DEE)')
    register_extracted(output, write=True)
    assert lookup_local_smiles('DEE', '10.1/x') == GLYCOL
    assert lookup_local_smiles('DEE') == DEE


def test_a_filled_blank_is_not_reported_as_a_replacement():
    block = {'material': ['DEE'], 'SMILES': [None]}
    output = {'doi': '10.1/x', 'text_extraction': [{'Li_salt': {'material': []}, 'solvent': block}]}
    assert run(output, '1,2-diethoxyethane (DEE)')['DEE']['replaced_smiles'] is None
    assert block['SMILES'] == [GLYCOL]


def test_the_database_keeps_a_structure_the_paper_established():
    from libs.monitor.extractions import chemical_rows
    malic = 'O=C(O)CC(O)C(=O)O'
    rows = chemical_rows({'additives': [{'name': 'DEE', 'SMILES': malic, 'smiles_source': 'main_text_name'},
                                        {'name': 'DEE', 'SMILES': malic, 'smiles_source': 'local'}]}, '10.1/x')
    assert [r['smiles'] for r in rows] == [malic, DEE]


def context_of(*names):
    return {'fingerprint': 'f', 'definitions': [{'label': 'E1', 'electrolyte': {
        'salts': [], 'solvents': [{'name': n, 'amount': 1.0, 'unit': 'v:v'} for n in names]}}]}


@pytest.mark.parametrize('source', ['main_text_name', 'supplementary_name', 'paper_resolution'])
def test_recipe_definitions_follow_the_records(source):
    output, _ = output_of(smiles=GLYCOL, source=source, full_name='1,2-diethoxyethane')
    context = output['formulation_context'] = context_of('DEE', 'EC')
    assert align_definitions(output) == context['definitions']
    dee, ec = context['definitions'][0]['electrolyte']['solvents']
    assert (dee['SMILES'], dee['smiles_source'], dee['full_name']) == (GLYCOL, source, '1,2-diethoxyethane')
    assert (dee['amount'], context['fingerprint']) == (1.0, 'f') and 'SMILES' not in ec
    assert align_definitions(output) == []   # nothing left to do


def test_definitions_are_left_alone_when_the_table_agrees_or_the_records_do_not():
    output, item = output_of()
    context = output['formulation_context'] = context_of('DEE')
    assert align_definitions(output) == []
    output['graph_digitization']['Figure2'] = {'series': [{'electrolyte': {
        'solvents': [{**item, 'SMILES': GLYCOL}]}}]}
    assert align_definitions(output) == [] and 'SMILES' not in context['definitions'][0]['electrolyte']['solvents'][0]


def test_an_si_context_is_aligned_with_its_paper_or_with_inherited_definitions():
    output, _ = output_of(smiles=GLYCOL, source='main_text_name')
    si = context_of('DEE')
    assert align_definitions(output, si) == si['definitions']
    # An SI document without records: one definition inherited, one read again.
    inherited = {'formulation_context': {'definitions': si['definitions'] + context_of('DEE')['definitions']}}
    assert len(align_definitions(inherited)) == 1


def test_mole_fractions_of_a_definition_use_the_aligned_structure():
    from libs.unit import DensityLookup, annotate_molar_composition
    output, _ = output_of(smiles=GLYCOL, source='main_text_name')
    output['formulation_context'] = context_of('DEE', 'DMC')
    solvents = output['formulation_context']['definitions'][0]['electrolyte']['solvents']
    solvents[1]['SMILES'] = 'COC(=O)OC'
    align_definitions(output)
    lookup = DensityLookup({GLYCOL: .842, DEE: .7134, 'COC(=O)OC': 1.07}, table_path=None, cache_path=None, online=False)
    annotate_molar_composition(output, densities=lookup)
    assert solvents[0]['mol_fraction'] == pytest.approx((.842/118.17) / (.842/118.17 + 1.07/90.08), rel=1e-3)


def test_an_older_record_without_a_source_does_not_hide_where_the_structure_is_from():
    output, _ = output_of(smiles=GLYCOL, source='paper_resolution')
    output['text_extraction'] = [{'Li_salt': {'material': []}, 'solvent': {'material': ['DEE'], 'SMILES': [GLYCOL]}}]
    output['formulation_context'] = context_of('DEE')
    align_definitions(output)
    dee = output['formulation_context']['definitions'][0]['electrolyte']['solvents'][0]
    assert (dee['SMILES'], dee['smiles_source']) == (GLYCOL, 'paper_resolution')
