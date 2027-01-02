"""Cross-document SI context, with deterministic model replies and no network."""
import io
import json
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
from PIL import Image

from libs.supplementary.context import grounded_facts, apply_context, build_context, enrich_structures
from libs.supplementary.documents import read_docx, prepare_docx
from libs.supplementary.manifest import checksum, save

DOI = '10.1038/example'


def docx(path):
    image = io.BytesIO()
    Image.new('RGB', (100, 100), 'blue').save(image, format='PNG')
    with ZipFile(path, 'w') as z:
        z.writestr('word/document.xml', '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><w:body>
<w:p><w:r><w:t>AB means eth</w:t></w:r><w:r><w:t>anol.</w:t></w:r></w:p>
<w:p><w:r><w:t>Table S1. Experimental conditions</w:t></w:r></w:p>
<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Sample</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Temperature (°C)</w:t></w:r></w:p></w:tc></w:tr><w:tr><w:tc><w:p><w:r><w:t>E1</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>40</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
<w:p><w:r><w:drawing><a:blip r:embed="rId1"/></w:drawing></w:r></w:p>
<w:p><w:r><w:t>Figure S1. Molecular structures of AB.</w:t></w:r></w:p>
</w:body></w:document>''')
        z.writestr('word/_rels/document.xml.rels', '<Relationships><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/></Relationships>')
        z.writestr('word/media/image1.png', image.getvalue())
    return path


def collection(tmp_path):
    path = docx(tmp_path / 'si.docx')
    asset = {'id': 'si1', 'parent_doi': DOI, 'eligible': True, 'status': 'downloaded', 'format': 'docx',
             'role': 'supplementary_information', 'path': path.name, 'sha256': checksum(path), 'bytes': path.stat().st_size}
    manifest = tmp_path / 'manifest.json'
    save(manifest, {'doi': DOI, 'assets': [asset]})
    return {'manifest_path': str(manifest)}


def facts(raw, quote):
    return grounded_facts([{**f, 'passage_id': 'p1', 'quote': quote} for f in raw],
                         [{'id': 'p1', 'text': quote, 'asset_id': 'si1', 'sha256': 'digest', 'location': 'page1'}])


def test_docx_preserves_runs_tables_and_embedded_si_figure(tmp_path):
    path = docx(tmp_path / 'si.docx')
    blocks = read_docx(path)
    assert blocks[0]['text'] == 'AB means ethanol.'
    assert blocks[2]['rows'] == [['Sample', 'Temperature (°C)'], ['E1', '40']]
    out = tmp_path / 'figures'
    assert prepare_docx(path, out) == []
    assert (out / 'FigureS1.png').is_file()
    assert json.loads((out / 'captions.json').read_text())[0]['label'] == 'Figure S1'
    from libs.table.extract import extract_tables
    tables = extract_tables(path, 'supplementary', out)
    assert len(tables) == 1 and tables[0].number == 'S1' and tables[0].rows[1] == ['E1', '40']


def test_context_is_grounded_cached_and_reverified(tmp_path):
    summary = collection(tmp_path)
    answer = {'facts': [{'kind': 'alias', 'target': 'AB', 'field': 'full_name', 'value': 'ethanol',
                         'passage_id': 'si1:block1:0', 'quote': 'AB means ethanol.'}]}
    llm = Mock(predict=Mock(return_value=json.dumps(answer)))
    prepare = Mock()
    one = build_context(DOI, summary, prepare_pdf=prepare, llm_factory=lambda: llm)
    assert len(one['facts']) == 1 and one['status'] == 'complete'
    assert one['documents'][0]['format'] == 'docx'
    build_context(DOI, summary, prepare_pdf=prepare, llm_factory=lambda: llm)
    assert llm.predict.call_count == 1
    # Input tampering invalidates reuse even if the context cache exists.
    (tmp_path / 'si.docx').write_bytes(b'changed')
    invalid = build_context(DOI, summary, prepare_pdf=prepare, llm_factory=lambda: llm)
    assert invalid['status'] == 'partial' and not invalid['facts']


def test_fabricated_or_unscoped_facts_cannot_become_defaults():
    quote = 'E1 was tested at 40 °C.'
    accepted = facts([{'kind': 'condition', 'target': 'all', 'field': 'temperature', 'value': 40, 'unit': '°C'}], quote)
    assert accepted[0]['target'] == ''
    assert not facts([{'kind': 'condition', 'target': 'E2', 'field': 'temperature', 'value': 40, 'unit': '°C'}], quote)
    assert not facts([{'kind': 'condition', 'target': 'E1', 'field': 'temperature', 'value': 50, 'unit': '°C'}], quote)
    assert not facts([{'kind': 'component_density', 'target': 'E1', 'value': 40, 'unit': 'mystery'}], quote)


def test_alias_resolution_and_specific_metadata_do_not_leak():
    context = {'facts': facts([{'kind': 'alias', 'target': 'AB', 'field': 'full_name', 'value': 'ethanol'}], 'AB means ethanol.') +
        facts([{'kind': 'condition', 'target': 'E1', 'field': 'temperature', 'value': 40, 'unit': '°C'},
               {'kind': 'cell_design', 'target': 'E1', 'field': 'n_p_ratio', 'value': 2, 'unit': None}], 'E1 was tested at 40 °C with N/P ratio 2.')}
    rows = [{'label': label, 'electrolyte': {'solvents': [{'name': 'AB'}]},
             'measurements': [{'conditions': {'temperature': {'value': 25, 'unit': '°C', 'source': 'default'}}}]} for label in ['E1', 'E2']]
    output = {'table_extraction': [{'rows': rows}]}
    resolver = Mock(return_value='CCO')
    apply_context(output, context, resolve_name=resolver)
    assert resolver.call_count == 1
    assert rows[0]['electrolyte']['solvents'][0]['SMILES'] == 'CCO'
    assert rows[0]['cell_design']['n_p_ratio']['value'] == 2
    assert rows[0]['measurements'][0]['conditions']['temperature']['source'] == 'supplementary'
    assert rows[1]['measurements'][0]['conditions']['temperature']['value'] == 25
    assert 'n_p_ratio' not in rows[1]['cell_design']


def test_a_name_capitalised_at_a_sentence_start_is_the_same_alias():
    # SI of 10.1016/j.joule.2026.102634: the Materials list and a structure
    # table write "ethyl ..." and "Ethyl ..."; the two once counted as a conflict.
    context = {'facts': facts([{'kind': 'alias', 'target': 'ETE', 'field': 'full_name',
                                'value': 'ethyl 1,1,2,2-tetrafluoroethyl ether'}],
                              'ethyl 1,1,2,2-tetrafluoroethyl ether (ETE)') +
                        facts([{'kind': 'alias', 'target': 'ETE', 'field': 'full_name',
                                'value': 'Ethyl 1,1,2,2-tetrafluoroethyl ether'}],
                              'Ethyl 1,1,2,2-tetrafluoroethyl ether (ETE)')}
    item = {'name': 'ETE'}
    output = {'graph_digitization': {'Figure2': {'series': [{'label': 'DME-ETE', 'electrolyte': {'solvents': [item]}}]}}}
    resolver = Mock(return_value='CCOC(F)(F)C(F)F')
    apply_context(output, context, resolve_name=resolver)
    resolver.assert_called_once_with('ethyl 1,1,2,2-tetrafluoroethyl ether')
    assert item['full_name'] == 'ethyl 1,1,2,2-tetrafluoroethyl ether'
    assert item['SMILES'] == 'CCOC(F)(F)C(F)F' and item['smiles_source'] == 'supplementary_name'


@pytest.mark.parametrize('first,second', [
    ('N-butylpyrrolidinone', 'n-butylpyrrolidinone'),   # on nitrogen vs normal chain
    ('ethyl methyl carbonate', 'diethyl carbonate'),
])
def test_aliases_that_differ_in_more_than_a_sentence_capital_stay_a_conflict(first, second):
    context = {'facts': facts([{'kind': 'alias', 'target': 'X', 'field': 'full_name', 'value': first}], f'{first} (X)') +
                        facts([{'kind': 'alias', 'target': 'X', 'field': 'full_name', 'value': second}], f'{second} (X)')}
    item = {'name': 'X'}
    output = {'table_extraction': [{'rows': [{'label': 'E1', 'electrolyte': {'solvents': [item]}}]}]}
    resolver = Mock(return_value='C')
    apply_context(output, context, resolve_name=resolver)
    assert resolver.call_count == 0 and 'full_name' not in item


def test_conflicts_and_explicit_main_values_are_retained():
    context = {'facts': sum([facts([{'kind': 'condition', 'target': 'E1', 'field': 'temperature', 'value': n, 'unit': '°C'}],
                                  f'E1 was tested at {n} °C.') for n in [30, 40]], [])}
    series = {'label': 'E1', 'conditions': {'temperature': {'value': 20, 'unit': '°C'}}}
    output = {'graph_digitization': {'Figure1': {'series': [series]}}}
    apply_context(output, context)
    assert series['conditions']['temperature']['value'] == 20
    assert len(series['supplementary_conflicts']['temperature']) == 2


def test_reported_density_changes_moles_without_mutating_shared_lookup():
    from libs.unit.annotate import annotate_molar_composition
    from libs.unit import DensityLookup
    context = {'facts': facts([{'kind': 'component_density', 'target': 'AB', 'value': 0.789, 'unit': 'g/mL'}],
                              'The density of AB is 0.789 g/mL.')}
    series = {'label': 'E1', 'electrolyte': {'solvents': [
        {'name': 'AB', 'SMILES': 'CCO', 'amount': 1, 'unit': 'v:v'},
        {'name': 'water', 'SMILES': 'O', 'amount': 1, 'unit': 'v:v'}]}, 'conditions': {}}
    output = {'graph_digitization': {'Figure1': {'series': [series]}}}
    lookup = DensityLookup({'water': 1.0}, table_path=None, cache_path=None, online=False)
    apply_context(output, context)
    annotate_molar_composition(output, densities=lookup)
    assert series['molar_composition']['status'] == 'ok'
    assert series['electrolyte']['solvents'][0]['mol_fraction'] == pytest.approx(0.236, abs=.002)
    assert series['molar_composition']['density_evidence'][0]['source'] == 'supplementary'
    assert lookup.lookup('AB', 'CCO') == (None, None)


def test_solution_density_is_scoped_and_in_conversion_cache_key():
    from libs.unit.annotate import annotate_molar_composition
    from libs.unit import DensityLookup
    from copy import deepcopy
    base = {'salts': [{'name': 'LiCl', 'SMILES': '[Li+].[Cl-]', 'concentration': 1, 'unit': 'M'}],
            'solvents': [{'name': 'ethanol', 'SMILES': 'CCO', 'amount': 1, 'unit': 'v:v'}]}
    rows = [{'label': label, 'electrolyte': deepcopy(base), 'measurements': []} for label in ['E1', 'E2']]
    context = {'facts': sum([facts([{'kind': 'electrolyte_density', 'target': label, 'value': value, 'unit': 'g/mL'}],
                                  f'{label} has a density of {value} g/mL.') for label, value in [('E1', 1.1), ('E2', 1.3)]], [])}
    output = {'table_extraction': [{'rows': rows}]}
    apply_context(output, context)
    annotate_molar_composition(output, densities=DensityLookup({'ethanol': .789}, table_path=None, cache_path=None, online=False))
    assert [r['molar_composition']['electrolyte_density'] for r in rows] == [1.1, 1.3]
    assert rows[0]['electrolyte']['salts'][0]['mol_fraction'] != rows[1]['electrolyte']['salts'][0]['mol_fraction']


def test_cross_document_structure_resolution_records_asset():
    output = {'table_extraction': [{'rows': [{'electrolyte': {'solvents': [{'name': 'AB'}]}}]}]}
    context = {'documents': [{'asset_id': 'si1', 'sha256': 'hash', 'directory': '/tmp/si'}]}
    def backfill(data, directory, model):
        item = data['table_extraction'][0]['rows'][0]['electrolyte']['solvents'][0]
        item.update(SMILES='CCO', structure_evidence={'figure': 'FigureS1.png'})
        return {'resolved': {'AB': {'SMILES': 'CCO'}}}
    enrich_structures(output, context, 'test-model', backfill=backfill)
    item = output['table_extraction'][0]['rows'][0]['electrolyte']['solvents'][0]
    assert item['smiles_source'] == 'supplementary_structure'
    assert item['structure_evidence']['asset_id'] == 'si1'


def test_acquisition_and_context_precede_main_then_si(tmp_path, monkeypatch):
    import download_and_extract as pipeline
    import libs.supplementary.context as context_module
    import libs.supplementary.extraction as extraction_module
    from libs.supplementary import service
    events = []
    path = tmp_path / 'main.xml'; path.write_text('<article/>')
    monkeypatch.setattr(pipeline, '_download_elsevier', lambda *args: (events.append('main_download') or (str(path), tmp_path)))
    monkeypatch.setattr(service, 'collect', lambda *args, **kwargs: (events.append('si_download') or {'manifest_path': 'unused'}))
    context = {'facts': [], 'documents': [], 'fingerprint': 'test', 'status': 'complete'}
    monkeypatch.setattr(context_module, 'build_context', lambda *args, **kwargs: events.append('si_context') or context)
    def main(*args, **kwargs):
        events.append('main_extract')
        assert kwargs['supplementary_context'] == context and kwargs['build_kg'] is False
        return {'status': 'extracted', 'output_path': None}
    monkeypatch.setattr(pipeline, '_run_extraction_pipeline', main)
    monkeypatch.setattr(extraction_module, 'extract_documents', lambda *args, **kwargs: (events.append('si_extract') or ({'status': 'complete'}, [])))
    pipeline.run_download_and_extraction(DOI, {'elsevier': 'key'}, provider='elsevier', supplementary='extract')
    assert events == ['main_download', 'si_download', 'si_context', 'main_extract', 'si_extract']


def test_legacy_experimental_alias_and_density_are_used_for_conversion():
    from libs.unit.annotate import annotate_molar_composition
    from libs.unit import DensityLookup
    context = {'facts': facts([{'kind': 'alias', 'target': 'AB', 'field': 'full_name', 'value': 'ethanol'},
                              {'kind': 'component_density', 'target': 'AB', 'value': .789, 'unit': 'g/mL'}],
                             'AB means ethanol. The density of AB is 0.789 g/mL.')}
    entry = {'Li_salt': {}, 'solvent': {'material': ['AB', 'water'], 'solvent_volume_ratio': [1, 1],
                                      'unit': ['v', 'v'], 'SMILES': [None, 'O']}}
    output = {'text_extraction': [entry]}
    apply_context(output, context, resolve_name=lambda name: 'CCO')
    annotate_molar_composition(output, densities=DensityLookup({'water': 1}, table_path=None, cache_path=None, online=False))
    assert entry['solvent']['SMILES'] == ['CCO', 'O']
    assert entry['solvent']['mol_fraction'][0] == pytest.approx(.236, abs=.002)
    assert entry['molar_composition']['density_evidence'][0]['source'] == 'supplementary'


def test_name_lookup_failure_is_nonfatal_and_explicit_temperature_matches():
    context = {'facts': facts([{'kind': 'alias', 'target': 'AB', 'field': 'full_name', 'value': 'ethanol'},
        {'kind': 'component_density', 'target': 'AB', 'value': .789, 'unit': 'g/mL', 'temperature_c': 25}],
        'AB means ethanol. The density of AB is 0.789 g/mL at 25 °C.')}
    rows = [{'electrolyte': {'solvents': [{'name': 'AB'}]}, 'measurements': measurements} for measurements in [
        [], [{'conditions': {'temperature': {'value': 298.15, 'unit': 'K'}}}],
        [{'conditions': {'temperature': {'value': 25, 'unit': '°C'}}}, {'conditions': {'temperature': {'value': 40, 'unit': '°C'}}}]]]
    output = {'table_extraction': [{'rows': rows}]}
    apply_context(output, context, resolve_name=Mock(side_effect=RuntimeError('offline')))
    assert output['supplementary_enrichment_diagnostics'][0]['stage'] == 'name_lookup'
    assert 'density' not in rows[0]['electrolyte']['solvents'][0]
    assert rows[1]['electrolyte']['solvents'][0]['density']['value'] == .789
    assert 'density' not in rows[2]['electrolyte']['solvents'][0]


def test_pdf_scheme_rendering_keeps_structure_and_figure_ids_distinct(tmp_path):
    import pymupdf
    from libs.supplementary.documents import prepare_structure_pages
    from libs.structure.backfill import _figures, _load_captions
    path = tmp_path / 'si.pdf'
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), 'Scheme S1. Molecular structure of AB')
        doc.save(path)
    (tmp_path / 'captions.json').write_text(json.dumps([{'label': 'Figure 1', 'caption': 'cycling'}]))
    Image.new('RGB', (10, 10)).save(tmp_path / 'Figure1.png')
    assert prepare_structure_pages(path, tmp_path) == []
    assert {number for number, _ in _figures(tmp_path)} == {'1', 'Structure1'}
    assert 'Molecular structure' in _load_captions(tmp_path)['Structure1']
    assert _load_captions(tmp_path)['1'] == 'cycling'


def test_docx_extraction_retains_parent_identity(tmp_path):
    from libs.supplementary.extraction import extract_documents
    summary = collection(tmp_path)
    def extract(doi, provider, path, work, **options):
        assert (work / 'FigureS1.png').is_file()
        assert Path(path).suffix == '.docx'
        output = work / 'extracted_data.json'
        save(output, {'doi': doi, 'graph_digitization': {'FigureS1': {'series': []}}})
        return {'status': 'extracted', 'output_path': str(output)}
    status, docs = extract_documents(DOI, summary, prepare_pdf=Mock(side_effect=AssertionError('not a PDF')),
                                    extract_pdf=extract, options={'sources': ['figures']})
    assert status['status'] == 'complete'
    assert docs[0]['source_document']['format'] == 'docx'
    assert docs[0]['source_document']['parent_doi'] == DOI
    assert docs[0]['graph_digitization']['FigureS1']['original_label'] == 'Figure S1'


def test_context_facts_remain_in_graph_under_parent_doi():
    from libs.kg.builder import build_paper_graph
    from libs.kg.ontology import ALIME
    from rdflib.namespace import DCTERMS, PROV
    from rdflib import Literal
    context = {'facts': facts([{'kind': 'condition', 'target': '', 'field': 'temperature', 'value': 40, 'unit': '°C'}],
                             'Some tests were performed at 40 °C.')}
    graph = build_paper_graph({'doi': DOI, 'supplementary_context': context})
    fact_nodes = list(graph.subjects(ALIME.valueSource, Literal('supplementary')))
    assert len(fact_nodes) == 1
    source = graph.value(fact_nodes[0], PROV.wasDerivedFrom)
    assert graph.value(source, DCTERMS.isPartOf) == graph.value(fact_nodes[0], DCTERMS.isPartOf)


def test_partial_context_retry_invalidates_downstream_fingerprint(tmp_path):
    summary = collection(tmp_path)
    llm = Mock(predict=Mock(side_effect=ValueError('model unavailable')))
    partial = build_context(DOI, summary, prepare_pdf=Mock(), llm_factory=lambda: llm)
    assert partial['status'] == 'partial'
    llm.predict.side_effect = None
    llm.predict.return_value = json.dumps({'facts': [{'kind': 'alias', 'target': 'AB', 'field': 'full_name',
        'value': 'ethanol', 'passage_id': 'si1:block1:0', 'quote': 'AB means ethanol.'}]})
    complete = build_context(DOI, summary, prepare_pdf=Mock(), llm_factory=lambda: llm)
    assert complete['status'] == 'complete'
    assert partial['fingerprint'] != complete['fingerprint']
    cache = next(tmp_path.glob('context/*/context.json'))
    cache.write_text('broken JSON')
    rebuilt = build_context(DOI, summary, prepare_pdf=Mock(), llm_factory=lambda: llm)
    assert rebuilt['fingerprint'] == complete['fingerprint']


def test_recipe_excerpts_are_stored_and_backfilled_without_model_calls(tmp_path):
    path = tmp_path / 'si.docx'
    with ZipFile(path, 'w') as z:
        z.writestr('word/document.xml', '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
<w:p><w:r><w:t>The baseline is 1 M LiPF6 in EC/DMC (1:1 by volume), denoted as LP30.</w:t></w:r></w:p>
<w:p><w:r><w:t>Cells were cycled at 25 °C.</w:t></w:r></w:p>
</w:body></w:document>''')
    asset = {'id': 'si1', 'parent_doi': DOI, 'eligible': True, 'status': 'downloaded', 'format': 'docx',
             'role': 'supplementary_information', 'path': path.name, 'sha256': checksum(path), 'bytes': path.stat().st_size}
    save(tmp_path / 'manifest.json', {'doi': DOI, 'assets': [asset]})
    summary = {'manifest_path': str(tmp_path / 'manifest.json')}
    llm = Mock(predict=Mock(return_value=json.dumps({'facts': []})))
    context = build_context(DOI, summary, prepare_pdf=Mock(), llm_factory=lambda: llm)
    assert [e['source']['location'] for e in context['recipe_passages']] == ['block1']
    # The conventional definition is read without a model; only the fact scan called it.
    assert context['formulation_context']['definitions'][0]['label'] == 'LP30'
    assert llm.predict.call_count == 1
    # A context cached before the registry gains the excerpts on reuse, deterministically.
    cache = next((tmp_path / 'context').glob('*/context.json'))
    stale = json.loads(cache.read_text())
    del stale['recipe_passages']
    save(cache, stale)
    reused = build_context(DOI, summary, prepare_pdf=Mock(), llm_factory=lambda: llm)
    assert reused['recipe_passages'] == context['recipe_passages'] and llm.predict.call_count == 1
    # Excerpts from an older gate are redone the same way.
    stale = json.loads(cache.read_text())
    stale.update(recipe_passages=[], recipe_gate=1)
    save(cache, stale)
    reused = build_context(DOI, summary, prepare_pdf=Mock(), llm_factory=lambda: llm)
    assert reused['recipe_passages'] == context['recipe_passages'] and llm.predict.call_count == 1


