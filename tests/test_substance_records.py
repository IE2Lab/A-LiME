"""Pure compounds remain distinct from cell recipes, from PDF detection to RDF."""
from copy import deepcopy
import io

from PIL import Image
import pymupdf
import pytest
from rdflib.namespace import RDF, RDFS, SKOS

from libs.kg import build_paper_graph
from libs.kg.ontology import ALIME, build_ontology_graph
from libs.records import normalize_records
from libs.records.finalize import finalize_extracted
from libs.records.subjects import valid_cas
from libs.table.extract import tables_from_pdf


def substance(cas='75-09-2', name='Dichloromethane'):
    return {'label': name, 'subject': {'type': 'chemical_substance', 'name': name,
            'cas': cas, 'aliases': ['C1-2Cl'], 'role': 'diluent'},
            'measurements': [
                {'property_fom': 'density', 'value': 1.3, 'unit': 'g/cm3'},
                {'property_fom': 'melting_point', 'value': -97, 'unit': '°C'},
                {'property_fom': 'molecular_weight', 'value': 85, 'unit': None}]}


def normalized(rows=None, **extra):
    return normalize_records({'rows': rows or [substance()], **extra},
                             {'kind': 'table', 'number': '1', 'page': 2}, 'table-vlm')


def test_substance_never_inherits_recipe_or_default_temperature():
    raw = substance()
    raw['electrolyte'] = {'solvents': [{'name': 'TEP'}]}
    result = normalized([raw], shared={'battery_chemistry': ['lithium-metal'],
        'cell_components': {'anode': 'Li'}, 'electrolyte': {'salts': [{'name': 'LiFSI'}]}})
    row = result['rows'][0]
    assert row['subject']['cas'] == '75-09-2'
    assert row['battery_chemistry'] == []
    assert all(not v for v in row['cell_components'].values())
    assert all(not v for v in row['electrolyte'].values())
    assert row['is_this_work'] is None
    assert all(m['conditions']['temperature'] is None for m in row['measurements'])
    assert row['measurements'][2]['unit'] is None
    before = deepcopy(row)
    finalize_extracted({'table_extraction': [result]}, {'cell_format': {'value': 'coin', 'source': 'paper_text'}})
    assert row == before


def test_explicit_conditions_and_provenance_survive():
    raw = substance()
    raw['conditions'] = {'temperature': {'value': 20, 'unit': '°C'}}
    raw['measurements'][1].update(conditions={'pressure': {'value': 100, 'unit': 'kPa'}},
        method='DSC', value_origin='supplier', origin_evidence='Supplier X', unit_source='reported')
    row = normalized([raw])['rows'][0]
    m = row['measurements'][1]
    assert m['conditions']['temperature']['value'] == 20
    assert m['conditions']['pressure'] == {'value': 100.0, 'unit': 'kPa'}
    assert m['method'] == 'DSC'
    assert m['origin_evidence'] == 'Supplier X'


def test_cas_is_an_identifier_and_invalid_checksum_is_retained_for_review():
    assert valid_cas('75-09-2')
    assert not valid_cas('75-09-3')
    row = normalized([substance(cas='75-09-3')])['rows'][0]
    assert row['subject']['cas'] is None
    assert row['subject']['cas_as_stated'] == '75-09-3'
    assert len(row['measurements']) == 3
    again = normalized([row])['rows'][0]
    assert again['subject']['cas_as_stated'] == '75-09-3'
    assert row['measurements'][0]['warnings']


def test_missing_transition_temperature_unit_is_not_assumed_celsius():
    raw = substance()
    raw['measurements'][1]['unit'] = None
    measurement = normalized([raw])['rows'][0]['measurements'][1]
    assert measurement['canonical_unit'] is None
    assert measurement['canonical_value'] is None


def test_chemical_measurements_have_no_dummy_cell_even_with_rdfs_inference():
    result = normalized([substance(), substance('107-06-2', '1,2-Dichloroethane')])
    g = build_paper_graph({'doi': '10.test/substances', 'table_extraction': [result]})
    assert len(set(g.subjects(RDF.type, ALIME.Chemical))) == 2
    assert len(set(g.subjects(RDF.type, ALIME.Measurement))) == 6
    assert not list(g.subjects(RDF.type, ALIME.Cell))
    assert (ALIME.hasMeasurement, RDFS.domain, ALIME.Cell) not in build_ontology_graph()
    for m in g.subjects(RDF.type, ALIME.Measurement):
        subject = g.value(m, ALIME.measurementSubject)
        assert (subject, RDF.type, ALIME.Chemical) in g
        assert not list(g.objects(m, ALIME.underProtocol))
        assert not list(g.objects(m, ALIME.isThisWork))
    assert len(list(g.triples((None, ALIME.casNumber, None)))) == 2
    assert list(g.triples((None, SKOS.altLabel, None)))


def test_formulation_measurement_has_electrolyte_subject_without_cell():
    raw = {'label': 'A', 'subject': {'type': 'electrolyte_formulation', 'name': 'A'},
           'electrolyte': {'solvents': [{'name': 'EC'}, {'name': 'DMC'}]},
           'measurements': [{'property_fom': 'ionic_conductivity', 'value': 1, 'unit': 'mS/cm'}]}
    g = build_paper_graph({'doi': '10.test/formulation', 'table_extraction': [normalized([raw])]})
    assert not list(g.subjects(RDF.type, ALIME.Cell))
    assert not list(g.triples((None, ALIME.hasElectrolyte, None)))
    m = next(g.subjects(RDF.type, ALIME.Measurement))
    assert (g.value(m, ALIME.measurementSubject), RDF.type, ALIME.Electrolyte) in g


def test_legacy_cell_schema_remains_compatible():
    raw = {'label': 'cell A', 'cell_components': {'anode': 'Li'},
           'measurements': [{'property_fom': 'ionic_conductivity', 'value': 1, 'unit': 'mS/cm'}]}
    row = normalized([raw])['rows'][0]
    assert row['subject']['type'] == 'cell'
    assert row['measurements'][0]['conditions']['temperature']['source'] == 'default'


@pytest.mark.parametrize('raster', [True, False])
def test_pdf_table_body_and_footnote_are_captured_without_next_figure(tmp_path, raster):
    doc = pymupdf.open()
    p = doc.new_page(width=600, height=800)
    p.insert_text((50, 70), 'Supplementary Table 1. Properties of diluents', fontsize=12)
    if raster:
        data = io.BytesIO()
        Image.new('RGB', (500, 200), 'white').save(data, format='PNG')
        p.insert_image(pymupdf.Rect(50, 80, 550, 280), stream=data.getvalue())
    else:
        for y in range(95, 281, 20):
            p.insert_text((50, y), 'Dichloromethane       1.3       -97       40', fontsize=10)
    p.insert_text((50, 300), 'Note: Density as reported.', fontsize=9)
    p.insert_text((50, 325), 'Supplementary Figure 2. Unrelated image', fontsize=12)
    p.insert_text((50, 345), 'Not part of Table 1', fontsize=12)
    pdf = tmp_path / 'paper.pdf'
    doc.save(pdf)
    doc.close()
    tables = tables_from_pdf(pdf, tmp_path / 'tables', dpi=72)
    assert len(tables) == 1
    assert tables[0].label == 'Supplementary Table 1'
    assert tables[0].footnotes == 'Note: Density as reported.'
    with Image.open(tables[0].image_path) as im:
        assert 240 <= im.height < 270
