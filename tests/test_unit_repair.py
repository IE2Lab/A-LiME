"""Offline unit-repair contracts: evidence, arithmetic ownership, and isolation."""
import argparse
from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from libs.repair.corpus import PaperCorpus, Passage
from libs.repair.units.collect import collect
from libs.repair.units.diagnostics import inspect_quantity
from libs.repair.units.evidence import EvidenceCorpus
from libs.repair.units.pipeline import repair_extracted_units, rollback, add_arguments, apply_options
from libs.unit import DensityLookup, annotate_molar_composition, molecular_weight
from libs.unit.repair_state import effective_unit, valid_repair

LIFSI = '[Li+].O=S(=O)(F)[N-]S(=O)(=O)F'
DME = 'COCCOC'


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv('A_LIME_MONITOR', 'off')
    monkeypatch.setenv('A_LIME_UNIT_REPAIR', 'off')
    monkeypatch.setenv('A_LIME_UPDATE_CHEMICAL_REGISTRY', '0')
    monkeypatch.delenv('A_LIME_UNIT_REPAIR_MODEL', raising=False)
    monkeypatch.delenv('A_LIME_UNIT_REPAIR_MAX_CALLS', raising=False)


@pytest.fixture
def densities():
    return DensityLookup({'DME': .867, 'LiFSI': 1.8, 'EC': 1.321, 'DMC': 1.069},
                         table_path=None, cache_path=None, online=False, empirical=False)


def corpus(*sentences):
    return EvidenceCorpus.from_paper(PaperCorpus('10.1/test', passages=[
        Passage('main' if i == 0 else f'si:{i}', t, f'page:{i+1}') for i, t in enumerate(sentences)]))


def recipe(unit=None):
    return {'label': 'E1', 'electrolyte': {
        'salts': [{'name': 'LiFSI', 'concentration': 1, 'unit': unit, 'SMILES': LIFSI}],
        'solvents': [{'name': 'DME', 'amount': 1, 'unit': 'v:v', 'SMILES': DME}]}}


def measurement(unit=None, **extra):
    return {'label': 'E1', 'measurements': [{'property_fom': 'ionic_conductivity',
                'value': 1.2, 'unit': unit, **extra}]}


def output(*rows):
    return {'doi': '10.1/test', 'text_measurements': {'rows': list(rows)}}


@pytest.fixture
def model_path(monkeypatch):
    """Re-enable the model loop, which the default skips when the scan finds nothing."""
    from libs.repair.units import pipeline
    monkeypatch.setattr(pipeline, 'MODEL_CAN_EXCEED_SCAN', True)


def run(data, evidence, densities, **options):
    return repair_extracted_units(data, corpus=evidence, repair_mode='rules', densities=densities, **options)


def test_off_is_exact_noop_without_sources_model_or_lookup(monkeypatch):
    data = output(recipe())
    before = deepcopy(data)
    monkeypatch.setattr(EvidenceCorpus, 'load', Mock(side_effect=AssertionError('read sources while off')))
    assert repair_extracted_units(data, llm=Mock(), densities=Mock()) is None
    assert data == before


@pytest.mark.parametrize('unit,code', [(None, 'assumed_molarity'), ('%', 'ambiguous_percentage_basis'),
                                      ('nonsense', 'unknown_unit')])
def test_diagnostics_cover_assumptions(unit, code):
    assert inspect_quantity(recipe(unit)['electrolyte']['salts'][0], 'salts') == [code]


def test_missing_unit_molarity_is_replaced_by_source_molality(densities):
    data = output(recipe())
    annotate_molar_composition(data, densities=densities)
    row = data['text_measurements']['rows'][0]
    old = row['electrolyte']['salts'][0]['mol_fraction']
    report = run(data, corpus('E1 contains 1 mol kg-1 LiFSI in DME.'), densities)
    item = row['electrolyte']['salts'][0]
    assert item['unit'] is None and item['concentration'] == 1
    assert effective_unit(item) == 'mol kg-1'
    expected = 1 / (1 + 1000 / molecular_weight(DME))
    assert item['mol_fraction'] == pytest.approx(expected, rel=1e-5)
    assert item['mol_fraction'] != old
    assert report['counts'] == {'repaired': 1}
    assert report['model_calls'] == 0
    assert not row['molar_composition']['assumptions']


@pytest.mark.parametrize('source_unit,expected', [('mS/cm', .0012), ('µS/cm', .0000012),
                                               ('S/m', .012), ('mS cm⁻¹', .0012)])