def test_the_same_file_held_twice_is_read_once(tmp_path):
    summary = collection(tmp_path)
    path = Path(summary['manifest_path'])
    manifest = json.loads(path.read_text())
    manifest['assets'].append({**manifest['assets'][0], 'id': 'manual-copy', 'manual': True})
    save(path, manifest)
    llm = Mock(predict=Mock(return_value=json.dumps({'facts': []})))
    context = build_context(DOI, summary, prepare_pdf=Mock(), llm_factory=lambda: llm)
    assert [d['asset_id'] for d in context['documents']] == ['si1']


DEE_FACTS = [{'kind': 'alias', 'target': 'DEE', 'field': 'full_name', 'value': 'Ethylene glycol diethyl ether'}]


def _dee(**item):
    return {'name': 'DEE', 'SMILES': 'CCOCC', 'smiles_source': 'local', **item}


def test_the_papers_definition_beats_a_table_hit_on_the_abbreviation():
    # SI of 10.1038/s41467-026-71861-7: DEE is ethylene glycol diethyl ether,
    # but the solvent table's first DEE is diethyl ether.
    context = {'facts': facts(DEE_FACTS, 'Ethylene glycol diethyl ether DEE')}
    solvent, subject = _dee(pubchem_cid=3283), {'type': 'chemical_substance', **_dee()}
    output = {'graph_digitization': {'Figure2': {'series': [{'label': 'ND', 'electrolyte': {'solvents': [solvent]}}]}},
              'table_extraction': [{'rows': [{'label': 'DEE', 'subject': subject}]}]}
    apply_context(output, context, resolve_name=lambda name: 'CCOCCOCC')
    for item in (solvent, subject):
        assert item['SMILES'] == 'CCOCCOCC' and item['smiles_source'] == 'supplementary_name'
        assert item['replaced_smiles'] == {'SMILES': 'CCOCC', 'smiles_source': 'local'}
    assert 'pubchem_cid' not in solvent


