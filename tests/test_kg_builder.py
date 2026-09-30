"""Unit tests for the knowledge-graph builder (no model, no network)."""

import json

import pytest
from rdflib import Graph, URIRef
from rdflib.namespace import DCTERMS, RDF, RDFS, SKOS

from libs.figure import vlm_digitizer as V
from libs.kg import build_paper_graph, write_paper_graph
from libs.kg.ontology import ALIME, CHEM, FORM, PROP, RES, XQ, cell_hash, chemical_iri, paper_iri


def _figure():
    """A schema-5 figure as the digitizer would write it, with SMILES stamped."""
    raw = {
        "shared": {
            "battery_chemistry": ["Li-ion"],   # canonicalised to lithium-ion, wording kept
            "cell_components": {"binder": "PVdF binder", "current_collector": "Ni-foam"},
            "electrolyte": {"solvents": [{"name": "PC"}]},
            "conditions": {"temperature": "70 °C"},
        },
        "panels": {"A": {"x_label": "Voltage", "x_unit": "V", "y_label": "Current density", "y_unit": "A/g"},
                   "B": {"x_label": "Cycle number", "y_label": "Specific capacitance", "y_unit": "F/g"}},
        "series": [
            {"label": "KOH", "panel": "A",
             "cell_components": {"cathode": "PPC-600"},
             "electrolyte": {"salts": [{"name": "KOH", "concentration": "6 M"}]},
             "conditions": {"voltage_range": "0-1 V", "current_density": "1 A/g"},
             "data_points": [{"x": 0.0, "y": -0.5}, {"x": 1.0, "y": 0.7}]},
            {"label": "KOH cycling", "panel": "B",
             "cell_components": {"cathode": "PPC-600"},
             "electrolyte": {"salts": [{"name": "KOH", "concentration": "6 M"}]},
             "data_points": [{"x": 1, "y": 200}, {"x": 500, "y": 160}, {"x": 1000, "y": 150}]},
        ],
        "warnings": ["Panel C is a schematic."],
    }
    fig = V.normalize_vlm_result(raw)
    for block in [fig["shared"], *fig["series"]]:
        for cat in ("solvents", "salts", "additives"):
            for item in block["electrolyte"][cat]:
                item["SMILES"] = {"PC": "CC1COC(=O)O1", "KOH": "[K+].[OH-]"}.get(item["name"])
                if item["name"] == "KOH":
                    item["pubchem_cid"] = 14797
    fig.update(target_panels=["A"], source="Figure7.png", method="vlm", model="ollama/qwen")
    return fig


def _extracted(**overrides):
    doc = {
        "doi": "10.1000/kg.test",
        "provider": "openalex",
        "title": "A test paper",
        "text_extraction": [
            {"graph_data": {"figure": 7, "graph_label": "A"},
             "cell": [{"name_cell": "EDLC coin cell", "name_cathode": "PPC-600", "name_anode": None,
                       "name_electrolyte": "6 M KOH", "name_separator": "Celgard 2400",
                       "name_current_collector": "Ni foam", "name_interlayer": None,
                       "measurement_condition": {"C_rate": [None],
                                                 "current_density": {"value": 1, "unit": "A/g"},
                                                 "temperature": {"value": None, "unit": None}}}]},
        ],
        "graph_digitization": {"Figure7": _figure()},
    }
    doc.update(overrides)
    return doc


@pytest.fixture
def graph():
    return build_paper_graph(_extracted())


def _one(graph, subject, predicate):
    values = list(graph.objects(subject, predicate))
    assert len(values) == 1, values
    return values[0]