def test_scalar_uses_existing_converter(source_unit, expected, densities):
    data = output(measurement())
    report = run(data, corpus(f'E1 has ionic conductivity of 1.2 {source_unit}.'), densities)
    item = data['text_measurements']['rows'][0]['measurements'][0]
    assert report['counts'] == {'repaired': 1}
    assert item['value'] == 1.2 and item['unit'] is None
    assert item['canonical_value'] == pytest.approx(expected)
    assert item['canonical_unit'] == 'S/cm'


def test_explicit_incorrect_unit_can_be_corrected_from_source(densities):
    data = output(measurement('S/cm'))
    report = run(data, corpus('E1 has ionic conductivity of 1.2 mS/cm.'), densities)
    assert report['results'][0]['diagnostics'] == ['source_unit_conflict']
    assert report['counts'] == {'repaired': 1}


@pytest.mark.parametrize('text', [
    'E2 contains 1 mol kg-1 LiFSI in DME.',
    'E1 contains 2 mol kg-1 LiFSI in DME.',
    'E1 contains 1 mol kg-1 LiTFSI in DME.',
    'E1 was studied; E2 contains 1 mol kg-1 LiFSI in DME.',
    'E1 and E2 contain 1 and 2 mol kg-1 LiFSI, respectively.',
])
def test_other_sample_quantity_or_chemical_cannot_repair(text, densities):
    data = output(recipe(), {**recipe(), 'label': 'E2'})
    run(data, corpus(text), densities)
    assert not data['text_measurements']['rows'][0]['electrolyte']['salts'][0].get('unit_repair')


def test_main_si_conflict_cannot_be_truncated_away(densities):
    data = output(recipe())
    report = run(data, corpus('E1 contains 1 M LiFSI in DME.', 'E1 contains 1 m LiFSI in DME.'), densities)
    assert report['counts'] == {'needs_review': 1}
    assert report['results'][0]['reason'] == 'conflicting_source_units'


def test_comparison_prose_is_not_paper_default(densities):
    row = recipe()
    row.update(is_this_work=False, cited_reference='4')
    report = run(output(row), corpus('E1 contains 1 M LiFSI in DME.'), densities)
    assert report['counts'] == {'unresolved': 1}


def test_wrong_temperature_is_not_applied(densities):
    row = measurement()
    row['conditions'] = {'temperature': {'value': 25, 'unit': '°C'}}
    report = run(output(row), corpus('E1 has ionic conductivity of 1.2 mS/cm at 60 °C.'), densities)
    assert report['counts'] == {'unresolved': 1}


def test_ratio_repair_is_grouped_and_originals_survive(densities):
    row = {'label': 'E1', 'electrolyte': {'solvents': [
        {'name': 'EC', 'amount': 1, 'unit': None, 'SMILES': 'O=C1OCCO1'},
        {'name': 'DMC', 'amount': 1, 'unit': None, 'SMILES': 'COC(=O)OC'}]}}
    report = run(output(row), corpus('E1 uses EC/DMC = 1:1 by weight.'), densities)
    assert report['counts'] == {'repaired': 2}
    ec, dmc = row['electrolyte']['solvents']
    assert ec['unit'] is None and dmc['unit'] is None
    assert effective_unit(ec) == effective_unit(dmc) == 'by weight'
    expected = (1/molecular_weight(ec['SMILES'])) / (1/molecular_weight(ec['SMILES']) + 1/molecular_weight(dmc['SMILES']))
    assert ec['mol_fraction'] == pytest.approx(expected, rel=1e-5)


@pytest.mark.parametrize('basis,accepted', [('of the total electrolyte', True),
                                         ('relative to solvent mass', False), ('', False)])
def test_percentage_denominator_is_required(basis, accepted, densities):
    row = recipe('M')
    row['electrolyte']['additives'] = [{'name': 'FEC', 'amount': 2, 'unit': '%', 'SMILES': 'O=C1OCC(F)O1'}]
    report = run(output(row), corpus(f'E1 contains 2 wt% FEC {basis}.'), densities)
    assert bool(report['counts'].get('repaired')) == accepted


def test_unknown_dependency_alone_does_not_call_agent(densities):
    row = recipe('M')
    row['electrolyte']['salts'][0].pop('SMILES')
    model = Mock(predict=Mock(side_effect=AssertionError('not a unit problem')))
    report = repair_extracted_units(output(row), corpus=corpus('E1 contains 1 M LiFSI in DME.'),
                                    repair_mode='llm', llm=model, densities=densities)
    assert report['model_calls'] == 0 and report['counts'] == {}


