"""SI extraction boundaries, reuse and DOI/document identity (no LLM calls)."""
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

import pytest

from libs.supplementary.extraction import extract_documents, attach_documents
from libs.supplementary.manifest import checksum, save

DOI = '10.1021/example.1'
OPTIONS = {'sources': ('figures', 'tables', 'text'), 'vlm_model': 'test/model'}


def document():
    return {'doi': DOI, 'provider': 'supplementary', 'title': 'SI title',
            'graph_digitization': {'FigureS1': {'method': 'ocr', 'points': [[1, 2]], 'source': 'FigureS1.png'}},
            'table_extraction': [{'schema_version': 1, 'source': {'kind': 'table', 'number': 'S1'},
                                  'rows': [{'row_index': 0, 'cell_components': {},
                                            'measurements': [{'property_fom': 'specific_capacity', 'value': 100, 'unit': 'mAh/g'}]}]}],
            'text_measurements': {'schema_version': 1, 'source': {'kind': 'text'},
                                  'rows': [{'row_index': 0, 'cell_components': {},
                                            'measurements': [{'property_fom': 'specific_capacity', 'value': 80, 'unit': 'mAh/g'}]}]},
            'text_extraction': []}


@pytest.fixture
def collection(tmp_path):
    assets = []
    for n in range(2):
        path = tmp_path / f'si{n}.pdf'
        path.write_bytes(f'%PDF- fake input {n}'.encode())
        assets.append({'id': f'asset{n}', 'parent_doi': DOI, 'status': 'downloaded', 'eligible': True,
                       'role': 'supplementary_information', 'format': 'pdf', 'path': path.name,
                       'sha256': checksum(path), 'bytes': path.stat().st_size})
    manifest = tmp_path / 'manifest.json'
    save(manifest, {'doi': DOI, 'assets': assets})
    return {'manifest_path': str(manifest)}


def fake_pipeline(doi, provider, pdf, directory, **kwargs):
    assert doi == DOI and provider == 'supplementary' and kwargs['build_kg'] is False
    path = directory / 'extracted_data.json'
    save(path, document())
    return {'status': 'extracted', 'output_path': str(path)}


def mine(collection, extractor=None, **options):
    return extract_documents(DOI, collection, prepare_pdf=Mock(),
                             extract_pdf=extractor or fake_pipeline, options={**OPTIONS, **options})


def test_same_parent_separate_documents_and_reuse(collection):
    run = Mock(side_effect=fake_pipeline)
    first, docs = mine(collection, run)
    assert first['status'] == 'complete' and len(docs) == 2 and run.call_count == 2
    assert {d['doi'] for d in docs} == {DOI}
    assert len({d['source_document']['extraction_directory'] for d in docs}) == 2
    assert all(d['graph_digitization']['FigureS1']['source_document']['parent_doi'] == DOI for d in docs)
    second, _ = mine(collection, run)
    assert all(r['reused'] for r in second['assets']) and run.call_count == 2
    mine(collection, run, vlm_model='different/model')
    assert run.call_count == 4


def test_changed_bytes_invalidates_reuse(collection):
    run = Mock(side_effect=fake_pipeline)
    mine(collection, run)
    path = Path(collection['manifest_path'])
    manifest = json.loads(path.read_text())
    asset = manifest['assets'][0]
    pdf = path.parent / asset['path']
    pdf.write_bytes(b'%PDF- new revision')
    asset.update(sha256=checksum(pdf), bytes=pdf.stat().st_size)
    save(path, manifest)
    result, _ = mine(collection, run)
    assert run.call_count == 3
    assert [a['reused'] for a in result['assets']] == [False, True]


def test_bad_input_and_unsupported_formats_are_explicit(collection):
    path = Path(collection['manifest_path'])
    manifest = json.loads(path.read_text())
    (path.parent / manifest['assets'][0]['path']).write_bytes(b'corrupt')
    manifest['assets'][1]['format'] = 'zip'
    save(path, manifest)
    run = Mock(side_effect=AssertionError('Do not invoke a model'))
    result, docs = mine(collection, run)
    assert result['status'] == 'partial' and not docs
    assert [r['status'] for r in result['assets']] == ['failed', 'unsupported_format']
    run.assert_not_called()


def test_one_failure_does_not_lose_other_document(collection):
    def run(*args, **kwargs):
        if args[2].endswith('si0.pdf'):
            raise RuntimeError('secret details')
        return fake_pipeline(*args, **kwargs)
    result, docs = mine(collection, run)
    assert len(docs) == 1 and result['status'] == 'partial'
    assert 'secret' not in json.dumps(result)
    recovered, docs = mine(collection)
    assert len(docs) == 2 and recovered['status'] == 'complete'


def test_parent_mismatch_never_extracts(collection):
    with pytest.raises(ValueError, match='parent DOI'):
        extract_documents('10.1021/other', collection, prepare_pdf=Mock(), extract_pdf=Mock(), options=OPTIONS)