class TestPaperAndFigure:
    def test_doi_becomes_a_resolvable_paper_iri(self, graph):
        paper = paper_iri("10.1000/kg.test")
        assert str(paper) == "https://doi.org/10.1000/kg.test"
        assert (paper, RDF.type, ALIME.Paper) in graph
        assert str(_one(graph, paper, DCTERMS.title)) == "A test paper"
        assert str(_one(graph, paper, DCTERMS.identifier)) == "10.1000/kg.test"

    def test_local_identifier_stays_local(self):
        g = build_paper_graph(_extracted(doi="my paper"))
        assert (RES["paper/my%20paper"], RDF.type, ALIME.Paper) in g

    def test_figure_panels_and_warnings(self, graph):
        fig = RES["paper/10.1000_kg.test/openalex/figure/7"]
        assert (paper_iri("10.1000/kg.test"), ALIME.hasFigure, fig) in graph
        assert str(_one(graph, fig, ALIME.imageFile)) == "Figure7.png"
        assert str(_one(graph, fig, ALIME.targetPanel)) == "A"
        assert "schematic" in str(_one(graph, fig, ALIME.warning))
        panels = set(graph.objects(fig, ALIME.hasPanel))
        assert panels == {RES["paper/10.1000_kg.test/openalex/figure/7/panel/A"], RES["paper/10.1000_kg.test/openalex/figure/7/panel/B"]}
        panel_a = RES["paper/10.1000_kg.test/openalex/figure/7/panel/A"]
        assert _one(graph, panel_a, ALIME.measuresProperty) == PROP["current_density"]
        assert _one(graph, panel_a, ALIME.againstQuantity) == XQ["voltage"]

    def test_extraction_run_provenance(self, graph):
        fig = RES["paper/10.1000_kg.test/openalex/figure/7"]
        from rdflib.namespace import PROV
        run = _one(graph, fig, PROV.wasGeneratedBy)
        assert (run, RDF.type, ALIME.ExtractionRun) in graph
        assert str(_one(graph, run, ALIME.model)) == "ollama/qwen"
        assert int(_one(graph, run, ALIME.schemaVersion)) == V.SCHEMA_VERSION


