"""EMMO alignment pinning, SHACL validation, Oxigraph store, exports, and ask()."""

import json

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, SKOS

from libs.kg import (
    ask, build_corpus, build_ontology_graph, load_corpus, open_corpus, query, schema_summary,
    to_networkx, validate_graph, write_graphml, write_neo4j_csv,
)
from libs.kg.ask import extract_sparql
from libs.kg.ontology import ALIME, RES, chemical_iri, paper_iri, resolve_emmo_mapping
from test_kg_corpus import _workspace

pyshacl = pytest.importorskip("pyshacl")


# ── EMMO alignment ──────────────────────────────────────────────────────────

def test_resolve_emmo_mapping_pins_iris_by_label(tmp_path):
    emmo = tmp_path / "battery.ttl"
    emmo.write_text("""
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
        <https://w3id.org/emmo/domain/battery> a owl:Ontology ; owl:versionInfo "9.9.9" .
        <https://w3id.org/emmo/domain/battery#battery_abc> a owl:Class ; skos:prefLabel "BatteryCell" .
    """)
    mapping = tmp_path / "map.json"
    mapping.write_text(json.dumps({"mappings": [
        {"alime": "Cell", "emmo_label": "BatteryCell", "iri": None},
        {"alime": "Salt", "emmo_label": "ElectrolyteSalt", "iri": None}]}))
    outcome = resolve_emmo_mapping([emmo], mapping)
    assert outcome == {"resolved": ["BatteryCell"], "unresolved": ["ElectrolyteSalt"]}
    doc = json.loads(mapping.read_text())
    assert doc["mappings"][0]["iri"] == "https://w3id.org/emmo/domain/battery#battery_abc"
    assert doc["emmo_domain_battery_version"] == "9.9.9"


def test_pinned_alignment_reaches_the_ontology():
    g = build_ontology_graph()
    parents = {str(o) for o in g.objects(ALIME.Cell, RDFS.subClassOf)}
    assert any("w3id.org/emmo/domain" in p for p in parents), parents


# ── SHACL ───────────────────────────────────────────────────────────────────

def test_corpus_conforms_to_shapes(tmp_path):
    root = _workspace(tmp_path)
    report = validate_graph(load_corpus(root=root))
    assert report["conforms"], report["results"]


def test_shapes_catch_a_salt_without_a_chemical(tmp_path):
    root = _workspace(tmp_path)
    graph = load_corpus(root=root)
    bad = URIRef("urn:bad-salt")
    graph.add((bad, RDF.type, ALIME.Salt))
    graph.add((bad, RDF.type, ALIME.ElectrolyteComponent))
    report = validate_graph(graph)
    assert not report["conforms"] and report["violation"] >= 1
    assert any(r["focus"] == "urn:bad-salt" and "chemical" in r["message"] for r in report["results"])
    assert any(r["severity"] == "warning" and r["focus"] == "urn:bad-salt" for r in report["results"])


def test_validation_included_in_build_summary(tmp_path):
    root = _workspace(tmp_path)
    summary = build_corpus(root, tmp_path / "kg.ttl", validate=True)
    assert summary["validation"]["conforms"] is True


# ── Oxigraph store ──────────────────────────────────────────────────────────

def test_persistent_store_round_trip(tmp_path):
    pytest.importorskip("oxrdflib")
    root = _workspace(tmp_path)
    store_dir = tmp_path / "kg.oxigraph"
    summary = build_corpus(root, tmp_path / "kg.ttl", store_dir=store_dir)
    assert summary["store"] == str(store_dir) and store_dir.exists()
    graph = open_corpus(tmp_path / "missing.ttl", root=tmp_path / "nowhere", store_dir=store_dir)
    rows = query(graph, "SELECT (COUNT(DISTINCT ?p) AS ?n) WHERE { ?p a alime:Paper }")
    assert int(rows[0]["n"]) == 3
    graph.close()
    # a rebuild replaces, not appends
    build_corpus(root, tmp_path / "kg.ttl", store_dir=store_dir)
    graph = open_corpus(store_dir=store_dir)
    assert int(query(graph, "SELECT (COUNT(DISTINCT ?p) AS ?n) WHERE { ?p a alime:Paper }")[0]["n"]) == 3
    graph.close()


# ── Exports ─────────────────────────────────────────────────────────────────

