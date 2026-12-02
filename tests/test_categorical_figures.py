"""Categorical sample identity from VLM response through measurement/RDF export."""

from copy import deepcopy

import pytest
from rdflib.namespace import RDF

from libs.figure import vlm_digitizer as V
from libs.kg import build_paper_graph
from libs.kg.ontology import ALIME, PROP
from libs.records.figures import figure_measurement_records


def comparison():
    labels = [f"LiFSI-TEP/C{i}-2Cl" for i in range(1, 6)]
    recipes = [{"solvents": [{"name": "TEP"}, {"name": f"C{i}-2Cl"}],
                "salts": [{"name": "LiFSI"}]} for i in range(1, 6)]
    raw = {
        "shared": {"battery_chemistry": ["lithium-ion"]},
        "panels": {"main": {"x_quantity": "category", "y_label": "Ionic conductivity",
                            "y_unit": "mS/cm", "y2_label": "Viscosity", "y2_unit": "mPa s",
                            "property_fom": ["ionic_conductivity", "viscosity"]}},
        "series": [],
    }
    for prop, axis, values in (("ionic_conductivity", "left", [2.03, 2.12, 1.85, 1.68, 1.64]),
                               ("viscosity", "right", [8.5, 9.5, 7.5, 8.2, 7.8])):
        raw["series"].append({"label": prop, "panel": "main", "y_axis": axis,
            "property_fom": [prop], "data_points": [
                {"x": label, "x_index": i + 1, "y": value,
                 "sample": {"electrolyte": deepcopy(recipe)}}
                for i, (label, value, recipe) in enumerate(zip(labels, values, recipes))]})
    return raw


def test_five_samples_two_properties_without_a_combined_mixture():
    raw = comparison()
    original = deepcopy(raw)
    result = V.normalize_vlm_result(raw)
    assert raw == original
    assert len(result["series"]) == 10
    for i, series in enumerate(result["series"]):
        category = i % 5 + 1
        assert [s["name"] for s in series["electrolyte"]["solvents"]] == ["TEP", f"C{category}-2Cl"]
        assert all(s["amount"] is None for s in series["electrolyte"]["solvents"])
        assert series["electrolyte"]["salts"][0]["concentration"] is None
        point = series["data_points"][0]
        assert point["x"] == point["x_category"] == f"LiFSI-TEP/C{category}-2Cl"
        assert point["x_index"] == category
        assert point["sample_ref"] == series["sample_ref"]
        assert series["source_series_index"] == i // 5
        assert series["conditions"]["temperature"]["source"] == "default"
        assert series["sample_metadata_status"] == "specified"
    assert [s["sample_ref"] for s in result["series"][:5]] == [s["sample_ref"] for s in result["series"][5:]]
    again = V.normalize_vlm_result(result)
    assert again["series"] == result["series"]


def test_point_conditions_override_defaults_and_complete_recipe_blocks_inheritance():
    raw = comparison()
    raw["shared"]["electrolyte"] = {"additives": [{"name": "VC", "amount": 2, "unit": "wt%"}]}
    raw["shared"]["conditions"] = {"temperature": {"value": 25, "unit": "°C", "source": "default"}}
    raw["series"][0]["data_points"][0]["sample"]["conditions"] = {"temperature": {"value": 40, "unit": "°C"}}
    result = V.normalize_vlm_result(raw)
    first = result["series"][0]
    assert first["conditions"]["temperature"] == {"value": 40.0, "unit": "°C"}
    assert first["electrolyte"]["additives"] == []
    rows = figure_measurement_records(result, {"doi": "10.test/example", "figure": "S8"})["rows"]
    assert len(rows) == 10
    assert rows[0]["measurements"][0]["conditions"]["temperature"] == {"value": 40.0, "unit": "°C"}
    assert rows[1]["measurements"][0]["conditions"]["temperature"]["source"] == "default"
    assert rows[0]["source"]["figure"] == "S8"
    assert rows[5]["measurements"][0]["unit"] == "mPa.s"