@pytest.mark.parametrize('item', [_dee(smiles_source='figure_structure'), _dee(smiles_source='paper_resolution'),
                                  _dee(SMILES='O(CC)CCOCC')])
def test_paper_specific_or_equivalent_structures_are_not_replaced(item):
    context = {'facts': facts(DEE_FACTS, 'Ethylene glycol diethyl ether DEE')}
    before = item['SMILES']
    apply_context({'graph_digitization': {'Figure2': {'series': [{'electrolyte': {'solvents': [item]}}]}}},
                  context, resolve_name=lambda name: 'CCOCCOCC')
    assert item['SMILES'] == before and 'replaced_smiles' not in item


def test_a_structure_the_definition_cannot_confirm_stays_out_of_the_registry(tmp_path):
    from libs.SMILES.registry import collect_candidates, update_registry
    context = {'facts': facts(DEE_FACTS, 'Ethylene glycol diethyl ether DEE')}
    item = _dee()
    output = {'doi': '10.1/x', 'graph_digitization': {'Figure2': {'series': [{'electrolyte': {'solvents': [item]}}]}}}
    apply_context(output, context, resolve_name=lambda name: None)
    assert item['SMILES'] == 'CCOCC' and item['smiles_unconfirmed'] is True
    report = update_registry(collect_candidates(output), table=tmp_path / 'table.csv')
    assert report['counts'] == {'skipped': 1}


