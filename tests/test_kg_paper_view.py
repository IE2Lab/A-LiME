"""The per-paper readable view: folding, duplicate hints, filtering, rendering."""

import copy
import json

import pytest

from libs.kg import build_paper_graph, paper_view, resolve_paper_graph, to_dot, to_html, write_paper_graph
from libs.kg.paper_view import electrolyte_formula, write_paper_view
from libs.kg.ontology import ALIME
from rdflib.namespace import RDF
from test_kg_corpus import _doc

LITFSI = "C(F)(F)(F)S(=O)(=O)[N-]S(=O)(=O)C(F)(F)F.[Li+]"


def _two_series_doc():
    """Figure 1 with a second series whose anode differs only by letter case.

    Mirrors 10.1002/advs.78925, where the VLM wrote "graphite-30% SiOx" for
    some series and "Graphite-30% SiOx" (copied from the SI) for others.
    """
    doc = _doc("10.1/view", "LiTFSI", LITFSI)
    fig = doc["graph_digitization"]["Figure1"]
    first = fig["series"][0]
    first["inherited"] = [k for k in first["inherited"] if k != "anode"]
    twin = copy.deepcopy(first)
    twin["label"] = "twin"
    first["cell_components"]["anode"] = {"name": "graphite-30% SiOx", "form": None, "as_stated": "graphite-30% SiOx"}
    twin["cell_components"]["anode"] = {"name": "Graphite-30% SiOx", "form": None, "as_stated": "Graphite-30% SiOx"}
    fig["series"].append(twin)
    return doc


def _kinds(view):
    out = {}
    for node in view["nodes"]:
        out.setdefault(node["kind"], []).append(node)
    return out


def test_view_folds_quantities_and_counts_points():
    graph = build_paper_graph(_doc("10.1/view", "LiTFSI", LITFSI))
    view = paper_view(graph)
    kinds = _kinds(view)
    assert set(kinds) >= {"paper", "figure", "series", "cell", "electrolyte", "chemical", "material"}
    assert "quantity" not in kinds and "observation" not in kinds
    assert view["stats"]["nodes"] < view["stats"]["triples"] / 5

    (series,) = kinds["series"]
    assert "2 digitized points" in series["lines"]
    (electrolyte,) = kinds["electrolyte"]
    assert electrolyte["lines"][0] == "1 M LiTFSI in DME"

    ids = {n["id"]: n for n in view["nodes"]}
    roles = {(ids[e["source"]]["kind"], e["label"], ids[e["target"]]["title"]) for e in view["edges"]}
    assert ("series", "tested cell", next(iter(kinds["cell"]))["title"]) in roles
    assert any(kind == "electrolyte" and label == "salt" for kind, label, _ in roles)
    assert any(kind == "cell" and label.startswith("cathode") for kind, label, _ in roles)


def test_case_only_twins_get_a_duplicate_edge():
    view = paper_view(build_paper_graph(_two_series_doc()))
    assert len(_kinds(view)["cell"]) == 2
    duplicates = [e for e in view["edges"] if e["style"] == "duplicate"]
    assert len(duplicates) == 1
    assert view["stats"]["possible_duplicate_cells"] == 1


def test_cell_filter_keeps_only_touching_series():
    graph = build_paper_graph(_two_series_doc())
    cells = sorted(str(graph.value(c, ALIME.cellHash)) for c in graph.subjects(RDF.type, ALIME.Cell))
    view = paper_view(graph, cells=[cells[0]])
    assert len(_kinds(view)["cell"]) == 1
    assert len(_kinds(view)["series"]) == 1
    assert view["stats"]["cells_shown"] == 1 and view["stats"]["cells_total"] == 2
    assert paper_view(graph, max_cells=1)["stats"]["cells_shown"] == 1
    with pytest.raises(ValueError, match="no cell matches"):
        paper_view(graph, cells=["nope"])


def test_formula_reads_like_a_paper():
    graph = build_paper_graph(_doc("10.1/view", "LiTFSI", LITFSI))
    electrolyte = next(graph.subjects(RDF.type, ALIME.Electrolyte))
    assert electrolyte_formula(graph, electrolyte) == "1 M LiTFSI in DME"


def test_dot_and_html_keep_label_markup_intact():
    view = paper_view(build_paper_graph(_doc("10.1/view", "LiTFSI", LITFSI)))
    dot = to_dot(view)
    assert dot.startswith("digraph paper {") and dot.rstrip().endswith("}")
    assert "</B>" in dot
    page = to_html(view)
    assert "</B>" in page and "<\\/B>" not in page          # DOT labels must survive embedding
    assert page.count("</script>") == 3                      # dot-src, nodes JSON, module
    nodes = json.loads(page.split('<script id="nodes" type="application/json">', 1)[1]
                       .split("</script>", 1)[0])
    assert {n["kind"] for n in nodes.values()} >= {"cell", "series"}


def test_write_by_suffix_and_resolve_by_doi(tmp_path):
    paper_dir = tmp_path / "wiley_LMB_image" / "10.1_view"
    paper_dir.mkdir(parents=True)
    write_paper_graph(_doc("10.1/view", "LiTFSI", LITFSI), paper_dir)
    ttl = resolve_paper_graph("10.1/view", tmp_path)
    assert ttl == paper_dir / "knowledge_graph.ttl"
    assert resolve_paper_graph(paper_dir, tmp_path) == ttl

    from rdflib import Graph
    graph = Graph().parse(ttl)
    for suffix in (".html", ".dot", ".json"):
        stats = write_paper_view(graph, tmp_path / f"view{suffix}")
        assert (tmp_path / f"view{suffix}").stat().st_size > 0 and stats["nodes"] > 0
    with pytest.raises(ValueError):
        write_paper_view(graph, tmp_path / "view.png")
    with pytest.raises(FileNotFoundError):
        resolve_paper_graph("10.1/missing", tmp_path)
