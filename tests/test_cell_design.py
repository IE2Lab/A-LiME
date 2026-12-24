"""Cell design, condition defaults, publication dates, reviews and snapshots."""

import gzip
import json

import pytest
from rdflib import Literal, URIRef
from rdflib.namespace import DCTERMS, RDF, XSD

from libs.figure import vlm_digitizer as V
from libs.figure.cell_design import (
    apply_condition_defaults, infer_configuration, normalize_cell_design,
    resolve_cell_design, scan_cell_design,
)
from libs.figure.cell_design import (
    parse_cell_configuration, parse_cell_format, parse_electrolyte_amount, parse_length_um,
    parse_loading, parse_ratio,
)
from libs.kg import build_corpus, load_corpus, query, write_paper_graph
from libs.kg.builder import build_paper_graph
from libs.kg.corpus import apply_reviews, diff_snapshots, list_snapshots, open_corpus
from libs.kg.ontology import ALIME, CELLCONFIG, CELLFORMAT, paper_iri
from libs.monitor.store import Store
from libs.records import normalize_records
from libs.records.finalize import finalize_extracted
from libs.records.paper_meta import crossref_publication_date, normalize_date


def _li(name="Li"):
    return {"name": name, "form": None}


# ── Parsing ────────────────────────────────────────────────────────────────

class TestDesignParsers:
    @pytest.mark.parametrize("raw,expected", [
        ("50 µm", 50.0), ("50 μm", 50.0), ({"value": 0.45, "unit": "mm"}, 450.0),
        ({"value": 20, "unit": "um"}, 20.0), (30, 30.0),
    ])
    def test_thickness_in_micrometres(self, raw, expected):
        assert parse_length_um(raw) == {"value": expected, "unit": "µm"}

    @pytest.mark.parametrize("raw,expected", [
        ("10.5 mg cm−2", {"value": 10.5, "unit": "mg/cm2"}),
        ({"value": 3, "unit": "mAh cm-2"}, {"value": 3.0, "unit": "mAh/cm2"}),
        ({"value": 3, "unit": "mAh/cm²"}, {"value": 3.0, "unit": "mAh/cm2"}),
    ])
    def test_loading(self, raw, expected):
        assert parse_loading(raw) == expected

    def test_loading_in_an_unknown_unit_is_dropped(self):
        assert parse_loading({"value": 3, "unit": "mA/cm2"}) is None

    @pytest.mark.parametrize("raw,expected", [("N/P = 2.5", 2.5), ("2:1", 2.0), (1.2, 1.2),
                                              ({"value": "1.05", "unit": None}, 1.05)])
    def test_np_ratio(self, raw, expected):
        assert parse_ratio(raw) == {"value": expected, "unit": None}

    @pytest.mark.parametrize("raw,expected", [
        ("3 g Ah-1", {"value": 3.0, "unit": "g/Ah"}),
        ({"value": 20, "unit": "μL"}, {"value": 20.0, "unit": "µL"}),
        ("5 µL mAh−1", {"value": 5.0, "unit": "µL/mAh"}),
        ({"value": 0.04, "unit": "mL"}, {"value": 40.0, "unit": "µL"}),
        ("6 µL mg-1", {"value": 6.0, "unit": "µL/mg"}),
    ])
    def test_electrolyte_amount(self, raw, expected):
        assert parse_electrolyte_amount(raw) == expected

    @pytest.mark.parametrize("raw,expected", [
        ("CR2032", "coin"), ("2032-type", "coin"), ("pouch cell", "pouch"),
        ("Swagelok-type cell", "swagelok"), ("18650", "cylindrical"), ("EL-Cell", "split"),
        ("coin", "coin"), ("mystery can", "other"),
    ])
    def test_cell_format(self, raw, expected):
        assert parse_cell_format(raw)["value"] == expected

    def test_cell_format_keeps_the_printed_wording(self):
        assert parse_cell_format("CR2032") == {"value": "coin", "as_stated": "CR2032"}

    @pytest.mark.parametrize("raw,expected", [
        ("Li||Cu", "asymmetric"), ("anode-free", "anode_free"), ("Li|Li symmetric cells", "symmetric"),
        ("full cell", "full"), ("half-cell", "half"),
    ])
    def test_cell_configuration(self, raw, expected):
        assert parse_cell_configuration(raw)["value"] == expected

    def test_normalize_keeps_a_source_marker(self):
        design = normalize_cell_design({"anode_thickness": {"value": 50, "unit": "µm",
                                                            "source": "paper_text"}})
        assert design["anode_thickness"] == {"value": 50.0, "unit": "µm", "source": "paper_text"}
        assert design["n_p_ratio"] is None


