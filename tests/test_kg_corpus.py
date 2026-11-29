"""Merging per-paper graphs and querying them; the store's kg columns."""

import json
from unittest.mock import Mock

import pytest
from rdflib import Graph
from rdflib.namespace import RDF

from libs.kg import CANNED_QUERIES, ask, build_corpus, load_corpus, open_store, query, write_paper_graph
from libs.kg.ontology import ALIME, RES, build_ontology_graph
from libs.monitor.store import Store


def _doc(doi, salt, smiles):
    return {
        "doi": doi, "provider": "test", "title": f"Paper {doi}",
        "publication_date": "2024-05-17", "extracted_at": "2026-10-01T09:00:00+00:00",
        "text_extraction": [],
        "graph_digitization": {"Figure1": {
            "schema_version": 5, "method": "vlm", "model": "m", "source": "Figure1.png",
            "target_panels": ["a"], "warnings": [],
            "shared": {"battery_chemistry": ["lithium-metal"], "battery_chemistry_as_stated": ["Li metal"],
                       "cell_components": {"cathode": {"name": "NCM811", "form": None, "as_stated": "NCM811"},
                                           "anode": {"name": "Li", "form": "foil", "as_stated": "Li foil"},
                                           "binder": None, "separator": None, "current_collector": None,
                                           "counter_or_reference_electrode": None, "other": []},
                       "electrolyte": {"solvents": [{"name": "DME", "amount": 1.0, "unit": "v:v", "SMILES": "COCCOC"}],
                                       "salts": [{"name": salt, "concentration": 1.0, "unit": "M", "SMILES": smiles}],
                                       "additives": []},
                       "conditions": {"C_rate": None, "current_density": None, "voltage_range": None, "temperature": None}},
            "panels": {"a": {"x_label": "Cycle number", "y_label": "Discharge capacity", "y_unit": "mAh/g",
                             "property_fom": ["discharge_capacity"], "property_fom_as_stated": [], "x_quantity": "cycle_number"}},
            "series": [{"label": "cell", "panel": "a", "battery_chemistry": ["lithium-metal"],
                        "battery_chemistry_as_stated": ["Li metal"],
                        "cell_components": {"cathode": {"name": "NCM811", "form": None, "as_stated": "NCM811"},
                                            "anode": {"name": "Li", "form": "foil", "as_stated": "Li foil"},
                                            "binder": None, "separator": None, "current_collector": None,
                                            "counter_or_reference_electrode": None, "other": []},
                        "electrolyte": {"solvents": [{"name": "DME", "amount": 1.0, "unit": "v:v", "SMILES": "COCCOC"}],
                                        "salts": [{"name": salt, "concentration": 1.0, "unit": "M", "SMILES": smiles}],
                                        "additives": []},
                        "conditions": {"C_rate": None, "current_density": None, "voltage_range": None, "temperature": None},
                        "inherited": ["battery_chemistry", "cathode", "anode", "solvents", "salts"],
                        "property_fom": ["discharge_capacity"], "x_quantity": "cycle_number",
                        "data_points": [{"x": 1, "y": 180}, {"x": 100, "y": 170}]}],
        }},
    }


def _workspace(tmp_path):
    root = tmp_path
    for provider, doi, salt, smiles in [("openalex", "10.1/a", "LiTFSI", "C(F)(F)(F)S(=O)(=O)[N-]S(=O)(=O)C(F)(F)F.[Li+]"),
                                        ("wiley", "10.1/b", "LiTFSI", "C(F)(F)(F)S(=O)(=O)[N-]S(=O)(=O)C(F)(F)F.[Li+]"),
                                        ("wiley", "10.1/c", "LiPF6", "F[P-](F)(F)(F)(F)F.[Li+]")]:
        paper_dir = root / f"{provider}_LMB_image" / doi.replace("/", "_")
        paper_dir.mkdir(parents=True)
        doc = _doc(doi, salt, smiles)
        (paper_dir / "extracted_data.json").write_text(json.dumps(doc))
        write_paper_graph(doc, paper_dir)
    return root


def test_shared_chemicals_and_materials_merge_into_one_node(tmp_path):
    root = _workspace(tmp_path)
    graph = load_corpus(root=root)
    materials = {str(m) for m in graph.subjects(RDF.type, ALIME.Material)}
    from libs.kg.ontology import material_iri
    assert materials == {str(material_iri("NCM811", "LiNi0.8Mn0.1Co0.1O2")), str(RES["material/Li"])}
    chemicals = list(graph.subjects(RDF.type, ALIME.Chemical))
    assert len(chemicals) == 3          # DME, LiTFSI, LiPF6 — LiTFSI once despite two papers
    # ontology is included so class labels resolve
    assert (ALIME.Cell, RDF.type, None) in graph