class TestSeriesAndCells:
    def test_series_link_to_a_cell_and_protocol(self, graph):
        series = RES["paper/10.1000_kg.test/openalex/figure/7/series/0"]
        assert str(_one(graph, series, RDFS.label)) == "KOH"
        cell = _one(graph, series, ALIME.testedCell)
        assert (cell, RDF.type, ALIME.Cell) in graph
        protocol = _one(graph, series, ALIME.underProtocol)
        voltage = _one(graph, protocol, ALIME.voltageRange)
        assert float(_one(graph, voltage, ALIME.minValue)) == 0.0
        assert float(_one(graph, voltage, ALIME.maxValue)) == 1.0
        temperature = _one(graph, protocol, ALIME.temperature)
        assert float(_one(graph, temperature, ALIME.value)) == 70.0
        assert str(_one(graph, temperature, ALIME.unit)) == "http://qudt.org/vocab/unit/DEG_C"
        inherited = {str(v) for v in graph.objects(series, ALIME.inheritedFromShared)}
        assert "temperature" in inherited and "solvents" in inherited

    def test_every_cell_hangs_off_the_paper(self, graph):
        cells = set(graph.subjects(RDF.type, ALIME.Cell))
        assert cells and cells == set(graph.objects(paper_iri("10.1000/kg.test"), ALIME.hasCell))

    def test_two_series_describing_the_same_cell_share_one_node(self, graph):
        s0 = RES["paper/10.1000_kg.test/openalex/figure/7/series/0"]
        s1 = RES["paper/10.1000_kg.test/openalex/figure/7/series/1"]
        assert _one(graph, s0, ALIME.testedCell) == _one(graph, s1, ALIME.testedCell)

    def test_cell_hash_ignores_wording(self):
        a = {"battery_chemistry": ["lithium-ion"], "cell_components": {"cathode": {"name": "NCM811", "form": None, "as_stated": "NCM-811"}}, "electrolyte": {}}
        b = {"battery_chemistry": ["lithium-ion"], "cell_components": {"cathode": {"name": "NCM811", "form": None, "as_stated": "LiNi0.8Co0.1Mn0.1O2"}}, "electrolyte": {}}
        c = {"battery_chemistry": ["lithium-ion"], "cell_components": {"cathode": {"name": "NCM811", "form": "foil", "as_stated": "x"}}, "electrolyte": {}}
        assert cell_hash(a) == cell_hash(b) != cell_hash(c)

    def test_cell_components_materials_and_forms(self, graph):
        cell = _one(graph, RES["paper/10.1000_kg.test/openalex/figure/7/series/0"], ALIME.testedCell)
        assert _one(graph, cell, ALIME.batteryChemistry) == CHEM["lithium-ion"]
        assert str(_one(graph, cell, ALIME.chemistryAsStated)) == "Li-ion"
        by_role = {str(_one(graph, c, ALIME.role)): c for c in graph.objects(cell, ALIME.hasComponent)}
        assert set(by_role) == {"cathode", "binder", "current_collector"}
        collector = by_role["current_collector"]
        assert (collector, RDF.type, ALIME.CurrentCollector) in graph
        assert _one(graph, collector, ALIME.material) == RES["material/Ni"]
        assert _one(graph, collector, ALIME.form) == FORM["foam"]
        assert str(_one(graph, collector, ALIME.asStated)) == "Ni-foam"
        assert str(_one(graph, RES["material/Ni"], RDFS.label)) == "Ni"

    def test_electrolyte_chemicals_amounts_and_pubchem_link(self, graph):
        cell = _one(graph, RES["paper/10.1000_kg.test/openalex/figure/7/series/0"], ALIME.testedCell)
        electrolyte = _one(graph, cell, ALIME.hasElectrolyte)
        salt = _one(graph, electrolyte, ALIME.hasSalt)
        assert (salt, RDF.type, ALIME.Salt) in graph
        chem = _one(graph, salt, ALIME.chemical)
        assert chem == chemical_iri("KOH", "[K+].[OH-]")
        assert str(_one(graph, chem, ALIME.smiles)) == "[K+].[OH-]"
        assert _one(graph, chem, SKOS.exactMatch) == URIRef("https://identifiers.org/pubchem.compound:14797")
        amount = _one(graph, salt, ALIME.amount)
        assert float(_one(graph, amount, ALIME.value)) == 6.0
        assert str(_one(graph, amount, ALIME.unitLabel)) == "M"
        assert str(_one(graph, amount, ALIME.unit)).endswith("/MOL-PER-L")
        solvent = _one(graph, electrolyte, ALIME.hasSolvent)
        solvent_amount = _one(graph, solvent, ALIME.amount)
        assert str(_one(graph, solvent_amount, ALIME.unitLabel)) == "v:v"
        assert list(graph.objects(solvent_amount, ALIME.unit)) == []   # no QUDT unit for a ratio

    def test_mol_fractions_sit_beside_reported_amounts(self):
        from libs.unit import DensityLookup, annotate_molar_composition

        doc = _extracted()
        annotate_molar_composition(doc, densities=DensityLookup(
            {"PC": 1.2047}, table_path=None, cache_path=None, online=False))
        g = build_paper_graph(doc)
        cell = _one(g, RES["paper/10.1000_kg.test/openalex/figure/7/series/0"], ALIME.testedCell)
        electrolyte = _one(g, cell, ALIME.hasElectrolyte)
        assert str(_one(g, electrolyte, ALIME.molarCompositionStatus)) == "ok"
        assert float(_one(g, electrolyte, ALIME.electrolyteDensity)) == pytest.approx(1.2047)
        assert str(_one(g, electrolyte, ALIME.electrolyteDensitySource)) == "major_solvent:PC"
        salt = _one(g, electrolyte, ALIME.hasSalt)
        solvent = _one(g, electrolyte, ALIME.hasSolvent)
        fractions = [float(_one(g, _one(g, c, ALIME.molFraction), ALIME.value)) for c in (salt, solvent)]
        assert sum(fractions) == pytest.approx(1.0, abs=1e-5)
        fraction = _one(g, salt, ALIME.molFraction)
        assert str(_one(g, fraction, ALIME.unitLabel)) == "mol/mol"
        assert str(_one(g, fraction, ALIME.unit)).endswith("/MOL-PER-MOL")
        # The reported amount is untouched, and the cell identity too.
        assert str(_one(g, _one(g, salt, ALIME.amount), ALIME.unitLabel)) == "M"
        unannotated = build_paper_graph(_extracted())
        assert cell == _one(unannotated, RES["paper/10.1000_kg.test/openalex/figure/7/series/0"],
                            ALIME.testedCell)

    def test_no_mol_fraction_triples_without_annotation(self, graph):
        assert list(graph.subject_objects(ALIME.molFraction)) == []
        assert list(graph.subject_objects(ALIME.molarCompositionStatus)) == []

    def test_chemical_iri_is_shared_across_papers(self):
        assert chemical_iri("KOH", "[K+].[OH-]") == chemical_iri("potassium hydroxide", "[K+].[OH-]")
        assert chemical_iri("KOH", None) != chemical_iri("KOH", "[K+].[OH-]")

    def test_metrics_only_where_meaningful(self, graph):
        cv = RES["paper/10.1000_kg.test/openalex/figure/7/series/0"]
        assert int(_one(graph, cv, ALIME.pointCount)) == 2
        assert list(graph.objects(cv, ALIME.retention)) == []
        cycling = RES["paper/10.1000_kg.test/openalex/figure/7/series/1"]
        assert _one(graph, cycling, ALIME.measuresProperty) == PROP["specific_capacitance"]
        assert _one(graph, cycling, ALIME.againstQuantity) == XQ["cycle_number"]
        assert float(_one(graph, cycling, ALIME.initialValue)) == 200.0
        assert float(_one(graph, cycling, ALIME.finalValue)) == 150.0
        assert float(_one(graph, cycling, ALIME.retention)) == pytest.approx(0.75)
        assert float(_one(graph, cycling, ALIME.cycleCount)) == 1000.0

    def test_dual_axis_series_is_narrowed_by_its_label(self):
        doc = _extracted(text_extraction=[])
        fig = doc["graph_digitization"]["Figure7"]
        fig["panels"]["B"]["property_fom"] = ["specific_capacitance", "coulombic_efficiency"]
        fig["series"][1]["property_fom"] = ["specific_capacitance", "coulombic_efficiency"]
        fig["series"][1]["label"] = "KOH Coulombic efficiency"
        fig["series"].append(dict(fig["series"][1], label="KOH unknown"))
        g = build_paper_graph(doc)
        s1 = RES["paper/10.1000_kg.test/openalex/figure/7/series/1"]
        assert list(g.objects(s1, ALIME.measuresProperty)) == [PROP["coulombic_efficiency"]]
        assert list(g.objects(s1, ALIME.retention)) == [] and float(_one(g, s1, ALIME.meanValue)) == 170.0
        s2 = RES["paper/10.1000_kg.test/openalex/figure/7/series/2"]
        assert set(g.objects(s2, ALIME.measuresProperty)) == {PROP["coulombic_efficiency"], PROP["specific_capacitance"]}

    def test_label_names_a_property_the_panel_omitted(self):
        doc = _extracted(text_extraction=[])
        fig = doc["graph_digitization"]["Figure7"]
        fig["series"][1]["label"] = "Si/C Coulombic efficiency"      # panel B only lists capacitance
        g = build_paper_graph(doc)
        s1 = RES["paper/10.1000_kg.test/openalex/figure/7/series/1"]
        assert list(g.objects(s1, ALIME.measuresProperty)) == [PROP["coulombic_efficiency"]]
        assert list(g.objects(s1, ALIME.retention)) == []

    def test_points_are_only_inlined_on_request(self):
        without = build_paper_graph(_extracted())
        assert not list(without.subjects(RDF.type, ALIME.DataPoint))
        with_points = build_paper_graph(_extracted(), include_points=True)
        points = list(with_points.subjects(RDF.type, ALIME.DataPoint))
        assert len(points) == 5