def test_a_defined_abbreviation_is_registered_for_its_paper_only(tmp_path, monkeypatch):
    from libs.SMILES.local_lookup import lookup_local_smiles
    from libs.SMILES.registry import register_extracted
    table = tmp_path / 'table.csv'
    table.write_text('abbr,name,category,smiles\nDEE,Diethyl ether,solvent,CCOCC\n'
                     'DEE,"1,2-Diethoxyethane",solvent,CCOCCOCC\n')
    monkeypatch.setenv('A_LIME_CHEMICAL_TABLE', str(table))
    before = table.read_bytes()
    output = {'doi': '10.1/x', 'graph_digitization': {'Figure2': {'series': [{'electrolyte': {'solvents': [_dee()]}}]}}}
    apply_context(output, {'facts': facts(DEE_FACTS, 'Ethylene glycol diethyl ether DEE')},
                  resolve_name=lambda name: 'CCOCCOCC')
    register_extracted(output, write=True)
    assert lookup_local_smiles('DEE', '10.1/x') == 'CCOCCOCC'
    assert lookup_local_smiles('Ethylene glycol diethyl ether') == 'CCOCCOCC'
    assert lookup_local_smiles('DEE') == lookup_local_smiles('DEE', '10.1/other') == 'CCOCC'
    assert table.read_bytes() == before