def test_missing_smiles_stays_unresolved_after_verified_unit(densities):
    row = recipe()
    row['electrolyte']['salts'][0]['name'] = 'UnknownSalt'
    row['electrolyte']['salts'][0].pop('SMILES')
    report = run(output(row), corpus('E1 contains 1 mol kg-1 UnknownSalt in DME.'), densities)
    assert report['counts'] == {'repaired': 1}
    assert row['electrolyte']['salts'][0]['mol_fraction'] is None
    assert row['molar_composition']['status'] != 'ok'


def test_table_header_requires_exact_table_row_property_and_cell(densities):
    row = measurement()
    data = {'doi': '10.1/test', 'table_extraction': [{'source': {'kind': 'table', 'number': '1'}, 'rows': [row]}]}
    evidence = EvidenceCorpus(tables=[{'source': 'document', 'label': 'Table 1', 'number': '1', 'sha256': 'fixture',
        'location': 'table:1', 'rows': [['Sample', 'ionic conductivity (mS/cm)'], ['E1', '1.2']]}])
    report = run(data, evidence, densities)
    assert report['counts'] == {'repaired': 1}
    assert row['measurements'][0]['canonical_value'] == pytest.approx(.0012)
    assert report['results'][0]['proposal']['evidence']['column'] == 1
    wrong = deepcopy(data)
    rollback(wrong, densities=densities)
    wrong['table_extraction'][0]['source']['number'] = '2'
    assert run(wrong, evidence, densities)['counts'] == {'unresolved': 1}


def test_printed_header_scale_is_deferred_not_guessed(densities):
    data = output(measurement())
    report = run(data, corpus('E1 has ionic conductivity of 1.2 × 10−4 S/cm.'), densities)
    assert report['counts'] == {'unresolved': 1}


def test_model_cannot_invent_unit_or_quote(densities, model_path):
    evidence = corpus('E1 contains 1 LiFSI in DME.')
    model = Mock(predict=Mock(return_value=json.dumps({'action': 'answer', 'unit': 'm',
        'passage_id': evidence.passages[0]['id'], 'quote': 'E1 contains 1 m LiFSI in DME.'})))
    report = repair_extracted_units(output(recipe()), corpus=evidence, repair_mode='llm', llm=model,
                                     densities=densities, max_calls=2)
    assert model.predict.call_count == report['model_calls'] == 2
    assert not report['counts'].get('repaired')
    assert all(s['verdict'] == 'quote_not_in_source' for s in report['results'][0]['steps'])


def test_full_scan_finds_evidence_beyond_the_first_excerpts_without_a_model(densities):
    evidence = corpus(*['E1 is an electrolyte.' for _ in range(8)], 'E1 contains 1 mol kg-1 LiFSI in DME.')
    model = Mock(predict=Mock(side_effect=AssertionError('the scan already has the answer')))
    report = repair_extracted_units(output(recipe()), corpus=evidence, repair_mode='llm', llm=model, densities=densities)
    assert report['counts'] == {'repaired': 1}
    assert report['model_calls'] == 0


def test_no_model_call_when_no_sentence_can_be_verified(densities):
    model = Mock(predict=Mock(side_effect=AssertionError('no answer could pass the verifier')))
    report = repair_extracted_units(output(recipe()), corpus=corpus('E1 contains LiFSI in DME.'),
                                    repair_mode='llm', llm=model, densities=densities)
    assert report['model_calls'] == 0 and report['counts'] == {'unresolved': 1}
    assert report['results'][0]['reason'] == 'no_verifiable_source_sentence'


def test_repeat_run_makes_no_new_calls_and_preserves_audit(densities):
    data = output(recipe())
    evidence = corpus('E1 contains 1 m LiFSI in DME.')
    first = run(data, evidence, densities)
    before = deepcopy(data)
    second = run(data, evidence, densities)
    assert first == second
    assert data == before
    assert not data.get('unit_repair_history')


def test_failed_attempt_is_cached_and_new_source_invalidates(densities, model_path):
    data = output(recipe())
    model = Mock(predict=Mock(return_value='{"action":"give_up","reason":"no unit"}'))
    evidence = corpus('E1 contains LiFSI in DME.')
    for _ in range(2):
        repair_extracted_units(data, corpus=evidence, repair_mode='llm', llm=model, densities=densities)
    assert model.predict.call_count == 1
    report = run(data, corpus('E1 contains 1 m LiFSI in DME.'), densities)
    assert report['counts'] == {'repaired': 1}


def test_changed_input_invalidates_effective_unit_and_rechecks(densities):
    data = output(recipe())
    evidence = corpus('E1 contains 1 m LiFSI in DME.')
    run(data, evidence, densities)
    item = data['text_measurements']['rows'][0]['electrolyte']['salts'][0]
    item['concentration'] = 2
    assert not valid_repair(item) and effective_unit(item) is None
    report = run(data, evidence, densities)
    assert not report['counts'].get('repaired')
    assert not item.get('unit_repair')