def test_sparql_across_papers(tmp_path):
    root = _workspace(tmp_path)
    graph = load_corpus(root=root)
    rows = query(graph, """
        SELECT ?doi ?retention WHERE {
          ?series alime:testedCell ?cell ; alime:retention ?retention .
          ?cell alime:batteryChemistry chem:lithium-metal ;
                alime:hasElectrolyte/alime:hasSalt/alime:chemical/rdfs:label "LiTFSI" .
          ?paper alime:hasFigure/alime:hasSeries ?series ; dcterms:identifier ?doi .
        } ORDER BY ?doi
    """)
    assert [r["doi"] for r in rows] == ["10.1/a", "10.1/b"]
    assert all(abs(float(r["retention"]) - 170 / 180) < 1e-9 for r in rows)


@pytest.mark.parametrize("persistent", [False, True], ids=["turtle", "oxigraph"])
def test_electrolyte_inventory_on_saved_graph(tmp_path, persistent):
    # Cell electrolytes may be unlabelled, text cells have only asStated,
    # and a formulation reported by an observation need not have a cell.
    if persistent:
        pytest.importorskip("oxrdflib")
        graph = open_store(tmp_path / "store")
    else:
        graph = Graph()
    graph.parse(format="turtle", data=f"""
        @prefix a: <{ALIME}> . @prefix ex: <urn:test:> .
        @prefix dc: <http://purl.org/dc/terms/> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        ex:p dc:identifier "10.1/p" ; a:hasCell [ a:hasElectrolyte ex:e1 ],
            [ a:hasElectrolyte ex:e2 ], [ a:hasElectrolyte ex:text ] .
        ex:q dc:identifier "10.1/q" .
        ex:rejected dc:identifier "10.1/x" ; a:reviewStatus "rejected" ;
            a:hasCell [ a:hasElectrolyte ex:e1 ] .
        ex:obs a:observationSubject ex:f ; a:inPaper ex:q .
        ex:text a a:Electrolyte ; a:asStated "commercial electrolyte" .
        ex:e1 a a:Electrolyte ; a:hasSalt ex:salt1 ; a:hasSolvent ex:dme, ex:ec .
        ex:e2 a a:Electrolyte ; a:hasSalt ex:salt2 ; a:hasSolvent ex:ec, ex:dme .
        ex:f a a:Electrolyte ; rdfs:label "baseline" ;
            a:hasSolvent ex:ec, ex:dme ; a:hasSalt ex:salt1 .
        ex:salt1 a:asStated "LiTFSI" ; a:amount [ a:value 1 ; a:unitLabel "M" ] .
        ex:salt2 a:asStated "LiTFSI" ; a:amount [ a:value 2 ; a:unitLabel "M" ] .
        ex:dme a:chemical [ rdfs:label "DME", "dimethoxyethane" ] .
        ex:ec a:asStated "EC" .
    """)
    rows = query(graph, CANNED_QUERIES["electrolytes"])
    graph.close()
    by_name = {row["electrolyte"]: row for row in rows}
    mix = "salt LiTFSI (1 M) + solvent DME + solvent EC"
    assert set(by_name) == {"commercial electrolyte", mix, mix.replace("1 M", "2 M")}
    assert by_name[mix]["reportedNames"] == "baseline"
    assert set(by_name[mix]["dois"].split("; ")) == {"10.1/p", "10.1/q"}


def test_ask_retries_an_electrolyte_iri_even_with_a_doi(tmp_path):
    graph = load_corpus(root=_workspace(tmp_path))
    bad = """SELECT ?e (COALESCE(?label, ?e) AS ?electrolyteLabel) ?doi WHERE {
        ?paper alime:hasCell/alime:hasElectrolyte ?e ; dcterms:identifier ?doi .
        OPTIONAL { ?e rdfs:label ?label }
    }"""
    model = Mock()
    good = """SELECT DISTINCT ?name WHERE {
        ?e alime:hasSolvent/alime:chemical/rdfs:label ?name
    }"""
    model.predict.side_effect = [bad, good]
    result = ask("Which solvents were used in electrolytes?", graph, llm=model)
    assert result["attempts"] == 2 and result["error"] is None
    assert result["sparql"] == good and result["rows"] == [{"name": "DME"}]

    model.predict.side_effect = [bad]
    result = ask("Give me the electrolyte URIs", graph, llm=model)
    assert result["attempts"] == 1 and result["rows"][0]["e"].startswith(str(RES))