def _docx_with(path, body, images):
    """A DOCX of ``body`` paragraphs whose images are ``{name: bytes}`` (rId = file stem)."""
    ns = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
          'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
          'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"')
    image_type = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/image'
    with ZipFile(path, 'w') as z:
        z.writestr('word/document.xml', f'<w:document {ns}><w:body>{body}</w:body></w:document>')
        z.writestr('word/_rels/document.xml.rels', '<Relationships>' + ''.join(
            f'<Relationship Id="{n.split(".")[0]}" Type="{image_type}" Target="media/{n}"/>' for n in images)
            + '</Relationships>')
        for name, content in images.items():
            z.writestr(f'word/media/{name}', content)
    return path


def _png(colour):
    stream = io.BytesIO()
    Image.new('RGB', (40, 30), colour).save(stream, format='PNG')
    return stream.getvalue()


def _p(text):
    return f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'


def _picture(rid, floating=''):
    box = f'<w:txbxContent>{_p(floating)}</w:txbxContent>'
    # Word writes a text box twice: DrawingML plus a legacy fallback.
    note = (f'<w:r><mc:AlternateContent><mc:Choice>{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback>'
            '</mc:AlternateContent></w:r>') if floating else ''
    return f'<w:p>{note}<w:r><w:drawing><a:blip r:embed="{rid}"/></w:drawing></w:r></w:p>'