def test_networkx_export_has_data_not_schema(tmp_path):
    root = _workspace(tmp_path)
    nxg = to_networkx(load_corpus(root=root))
    assert nxg.number_of_nodes() > 20 and nxg.number_of_edges() > 20
    assert str(ALIME.Cell) not in nxg            # class definitions are left out
    paper = nxg.nodes[str(paper_iri("10.1/a"))]      # too short for a DOI, so a local IRI
    assert paper["type"] == "Paper" and paper["label"] == "Paper 10.1/a"
    material = nxg.nodes[str(RES["material/NCM811"])]
    assert material["label"] == "NCM811"
    types = {d["type"] for _, _, d in nxg.edges(data=True)}
    assert {"hasFigure", "hasSeries", "testedCell", "hasSalt", "chemical"} <= types


def test_graphml_and_neo4j_files(tmp_path):
    root = _workspace(tmp_path)
    graph = load_corpus(root=root)
    path = write_graphml(graph, tmp_path / "out" / "kg.graphml")
    assert path.exists() and path.stat().st_size > 1000
    summary = write_neo4j_csv(graph, tmp_path / "neo4j")
    nodes = (tmp_path / "neo4j" / "nodes.csv").read_text().splitlines()
    edges = (tmp_path / "neo4j" / "edges.csv").read_text().splitlines()
    assert nodes[0].startswith(":ID,:LABEL,") and edges[0] == ":START_ID,:END_ID,:TYPE"
    assert len(nodes) - 1 == summary["node_count"] and len(edges) - 1 == summary["edge_count"]
    assert "neo4j-admin" in summary["import_command"]


# ── ask() ───────────────────────────────────────────────────────────────────

class _FakeLLM:
    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    def predict(self, prompt):
        self.prompts.append(prompt)
        return self.replies.pop(0)


def test_extract_sparql_strips_fences_and_prose():
    text = "Sure! Here you go:\n```sparql\nSELECT ?x WHERE { ?x a alime:Paper }\n```\nHope this helps."
    assert extract_sparql(text) == "SELECT ?x WHERE { ?x a alime:Paper }"
    assert extract_sparql("PREFIX a: <urn:a> SELECT ?x WHERE {}") .startswith("PREFIX")


def test_schema_summary_lists_classes_properties_and_vocabularies():
    text = schema_summary()
    assert "DataSeries" in text and "testedCell" in text and "chem: " in text
    assert "lithium-metal" in text and "discharge_capacity" in text


def test_ask_runs_the_generated_query(tmp_path):
    root = _workspace(tmp_path)
    graph = load_corpus(root=root)
    llm = _FakeLLM(["```sparql\nSELECT ?doi WHERE { ?p a alime:Paper ; dcterms:identifier ?doi } ORDER BY ?doi\n```"])
    answer = ask("which papers are there?", graph, llm=llm)
    assert [r["doi"] for r in answer["rows"]] == ["10.1/a", "10.1/b", "10.1/c"]
    assert answer["attempts"] == 1 and answer["error"] is None
    assert "which papers are there?" in llm.prompts[0] and "CLASSES" in llm.prompts[0]


def test_ask_retries_with_the_error(tmp_path):
    root = _workspace(tmp_path)
    graph = load_corpus(root=root)
    llm = _FakeLLM(["SELECT ?x WHERE { broken",
                    "SELECT ?doi WHERE { ?p a alime:Paper ; dcterms:identifier ?doi } LIMIT 1"])
    answer = ask("papers?", graph, llm=llm)
    assert answer["attempts"] == 2 and answer["error"] is None and len(answer["rows"]) == 1
    assert "previous query failed" in llm.prompts[1]


def test_ask_gives_up_after_retries(tmp_path):
    root = _workspace(tmp_path)
    graph = load_corpus(root=root)
    llm = _FakeLLM(["nonsense", "still nonsense"])
    answer = ask("?", graph, llm=llm, retries=1)
    assert answer["attempts"] == 2 and answer["error"] and answer["rows"] == []


# ── InChIKey identity ───────────────────────────────────────────────────────

def test_inchikey_identity_when_rdkit_present():
    pytest.importorskip("rdkit")
    assert str(chemical_iri("KOH", "[K+].[OH-]")).endswith("/chemical/KWYUFKZDYYNOTN-UHFFFAOYSA-M")
    # two SMILES spellings of ethylene carbonate share one node
    assert chemical_iri("EC", "C1COC(=O)O1") == chemical_iri("ethylene carbonate", "O=C1OCCO1")