@pytest.mark.parametrize("anode,cathode,expected", [
    ("Li", "Li", "symmetric"), ("Li", "Cu", "asymmetric"), ("Cu", "NCM811", "anode_free"),
    ("graphite", "Li", "half"), ("Li", "NCM811", "full"), ("graphite", "LFP", "full"),
    (None, "NCM811", None),
])
def test_configuration_inferred_from_electrodes(anode, cathode, expected):
    components = {"anode": _li(anode) if anode else None, "cathode": _li(cathode)}
    assert infer_configuration(components) == expected


# ── Scanning the experimental section ─────────────────────────────────────

EXPERIMENTAL = (
    "CR2032 coin cells were assembled in an Ar-filled glovebox using 50 μm thick Li foil as the anode. "
    "The NCM811 cathode had a mass loading of 12.3 mg cm−2. The N/P ratio was 2.5 and 40 μL of "
    "electrolyte was added to each cell. The electrolyte was prepared by dissolving 1 M LiFSI in 1 mL DME."
)


class TestScan:
    def test_single_values_become_paper_level_fields(self):
        fields = scan_cell_design(EXPERIMENTAL)["fields"]
        assert fields["cell_format"]["value"] == "coin"
        assert fields["anode_thickness"]["value"] == 50.0
        assert fields["cathode_loading"] == {**fields["cathode_loading"], "value": 12.3, "unit": "mg/cm2"}
        assert fields["n_p_ratio"]["value"] == 2.5
        # the 1 mL the solution was made up in is not the amount per cell
        assert fields["electrolyte_amount"]["value"] == 40.0
        assert "40 μL" in fields["electrolyte_amount"]["evidence"]

    def test_two_different_values_are_ambiguous_and_fill_nothing(self):
        scan = scan_cell_design(EXPERIMENTAL + " Pouch cells were assembled with 3 g Ah−1 electrolyte.")
        assert "cell_format" not in scan["fields"] and set(scan["ambiguous"]["cell_format"]) == {"coin", "pouch"}
        assert "electrolyte_amount" in scan["ambiguous"]

    def test_es_ratio_is_not_a_volume(self):
        fields = scan_cell_design("Cells were assembled with an E/S ratio of 2.9 μL mg−1.")["fields"]
        assert fields["electrolyte_amount"]["unit"] == "µL/mg"

    def test_a_sentence_about_one_figure_is_ignored(self):
        text = "The full cell shows a cathode loading of 9.72 mg cm−2 (Figure 7f)."
        assert scan_cell_design(text) == {"fields": {}, "ambiguous": {}}

    def test_plating_capacity_is_not_a_loading(self):
        text = "Li||Cu cells were tested at 1 mA cm−2 with a capacity of 1 mAh cm−2 in coin cells."
        assert "cathode_loading" not in scan_cell_design(text)["fields"]


