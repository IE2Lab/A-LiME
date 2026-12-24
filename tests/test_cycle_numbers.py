"""Cycle counts stored as numbers, and sample codes resolved through a composition table."""

from copy import deepcopy

import pytest

from libs.figure import vlm_digitizer as V
from libs.formulations import apply_formulations, table_definitions
from libs.kg.builder import build_paper_graph
from libs.kg.ontology import ALIME
from libs.records.cycles import annotate_cycle_numbers, measurement_cycle_number, parse_cycle_number
from libs.SMILES.local_lookup import lookup_local_smiles


@pytest.mark.parametrize("text, ordinal, expected", [
    ("retention after 500 cycles", False, 500),
    ("85% after 1,000 cycles", False, 1000),
    ("80% at the 300th cycle", False, 300),
    ("78.9% 200th", True, 200),
    ("78.9% 200th", False, None),
    ("from 100 to 500 cycles", False, None),
    ("the 5th and 500th cycles", False, None),
    ("cycled at 25 °C", False, None),
    ("70.8%", True, None),
])
def test_parse_cycle_number(text, ordinal, expected):
    assert parse_cycle_number(text, ordinal=ordinal) == expected


def test_the_sentence_gives_its_count_to_the_retention_only():
    sentence = "The capacity is 129.9 mAh g-1 with 70.8% retention after 500 cycles."
    assert measurement_cycle_number({"property_fom": "capacity_retention"}, sentence) == 500
    assert measurement_cycle_number({"property_fom": "specific_capacity"}, sentence) is None
    assert measurement_cycle_number({"property_fom": "capacity_retention", "cycle_number": 490.0}, sentence) == 490


def _retention_figure():
    figure = V.normalize_vlm_result({
        "panels": {"a": {"x_label": "Cycle Numbers", "y_label": "Capacity / Ah", "y_unit": "Ah",
                         "property_fom": ["capacity"], "x_quantity": "cycle_number"}},
        "series": [{"label": "E1", "panel": "a", "data_points": [{"x": 1, "y": 0.9}, {"x": 500, "y": 0.5}]}],
        "annotated_values": [
            {"label": "E1", "panel": "a", "property_fom": "capacity_retention", "unit": "%",
             "property_as_stated": text, "value": value, "value_as_stated": f"{value}%"}
            for value, text in ((78.9, "78.9% 200th"), (70.8, "70.8% 500th"))]})
    figure.update(method="vlm", model="m", source="Figure5.png")
    return figure


def test_printed_retentions_carry_their_cycle_into_the_graph():
    figure = _retention_figure()
    points = [s["data_points"][0] for s in figure["series"] if s.get("annotation")]
    assert [(p["y"], p["cycle_number"]) for p in points] == [(78.9, 200), (70.8, 500)]
    old = deepcopy(figure)
    for series in old["series"]:
        for point in series["data_points"]:
            point.pop("cycle_number", None)
    extracted = {"doi": "10.1/x", "graph_digitization": {"Figure5": old}}
    assert annotate_cycle_numbers(extracted) == 2 and annotate_cycle_numbers(extracted) == 0
    graph = build_paper_graph(extracted)
    assert {float(o) for o in graph.objects(None, ALIME.cycleNumber)} == {200.0, 500.0}
    # Two cycles of one cell are two results, not a contradiction.
    assert not list(graph.subject_objects(ALIME.possibleConflictWith))


def _recipe(molar, fec=None, salt="NaPF6"):
    return {"salts": [{"name": salt, "concentration": molar, "unit": "M"}] if salt else [],
            "solvents": [{"name": "TMP", "amount": 2.0, "unit": "v:v"}, {"name": "F-EPE", "amount": 1.0, "unit": "v:v"}],
            "additives": [{"name": "FEC", "amount": fec, "unit": "wt%"}] if fec else [], "fillers": []}


def _paper(*records, rows=None):
    rows = rows or [("1.5M HT12", _recipe(1.5)), ("1.5M HT12-F", _recipe(1.5, 2.0))]
    return {"doi": "10.1/x", "text_measurements": {"rows": list(records)}, "table_extraction": [{
        "source": {"kind": "table", "label": "Table 1"},
        "rows": [{"label": label, "row_index": i, "electrolyte": recipe,
                  "subject": {"type": "electrolyte_formulation", "name": label}}
                 for i, (label, recipe) in enumerate(rows)]}]}


def _record(label, **electrolyte):
    return {"label": label, "electrolyte": {"salts": [], "solvents": [], "additives": [], "fillers": [], **electrolyte}}


def _names(record):
    return {c: [i["name"] for i in record["electrolyte"][c]] for c in ("salts", "solvents", "additives")}


@pytest.mark.parametrize("label, additives", [
    ("1.5M HT12", []), ("1.5M HT12-F", ["FEC"]), ("NFM half cell with 1.5M HT12 electrolyte", []),
    ("half-cell with 1.5M HT12-F electrolyte at 1C", ["FEC"])])
def test_a_sample_code_takes_its_recipe_from_the_table(label, additives):
    record = _record(label)
    apply_formulations(_paper(record), {})
    assert _names(record) == {"salts": ["NaPF6"], "solvents": ["TMP", "F-EPE"], "additives": additives}
    assert record["electrolyte_resolution"]["match"] == "table_label"
    assert record["electrolyte_resolution"]["evidence"]["location"] == "Table 1"


@pytest.mark.parametrize("label", ["NFM with 1.5M HT12 electrolyte after adding FEC", "11.5M HT12", "1.5M HT12-X"])
def test_a_label_that_only_contains_the_code_is_left_alone(label):
    record = _record(label)
    apply_formulations(_paper(record), {})
    assert not any(_names(record).values()) and "electrolyte_resolution" not in record


def test_another_ingredient_or_paper_is_not_overwritten():
    other = _record("1.5M HT12", solvents=[{"name": "DME", "amount": 1.0, "unit": "v:v"}])
    cited = {**_record("1.5M HT12"), "cited_reference": "[3]", "is_this_work": False}
    apply_formulations(_paper(other, cited), {})
    assert _names(other)["solvents"] == ["DME"] and not any(_names(cited).values())


def test_only_complete_and_unambiguous_rows_define_a_code():
    rows = [("E10", _recipe(1.0)), ("E10", _recipe(2.0)), ("E20", _recipe(1.0, salt=None)), ("E30", _recipe(3.0))]
    definitions, _ = table_definitions(_paper(rows=rows))
    assert [d["label"] for d in definitions] == ["E30"]


def test_f_epe_is_tte():
    assert lookup_local_smiles("F-EPE") == lookup_local_smiles("TTE") is not None