def test_merge_preserves_main_and_replaces_si_instead_of_appending(collection, tmp_path):
    summary, docs = mine(collection)
    main = document()
    main.update(title='Main title', provider='openalex')
    path = tmp_path / 'main.json'
    save(path, main)
    original = deepcopy(main)
    kg = Mock(return_value=('graph.ttl', 12))
    outcome = {'status': 'extracted', 'output_path': str(path)}
    for _ in range(2):
        outcome = attach_documents(DOI, outcome, summary, docs, write_kg=kg)
    merged = json.loads(path.read_text())
    assert all(merged[k] == v for k, v in original.items())
    assert len(merged['supplementary_extraction']) == 2
    assert outcome['kg_path'] == 'graph.ttl'


def test_si_graph_uses_one_paper_and_distinct_measurements(collection, tmp_path):
    from libs.kg import build_paper_graph, ALIME
    from rdflib.namespace import RDF, PROV
    _, docs = mine(collection)
    main = document()
    main.update(provider='openalex', supplementary_extraction=docs)
    graph = build_paper_graph(main, paper_dir=tmp_path)
    assert len(set(graph.subjects(RDF.type, ALIME.Paper))) == 1
    assert len(set(graph.subjects(RDF.type, ALIME.Measurement))) == 6
    assert len(set(graph.subjects(RDF.type, ALIME.Figure))) == 3
    assert len(set(graph.objects(None, PROV.used))) == 2
    assert not any('supplementary document:' in str(w) for w in graph.objects(None, ALIME.warning))


def test_entrypoints_extract_si_and_preserve_options(collection, tmp_path, monkeypatch):
    import download_and_extract as download
    import run_search_and_extract as search
    from libs.supplementary import service
    monkeypatch.setattr(service, 'collect', Mock(return_value=collection))
    path = tmp_path / 'main.json'
    save(path, {**document(), 'provider': 'openalex'})
    monkeypatch.setattr(download, '_extract_one', Mock(return_value={'doi': DOI, 'provider': 'openalex', 'status': 'extracted',
                                                                  'output_path': str(path)}))
    monkeypatch.setattr(download, '_prepare_pdf_for_extraction', Mock())
    extractor = Mock(side_effect=fake_pipeline)
    monkeypatch.setattr(download, '_run_extraction_pipeline', extractor)
    monkeypatch.setattr(download, '_write_knowledge_graph', Mock(return_value=(None, None)))
    outcome = search.extract_one({'doi': DOI}, {}, supplementary='extract', sources=('tables', 'text'),
                                 vlm_model='my/model', decision={'action': 'extract', 'provider': 'openalex', 'oa_url': 'unused'})
    assert outcome['supplementary']['extraction']['status'] == 'complete'
    assert len(json.loads(path.read_text())['supplementary_extraction']) == 2
    assert extractor.call_args.kwargs['sources'] == ('tables', 'text')
    assert extractor.call_args.kwargs['vlm_model'] == 'my/model'
    assert service.collect.call_args.kwargs['mode'] == 'download'


def test_main_failure_still_extracts_si(collection, monkeypatch):
    import download_and_extract as download
    from libs.supplementary import service
    monkeypatch.setattr(service, 'collect', Mock(return_value=collection))
    monkeypatch.setattr(download, '_extract_one', Mock(side_effect=RuntimeError('main failed')))
    monkeypatch.setattr(download, '_prepare_pdf_for_extraction', Mock())
    monkeypatch.setattr(download, '_run_extraction_pipeline', fake_pipeline)
    with pytest.raises(RuntimeError) as error:
        download.run_download_and_extraction(DOI, {}, supplementary='extract')
    assert error.value.supplementary['extraction']['documents'] == 2


def test_cli_defaults_enable_extraction_and_allow_off():
    import argparse
    from libs.supplementary.__main__ import add_arguments
    from flows import alime_flow
    parser = argparse.ArgumentParser()
    add_arguments(parser)
    assert parser.parse_args([]).supplementary == 'extract'
    assert parser.parse_args(['--supplementary', 'off']).supplementary == 'off'
    assert alime_flow._flow_options(alime_flow._parse_args([]))['supplementary'] == 'extract'
    assert 'supplementary' not in alime_flow._flow_options(alime_flow._parse_args(['--supplementary', 'off']))


def test_supplementary_table_labels():
    from libs.table.extract import TABLE_LABEL_RE, _number_from_label
    for label, number in [('Table S1. Measurements', 'S1'), ('Supplementary Table 2. Measurements', '2')]:
        assert TABLE_LABEL_RE.match(label).group(2) == number
        assert _number_from_label(label) == number