class TestResolve:
    def test_paper_values_fill_only_empty_fields_and_are_marked(self):
        scan = scan_cell_design(EXPERIMENTAL)
        design = normalize_cell_design({"anode_thickness": {"value": 20, "unit": "µm"}})
        filled = resolve_cell_design(design, {"anode": _li("Li"), "cathode": _li("NCM811")}, scan)
        assert design["anode_thickness"] == {"value": 20.0, "unit": "µm"}     # stated wins
        assert design["cell_format"]["source"] == "paper_text"
        assert design["cell_configuration"] == {"value": "full", "source": "inferred"}
        assert set(filled) == {"cell_configuration", "cell_format", "cathode_loading",
                               "n_p_ratio", "electrolyte_amount"}

    def test_li_thickness_does_not_describe_a_graphite_anode(self):
        design = normalize_cell_design({})
        resolve_cell_design(design, {"anode": _li("graphite"), "cathode": _li("NCM811")},
                            scan_cell_design(EXPERIMENTAL))
        assert design["anode_thickness"] is None

    def test_symmetric_cells_get_no_cathode_loading_or_np(self):
        design = normalize_cell_design({})
        resolve_cell_design(design, {"anode": _li("Li"), "cathode": _li("Li")},
                            scan_cell_design(EXPERIMENTAL))
        assert design["cathode_loading"] is None and design["n_p_ratio"] is None
        assert design["anode_thickness"]["value"] == 50.0


def test_each_cell_format_keeps_its_own_electrolyte_amount():
    """10.1016/j.elecom.2019.106635: 250 uL per coin cell, 7.5 g per pouch cell."""
    text = ("The half-cells (R2016) were assembled in a glove box by adding 250 uL electrolyte. "
            "1 Ah NFM/HC pouch cells were assembled with NFM cathode. After drying under vacuum at "
            "80 °C for 48 h, the pouch cells were activated with 7.5 g electrolyte.")
    scan = scan_cell_design(text)
    assert "electrolyte_amount" not in scan["fields"]
    amounts = {}
    for cell_format in ("coin", "pouch", None):
        design = normalize_cell_design({"cell_format": cell_format})
        resolve_cell_design(design, None, scan)
        amounts[cell_format] = design["electrolyte_amount"]
    assert amounts == {"coin": {"value": 250.0, "unit": "µL", "source": "paper_text"},
                       "pouch": {"value": 7.5, "unit": "g", "source": "paper_text"}, None: None}


def test_a_coin_cell_amount_never_fills_a_pouch_cell():
    scan = scan_cell_design("CR2032 coin cells were assembled with 40 µL electrolyte. "
                            "Pouch cells were assembled in a dry room.")
    design = normalize_cell_design({"cell_format": "pouch"})
    resolve_cell_design(design, None, scan)
    assert design["electrolyte_amount"] is None


def test_an_abbreviation_before_a_number_does_not_end_a_sentence():
    fields = scan_cell_design("Coin cells were filled with approx. 20 µL of electrolyte.")["fields"]
    assert fields["electrolyte_amount"]["value"] == 20.0


# ── Temperature default ───────────────────────────────────────────────────

class TestTemperatureDefault:
    def test_unstated_temperature_becomes_25_c_marked_default(self):
        conditions = {"temperature": None}
        assert apply_condition_defaults(conditions, ["discharge_capacity"]) == ["temperature"]
        assert conditions["temperature"] == {"value": 25.0, "unit": "°C", "source": "default"}

    def test_stated_temperature_is_kept(self):
        conditions = {"temperature": {"value": 60.0, "unit": "°C"}}
        assert apply_condition_defaults(conditions, "ionic_conductivity") == []
        assert conditions["temperature"] == {"value": 60.0, "unit": "°C"}

    @pytest.mark.parametrize("fom", ["melting_point", "glass_transition_temperature"])
    def test_not_for_a_property_that_is_a_temperature(self, fom):
        conditions = {"temperature": None}
        assert apply_condition_defaults(conditions, fom) == []
        assert conditions["temperature"] is None

    def test_not_for_a_curve_plotted_against_temperature(self):
        conditions = {"temperature": None}
        assert apply_condition_defaults(conditions, ["ionic_conductivity"], "temperature") == []

    def test_the_default_survives_renormalisation(self):
        conditions = V._normalize_conditions(
            {"temperature": {"value": 25.0, "unit": "°C", "source": "default"}})
        assert conditions["temperature"]["source"] == "default"


