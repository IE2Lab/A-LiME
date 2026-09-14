"""Export the knowledge graph to property-graph tools (networkx, GraphML, Neo4j).

RDF is the working representation; these exports are for browsing. Every
IRI or blank node that appears as the subject or object of a relationship
becomes a node with its literal properties as attributes; every object
property becomes a typed edge. Ontology terms (classes, property
definitions, shapes) are left out so a viewer sees data, not schema.
"""

from __future__ import annotations

import csv
from pathlib import Path

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SH, SKOS

_SCHEMA_TYPES = {OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty, OWL.Ontology,
                 SKOS.ConceptScheme, SH.NodeShape, SH.PropertyShape}


def local_name(iri) -> str:
    text = str(iri)
    for sep in ("#", "/", ":"):
        if sep in text:
            tail = text.rsplit(sep, 1)[1]
            if tail:
                return tail
    return text


def _is_schema(graph: Graph, node) -> bool:
    return any(t in _SCHEMA_TYPES for t in graph.objects(node, RDF.type))


def to_networkx(graph: Graph):
    """A ``networkx.MultiDiGraph`` of the instance data.

    Node attributes: ``iri``, ``label`` (rdfs:label / skos:prefLabel /
    local name), ``type`` (class local names joined by ``;``) and every
    literal property by its local name. Edge key and ``type``: the
    predicate's local name.
    """
    import networkx as nx

    nxg = nx.MultiDiGraph()
    nodes: set = set()
    for s, p, o in graph:
        if isinstance(o, Literal) or p == RDF.type:
            continue
        if _is_schema(graph, s) or _is_schema(graph, o):
            continue
        nodes.add(s)
        nodes.add(o)
        nxg.add_edge(str(s), str(o), key=local_name(p), type=local_name(p))

    for node in nodes:
        attrs: dict = {"iri": str(node)}
        types = sorted(local_name(t) for t in graph.objects(node, RDF.type))
        if types:
            attrs["type"] = ";".join(types)
        label = graph.value(node, RDFS.label) or graph.value(node, SKOS.prefLabel)
        attrs["label"] = str(label) if label is not None else local_name(node)
        for p, o in graph.predicate_objects(node):
            if isinstance(o, Literal) and p not in (RDFS.label, SKOS.prefLabel):
                key = local_name(p)
                value = str(o)
                attrs[key] = f"{attrs[key]}; {value}" if key in attrs else value
        nxg.add_node(str(node), **attrs)
    return nxg


def write_graphml(graph: Graph, path) -> Path:
    """GraphML for Gephi, Cytoscape, yEd."""
    import networkx as nx

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    nx.write_graphml(to_networkx(graph), str(path))
    return path


def write_neo4j_csv(graph: Graph, out_dir) -> dict:
    """``nodes.csv`` + ``edges.csv`` in ``neo4j-admin database import`` format.

    Node labels are the RDF classes; edge types the predicate local names.
    The returned dict includes the import command to run.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    nxg = to_networkx(graph)

    columns: list[str] = []
    for _, attrs in nxg.nodes(data=True):
        for key in attrs:
            if key not in ("iri", "type") and key not in columns:
                columns.append(key)
    nodes_path = out_dir / "nodes.csv"
    with open(nodes_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([":ID", ":LABEL", *columns])
        for node, attrs in nxg.nodes(data=True):
            labels = attrs.get("type", "Resource").replace(";", ";")
            writer.writerow([node, labels or "Resource", *(attrs.get(c, "") for c in columns)])

    edges_path = out_dir / "edges.csv"
    with open(edges_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([":START_ID", ":END_ID", ":TYPE"])
        for s, o, key in nxg.edges(keys=True):
            writer.writerow([s, o, key])

    command = (f"neo4j-admin database import full --nodes={nodes_path} "
               f"--relationships={edges_path} --array-delimiter=';' <database>")
    return {"nodes": str(nodes_path), "edges": str(edges_path),
            "node_count": nxg.number_of_nodes(), "edge_count": nxg.number_of_edges(),
            "import_command": command}
