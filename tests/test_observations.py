"""Unified analysis across evidence sources; all fixtures are offline."""

from copy import deepcopy
import csv
import json

import pytest
from libs.figure.vlm_digitizer import normalize_vlm_result
from libs.kg import (
    build_corpus, build_paper_graph, observation_rows, query,
    schema_summary, write_observations, write_paper_graph,
)
from libs.kg.corpus import CANNED_QUERIES, apply_reviews, load_corpus, open_corpus
from libs.kg.observations import refresh_observations
from libs.records import normalize_records


DOI = "10.1000/observations"
RECIPE = {"battery_chemistry": ["lithium-metal"],
          "cell_components": {"anode": "Li foil", "cathode": "NCM811"},
          "electrolyte": {"solvents": [{"name": "DME", "amount": 1, "unit": "v:v"}],
                          "salts": [{"name": "LiFSI", "concentration": 1, "unit": "M"}]}}


def figure(prop="ionic_conductivity", unit="mS/cm", xq="temperature", xunit="°C", points=None):
    return normalize_vlm_result({
        "shared": {**deepcopy(RECIPE), "conditions": {"temperature": "25 °C"}},
        "panels": {"a": {"property_fom": [prop], "y_unit": unit, "x_quantity": xq, "x_unit": xunit}},
        "series": [{"label": "sample A", "panel": "a", "data_points": points or [{"x": 20, "y": 1}, {"x": 40, "y": 2}]}],
    })


def records(kind="table", value=1, unit="mS/cm", prop="ionic_conductivity", **measurement):
    row = {**deepcopy(RECIPE), "label": "sample A", "row_index": 2,
           "conditions": {"temperature": "25 °C"},
           "measurements": [{"property_fom": prop, "value": value, "unit": unit,
                             "value_as_stated": str(value), **measurement}]}
    return normalize_records({"rows": [row]}, {"kind": kind, "number": "1" if kind == "table" else None,
                                               "label": "Table 1" if kind == "table" else "Text", "page": 3},
                             method=f"{kind}-llm", model="fixture")


def document(**changes):
    doc = {"doi": DOI, "provider": "test", "publication_date": "2025-01-01",
           "graph_digitization": {"Figure1": figure()}, "text_extraction": [],
           "table_extraction": [records()], "text_measurements": records("text", unit="S/cm", value=0.001)}
    doc.update(changes)
    return doc


def si(doc, asset="si-1"):
    return {**deepcopy(doc), "source_document": {"parent_doi": DOI, "asset_id": asset,
            "role": "supplementary_information", "sha256": "abc123", "path": "/attachments/si.pdf"}}


def test_all_sources_and_si_are_one_view_with_stable_evidence_ids():
    main = document(supplementary_extraction=[si(document())])
    original = deepcopy(main)
    graph = build_paper_graph(main)
    rows = observation_rows(graph)
    assert main == original  # projection never mutates the extraction
    assert len(rows) == 8  # two curve points + table + text in each document
    assert {r["source"]["kind"] for r in rows} == {"figure", "table", "text"}
    assert {r["source"]["document_role"] for r in rows} == {"manuscript", "supplementary_information"}
    assert {r["doi"] for r in rows} == {DOI}
    assert len({r["observation_id"] for r in rows}) == 8
    assert {r["observation_id"] for r in rows} == {r["observation_id"] for r in observation_rows(build_paper_graph(main))}
    assert all(r["experiment_id"] is None for r in rows)
    assert all(r["identity_status"] == "extracted_description" for r in rows)
    for row in rows:
        assert row["source"]["result_id"] and row["source"]["locator"]["json_pointer"].startswith("/")
        if row["source"]["document_role"] == "supplementary_information":
            assert row["source"]["sha256"] == "abc123"
            assert row["source"]["file"] == "/attachments/si.pdf"
    scalar = next(r for r in rows if r["source"]["kind"] == "table")
    assert scalar["canonical_value"] == 0.001 and scalar["canonical_unit"] == "S/cm"
    assert scalar["source"]["locator"]["page"] == 3
    assert scalar["sample"]["electrolyte"]["salts"][0]["amount"]["value"] == 1


def test_temperature_axis_overrides_constant_conditions():
    rows = observation_rows(build_paper_graph(document(table_extraction=[], text_measurements=None)))
    assert [r["conditions"]["temperature"]["value"] for r in rows] == [20, 40]
    assert all(r["conditions"]["temperature"]["source"] == "digitized_axis" for r in rows)
    assert [r["x"] for r in rows] == [20, 40]