def _figure_raw():
    return {
        "shared": {
            "battery_chemistry": ["lithium-metal"],
            "cell_components": {"anode": {"name": "Li foil"}, "cathode": {"name": "NCM811"}},
            "electrolyte": {"solvents": [{"name": "DME"}], "salts": [{"name": "LiFSI", "concentration": 1, "unit": "M"}]},
            "conditions": {"C_rate": 0.5},
            "cell_design": {"cell_format": {"value": "coin", "as_stated": "CR2032"},
                            "n_p_ratio": {"value": 3, "unit": None}},
        },
        "panels": {"a": {"x_label": "Cycle number", "x_unit": "", "y_label": "Capacity",
                         "y_unit": "mAh g-1", "property_fom": ["discharge_capacity"],
                         "x_quantity": "cycle_number"},
                   "b": {"x_label": "Temperature", "x_unit": "°C", "y_label": "σ", "y_unit": "mS/cm",
                         "property_fom": ["ionic_conductivity"], "x_quantity": "temperature"}},
        "series": [
            {"label": "LHCE", "panel": "a",
             "cell_design": {"anode_thickness": {"value": 20, "unit": "µm"}},
             "data_points": [{"x": 1, "y": 200}, {"x": 300, "y": 180}]},
            {"label": "LHCE pouch", "panel": "a", "conditions": {"temperature": "45 °C"},
             "cell_design": {"cell_format": {"value": "pouch", "as_stated": "pouch cell"}},
             "data_points": [{"x": 1, "y": 190}, {"x": 100, "y": 150}]},
            {"label": "σ", "panel": "b", "data_points": [{"x": 25, "y": 1}, {"x": 60, "y": 3}]},
        ],
    }


class TestFigureSchema:
    def test_series_inherit_design_and_get_defaults(self):
        series = V.normalize_vlm_result(_figure_raw())["series"]
        first, pouch, sigma = series
        assert first["cell_design"]["cell_format"] == {"value": "coin", "as_stated": "CR2032"}
        assert first["cell_design"]["anode_thickness"] == {"value": 20.0, "unit": "µm"}
        assert first["cell_design"]["n_p_ratio"]["value"] == 3.0
        assert {"cell_format", "n_p_ratio"} <= set(first["inherited"])
        assert first["cell_design"]["cell_configuration"] == {"value": "full", "source": "inferred"}
        assert first["conditions"]["temperature"] == {"value": 25.0, "unit": "°C", "source": "default"}
        assert pouch["cell_design"]["cell_format"]["value"] == "pouch"
        assert pouch["conditions"]["temperature"] == {"value": 45.0, "unit": "°C"}
        assert sigma["conditions"]["temperature"] is None      # swept, not fixed

    def test_records_get_defaults_per_measurement(self):
        parsed = {"shared": {"conditions": {}}, "rows": [{
            "label": "PEO/LiTFSI",
            "electrolyte": {"solvents": [{"name": "PEO"}], "salts": [{"name": "LiTFSI"}]},
            "measurements": [
                {"property_fom": "ionic_conductivity", "value": 0.0001, "unit": "S/cm"},
                {"property_fom": "melting_point", "value": 60, "unit": "°C"},
                {"property_fom": "ionic_conductivity", "value": 0.001, "unit": "S/cm",
                 "conditions": {"temperature": {"value": 60, "unit": "°C"}}}]}]}
        rows = normalize_records(parsed, {"kind": "table"}, method="t")["rows"]
        temps = [m["conditions"]["temperature"] for m in rows[0]["measurements"]]
        assert temps == [{"value": 25.0, "unit": "°C", "source": "default"}, None,
                         {"value": 60.0, "unit": "°C"}]
        assert "cell_design" in rows[0]


# ── Paper-level completion and the graph ──────────────────────────────────

def _extracted():
    figure = V.normalize_vlm_result(_figure_raw())
    figure.update(method="vlm", model="m", source="Figure2.png")
    return {"doi": "10.1/x", "provider": "test", "title": "T",
            "publication_date": "2024-03-05", "extracted_at": "2026-10-01T00:00:00+00:00",
            "cell_design": scan_cell_design(EXPERIMENTAL),
            "graph_digitization": {"Figure2": figure}}