def test_main_without_figures_can_publish_si_results(collection, tmp_path, monkeypatch):
    import download_and_extract as download
    from libs.supplementary import service
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(service, 'collect', Mock(return_value=collection))
    monkeypatch.setattr(download, '_extract_one', Mock(return_value={'doi': DOI, 'provider': 'openalex',
        'status': 'no_target_figures', 'title': 'Parent paper', 'output_path': None}))
    monkeypatch.setattr(download, '_prepare_pdf_for_extraction', Mock())
    monkeypatch.setattr(download, '_run_extraction_pipeline', fake_pipeline)
    result = download.run_download_and_extraction(DOI, {}, supplementary='extract', build_kg=False)
    assert result['status'] == 'extracted'
    data = json.loads(Path(result['output_path']).read_text())
    assert data['doi'] == DOI and data['title'] == 'Parent paper'
    assert len(data['supplementary_extraction']) == 2


def test_direct_cli_defaults_and_local_pdf_behavior(tmp_path, monkeypatch):
    import sys
    from download_and_extract import parse_args
    monkeypatch.setattr(sys, 'argv', ['download_and_extract.py', DOI])
    assert parse_args().supplementary == 'extract'
    pdf = tmp_path / 'local.pdf'
    pdf.write_bytes(b'%PDF- fake')
    monkeypatch.setattr(sys, 'argv', ['download_and_extract.py', '--pdf', str(pdf)])
    assert parse_args().supplementary == 'off'


def test_si_documents_get_the_articles_composition_statements(collection, tmp_path, monkeypatch):
    # 10.1038/s41467-025-64278-1: SI captions say "DCE41"; only the article defines it.
    import download_and_extract as download
    from libs.supplementary import service
    statements = ["To regulate the cation-solvent interactions, different concentrations of ZnCl2 were added "
                  "at 1 m, 2 m and 3 m, denoted as DCE41, DCE42 and DCE43, respectively."]
    monkeypatch.setattr(service, 'collect', Mock(return_value=collection))
    path = tmp_path / 'main.json'
    save(path, {**document(), 'provider': 'openalex'})
    monkeypatch.setattr(download, '_extract_one', Mock(return_value={
        'doi': DOI, 'provider': 'openalex', 'status': 'extracted', 'output_path': str(path),
        'composition_statements': statements}))
    monkeypatch.setattr(download, '_prepare_pdf_for_extraction', Mock())
    extractor = Mock(side_effect=fake_pipeline)
    monkeypatch.setattr(download, '_run_extraction_pipeline', extractor)
    monkeypatch.setattr(download, '_write_knowledge_graph', Mock(return_value=(None, None)))
    download.run_download_and_extraction(DOI, {}, supplementary='extract', sources=('figures',))
    assert extractor.call_args.kwargs['parent_statements'] == statements


def test_articles_statements_go_first_and_change_the_cache_key(collection):
    import download_and_extract as download
    own = ["SI sentence with 1 M LiPF6.", "Shared sentence."]
    merged = download.with_parent_statements(own, ["Shared sentence.", "Article defines DCE41."])
    assert merged == ["[main article] Article defines DCE41.", *own]
    run = Mock(side_effect=fake_pipeline)
    mine(collection, run)
    mine(collection, run, parent_statements=["Article defines DCE41."])
    assert run.call_count == 4


def test_the_same_file_held_twice_is_mined_once(collection):
    path = Path(collection['manifest_path'])
    manifest = json.loads(path.read_text())
    manifest['assets'].append({**manifest['assets'][0], 'id': 'manual-copy', 'manual': True})
    save(path, manifest)
    run = Mock(side_effect=fake_pipeline)
    result, docs = mine(collection, run)
    assert run.call_count == 2 and len(docs) == 2
    assert result['assets'][-1] == {'asset_id': 'manual-copy', 'status': 'duplicate', 'duplicate_of': 'asset0'}
    assert result['status'] == 'complete'


def test_combined_article_plus_si_copy_is_not_mined(collection):
    # Cell Press "Article plus supplemental information" repeats the article and the SI.
    path = Path(collection['manifest_path'])
    manifest = json.loads(path.read_text())
    manifest['assets'][1]['labels'] = ['Document S2. Article plus supplemental information (mmc3.pdf)']
    save(path, manifest)
    run = Mock(side_effect=fake_pipeline)
    result, docs = mine(collection, run)
    assert run.call_count == 1 and len(docs) == 1 and result['status'] == 'complete'
    assert [r['status'] for r in result['assets']] == ['extracted', 'combined_article_copy']


def test_combined_copy_is_mined_when_it_is_the_only_document():
    from libs.supplementary.manifest import combined_article_copies
    only = [{'id': 'a', 'format': 'pdf', 'labels': ['Article plus supplemental information']}]
    assert combined_article_copies(only) == set()
    assert combined_article_copies(only + [{'id': 'b', 'format': 'pdf'}]) == {'a'}
