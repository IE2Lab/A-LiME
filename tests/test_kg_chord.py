"""Aggregation and output checks for class-group chord diagrams."""
import csv

import pytest
from rdflib import Graph

from build_knowledge_graph import main
from libs.kg.chord import graph_links, turtle_links, write_chord
from libs.kg.ontology import ALIME, VOCAB


def test_chord(tmp_path):
    path = tmp_path / "knowledge_graph.ttl"
    path.write_text(f"""
        @prefix a: <{ALIME}> .
        @prefix ex: <https://example.org/> .
        ex:p a a:Paper ; a:hasObservation ex:o ; a:hasFigure ex:f .
        ex:f a a:Figure .
        ex:o a a:Observation ; a:inPaper ex:p ; a:value 4 ;
            a:measuresProperty <{VOCAB}property/capacity> ;
            a:sourceDocument ex:untyped .
        ex:c a a:Cell ; a:hasComponent ex:a, ex:b .
        ex:a a a:Anode, a:CellComponent .
        ex:b a a:Cathode .
    """)
    counts = {("Observations", "Papers"): 1, ("Observations", "Concepts"): 1,
              ("Cells", "Components"): 2}
    assert graph_links(Graph().parse(path)) == turtle_links(path) == counts
    out = tmp_path / "counts.csv"
    for args in (["--chord", str(path)], ["--chord", "--corpus", str(path)]):
        assert main(args + ["--out", str(out)]) == 0
        with out.open() as stream:
            assert {(a, b): int(n) for a, b, n in list(csv.reader(stream))[1:]} == counts
    svg = tmp_path / "diagram.svg"
    write_chord(counts, svg, "Sample")
    assert "4 distinct links" in svg.read_text()
    with pytest.raises(ValueError, match="No links"):
        write_chord({}, svg, "Empty")
