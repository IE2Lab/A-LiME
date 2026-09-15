"""Merge per-paper graphs into one corpus graph and query it.

Each paper's ``knowledge_graph.ttl`` is self-contained. Cross-paper facts
("which papers used LiTFSI in a lithium-metal cell?") come from loading them
into one graph: shared materials and chemicals have deterministic IRIs, so
they simply coincide. The merged graph is written to ``data/alime_kg.ttl``
next to the provenance database; it is a derived artifact and can always be
rebuilt with ``python build_knowledge_graph.py --merge``.
"""

from __future__ import annotations

import os
from pathlib import Path

from rdflib import Graph, URIRef
from rdflib.namespace import RDF, SH

from libs.kg.ontology import PREFIXES, RES, bind_prefixes, build_ontology_graph

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
KG_FILENAME = "knowledge_graph.ttl"
IMAGE_DIR_GLOB = "*_LMB_image"
DEFAULT_CORPUS_PATH = PROJECT_ROOT / "data" / "alime_kg.ttl"
SHAPES_PATH = PROJECT_ROOT / "ontology" / "alime-shapes.ttl"
# Oxigraph is quad-based: triples live in a named graph, so the corpus always
# uses this one name and any process can find them again.
CORPUS_GRAPH_ID = URIRef(str(RES) + "corpus")


def resolve_corpus_path(path=None) -> Path:
    """``A_LIME_KG`` env var wins over the default, mirroring ``A_LIME_DB``."""
    if path is not None:
        return Path(path)
    env = os.getenv("A_LIME_KG")
    return Path(env) if env else DEFAULT_CORPUS_PATH


def resolve_store_dir(store_dir=None) -> Path | None:
    """Directory of the persistent Oxigraph store, if one is configured.

    ``A_LIME_KG_STORE`` names it; unset means "files only", which is the
    default and fine until the corpus stops fitting in memory.
    """
    if store_dir is not None:
        return Path(store_dir)
    env = os.getenv("A_LIME_KG_STORE")
    return Path(env) if env else None


def open_store(store_dir, create: bool = True) -> Graph:
    """Open the persistent Oxigraph corpus (needs the optional ``oxrdflib``)."""
    try:
        graph = Graph(store="Oxigraph", identifier=CORPUS_GRAPH_ID)
    except Exception as e:  # rdflib raises a PluginException when the store is absent
        raise ImportError(
            "Persistent store needs the optional 'oxrdflib' package: "
            "uv pip install oxrdflib") from e
    store_dir = Path(store_dir)
    store_dir.parent.mkdir(parents=True, exist_ok=True)
    # oxrdflib's create=True refuses an existing directory, so only create when absent.
    if not store_dir.exists() and not create:
        raise FileNotFoundError(f"No Oxigraph store at {store_dir}")
    graph.open(str(store_dir), create=not store_dir.exists())
    return bind_prefixes(graph)


def find_extracted_json(root=PROJECT_ROOT) -> list[Path]:
    """Every ``extracted_data.json`` under the ``<provider>_LMB_image`` dirs."""
    return sorted(Path(root).glob(f"{IMAGE_DIR_GLOB}/*/extracted_data.json"))


def find_paper_graphs(root=PROJECT_ROOT) -> list[Path]:
    return sorted(Path(root).glob(f"{IMAGE_DIR_GLOB}/*/{KG_FILENAME}"))


def load_corpus(paths=None, root=PROJECT_ROOT, include_ontology=True) -> Graph:
    """Parse the given per-paper graphs (default: all found under ``root``)."""
    graph = build_ontology_graph() if include_ontology else bind_prefixes(Graph())
    for path in (paths if paths is not None else find_paper_graphs(root)):
        graph.parse(str(path), format="turtle")
    return graph


def write_corpus(graph: Graph, path=None) -> Path:
    path = resolve_corpus_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    graph.serialize(destination=str(path), format="turtle")
    return path


def build_corpus(root=PROJECT_ROOT, path=None, paths=None, store_dir=None,
                 validate: bool = False) -> dict:
    """Merge every per-paper graph into the corpus file; return a summary.

    With ``store_dir`` the merged graph is also loaded (replacing whatever was
    there) into a persistent Oxigraph store; with ``validate`` the SHACL
    shapes are run and their summary included under ``"validation"``.
    """
    paths = list(paths if paths is not None else find_paper_graphs(root))
    graph = load_corpus(paths, root=root)
    written = write_corpus(graph, path)
    summary = {"path": str(written), "papers": len(paths), "triples": len(graph)}
    if store_dir is not None:
        store = open_store(store_dir)
        try:
            store.remove((None, None, None))
            for triple in graph:
                store.add(triple)
            store.commit()
        finally:
            store.close()
        summary["store"] = str(store_dir)
    if validate:
        summary["validation"] = validate_graph(graph)
    return summary


def open_corpus(path=None, root=PROJECT_ROOT, store_dir=None) -> Graph:
    """The corpus to query: the Oxigraph store if configured, else the Turtle
    file, else the per-paper graphs merged on the fly."""
    store_dir = resolve_store_dir(store_dir)
    if store_dir is not None and Path(store_dir).exists():
        return open_store(store_dir, create=False)
    corpus_path = resolve_corpus_path(path)
    if corpus_path.exists():
        graph = bind_prefixes(Graph())
        graph.parse(str(corpus_path), format="turtle")
        return graph
    return load_corpus(root=root)


_SEVERITY_NAMES = {SH.Violation: "violation", SH.Warning: "warning", SH.Info: "info"}