def test_finalize_fills_from_the_paper_and_is_idempotent():
    data = _extracted()
    filled = finalize_extracted(data)
    first = data["graph_digitization"]["Figure2"]["series"][0]
    assert first["cell_design"]["electrolyte_amount"]["source"] == "paper_text"
    assert first["cell_design"]["anode_thickness"]["value"] == 20.0      # its own value wins
    assert filled["electrolyte_amount"] == 3
    assert not finalize_extracted(data)


def test_finalize_leaves_rows_credited_to_other_papers_alone():
    # A literature-comparison table row describes the cited paper's cell, so
    # this paper's electrolyte amount must not be copied onto it.
    def row(is_this_work):
        return {"label": "Na//graphite", "is_this_work": is_this_work,
                "cited_reference": None if is_this_work else "25",
                "subject": {"type": "cell"},
                "cell_components": {"cathode": {"name": "graphite"}, "anode": {"name": "Na"}},
                "electrolyte": {"salts": [{"name": "NaPF6"}], "solvents": [{"name": "EMC"}]},
                "measurements": [{"property_fom": "specific_capacity", "value": 54, "unit": "mAh/g"}]}
    data = {"cell_design": scan_cell_design(EXPERIMENTAL),
            "table_extraction": [{"rows": [row(True), row(False)]}]}
    finalize_extracted(data)
    own, cited = data["table_extraction"][0]["rows"]
    assert (own.get("cell_design") or {}).get("electrolyte_amount")
    assert not (cited.get("cell_design") or {}).get("electrolyte_amount")


class TestGraph:
    def test_dates_design_value_sources_and_review_status(self):
        g = build_paper_graph(_extracted())
        paper = paper_iri("10.1/x")
        issued = g.value(paper, DCTERMS.issued)
        assert (str(issued), issued.datatype) == ("2024-03-05", XSD.date)
        assert int(g.value(paper, ALIME.publicationYear)) == 2024
        designs = list(g.subjects(RDF.type, ALIME.CellDesign))
        assert len(designs) == 3
        formats = {g.value(d, ALIME.cellFormat) for d in designs}
        assert formats == {CELLFORMAT["coin"], CELLFORMAT["pouch"]}
        assert CELLCONFIG["full"] in set(g.objects(None, ALIME.cellConfiguration))
        sources = {str(o) for o in g.objects(None, ALIME.valueSource)}
        assert {"default", "paper_text"} <= sources
        statuses = {str(o) for o in g.objects(None, ALIME.reviewStatus)}
        assert statuses == {"unreviewed"}

    def test_a_json_without_the_new_fields_still_gets_defaults(self):
        old = _extracted()
        for series in old["graph_digitization"]["Figure2"]["series"]:
            series["conditions"]["temperature"] = None
            series["cell_design"] = None
        g = build_paper_graph(old)
        assert {str(o) for o in g.objects(None, ALIME.valueSource)} >= {"default"}

    def test_an_implausible_curve_is_flagged(self):
        data = _extracted()
        series = data["graph_digitization"]["Figure2"]["series"][0]
        series["data_points"] = [{"x": 1, "y": 200}, {"x": 2, "y": 9000}]
        g = build_paper_graph(data)
        flagged = [s for s in g.subjects(ALIME.reviewStatus, Literal("flagged"))
                   if (s, RDF.type, ALIME.DataSeries) in g]
        assert len(flagged) == 1
        assert any("plausible range" in str(w) for w in g.objects(flagged[0], ALIME.warning))


    def test_a_capacity_that_grows_tenfold_is_flagged(self):
        data = _extracted()
        series = data["graph_digitization"]["Figure2"]["series"][0]
        series["data_points"] = [{"x": 1, "y": 20}, {"x": 500, "y": 200}]
        g = build_paper_graph(data)
        flagged = [s for s in g.subjects(ALIME.reviewStatus, Literal("flagged"))
                   if (s, RDF.type, ALIME.DataSeries) in g]
        assert len(flagged) == 1 and "10x the initial" in str(g.value(flagged[0], ALIME.warning))


# ── Publication dates ─────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    ("2024-03-05", "2024-03-05"), ("2024-3", "2024-03"), (2024, "2024"),
    ([[2024, 3, 5]], "2024-03-05"), ({"date-parts": [[2023, 11]]}, "2023-11"),
    ("2024-02-30", "2024-02"), ("n/a", None), (None, None), ("0099", None),
])
def test_normalize_date(raw, expected):
    assert normalize_date(raw) == expected