class TestTextExtractionAndLegacy:
    def test_text_cells_are_separate_nodes_linked_to_their_figure(self, graph):
        text_cells = [c for c in graph.subjects(RDF.type, ALIME.Cell)
                      if str(_one(graph, c, ALIME.extractionSource)) == "text"]
        assert len(text_cells) == 1
        cell = text_cells[0]
        assert str(_one(graph, cell, RDFS.label)) == "EDLC coin cell"
        assert _one(graph, cell, ALIME.describesFigure) == RES["paper/10.1000_kg.test/openalex/figure/7"]
        roles = {str(_one(graph, c, ALIME.role)) for c in graph.objects(cell, ALIME.hasComponent)}
        assert roles == {"cathode", "separator", "current_collector"}
        electrolyte = _one(graph, cell, ALIME.hasElectrolyte)
        assert str(_one(graph, electrolyte, ALIME.asStated)) == "6 M KOH"
        protocol = _one(graph, cell, ALIME.reportedProtocol)
        density = _one(graph, protocol, ALIME.currentDensity)
        assert float(_one(graph, density, ALIME.value)) == 1.0
        assert list(graph.objects(protocol, ALIME.temperature)) == []

    def test_ocr_figure_yields_series_without_cells(self):
        doc = _extracted(text_extraction=[], graph_digitization={"Figure3": {
            "target_panels": ["b"], "source": "Figure3.png", "method": "ocr",
            "x_axis": {"label": "Cycle Number", "unit": None},
            "y_axis": {"label": "Specific Capacity", "unit": "mAh/g"},
            "series": [{"label": "blue_markers", "points": [[1.0, 150.2], [2.0, 148.5]], "confidence": 0.95}],
            "warnings": [],
        }})
        g = build_paper_graph(doc)
        series = RES["paper/10.1000_kg.test/openalex/figure/3/series/0"]
        assert (series, RDF.type, ALIME.DataSeries) in g
        assert list(g.objects(series, ALIME.testedCell)) == []
        assert _one(g, series, ALIME.measuresProperty) == PROP["specific_capacity"]
        assert float(_one(g, series, ALIME.retention)) == pytest.approx(148.5 / 150.2)

    def test_pre_schema_vlm_figure_is_normalised(self):
        legacy = {
            "target_panels": [""], "source": "Figure9.png", "method": "vlm", "model": "m",
            "metadata": {"cycling_conditions": {"C_rate": "<not specified>", "voltage_range": "0.4 V",
                                                "temperature": "-30 °C to 60 °C"},
                         "electrolyte_details": {"solvents": [{"name": "H2O", "amount": "<string>", "SMILES": "O"}],
                                                 "salts": [{"name": "H2SO4", "concentration": "3 M", "SMILES": "OS(=O)(=O)O"}],
                                                 "additives": []}},
            "axes": {"x_label": "", "x_unit": "°C", "y_label": "Specific Capacitance / F g⁻¹", "y_unit": ""},
            "series": [{"label": "Capacitance retention", "data_points": [{"x": -30, "y": 98}, {"x": 60, "y": 130}]}],
            "warnings": [],
        }
        g = build_paper_graph(_extracted(text_extraction=[], graph_digitization={"Figure9": legacy}))
        series = RES["paper/10.1000_kg.test/openalex/figure/9/series/0"]
        cell = _one(g, series, ALIME.testedCell)
        salt = _one(g, _one(g, cell, ALIME.hasElectrolyte), ALIME.hasSalt)
        assert str(_one(g, _one(g, salt, ALIME.chemical), ALIME.smiles)) == "OS(=O)(=O)O"
        assert _one(g, series, ALIME.againstQuantity) == XQ["temperature"]

    def test_garbage_never_raises(self):
        doc = {"doi": "10.1/x", "text_extraction": {"unexpected": "shape"},
               "graph_digitization": {"Figure1": "not a dict", "Figure2": {"series": [None, 3, {"label": None}]}}}
        g = build_paper_graph(doc)
        assert (paper_iri("10.1/x"), RDF.type, ALIME.Paper) in g
        # non-dict entries are dropped by the normaliser, so the one dict is series 0
        assert (RES["paper/10.1_x/unknown/figure/2/series/0"], RDF.type, ALIME.DataSeries) in g


