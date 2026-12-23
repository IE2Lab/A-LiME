"""Knowledge-graph export of A-LiME extraction results.

``extracted_data.json`` is the source of truth; this package writes an RDF
view of it next to the JSON (``knowledge_graph.ttl``) with stable identities
for materials and chemicals, so the same salt in two papers is one node, and
merges those files into a corpus graph you can query with SPARQL.

- ``ontology``  — namespaces, IRI minting, the ``alime`` ontology itself.
- ``builder``   — JSON -> per-paper graph.
- ``metrics``   — derived scalar performance metrics per series.
- ``observations`` — unified evidence rows across curves, tables, text and SI.
- ``corpus``    — merge per-paper graphs, run queries, SHACL validation,
                  optional persistent Oxigraph store.
- ``export``    — networkx / GraphML / Neo4j CSV for browsing.
- ``paper_view`` — one paper folded into a readable figure (DOT / HTML / JSON).
- ``ask``       — plain-language question -> SPARQL via the configured LLM.
- ``emmo``      — fetch the EMMO domain modules that the alignment is pinned to.
"""

from .builder import KG_FILENAME, build_from_file, build_paper_graph, write_paper_graph
from .ask import ask, schema_summary
from .corpus import (
    CANNED_QUERIES, DEFAULT_CORPUS_PATH, SHAPES_PATH, build_corpus, build_si_only_graphs,
    find_extracted_json, find_paper_graphs, find_si_only_json, format_table, load_corpus, open_corpus, open_store, query,
    resolve_corpus_path, resolve_store_dir, validate_graph, write_corpus,
)
from .emmo import fetch_emmo, local_emmo_files
from .export import to_networkx, write_graphml, write_neo4j_csv
from .paper_view import paper_view, resolve_paper_graph, to_dot, to_html, write_paper_view
from .ontology import ALIME, RES, build_ontology_graph, resolve_emmo_mapping
from .observations import observation_rows, write_observations

__all__ = [
    "ALIME", "RES", "KG_FILENAME", "CANNED_QUERIES", "DEFAULT_CORPUS_PATH", "SHAPES_PATH",
    "build_paper_graph", "write_paper_graph", "build_from_file", "build_ontology_graph",
    "build_corpus", "build_si_only_graphs", "find_extracted_json", "find_paper_graphs",
    "find_si_only_json", "format_table",
    "load_corpus", "open_corpus", "open_store", "query", "resolve_corpus_path",
    "resolve_store_dir", "validate_graph", "write_corpus",
    "ask", "schema_summary", "fetch_emmo", "local_emmo_files", "resolve_emmo_mapping",
    "to_networkx", "write_graphml", "write_neo4j_csv",
    "observation_rows", "write_observations",
    "paper_view", "resolve_paper_graph", "to_dot", "to_html", "write_paper_view",
]