def test_rollback_rebuilds_original_conversion(densities):
    data = output(recipe())
    annotate_molar_composition(data, densities=densities)
    original = deepcopy(data['text_measurements'])
    run(data, corpus('E1 contains 1 m LiFSI in DME.'), densities)
    rollback(data, densities=densities)
    assert data['text_measurements'] == original


def test_legacy_parallel_arrays_keep_units(densities):
    data = {'doi': '10.1/test', 'text_extraction': [{'name_cell': 'E1',
        'Li_salt': {'material': ['LiFSI'], 'concentration': [1], 'unit': [None], 'SMILES': [LIFSI]},
        'solvent': {'material': ['DME'], 'solvent_volume_ratio': [1], 'unit': ['v:v'], 'SMILES': [DME]}}]}
    report = run(data, corpus('E1 contains 1 m LiFSI in DME.'), densities)
    assert report['counts'] == {'repaired': 1}
    block = data['text_extraction'][0]['Li_salt']
    assert block['unit'] == [None]
    assert block['unit_repairs']['0']['effective_unit'] == 'm'
    assert block['mol_fraction'][0] == pytest.approx(1/(1+1000/molecular_weight(DME)), rel=1e-5)


def test_audits_and_quarantined_recipes_are_not_repaired(densities):
    row = recipe()
    row['electrolyte_validation'] = {'status': 'needs_review', 'original_electrolyte': deepcopy(row)}
    data = output(row)
    data['unit_repair_history'] = [output(recipe())]
    before = deepcopy(data)
    report = run(data, corpus('E1 contains 1 m LiFSI in DME.'), densities)
    assert report['counts'] == {'needs_review': 2}
    assert data['text_measurements'] == before['text_measurements']


def test_raw_units_preserved_only_when_feature_enabled(monkeypatch):
    from libs.figure.vlm_digitizer import _normalize_item, _normalize_electrolyte
    raw = {'name': 'LiFSI', 'concentration': 1, 'unit': None}
    assert 'quantity_as_extracted' not in _normalize_item(raw, 'salts')
    monkeypatch.setenv('A_LIME_UNIT_REPAIR', 'rules')
    assert _normalize_item(raw, 'salts')['quantity_as_extracted'] == {'value': 1, 'unit': None, 'unit_source': None}
    normalized = _normalize_electrolyte({'solvents': [{'name': 'EC', 'amount': '1:1'}, {'name': 'DMC'}]})
    for item in normalized['solvents']:
        assert inspect_quantity(item, 'solvents') == ['assumed_ratio_basis']


def test_kg_keeps_original_and_effective_units(densities):
    from libs.kg.builder import build_paper_graph
    from libs.kg.ontology import ALIME
    data = output(measurement())
    run(data, corpus('E1 has ionic conductivity of 1.2 mS/cm.'), densities)
    graph = build_paper_graph(data)
    assert [str(u) for u in graph.objects(None, ALIME.effectiveUnitLabel)] == ['mS/cm', 'mS/cm']
    assert list(graph.objects(None, ALIME.unitRepairEvidence))
    assert [float(v) for v in graph.objects(None, ALIME.canonicalValue)] == [.0012, .0012]
    from libs.kg.observations import observation_rows
    rows = observation_rows(graph)
    assert rows[0]['canonical_value'] == .0012
    assert rows[0]['effective_unit'] == 'mS/cm'
    assert rows[0]['unit'] is None


def test_cli_options_are_independent(monkeypatch):
    monkeypatch.setenv('A_LIME_REPAIR', 'llm')
    parser = argparse.ArgumentParser()
    add_arguments(parser)
    args = parser.parse_args(['--repair-units', 'rules', '--repair-units-max-calls', '0'])
    assert apply_options(args.repair_units, args.repair_units_model, args.repair_units_max_calls) == 'rules'
    import os
    assert os.environ['A_LIME_REPAIR'] == 'llm'


def test_standalone_dry_run_and_write(tmp_path):
    from libs.repair.units.__main__ import reprocess
    path = tmp_path / 'extracted_data.json'
    source = tmp_path / 'paper.xml'
    source.write_text('<article><p>E1 has ionic conductivity of 1.2 mS/cm.</p></article>')
    data = output(measurement())
    data['source_document'] = {'path': str(source)}
    path.write_text(json.dumps(data))
    original = path.read_bytes()
    reports = reprocess([path])
    assert reports[0]['unit_repair']['counts'] == {'repaired': 1}
    assert path.read_bytes() == original
    assert not (tmp_path / 'knowledge_graph.ttl').exists()
    reprocess([path], write=True)
    assert path.read_bytes() != original
    assert path.with_name('extracted_data.json.before-unit-repair').read_bytes() == original
    graph = (tmp_path / 'knowledge_graph.ttl').read_text()
    assert 'mS/cm' in graph and 'alime-unit-repair-' not in graph
    reprocess([path], write=True, undo=True)
    restored = json.loads(path.read_text())
    item = restored['text_measurements']['rows'][0]['measurements'][0]
    assert 'unit_repair' not in item and item['canonical_value'] is None