def test_inverse_temperature_axis_is_not_reported_as_literal_temperature():
    f = figure(xunit="1000/K")
    rows = observation_rows(build_paper_graph(document(graph_digitization={"Figure1": f})))
    points = [r for r in rows if r["source"]["kind"] == "figure"]
    assert all("temperature" not in r["conditions"] for r in points)
    assert all(r["review_status"] == "flagged" for r in points)


def test_curve_summaries_have_explicit_baseline_units_and_interval():
    f = figure("discharge_capacity", "mAh/g", "cycle_number", None, [{"x": 1, "y": 200}, {"x": 100, "y": 160}])
    rows = observation_rows(build_paper_graph(document(graph_digitization={"Figure1": f}, table_extraction=[], text_measurements=None)))
    assert len(rows) == 3
    derived = next(r for r in rows if r["observation_kind"] == "derived_summary")
    assert derived["property_fom"] == "capacity_retention"
    assert derived["value"] == 80 and derived["canonical_unit"] == "%"
    assert derived["derivation"]["initial_y"] == 200
    assert derived["derivation"]["x_start"] == 1 and derived["derivation"]["x_end"] == 100
    assert derived["comparison_key"] is None
    # Already-normalized retention must retain its reported baseline.
    f["series"][0]["property_fom"] = ["capacity_retention"]
    f["panels"]["a"].update(property_fom=["capacity_retention"], y_unit="%")
    rows = observation_rows(build_paper_graph(document(graph_digitization={"Figure1": f}, table_extraction=[], text_measurements=None)))
    assert all(r["observation_kind"] != "derived_summary" for r in rows)


def test_mean_is_unweighted_and_missing_units_stay_unknown():
    f = figure("coulombic_efficiency", None, "cycle_number", None, [{"x": 1, "y": 90}, {"x": 100, "y": 100}])
    rows = observation_rows(build_paper_graph(document(graph_digitization={"Figure1": f}, table_extraction=[], text_measurements=None)))
    summary = next(r for r in rows if r["observation_kind"] == "derived_summary")
    assert summary["value"] == 95 and "not time-weighted" in summary["derivation"]["formula"]
    assert all(r["canonical_value"] is None for r in rows)
    assert all(r["unit"] is None for r in rows)


def test_candidates_preserve_equal_and_conflicting_evidence_without_merging():
    doc = document(graph_digitization={}, supplementary_extraction=[si(document(graph_digitization={}, text_measurements=None,
                   table_extraction=[records(value=2)]))])
    rows = observation_rows(build_paper_graph(doc))
    assert len(rows) == 3
    main = [r for r in rows if r["source"]["document_role"] == "manuscript"]
    assert all(len(r["possible_duplicates"]) == 1 for r in main)
    assert all(len(r["possible_conflicts"]) == 1 for r in main)
    supplement = next(r for r in rows if r["source"]["document_role"] != "manuscript")
    assert len(supplement["possible_conflicts"]) == 2
    assert len({r["comparison_key"] for r in rows}) == 1


def rate_test(*rates):
    """One figure with a series per entry of ``rates``, equal but for rates and values."""
    entry = figure("discharge_capacity", "mAh/g", "cycle_number", None, [{"x": 1, "y": 180}, {"x": 2, "y": 170}])
    series = entry["series"][0]
    entry["series"] = [deepcopy(series) for _ in rates]
    for i, (item, values) in enumerate(zip(entry["series"], rates)):
        item["conditions"] = {"C_rate": {"value": values, "unit": "C"}}
        item["data_points"] = [{"x": 1, "y": 180 - i}, {"x": 2, "y": 170 - i}]
    return document(graph_digitization={"Figure1": entry}, table_extraction=[], text_measurements=None)


def points_of(doc):
    return [r for r in observation_rows(build_paper_graph(doc)) if r["observation_kind"] != "derived_summary"]


def test_every_tested_rate_is_exported_in_ascending_order():
    rows = points_of(rate_test([6.0, 0.5, 10.0, 2.0, 4.0]))
    assert len(rows) == 2
    assert all(r["conditions"]["C_rate"] == {"value": [0.5, 2, 4, 6, 10], "unit": "C"} for r in rows)