def test_crossref_prefers_the_earliest_publication():
    message = {"published-print": {"date-parts": [[2025, 1]]},
               "published": {"date-parts": [[2024, 12, 2]]}}
    assert crossref_publication_date(message) == "2024-12-02"


# ── Store: dates and reviews ──────────────────────────────────────────────

def test_store_keeps_dates_without_registering_the_paper(tmp_path):
    store = Store(tmp_path / "a.db")
    store.set_publication_date("10.1/x", "2024-03-05")
    assert store.get_publication_date("10.1/x") == "2024-03-05"
    assert store.get_paper("10.1/x") is None          # the search flow will not skip it


def test_latest_review_is_in_force_and_history_is_kept(tmp_path):
    store = Store(tmp_path / "a.db")
    store.add_review("10.1/x", "flagged", note="check Fig 2")
    store.add_review("10.1/x", "accepted")
    assert store.current_reviews()["10.1/x"]["status"] == "accepted"
    assert [h["status"] for h in store.review_history("10.1/x")] == ["flagged", "accepted"]
    with pytest.raises(ValueError):
        store.add_review("10.1/x", "maybe")


def test_review_cli_records_a_decision(tmp_path, capsys):
    from libs.monitor.review import main
    assert main(["set", "10.1/x", "rejected", "--note", "a review article"]) == 0
    assert main(["list"]) == 0
    assert "rejected   10.1/x — a review article" in capsys.readouterr().out


# ── Corpus: reviews and snapshots ─────────────────────────────────────────

def _corpus_root(tmp_path):
    for doi in ("10.1/x", "10.1/y"):
        data = _extracted()
        data["doi"] = doi
        paper_dir = tmp_path / "test_LMB_image" / doi.replace("/", "_")
        paper_dir.mkdir(parents=True)
        (paper_dir / "extracted_data.json").write_text(json.dumps(data))
        write_paper_graph(data, paper_dir)
    return tmp_path


def test_reviews_override_the_automatic_status(tmp_path):
    graph = load_corpus(root=_corpus_root(tmp_path))
    series = next(graph.subjects(ALIME.reviewStatus, Literal("unreviewed")))
    applied = apply_reviews(graph, {"10.1/x": {"status": "rejected", "note": "review"},
                                    str(series): {"status": "accepted"},
                                    "10.9/not-here": {"status": "accepted"}})
    assert applied == 2
    assert str(graph.value(paper_iri("10.1/x"), ALIME.reviewStatus)) == "rejected"
    assert {str(o) for o in graph.objects(series, ALIME.reviewStatus)} == {"accepted"}


def test_comparable_cycling_skips_rejected_papers(tmp_path):
    root = _corpus_root(tmp_path)
    build_corpus(root, tmp_path / "kg.ttl", reviews={"10.1/x": {"status": "rejected"}})
    from libs.kg import CANNED_QUERIES
    rows = query(open_corpus(tmp_path / "kg.ttl"), CANNED_QUERIES["comparable_cycling"])
    assert rows and {r["doi"] for r in rows} == {"10.1/y"}
    assert {r["format"] for r in rows} == {"coin", "pouch"}
    assert {r.get("temperatureSource") for r in rows} == {"default", None}