@pytest.mark.parametrize("persistent", [False, True], ids=["turtle", "oxigraph"])
def test_ask_metal_inventory_filters_entries_before_grouping(tmp_path, monkeypatch, persistent):
    from libs.kg.ontology import CHEM
    if persistent:
        pytest.importorskip("oxrdflib")
        graph = open_store(tmp_path / "store")
    else:
        graph = Graph()
    graph.parse(format="turtle", data=f"""
        @prefix a: <{ALIME}> . @prefix chem: <{CHEM}> . @prefix ex: <urn:test:> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        @prefix dc: <http://purl.org/dc/terms/> .
        ex:p dc:identifier "10.1/p" ; a:hasCell [ a:hasElectrolyte ex:li ],
            [ a:hasElectrolyte ex:zn ], [ a:hasElectrolyte ex:mix ],
            [ a:batteryChemistry chem:sodium-ion ; a:hasElectrolyte ex:na ] .
        ex:q dc:identifier "10.1/q" ; a:hasCell [ a:batteryChemistry chem:magnesium-metal ;
                                                   a:hasElectrolyte ex:mg ] .
        ex:li a a:Electrolyte ; a:hasSalt [ a:asStated "LiTFSI" ] .
        ex:zn a a:Electrolyte ; a:hasSalt [ a:chemical [ rdfs:label "salt X" ; a:smiles "[Zn+2].[Cl-].[Cl-]" ] ] .
        ex:mix a a:Electrolyte ; a:asStated "1 M LiCl and SODIUM chloride" .
        ex:na a a:Electrolyte ; a:asStated "baseline" .
        ex:mg a a:Electrolyte ; a:asStated "baseline" .
        ex:unknown a a:Electrolyte ; rdfs:label "Nafion in liquid" .
    """)
    factory = Mock(side_effect=AssertionError("offline inventory should never build a model"))
    monkeypatch.setattr("libs.llm.build_text_llm", factory)
    answer = ask("List out all the unique lithium, sodium, and zinc electrolytes extracted", graph)
    assert answer["attempts"] == 0 and answer["error"] is None
    assert {r["electrolyte"]: set(r["metals"].split("; ")) for r in answer["rows"]} == {
        "salt LiTFSI": {"lithium"}, "salt salt X": {"zinc"}, "baseline": {"sodium"},
        "1 M LiCl and SODIUM chloride": {"lithium", "sodium"},
    }
    assert all(r["dois"] == "10.1/p" for r in answer["rows"])
    single = ask("List Zn electrolytes", graph)
    assert [r["electrolyte"] for r in single["rows"]] == ["salt salt X"]
    assert ask("Which electrolytes were extracted for Zn batteries?", graph)["rows"] == single["rows"]
    all_rows = ask("List out all the unique electrolytes extracted", graph)
    assert all_rows["sparql"] == CANNED_QUERIES["electrolytes"].strip()
    assert len(all_rows["rows"]) == 5
    factory.assert_not_called()
    graph.close()


def test_constrained_inventory_uses_the_model_and_preserves_empty_response_error():
    model = Mock()
    model.predict.side_effect = RuntimeError("Ollama returned no final message content")
    result = ask("List all lithium electrolytes extracted with EC above 1 M", Graph(), llm=model)
    assert result["attempts"] == 1 and result["sparql"] == "" and result["rows"] == []
    assert "no final message content" in result["error"]
    model.predict.assert_called_once()


def test_build_corpus_writes_file_with_summary(tmp_path):
    root = _workspace(tmp_path)
    out = tmp_path / "data" / "alime_kg.ttl"
    summary = build_corpus(root, out)
    assert summary["papers"] == 3 and summary["path"] == str(out) and out.exists()
    assert summary["triples"] > len(build_ontology_graph())


def test_ontology_declares_every_vocabulary_concept():
    g = build_ontology_graph()
    from rdflib.namespace import SKOS
    from libs.figure.component_names import BATTERY_CHEMISTRIES
    from libs.figure.property_names import PROPERTY_FOMS
    notations = {str(n) for n in g.objects(None, SKOS.notation)}
    assert set(BATTERY_CHEMISTRIES) <= notations and set(PROPERTY_FOMS) <= notations


def test_store_gains_kg_columns_on_an_existing_database(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE papers (doi TEXT PRIMARY KEY, title TEXT, provider TEXT, search_provider TEXT, "
                 "status TEXT NOT NULL, output_path TEXT, first_seen_at TEXT NOT NULL, last_attempt_at TEXT, "
                 "attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, run_id INTEGER)")
    conn.execute("INSERT INTO papers (doi, status, first_seen_at) VALUES ('10.1/x', 'extracted', 'now')")
    conn.commit(); conn.close()

    store = Store(db)
    assert store.get_paper("10.1/x").kg_path is None
    store.record_attempt("10.1/x", "extracted", kg_path="a/knowledge_graph.ttl", kg_triples=42)
    record = store.get_paper("10.1/x")
    assert (record.kg_path, record.kg_triples, record.attempts) == ("a/knowledge_graph.ttl", 42, 1)
    # omitting the kg fields keeps the earlier values
    store.record_attempt("10.1/x", "extracted")
    assert store.get_paper("10.1/x").kg_triples == 42