def test_a_single_rate_and_a_range_keep_their_form():
    assert points_of(rate_test(0.5))[0]["conditions"]["C_rate"] == {"value": 0.5, "unit": "C"}
    assert points_of(rate_test([5.0, 1.0]))[0]["conditions"]["C_rate"] == {"min": 1, "max": 5, "unit": "C"}


def test_rate_tests_are_compared_on_all_their_rates():
    same = points_of(rate_test([1.0, 2.0, 3.0, 4.0], [4.0, 3.0, 2.0, 1.0]))
    assert [len(r["possible_conflicts"]) for r in same] == [1] * 4
    # One rate in common is not the same test.
    other = points_of(rate_test([1.0, 2.0, 3.0, 4.0], [1.0, 5.0, 6.0, 7.0]))
    assert not any(r["possible_conflicts"] + r["possible_duplicates"] for r in other)


def test_different_context_or_paper_does_not_create_candidate_links():
    a = document(graph_digitization={})
    b = deepcopy(a)
    b["doi"] = "10.1000/another"
    b["text_measurements"]["rows"][0]["measurements"][0]["conditions"]["temperature"] = {"value": 50, "unit": "°C"}
    graph = build_paper_graph(a) + build_paper_graph(b)
    refresh_observations(graph)
    for row in observation_rows(graph):
        for other in row["possible_duplicates"] + row["possible_conflicts"]:
            match = next(r for r in observation_rows(graph) if r["observation_id"] == other)
            assert match["doi"] == row["doi"]
            assert match["conditions"] == row["conditions"]


def test_reviews_propagate_from_source_with_explicit_observation_overrides():
    graph = build_paper_graph(document(graph_digitization={}))
    row = observation_rows(graph)[0]
    apply_reviews(graph, {row["source"]["result_id"]: {"status": "rejected"}})
    refresh_observations(graph)
    assert next(r for r in observation_rows(graph) if r["observation_id"] == row["observation_id"])["review_status"] == "rejected"
    assert len(observation_rows(graph, usable_only=True)) == 1
    apply_reviews(graph, {row["observation_id"]: {"status": "accepted"}})
    refresh_observations(graph)
    assert len(observation_rows(graph, usable_only=True)) == 2


def test_categorical_figures_are_not_duplicated_as_curve_points():
    f = normalize_vlm_result({"shared": RECIPE,
        "panels": {"a": {"property_fom": ["ionic_conductivity"], "y_unit": "mS/cm", "x_quantity": "category"}},
        "series": [{"label": "A", "panel": "a", "data_points": [{"x_category": "A", "y": 1}]}]})
    rows = observation_rows(build_paper_graph(document(graph_digitization={"Figure1": f}, table_extraction=[], text_measurements=None)))
    assert len(rows) == 1 and rows[0]["observation_kind"] == "digitized_point"
    assert rows[0]["x_category"] == "A"
    f["series"][0]["property_fom"] = ["other"]
    rows = observation_rows(build_paper_graph(document(graph_digitization={"Figure1": f}, table_extraction=[], text_measurements=None)))
    assert len(rows) == 1 and rows[0]["property_fom"] == "other"
    assert rows[0]["x_category"] == "A" and rows[0]["review_status"] == "flagged"


def test_right_axis_and_ambiguous_curve_properties_are_handled_conservatively():
    f = figure(xq="cycle_number", xunit=None)
    f["panels"]["a"].update(y_unit="mAh/g", y2_unit="mS/cm")
    f["series"][0]["y_axis"] = "right"
    rows = observation_rows(build_paper_graph(document(graph_digitization={"Figure1": f}, table_extraction=[], text_measurements=None)))
    assert all(r["unit"] == "mS/cm" for r in rows)
    f["series"][0]["property_fom"] = ["ionic_conductivity", "viscosity"]
    rows = observation_rows(build_paper_graph(document(graph_digitization={"Figure1": f}, table_extraction=[], text_measurements=None)))
    assert all(r["property_fom"] == "other" and r["canonical_value"] is None and r["review_status"] == "flagged" for r in rows)


def test_unknown_subject_and_nonfinite_points_do_not_invent_data():
    f = figure()
    f["series"][0]["data_points"] = [{"x": 0, "y": float("nan")}, {"x": 20, "y": 1}]
    rows = observation_rows(build_paper_graph(document(graph_digitization={"Figure1": f}, table_extraction=[], text_measurements=None)))
    assert len(rows) == 1 and rows[0]["source"]["locator"]["point_index"] == 1
    json.dumps(rows, allow_nan=False)