def test_text_floating_over_a_figure_does_not_shift_the_captions(tmp_path):
    colours = {'S1': 'red', 'S2': 'green', 'S3': 'blue'}
    body = ''.join(_picture(f'i{n}', f'Step {n} (1 mA cm-2)') + _p(f'Figure {n}. Profile of step {n}.') for n in colours)
    path = _docx_with(tmp_path / 'si.docx', body, {f'i{n}.png': _png(c) for n, c in colours.items()})
    assert read_docx(path)[0]['text'] == 'Step S1 (1 mA cm-2)'  # once, not once per copy
    assert prepare_docx(path, tmp_path / 'out') == []
    for name, colour in colours.items():
        with Image.open(tmp_path / 'out' / f'Figure{name}.png') as image:
            assert image.getpixel((0, 0)) == Image.new('RGB', (1, 1), colour).getpixel((0, 0))


def test_a_caption_inside_the_text_box_still_names_its_figure(tmp_path):
    body = _picture('a', 'Figure S1. Boxed caption.') + _p('Prose.') + _picture('b') + _p('Figure S2. Next.')
    path = _docx_with(tmp_path / 'si.docx', body, {'a.png': _png('red'), 'b.png': _png('blue')})
    prepare_docx(path, tmp_path / 'out')
    with Image.open(tmp_path / 'out' / 'FigureS1.png') as image:
        assert image.getpixel((0, 0)) == (255, 0, 0)