@pytest.mark.parametrize("mapping", [False, True])
def test_legacy_indices_do_not_invent_categories_or_assign_a_combined_recipe(mapping):
    raw = comparison()
    raw["series"] = raw["series"][:1]
    series = raw["series"][0]
    series["electrolyte"] = {"solvents": [{"name": "TEP"}] + [{"name": f"C{i}-2Cl"} for i in range(1, 6)]}
    for i, point in enumerate(series["data_points"], 1):
        point.pop("sample")
        point["x"] = i
    if mapping:
        raw["panels"]["main"]["x_categories"] = {str(i): f"C{i}-2Cl" for i in range(1, 6)}
    result = V.normalize_vlm_result(raw)
    for i, sample in enumerate(result["series"], 1):
        assert sample["electrolyte"]["solvents"] == []
        assert sample["sample_metadata_status"] == "unresolved"
        assert sample["unresolved_sample_metadata"]["electrolyte"] == series["electrolyte"]
        assert sample["data_points"][0]["x"] == (f"C{i}-2Cl" if mapping else None)
        assert sample["data_points"][0]["x_index"] == i


def test_graph_keeps_ten_values_five_samples_and_default_provenance_without_numeric_x():
    figure = V.normalize_vlm_result(comparison())
    graph = build_paper_graph({"doi": "10.1000/categories", "graph_digitization": {"Figure8": figure}},
                             include_points=True)
    measurements = list(graph.subjects(RDF.type, ALIME.Measurement))
    assert len(measurements) == 10
    assert len(list(graph.subjects(RDF.type, ALIME.Cell))) == 5
    # The legacy nodes remain intact; the analysis view adds five evidence
    # observations for conductivity without adding another Measurement.
    nodes = set(graph.subjects(ALIME.measuresProperty, PROP.ionic_conductivity))
    observations = set(graph.subjects(RDF.type, ALIME.Observation))
    assert len(nodes - observations) == 11  # panel + 5 series + 5 values
    assert len(nodes & observations) == 5
    assert not list(graph.triples((None, ALIME.x, None)))
    assert not list(graph.triples((None, ALIME.xMin, None)))
    assert len(list(graph.subjects(RDF.type, ALIME.DataPoint))) == 10
    for measurement in measurements:
        protocol = graph.value(measurement, ALIME.underProtocol)
        temperature = graph.value(protocol, ALIME.temperature)
        assert str(graph.value(temperature, ALIME.valueSource)) == "default"
        assert graph.value(measurement, ALIME.fromFigure) is not None
        assert graph.value(measurement, ALIME.fromSeries) is not None
        assert str(graph.value(measurement, ALIME.valueSource)) == "digitized"
        assert str(graph.value(measurement, ALIME.xCategory)).startswith("LiFSI-TEP/")
    # Values remain queryable even when the optional full points are omitted.
    compact = build_paper_graph({"doi": "10.1000/categories", "graph_digitization": {"Figure8": figure}})
    assert len(list(compact.subjects(RDF.type, ALIME.Measurement))) == 10


def test_numeric_curves_keep_numeric_coordinates_and_no_categorical_measurements():
    raw = {"panels": {"main": {"x_quantity": "temperature", "x_unit": "°C",
                                "y_label": "Ionic conductivity", "y_unit": "mS/cm"}},
           "series": [{"label": "electrolyte", "data_points": [{"x": 20, "y": 2}, {"x": 40, "y": 3}]}]}
    result = V.normalize_vlm_result(raw)
    assert result["series"][0]["data_points"] == raw["series"][0]["data_points"]
    assert result["series"][0]["conditions"]["temperature"] is None
    assert figure_measurement_records(result)["rows"] == []