def test_exports_and_corpus_rebuild_are_reproducible(tmp_path):
    folder = tmp_path / "test_LMB_image" / DOI.replace("/", "_")
    folder.mkdir(parents=True)
    doc = document(supplementary_extraction=[si(document())])
    (folder / "extracted_data.json").write_text(json.dumps(doc))
    write_paper_graph(doc, folder)
    per_paper = (folder / "observations.jsonl").read_text()
    write_paper_graph(doc, folder)
    assert (folder / "observations.jsonl").read_text() == per_paper
    summary = build_corpus(tmp_path, tmp_path / "data" / "kg.ttl", reviews={},
                           snapshot=True, snapshot_dir=tmp_path / "snapshots")
    assert summary["observations"] == 8
    assert len((tmp_path / "data" / "kg_observations.jsonl").read_text().splitlines()) == 8
    graph = load_corpus(root=tmp_path)
    frozen = open_corpus(tmp_path / "snapshots" / summary["snapshot"] / "alime_kg.ttl.gz")
    assert observation_rows(frozen) == observation_rows(graph)
    rows = query(graph, CANNED_QUERIES["observation_coverage"])
    assert sum(int(r["count"]) for r in rows) == 8
    assert len(query(graph, CANNED_QUERIES["observations"])) == 8
    out = tmp_path / "rows.csv"
    write_observations(graph, out)
    with out.open() as handle:
        exported = list(csv.DictReader(handle))
    assert len(exported) == 8 and json.loads(exported[0]["source"])["locator"]
    empty = tmp_path / "empty.csv"
    write_observations(build_paper_graph({"doi": DOI}), empty)
    assert empty.read_text().startswith("schema_version,observation_id,")
    with pytest.raises(ValueError, match=".jsonl or .csv"):
        write_observations(graph, tmp_path / "bad.txt")


def test_qa_schema_teaches_source_coverage_and_distinguishes_experiments():
    text = schema_summary()
    assert "UNIFIED OBSERVATION VIEW" in text
    assert "Never count observations as experiments" in text
    assert "possibleConflictWith" in text and "sourceLocator" in text


def test_qa_executes_a_cross_source_observation_query():
    from libs.kg import ask, build_ontology_graph

    class Model:
        def predict(self, prompt):
            assert "conductivity across manuscript and SI" in prompt
            assert "UNIFIED OBSERVATION VIEW" in prompt
            return "```sparql\n" + CANNED_QUERIES["observations"] + "\n```"

    graph = build_ontology_graph() + build_paper_graph(document(supplementary_extraction=[si(document())]))
    answer = ask("conductivity across manuscript and SI", graph, llm=Model())
    assert answer["error"] is None and answer["attempts"] == 1
    assert len(answer["rows"]) == 8
    assert {str(r["source"]) for r in answer["rows"]} == {"figure", "table", "text"}
    assert all(r["document"] and r["locator"] for r in answer["rows"])


def test_observation_shapes(tmp_path):
    pytest.importorskip("pyshacl")
    from libs.kg import build_ontology_graph, validate_graph
    graph = build_ontology_graph() + build_paper_graph(document(supplementary_extraction=[si(document())]))
    result = validate_graph(graph)
    assert result["conforms"], result["results"]


def test_cli_export_from_saved_graph(tmp_path, monkeypatch, capsys):
    from build_knowledge_graph import main
    graph = build_paper_graph(document())
    corpus = tmp_path / "kg.ttl"
    graph.serialize(destination=corpus, format="turtle")
    monkeypatch.delenv("A_LIME_KG_STORE", raising=False)
    out = tmp_path / "observations.jsonl"
    assert main(["--corpus", str(corpus), "--export", "observations", "--out", str(out)]) == 0
    assert "Observations: 4" in capsys.readouterr().out
    assert len(out.read_text().splitlines()) == 4


def test_retired_property_concepts_still_appear_in_observation_queries():
    from libs.kg import build_ontology_graph
    f = figure("voltage", "V", "time", "h")
    graph = build_ontology_graph() + build_paper_graph(document(graph_digitization={"Figure1": f}, table_extraction=[], text_measurements=None))
    assert len(query(graph, CANNED_QUERIES["observations"])) == 2