def test_one_unreadable_image_does_not_lose_the_document(tmp_path):
    body = _picture('bad') + _p('Figure S1. Metafile.') + _picture('good') + _p('Figure S2. Raster.')
    path = _docx_with(tmp_path / 'si.docx', body, {'bad.emf': b'not an image', 'good.png': _png('red')})
    diagnostics = prepare_docx(path, tmp_path / 'out')
    assert [d['status'] for d in diagnostics] == ['unsupported_image']
    assert (tmp_path / 'out' / 'FigureS2.png').is_file() and not (tmp_path / 'out' / 'FigureS1.png').exists()


def test_an_image_that_opens_but_cannot_be_converted_is_only_reported(tmp_path, monkeypatch):
    """Pillow opens an EMF and fails on convert, after which the figure had no images to size."""
    path = _docx_with(tmp_path / 'si.docx', _picture('a') + _p('Figure S1. Metafile.'), {'a.png': _png('red')})
    monkeypatch.setattr('PIL.Image.Image.convert', Mock(side_effect=OSError('cannot find loader')))
    assert [d['error'] for d in prepare_docx(path, tmp_path / 'out')] == ['OSError']


@pytest.mark.parametrize('mode', ['RGBA', 'P'])
def test_a_transparent_background_is_flattened_to_white(tmp_path, mode):
    """Black axes on a transparent background came out black on black, unreadable."""
    image = Image.new('RGBA', (40, 30), (0, 0, 0, 0))
    image.putpixel((5, 5), (0, 0, 0, 255))
    options = {}
    if mode == 'P':
        image = Image.new('P', (40, 30), 0)
        image.putpalette([0, 0, 0, 0, 0, 0])
        image.putpixel((5, 5), 1)
        options = {'transparency': b'\x00\xff'}
    stream = io.BytesIO()
    image.save(stream, format='PNG', **options)
    path = _docx_with(tmp_path / 'si.docx', _picture('a') + _p('Figure S1. Plot.'), {'a.png': stream.getvalue()})
    assert prepare_docx(path, tmp_path / 'out') == []
    with Image.open(tmp_path / 'out' / 'FigureS1.png') as flat:
        assert flat.getpixel((0, 0)) == (255, 255, 255) and flat.getpixel((5, 5)) == (0, 0, 0)