def validate_graph(graph: Graph, shapes_path=SHAPES_PATH, max_results: int = 200) -> dict:
    """Run the SHACL shapes over a corpus graph (needs the optional ``pyshacl``).

    Returns ``conforms``, counts per severity and the first ``max_results``
    results as ``{severity, focus, path, message}``. Validate the *corpus*
    (ontology included): class checks on SKOS concepts need the vocabulary.
    """
    try:
        import pyshacl
    except ImportError as e:
        raise ImportError("SHACL validation needs the optional 'pyshacl' package: "
                          "uv pip install pyshacl") from e
    shapes = Graph().parse(str(shapes_path), format="turtle")
    conforms, report, _ = pyshacl.validate(graph, shacl_graph=shapes, inference="none",
                                           advanced=True, abort_on_first=False)
    results = []
    counts = {"violation": 0, "warning": 0, "info": 0}
    for result in report.subjects(RDF.type, SH.ValidationResult):
        severity = _SEVERITY_NAMES.get(report.value(result, SH.resultSeverity), "violation")
        counts[severity] = counts.get(severity, 0) + 1
        if len(results) < max_results:
            path = report.value(result, SH.resultPath)
            results.append({
                "severity": severity,
                "focus": str(report.value(result, SH.focusNode)),
                "path": str(path) if path is not None else None,
                "message": str(report.value(result, SH.resultMessage) or ""),
            })
    results.sort(key=lambda r: ({"violation": 0, "warning": 1, "info": 2}[r["severity"]], r["focus"]))
    return {"conforms": bool(conforms), **counts, "results": results}


def query(graph: Graph, sparql: str) -> list[dict]:
    """Run a SELECT query; the usual prefixes are pre-declared. Rows are plain dicts."""
    # Plain strings: the Oxigraph store rejects rdflib's DefinedNamespace objects.
    result = graph.query(sparql, initNs={prefix: str(ns) for prefix, ns in PREFIXES.items()})
    columns = [str(v) for v in (result.vars or [])]
    rows = []
    for record in result:
        rows.append({col: (None if value is None else value.toPython())
                     for col, value in zip(columns, record)})
    return rows


def format_table(rows: list[dict]) -> str:
    if not rows:
        return "(no rows)"
    columns = list(rows[0])
    cells = [[("" if row.get(c) is None else str(row.get(c))) for c in columns] for row in rows]
    widths = [max(len(c), *(len(r[i]) for r in cells)) for i, c in enumerate(columns)]
    lines = [" | ".join(c.ljust(w) for c, w in zip(columns, widths)),
             "-+-".join("-" * w for w in widths)]
    lines += [" | ".join(v.ljust(w) for v, w in zip(r, widths)) for r in cells]
    return "\n".join(lines)


# Ready-made questions, runnable with ``build_knowledge_graph.py --query <name>``.
CANNED_QUERIES = {
    "papers": """
        SELECT ?paper ?title (COUNT(DISTINCT ?series) AS ?series_count) WHERE {
          ?paper a alime:Paper ; alime:hasFigure/alime:hasSeries ?series .
          OPTIONAL { ?paper dcterms:title ?title }
        } GROUP BY ?paper ?title ORDER BY ?paper
    """,
    "salts": """
        SELECT ?salt (COUNT(DISTINCT ?paper) AS ?papers) (COUNT(DISTINCT ?cell) AS ?cells) WHERE {
          ?cell alime:hasElectrolyte/alime:hasSalt/alime:chemical ?chem .
          ?chem rdfs:label ?salt .
          ?paper alime:hasCell ?cell .
        } GROUP BY ?salt ORDER BY DESC(?papers) ?salt
    """,
    "solvents": """
        SELECT ?solvent (COUNT(DISTINCT ?paper) AS ?papers) (COUNT(DISTINCT ?cell) AS ?cells) WHERE {
          ?cell alime:hasElectrolyte/alime:hasSolvent/alime:chemical ?chem .
          ?chem rdfs:label ?solvent .
          ?paper alime:hasCell ?cell .
        } GROUP BY ?solvent ORDER BY DESC(?papers) ?solvent
    """,
    "additives": """
        SELECT ?additive (COUNT(DISTINCT ?paper) AS ?papers) (COUNT(DISTINCT ?cell) AS ?cells) WHERE {
          ?cell alime:hasElectrolyte/alime:hasAdditive/alime:chemical ?chem .
          ?chem rdfs:label ?additive .
          ?paper alime:hasCell ?cell .
        } GROUP BY ?additive ORDER BY DESC(?papers) ?additive
    """,
    "fillers": """
        SELECT ?filler (COUNT(DISTINCT ?paper) AS ?papers) (COUNT(DISTINCT ?cell) AS ?cells) WHERE {
          ?cell alime:hasElectrolyte/alime:hasFiller/alime:chemical ?chem .
          ?chem rdfs:label ?filler .
          ?paper alime:hasCell ?cell .
        } GROUP BY ?filler ORDER BY DESC(?papers) ?filler
    """,
    "materials": """
        SELECT ?material ?role (COUNT(DISTINCT ?cell) AS ?cells) WHERE {
          ?cell alime:hasComponent ?comp .
          ?comp alime:role ?role ; alime:material ?m .
          ?m rdfs:label ?material .
        } GROUP BY ?material ?role ORDER BY DESC(?cells) ?material
    """,
    "retention": """
        SELECT ?paper ?figure ?label ?chemistry ?retention ?cycleCount WHERE {
          ?series alime:retention ?retention ; rdfs:label ?label ; alime:testedCell ?cell .
          OPTIONAL { ?series alime:cycleCount ?cycleCount }
          OPTIONAL { ?cell alime:batteryChemistry/skos:notation ?chemistry }
          ?fig alime:hasSeries ?series ; alime:figureNumber ?figure .
          ?paper alime:hasFigure ?fig .
        } ORDER BY DESC(?retention)
    """,
}
