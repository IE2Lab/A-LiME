"""Merging per-paper graphs and querying them; the store's kg columns."""

import json

from rdflib.namespace import RDF

from libs.kg import build_corpus, load_corpus, query, write_paper_graph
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