def test_new_implausibility_is_reviewable_not_silently_committed(densities):
    data = output(measurement())
    report = run(data, corpus('E1 has ionic conductivity of 1.2 S/cm.'), densities)
    assert report['counts'] == {'needs_review': 1}
    assert report['results'][0]['conversion_status'] == 'new_validation_warning'
    assert not data['text_measurements']['rows'][0]['measurements'][0].get('unit_repair')


def test_normalizing_repaired_historical_items_preserves_effective_units(densities, monkeypatch):
    from libs.figure.vlm_digitizer import _normalize_item
    from libs.records.schema import normalize_measurement
    data = output(recipe(), measurement())
    run(data, corpus('E1 contains 1 m LiFSI in DME. E1 has ionic conductivity of 1.2 mS/cm.'), densities)
    monkeypatch.setenv('A_LIME_UNIT_REPAIR', 'rules')
    salt = _normalize_item(data['text_measurements']['rows'][0]['electrolyte']['salts'][0], 'salts')
    assert valid_repair(salt) and effective_unit(salt) == 'm'
    measured = normalize_measurement(data['text_measurements']['rows'][1]['measurements'][0])
    assert valid_repair(measured) and measured['canonical_value'] == .0012


def test_repeated_candidate_scope_uses_one_model_attempt(densities, model_path):
    data = output(recipe(), recipe())
    model = Mock(predict=Mock(return_value='{"action":"give_up","reason":"source lacks unit"}'))
    report = repair_extracted_units(data, corpus=corpus('E1 uses LiFSI in DME.'),
                                    repair_mode='llm', llm=model, densities=densities)
    assert model.predict.call_count == 1
    assert report['results'][1]['reused_attempt'] is True


def test_density_override_changes_invalidate_existing_repair(densities):
    data = output(recipe())
    evidence = corpus('E1 contains 1 m LiFSI in DME.')
    first = run(data, evidence, densities)
    densities._overrides_by_name['dme'] = .9
    second = run(data, evidence, densities)
    assert first['key'] != second['key']
    assert data['unit_repair_history']


def test_reported_density_does_not_trigger_fallback_lookup(densities, monkeypatch):
    row = recipe()
    for item in row['electrolyte']['salts'] + row['electrolyte']['solvents']:
        item['density'] = {'value': 1.0, 'unit': 'g/mL', 'source': 'paper'}
    lookup = Mock(side_effect=AssertionError('Reported density should win'))
    monkeypatch.setattr(densities, 'lookup', lookup)
    report = run(output(row), corpus('E1 contains 1 m LiFSI in DME.'), densities)
    assert report['counts'] == {'repaired': 1}
    lookup.assert_not_called()


def _change_during_scan(monkeypatch, change):
    from libs.repair.units import pipeline
    real = pipeline.proposals
    def scan(candidate, evidence):
        change()
        return real(candidate, evidence)
    monkeypatch.setattr(pipeline, 'proposals', scan)


def test_source_changed_during_repair_is_rejected(tmp_path, densities, monkeypatch):
    import hashlib
    source = tmp_path / 'source.xml'
    source.write_text('original')
    evidence = corpus(*['E1 is an electrolyte.' for _ in range(8)], 'E1 contains 1 m LiFSI in DME.')
    evidence.files[str(source)] = hashlib.sha256(source.read_bytes()).hexdigest()
    _change_during_scan(monkeypatch, lambda: source.write_text('changed'))
    report = repair_extracted_units(output(recipe()), corpus=evidence, repair_mode='llm',
                                     llm=Mock(), densities=densities)
    assert report['counts'] == {'needs_review': 1}
    assert report['results'][0]['conversion_status'] == 'source_changed_during_repair'


def test_input_changed_during_repair_is_rejected(densities, monkeypatch):
    data = output(recipe())
    evidence = corpus(*['E1 is an electrolyte.' for _ in range(8)], 'E1 contains 1 m LiFSI in DME.')
    salt = data['text_measurements']['rows'][0]['electrolyte']['salts'][0]
    _change_during_scan(monkeypatch, lambda: salt.update(concentration=2))
    report = repair_extracted_units(data, corpus=evidence, repair_mode='llm', llm=Mock(), densities=densities)
    assert not report['counts'].get('repaired')