def test_snapshots_freeze_the_corpus_and_diff(tmp_path):
    root = _corpus_root(tmp_path)
    snaps = tmp_path / "snaps"
    first = build_corpus(root, tmp_path / "kg.ttl", reviews={}, snapshot=True, snapshot_dir=snaps)
    manifest = json.loads((snaps / first["snapshot"] / "manifest.json").read_text())
    assert {p["doi"] for p in manifest["papers"]} == {"10.1/x", "10.1/y"}
    assert all(p["publication_date"] == "2024-03-05" and p["json_sha1"] for p in manifest["papers"])

    # a third paper arrives, the snapshot can still be queried as it was
    data = _extracted()
    data.update(doi="10.1/z", publication_date="2019-01-01")
    paper_dir = root / "test_LMB_image" / "10.1_z"
    paper_dir.mkdir()
    (paper_dir / "extracted_data.json").write_text(json.dumps(data))
    write_paper_graph(data, paper_dir)
    from libs.kg.corpus import write_snapshot
    second = write_snapshot(load_corpus(root=root), sorted(root.glob("*_LMB_image/*/knowledge_graph.ttl")),
                            snaps, snapshot_id="later")
    diff = diff_snapshots(first["snapshot"], "later", snaps)
    assert [p["doi"] for p in diff["added"]] == ["10.1/z"]
    assert diff["added"][0]["publication_date"] == "2019-01-01"     # an old paper ingested late
    assert not diff["removed"] and not diff["re_extracted"]
    assert [s["snapshot_id"] for s in list_snapshots(snaps)] == sorted([first["snapshot"], "later"])

    frozen = open_corpus(snaps / first["snapshot"] / "alime_kg.ttl.gz")
    papers = {str(r["doi"]) for r in query(frozen, "SELECT ?doi WHERE { ?p a alime:Paper ; dcterms:identifier ?doi }")}
    assert papers == {"10.1/x", "10.1/y"}
    assert second["papers"][-1]["doi"] == "10.1/z"
    with gzip.open(snaps / "later" / "alime_kg.ttl.gz") as f:
        assert b"CorpusSnapshot" in f.read()


# ── Backfill helpers ──────────────────────────────────────────────────────

def test_backfill_finds_the_source_and_counts_what_it_filled(tmp_path):
    from backfill_extracted_data import count_filled, find_content_file, upgrade_legacy_figures
    (tmp_path / "wiley_LMB_xml").mkdir()
    pdf = tmp_path / "wiley_LMB_xml" / "10.1002-adma.123.pdf"
    pdf.write_bytes(b"%PDF")
    paper_dir = tmp_path / "wiley_LMB_image" / "10.1002_adma.123"
    paper_dir.mkdir(parents=True)
    assert find_content_file(paper_dir, "wiley", root=tmp_path) == pdf

    data = {"graph_digitization": {"Figure1": {
        "metadata": {"cycling_conditions": {"C_rate": "0.5C"}},
        "axes": {"x_label": "Cycle", "y_label": "Capacity", "y_unit": "mAh/g"},
        "series": [{"label": "a", "data_points": [{"x": 1, "y": 100}]}],
        "method": "vlm", "model": "m", "source": "Figure1.png"}}}
    assert upgrade_legacy_figures(data) == 1
    entry = data["graph_digitization"]["Figure1"]
    assert entry["schema_version"] == V.SCHEMA_VERSION and entry["source"] == "Figure1.png"
    assert count_filled(data)["temperature"] == 1


def test_local_paper_keeps_its_pdf_in_its_own_folder(tmp_path):
    from backfill_extracted_data import find_content_file
    elsevier = tmp_path / "local_LMB_image" / "10.1016_j.nanoen.2026.112619"
    elsevier.mkdir(parents=True)
    main = elsevier / "1-s2.0-S2211285526009237-main.pdf"
    main.write_bytes(b"%PDF")
    (elsevier / "1-s2.0-S2211285526009237-mmc1.pdf").write_bytes(b"%PDF")
    assert find_content_file(elsevier, "local", root=tmp_path) == main

    rsc = tmp_path / "local_LMB_image" / "10.1039_d5dd00516g"
    rsc.mkdir()
    (rsc / "d5dd00516g1.pdf").write_bytes(b"%PDF")   # the ESI
    (rsc / "d5dd00516g.pdf").write_bytes(b"%PDF")
    assert find_content_file(rsc, "local", root=tmp_path) == rsc / "d5dd00516g.pdf"

    unclear = tmp_path / "local_LMB_image" / "10.1/x"
    unclear.mkdir(parents=True)
    (unclear / "a.pdf").write_bytes(b"%PDF")
    (unclear / "b.pdf").write_bytes(b"%PDF")
    assert find_content_file(unclear, "local", root=tmp_path) is None