def test_panel_suffix_resolves_category_and_audit_metadata_is_not_a_mixture():
    from libs.unit.annotate import iter_electrolytes
    from libs.structure.backfill import electrolyte_items
    raw = comparison()
    raw["panels"]["other"] = {"x_quantity": "temperature", "y_label": "Conductivity"}
    series = raw["series"][0]
    series.pop("panel")
    series["label"] = "ionic_conductivity (Panel main)"
    # A single-letter suffix is the legacy supported spelling.
    raw["panels"]["a"] = raw["panels"].pop("main")
    series["label"] = "ionic_conductivity (Panel a)"
    raw["series"] = [series]
    series["electrolyte"] = {"solvents": [{"name": "TEP"}, {"name": "C1-2Cl"}, {"name": "C2-2Cl"}]}
    for point in series["data_points"]:
        point.pop("sample")
    result = V.normalize_vlm_result(raw)
    assert len(result["series"]) == 5
    assert all(s["panel"] == "a" and s["sample_metadata_status"] == "unresolved" for s in result["series"])
    assert list(iter_electrolytes(result)) == []
    assert list(electrolyte_items(result)) == []


def test_dual_axis_recovery_keeps_categorical_sample_metadata():
    raw = comparison()
    right = raw["series"].pop()
    result = V.normalize_vlm_result(raw)
    # Recovery uses the legend of its left-axis twin and only supplies points.
    extra = {"series": [{"label": "ionic_conductivity", "panel": "main",
                         "data_points": [{"x": p["x"], "y": p["y"]} for p in right["data_points"]]}]}
    V._merge_right_axis(raw, extra, result, ["main"])
    recovered = V.normalize_vlm_result(raw)
    assert len(recovered["series"]) == 10
    assert recovered["series"][5]["electrolyte"] == recovered["series"][0]["electrolyte"]
    assert recovered["series"][5]["property_fom"] == ["viscosity"]


def test_one_bar_per_series_keeps_its_own_recipe_without_a_category_label():
    """Nat. Commun. 10.1038/s41467-025-65138-8 Fig. 5b: four series, one bar each,
    legend = sample, x read only as positions 1..4. Each bar is one sample."""
    recipes = {"LiPF6-EC/DEC": {"salts": [{"name": "LiPF6", "concentration": 1, "unit": "M"}],
                                "solvents": [{"name": "EC", "amount": 1, "unit": "v:v"},
                                             {"name": "DEC", "amount": 1, "unit": "v:v"}]},
               "LiFSI-TEP": {"salts": [{"name": "LiFSI", "concentration": 1, "unit": "mol:mol"}],
                             "solvents": [{"name": "TEP", "amount": 1.5, "unit": "mol:mol"}]}}
    raw = {"shared": {"battery_chemistry": ["lithium-ion"]},
           "panels": {"b": {"x_quantity": "category", "y_label": "Viscosity", "y_unit": "mPa s",
                            "property_fom": ["viscosity"]}},
           "series": [{"label": label, "panel": "b", "property_fom": ["viscosity"],
                       "electrolyte": deepcopy(recipe), "data_points": [{"x": i, "y": y}]}
                      for i, ((label, recipe), y) in enumerate(zip(recipes.items(), (4.5, 87)), 1)]}
    result = V.normalize_vlm_result(raw)
    assert [s["label"] for s in result["series"]] == list(recipes)
    for sample, (label, recipe) in zip(result["series"], recipes.items()):
        assert [x["name"] for x in sample["electrolyte"]["salts"]] == [x["name"] for x in recipe["salts"]]
        assert [x["name"] for x in sample["electrolyte"]["solvents"]] == [x["name"] for x in recipe["solvents"]]
        assert sample["sample_metadata_status"] == "specified"
        assert "unresolved_sample_metadata" not in sample
        assert any("label is missing" in w for w in sample["sample_warnings"])
        assert sample["data_points"][0]["x"] is None            # no category invented
    assert result["series"][0]["sample_ref"] != result["series"][1]["sample_ref"]

    graph = build_paper_graph({"doi": "10.1/bars", "provider": "test", "graph_digitization": {
        "Figure5": {**raw, "schema_version": 7, "method": "vlm"}}})
    salts = {float(graph.value(m, ALIME.value)): {str(n) for n in graph.objects(
                 graph.value(graph.value(graph.value(m, ALIME.measurementSubject), ALIME.hasElectrolyte),
                             ALIME.hasSalt), ALIME.asStated)}
             for m in graph.subjects(RDF.type, ALIME.Measurement)}
    assert salts == {4.5: {"LiPF6"}, 87.0: {"LiFSI"}}