def test_actual_xml_header_recovery_without_model(tmp_path, densities):
    source = tmp_path / 'source.xml'
    source.write_text('''<article><table-wrap><label>Table 1</label><table>
    <tr><th>Sample</th><th>ionic conductivity (mS/cm)</th></tr>
    <tr><td>E1</td><td>1.2</td></tr></table></table-wrap></article>''')
    row = measurement()
    data = {'doi':'10.1/test','provider':'springer','table_extraction':[
        {'source':{'kind':'table','number':'1'},'rows':[row]}]}
    report = repair_extracted_units(data, repair_mode='rules', content_path=source,
                                    paper_dir=tmp_path, densities=densities)
    assert report['counts'] == {'repaired': 1}
    assert row['measurements'][0]['canonical_value'] == .0012


def test_si_parent_and_manifest_stay_synchronized(tmp_path):
    from libs.repair.units.__main__ import reprocess
    import hashlib
    parent_dir = tmp_path/'main'; parent_dir.mkdir()
    si_root = tmp_path/'si'; si_root.mkdir()
    child_dir = si_root/'extraction'/'child'; child_dir.mkdir(parents=True)
    source = si_root/'source.xml'
    source.write_text('<article><p>E1 has ionic conductivity of 1.2 mS/cm.</p></article>')
    child = output(measurement())
    child['source_document'] = {'kind':'supplementary','parent_doi':child['doi'],'asset_id':'si1',
        'extraction_directory':str(child_dir),'path':str(source),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()}
    child_path = child_dir/'extracted_data.json'; child_path.write_text(json.dumps(child))
    parent = {'doi':child['doi'],'supplementary_extraction':[deepcopy(child)]}
    parent_path = parent_dir/'extracted_data.json'; parent_path.write_text(json.dumps(parent))
    manifest = si_root/'manifest.json'
    manifest.write_text(json.dumps({'assets':[{'id':'si1','extraction':{'output_path':str(child_path.relative_to(si_root))}}]}))
    reprocess([parent_path], write=True)
    saved_child = json.loads(child_path.read_text())
    assert json.loads(parent_path.read_text())['supplementary_extraction'][0] == saved_child
    assert saved_child['unit_repair']['counts'] == {'repaired':1}
    assert json.loads(manifest.read_text())['assets'][0]['extraction']['output_sha256'] == hashlib.sha256(child_path.read_bytes()).hexdigest()
    assert (parent_dir/'knowledge_graph.ttl').is_file()
    assert (child_dir/'knowledge_graph.ttl').is_file()


def test_graph_build_failure_leaves_original_json_intact(tmp_path, monkeypatch):
    from libs.repair.units.__main__ import reprocess
    import libs.kg.builder as builder
    source = tmp_path/'paper.xml'; source.write_text('<article>E1 has ionic conductivity of 1.2 mS/cm.</article>')
    data = output(measurement()); data['source_document'] = {'path':str(source)}
    path = tmp_path/'extracted_data.json'; path.write_text(json.dumps(data))
    original = path.read_bytes()
    monkeypatch.setattr(builder, 'build_paper_graph', Mock(side_effect=RuntimeError('test failure')))
    with pytest.raises(RuntimeError):
        reprocess([path], write=True)
    assert path.read_bytes() == original
    assert not (tmp_path/'knowledge_graph.ttl').exists()


def test_flow_and_download_cli_forward_independent_options(monkeypatch):
    import sys
    import download_and_extract as download
    from flows.alime_flow import _parse_args, _flow_options
    monkeypatch.setattr(sys, 'argv', ['download_and_extract.py','--doi','10.1/test','--repair-units','llm',
                                     '--repair-units-model','local-model','--repair-units-max-calls','2'])
    args = download.parse_args()
    assert args.repair_units == 'llm' and args.repair_units_max_calls == 2
    args = _parse_args(['--repair-units','rules','--repair-units-max-calls','0'])
    options = _flow_options(args)
    assert options['repair_units'] == 'rules' and options['repair_units_max_calls'] == 0