def test_docx_table_footnote_is_kept(tmp_path):
    from libs.table.extract import extract_tables
    table = f'<w:tbl><w:tr><w:tc>{_p("Cycles before failure1")}</w:tc></w:tr></w:tbl>'
    note = ('<w:p><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>1</w:t></w:r>'
            '<w:r><w:t>Onset of a CE decrease of more than 1 %.</w:t></w:r></w:p>')
    path = _docx_with(tmp_path / 'si.docx', _p('Table S2. Raw data.') + table + note + _p('Table S3. Other.') + table
                      + _p('Body text.'), {})
    first, second = extract_tables(path, 'supplementary', tmp_path)
    assert first.footnotes == '1Onset of a CE decrease of more than 1 %.'
    assert second.footnotes == ''


def test_the_salt_of_named_solvates_is_defined_too():
    from libs.supplementary.context import prompt_context, solvate_aliases
    quote = 'Mg(THF)6(CB11H12)2 (MMC-THF) and Mg(DME)3(CB11H12)2 (MMC-DME)'
    raw = [{'kind': 'alias', 'field': 'full_name', 'target': 'MMC-THF', 'value': 'Mg(THF)6(CB11H12)2'},
           {'kind': 'alias', 'field': 'full_name', 'target': 'MMC-DME', 'value': 'Mg(DME)3(CB11H12)2'}]
    found = [{**f, 'evidence': {'passage_id': 'p1', 'quote': quote}} for f in raw]
    assert [(f['target'], f['value']) for f in solvate_aliases(found)] == [('MMC', 'Mg(CB11H12)2')]
    assert 'MMC is the salt Mg(CB11H12)2' in prompt_context({'facts': found})
    # The paper's own definition, or solvates that disagree, leave nothing to derive.
    assert solvate_aliases([*found, {**found[0], 'target': 'MMC', 'value': 'something else'}]) == []
    assert solvate_aliases([found[0], {**found[1], 'value': 'Mg(DME)3(B12H12)'}]) == []
    # A hyphenated name that is not a solvate.
    assert solvate_aliases([{**found[0], 'target': 'BM-LiH', 'value': 'ball-milled LiH'}]) == []

    item = {'name': 'MMC', 'concentration': 0.4, 'unit': 'm', 'SMILES': None}
    output = {'doi': DOI, 'table_extraction': [{'shared': {'electrolyte': {}}, 'rows': [
        {'subject': {'type': 'cell'}, 'measurements': [], 'electrolyte': {'salts': [item], 'solvents': []}}]}]}
    apply_context(output, {'facts': found}, resolve_name=lambda name: None)
    assert item['full_name'] == 'Mg(CB11H12)2' and item['name_evidence']['quote'] == quote