class TestWriting:
    def test_write_paper_graph_is_deterministic_apart_from_timestamp(self, tmp_path):
        doc = _extracted()
        tmp_path = tmp_path / "10.1000_kg.test"       # the usual <doi_safe> output directory
        tmp_path.mkdir()
        (tmp_path / "captions.json").write_text(json.dumps([{"label": "Figure 7", "caption": "CV curves."}]))
        (tmp_path / "digitized_Figure7").mkdir()
        (tmp_path / "digitized_Figure7" / "Figure7_vlm.json").write_text("{}")
        path, n = write_paper_graph(doc, tmp_path)
        assert path == tmp_path / "knowledge_graph.ttl" and path.exists() and n > 50
        g = Graph().parse(str(path), format="turtle")
        fig = RES["paper/10.1000_kg.test/openalex/figure/7"]
        assert str(_one(g, fig, ALIME.caption)) == "CV curves."
        assert str(_one(g, RES["paper/10.1000_kg.test/openalex/figure/7/series/0"], ALIME.dataFile)) == "digitized_Figure7/Figure7_vlm.json"
        first = {t for t in g if t[1] != ALIME.builtAt}
        write_paper_graph(doc, tmp_path)
        second = {t for t in Graph().parse(str(path), format="turtle") if t[1] != ALIME.builtAt}
        assert first == second

    def test_two_extractions_of_one_paper_keep_both_under_one_node(self, tmp_path):
        local = tmp_path / "local_LMB_image" / "10.1000_kg.test"
        rerun = tmp_path / "openalex_LMB_image" / "10.1000_kg.test_ollama"
        g = Graph()
        for paper_dir, provider in ((local, "local"), (rerun, "openalex")):
            paper_dir.mkdir(parents=True)
            g += build_paper_graph(_extracted(provider=provider), paper_dir)
        paper = paper_iri("10.1000/kg.test")
        figures = set(g.objects(paper, ALIME.hasFigure))
        assert figures == {RES["paper/10.1000_kg.test/local/figure/7"],
                           RES["paper/10.1000_kg.test/openalex/10.1000_kg.test_ollama/figure/7"]}
        # one series per extraction, sharing the same paper-scoped cell
        series = [s for f in figures for s in g.objects(f, ALIME.hasSeries) if str(s).endswith("/series/0")]
        assert len(series) == 2 and len({g.value(s, ALIME.testedCell) for s in series}) == 1

    def test_jsonld_is_written_on_request(self, tmp_path):
        write_paper_graph(_extracted(), tmp_path, jsonld=True)
        assert (tmp_path / "knowledge_graph.jsonld").exists()