@pytest.mark.parametrize('provider', ['elsevier', 'supplementary'])
def test_original_extraction_repairs_before_json_and_kg_save(tmp_path, monkeypatch, provider):
    from types import SimpleNamespace
    import download_and_extract as pipeline
    import libs.formulations as formulations
    import libs.figure.electrodes as electrodes
    import libs.SMILES.registry as registry
    monkeypatch.setenv('A_LIME_UNIT_REPAIR', 'rules')
    source = tmp_path / 'paper.xml'
    sentence = 'E1 has ionic conductivity of 1.2 mS/cm.'
    source.write_text(f'<article><p>{sentence}</p></article>')
    pp = SimpleNamespace(metadata={'title': 'Source fixture'}, texts=[sentence], caption=[], experimental_texts=[])
    monkeypatch.setattr(pipeline, 'Preprocessing', Mock(return_value=pp))
    monkeypatch.setattr(pipeline, 'build_text_llm', Mock(return_value=Mock()))
    monkeypatch.setattr(pipeline, 'scan_paper', Mock(return_value={}))
    monkeypatch.setattr(pipeline, 'cell_design_statements', Mock(return_value=''))
    monkeypatch.setattr(pipeline, '_composition_context', Mock(return_value=sentence))
    monkeypatch.setattr(pipeline, '_extract_text_records', Mock(return_value={'rows': [measurement()]}))
    monkeypatch.setattr(pipeline, 'resolve_publication_date', Mock(return_value=None))
    monkeypatch.setattr(pipeline, 'backfill_structure_smiles', Mock(return_value=None))
    monkeypatch.setattr(pipeline, 'repair_extracted_output', Mock(return_value=None))
    monkeypatch.setattr(formulations, 'scan_formulations', Mock(return_value={}))
    monkeypatch.setattr(formulations, 'apply_formulations', Mock(return_value={}))
    monkeypatch.setattr(electrodes, 'scan_electrodes', Mock(return_value={}))
    monkeypatch.setattr(electrodes, 'annotate_electrodes', Mock())
    monkeypatch.setattr(registry, 'register_extracted', Mock(return_value={}))
    result = pipeline._run_extraction_pipeline('10.1/test', provider, source, tmp_path, sources=('text',))
    saved = json.loads((tmp_path / 'extracted_data.json').read_text())
    item = saved['text_measurements']['rows'][0]['measurements'][0]
    assert saved['unit_repair']['counts']['repaired'] == 1
    assert item['value'] == 1.2 and item['unit'] is None
    assert item['canonical_value'] == .0012 and valid_repair(item)
    assert result['kg_path']
    observations = [json.loads(line) for line in (tmp_path / 'observations.jsonl').read_text().splitlines()]
    assert any(row.get('effective_unit') == 'mS/cm' for row in observations)


def test_reprocessing_preserves_point_export_and_refreshes_jsonld(tmp_path):
    from libs.repair.units.__main__ import reprocess
    from libs.kg.builder import write_paper_graph
    from libs.kg.ontology import ALIME
    from rdflib import Graph, RDF
    from rdflib.compare import isomorphic
    source = tmp_path / 'source.xml'
    source.write_text('<article><p>E1 has ionic conductivity of 1.2 mS/cm.</p></article>')
    data = output(measurement())
    data['source_document'] = {'path': str(source)}
    data['graph_digitization'] = {'Figure1.png': {'series': [{'label': 'E1',
        'data_points': [[1, 100], [2, 90]], 'x_quantity': 'cycle_number', 'y_quantity': 'specific_capacity'}]}}
    path = tmp_path / 'extracted_data.json'
    path.write_text(json.dumps(data))
    write_paper_graph(data, tmp_path, include_points=True, jsonld=True)
    before = Graph().parse(tmp_path / 'knowledge_graph.ttl')
    count = len(list(before.subjects(RDF.type, ALIME.DataPoint)))
    assert count == 2
    reprocess([path], write=True)
    after = Graph().parse(tmp_path / 'knowledge_graph.ttl')
    assert len(list(after.subjects(RDF.type, ALIME.DataPoint))) == count
    assert isomorphic(after, Graph().parse(tmp_path / 'knowledge_graph.jsonld', format='json-ld'))
    assert len(list(after.triples((None, ALIME.effectiveUnitLabel, None)))) >= 1


def test_unit_warning_supersession_is_candidate_scoped_and_ordered():
    from libs.monitor.agent import build_digest
    def issue(kind, doi, candidate, message):
        return {'kind': kind, 'doi': doi, 'details': {'candidate_id': candidate}, 'message': message}
    issues = [issue('unit_repair_needs_review', '10.1/a', 'one', 'old warning'),
              issue('unit_repaired', '10.1/a', 'one', 'repaired'),
              issue('unit_repair_needs_review', '10.1/a', 'two', 'other candidate'),
              issue('unit_repair_needs_review', '10.1/b', 'one', 'other paper'),
              issue('unit_repaired', '10.1/a', 'three', 'repaired earlier'),
              issue('unit_repair_needs_review', '10.1/a', 'three', 'later warning')]
    digest, counts, _ = build_digest(issues)
    assert 'old warning' not in digest
    assert all(message in digest for message in ('other candidate', 'other paper', 'later warning'))
    assert '1 repaired later for the matching candidate; 3 unresolved' in digest
    assert counts['unit_repair_needs_review'] == 4  # the audit still counts every event


def test_unresolved_measurement_is_flagged_in_kg(densities):
    from libs.kg.builder import build_paper_graph
    from libs.kg.ontology import ALIME
    from rdflib import Literal
    data = output(measurement())
    run(data, corpus('E1 has an unreported conductivity unit.'), densities)
    graph = build_paper_graph(data)
    nodes = list(graph.subjects(ALIME.unitRepairStatus, Literal('unresolved')))
    assert any(graph.value(node, ALIME.reviewStatus) == Literal('flagged') for node in nodes)


def test_measurement_comparison_flag_prevents_this_work_prose_repair(densities):
    data = output(measurement(is_this_work=False))
    report = run(data, corpus('E1 has ionic conductivity of 1.2 mS/cm.'), densities)
    assert report['counts'] == {'unresolved': 1}


def test_explicit_solvent_blend_percentage_basis(densities):
    row = {'label': 'E1', 'electrolyte': {'solvents': [
        {'name': 'EC', 'amount': 50, 'unit': '%', 'SMILES': 'O=C1OCCO1'},
        {'name': 'DMC', 'amount': 50, 'unit': '%', 'SMILES': 'COC(=O)OC'}]}}
    report = run(output(row), corpus('E1 contains 50 wt% EC of the solvent blend. E1 contains 50 wt% DMC of the solvent blend.'), densities)
    assert report['counts'] == {'repaired': 2}
    assert sum(s['mol_fraction'] for s in row['electrolyte']['solvents']) == pytest.approx(1)


def test_molality_with_explicit_solution_denominator_abstains(densities):
    report = run(output(recipe()), corpus('E1 contains 1 mol kg-1 LiFSI per kilogram of solution.'), densities)
    assert not report['counts'].get('repaired')


def test_table_header_temperature_must_match(densities):
    row = measurement(conditions={'temperature': {'value': 25, 'unit': '°C', 'source': 'paper'}})
    data = {'doi': '10.1/test', 'table_extraction': [{'source': {'kind': 'table', 'number': '1'}, 'rows': [row]}]}
    evidence = EvidenceCorpus(tables=[{'source': 'document', 'number': '1', 'sha256': 'fixture', 'location': 'table:1',
        'rows': [['Sample', 'ionic conductivity (mS/cm) at 50 °C'], ['E1', '1.2']]}])
    assert run(data, evidence, densities)['counts'] == {'unresolved': 1}
    evidence.tables[0]['rows'][0][1] = 'ionic conductivity (mS/cm) at 25 °C'
    assert run(data, evidence, densities)['counts'] == {'repaired': 1}


def test_caption_files_participate_in_source_change_check(tmp_path):
    path = tmp_path / 'captions.json'
    path.write_text(json.dumps({'Figure1': 'E1 has ionic conductivity of 1.2 mS/cm.'}))
    paper = PaperCorpus('10.1/test', paper_dir=tmp_path)
    paper._load_captions()
    evidence = EvidenceCorpus.from_paper(paper)
    assert evidence.unchanged() and evidence.passages[0]['location'] == 'caption:0'
    path.write_text('{}')
    assert not evidence.unchanged()


def test_mismatched_source_document_checksum_rejects_evidence(tmp_path, densities):
    path = tmp_path / 'source.xml'
    path.write_text('<article>E1 has ionic conductivity of 1.2 mS/cm.</article>')
    data = output(measurement())
    data['source_document'] = {'path': str(path), 'sha256': 'stale'}
    report = repair_extracted_units(data, content_path=path, repair_mode='rules', densities=densities)
    assert report['counts'] == {'unresolved': 1}
    assert 'checksum mismatch' in report['source_diagnostics'][0]


def test_rollback_preserves_solver_options_and_unrelated_recipes(densities):
    row = recipe()
    data = output(row)
    annotate_molar_composition(data, densities=densities, density_model='major_solvent')
    before = deepcopy(row['molar_composition'])
    unrelated = recipe('M')
    unrelated['label'] = 'E2'
    unrelated['molar_composition'] = {'status': 'untouched'}
    data['text_measurements']['rows'].append(unrelated)
    run(data, corpus('E1 contains 1 m LiFSI in DME.'), densities)
    assert row['electrolyte']['salts'][0]['unit_repair']['conversion_options']['density_model'] == 'major_solvent'
    rollback(data, densities=densities)
    assert row['molar_composition'] == before
    assert unrelated['molar_composition'] == {'status': 'untouched'}
