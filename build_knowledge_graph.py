"""Build, merge and query the A-LiME knowledge graph from extracted JSON.

Runs offline: no model, no network. Every ``extracted_data.json`` under the
``<provider>_LMB_image/`` directories gets a ``knowledge_graph.ttl`` beside
it; ``--merge`` combines them (plus the ontology) into ``data/alime_kg.ttl``.

    python build_knowledge_graph.py                    # backfill every paper on disk
    python build_knowledge_graph.py --merge            # ... and write data/alime_kg.ttl
    python build_knowledge_graph.py --merge --snapshot # ... and freeze it under data/kg_snapshots/<id>/
    python build_knowledge_graph.py --list-snapshots
    python build_knowledge_graph.py --diff-snapshots OLD NEW   # papers added / removed / re-extracted
    python build_knowledge_graph.py --query comparable_cycling --corpus data/kg_snapshots/<id>/alime_kg.ttl.gz
    python build_knowledge_graph.py --points           # inline the raw (x, y) points too
    python build_knowledge_graph.py --jsonld           # also write knowledge_graph.jsonld
    python build_knowledge_graph.py path/to/extracted_data.json   # just these files
    python build_knowledge_graph.py --query retention  # a canned query (see --list-queries)
    python build_knowledge_graph.py --query q.rq       # a SPARQL file
    python build_knowledge_graph.py --query "SELECT ..."
    python build_knowledge_graph.py --ontology         # (re)write ontology/alime.ttl only
    python build_knowledge_graph.py --fetch-emmo       # download the EMMO domain modules and pin the alignment
    python build_knowledge_graph.py --emmo-ttl a.ttl b.ttl   # ... or pin from Turtle files you already have
    python build_knowledge_graph.py --validate         # SHACL-check the corpus (needs pyshacl)
    python build_knowledge_graph.py --merge --store data/alime_kg.oxigraph   # also load a persistent store
    python build_knowledge_graph.py --export graphml --out kg.graphml        # Gephi / Cytoscape
    python build_knowledge_graph.py --export neo4j --out neo4j_import/       # nodes.csv + edges.csv
    python build_knowledge_graph.py --export observations --out data/observations.csv
    python build_knowledge_graph.py --query observation_coverage
    python build_knowledge_graph.py --chord --out corpus.svg
    python build_knowledge_graph.py --chord 10.1002/advs.78925 --out paper.pdf
    python build_knowledge_graph.py --paper-view 10.1002/advs.78925 --out view.html   # one paper, readable
    python build_knowledge_graph.py --paper-view 10.1002/advs.78925 --max-cells 2 --out fig.dot
    python build_knowledge_graph.py --ask "which lithium-metal cells used LiTFSI?"   # LLM -> SPARQL
    python build_knowledge_graph.py --ask "..." --llm-backend ollama --llm-model llama3.1
                                                       # (otherwise the backend comes from .env)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
# --ask uses the same text LLM as the miners (A_LIME_LLM_* / OPENAI_API_KEY),
# so read .env from the project root like download_and_extract.py does.
load_dotenv(PROJECT_ROOT / ".env")

from libs.kg import (  # noqa: E402
    CANNED_QUERIES, ask, build_corpus, build_from_file, build_ontology_graph, fetch_emmo,
    find_extracted_json, format_table, local_emmo_files, open_corpus, query,
    resolve_emmo_mapping, resolve_paper_graph, resolve_store_dir, validate_graph, write_graphml,
    write_neo4j_csv, write_observations, write_paper_view,
)
from libs.kg.corpus import diff_snapshots, list_snapshots  # noqa: E402

ONTOLOGY_PATH = PROJECT_ROOT / "ontology" / "alime.ttl"


def write_ontology(path: Path = ONTOLOGY_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    build_ontology_graph().serialize(destination=str(path), format="turtle")
    return path


def backfill(paths, include_points=False, jsonld=False) -> list[dict]:
    rows = []
    for json_path in paths:
        # SI output sits in <paper>--<hash>/extraction/<slot>/.
        paper = (json_path.parents[2].name + " (SI)" if json_path.parent.parent.name == "extraction"
                 else json_path.parent.name)
        try:
            ttl, n = build_from_file(json_path, include_points=include_points, jsonld=jsonld)
            rows.append({"paper": paper, "triples": n, "graph": str(ttl)})
        except Exception as e:  # one bad file must not stop the backfill
            rows.append({"paper": paper, "triples": 0, "graph": f"FAILED: {e}"})
    return rows


def run_query(text: str, corpus_path=None, store_dir=None) -> str:
    if text in CANNED_QUERIES:
        sparql = CANNED_QUERIES[text]
    elif Path(text).is_file():
        sparql = Path(text).read_text(encoding="utf-8")
    elif len(text.split()) == 1:
        # A single word is a canned-query name that does not exist, not SPARQL.
        raise SystemExit(f"Unknown canned query '{text}'. Available: "
                         f"{', '.join(CANNED_QUERIES)} (or pass a .rq file / SELECT text).")
    else:
        sparql = text
    graph = open_corpus(corpus_path, root=PROJECT_ROOT, store_dir=store_dir)
    return format_table(query(graph, sparql))


def run_validation(corpus_path=None, store_dir=None, show: int = 30) -> tuple[str, bool]:
    graph = open_corpus(corpus_path, root=PROJECT_ROOT, store_dir=store_dir)
    report = validate_graph(graph)
    lines = [f"SHACL: {'conforms' if report['conforms'] else 'does NOT conform'} — "
             f"{report['violation']} violation(s), {report['warning']} warning(s), {report['info']} info"]
    for result in report["results"][:show]:
        lines.append(f"  [{result['severity']}] {result['focus']}"
                     + (f" ({result['path'].rsplit('#', 1)[-1]})" if result['path'] else "")
                     + f": {result['message']}")
    if len(report["results"]) > show:
        lines.append(f"  ... {len(report['results']) - show} more")
    return "\n".join(lines), report["conforms"]


def run_export(kind: str, out, corpus_path=None, store_dir=None, usable_only=False) -> str:
    graph = open_corpus(corpus_path, root=PROJECT_ROOT, store_dir=store_dir)
    if kind == "observations":
        summary = write_observations(graph, out, usable_only=usable_only)
        return (f"Observations: {summary['observations']} -> {summary['path']}"
                + ("\nNo observations found. Rebuild saved JSON offline with --merge to backfill the view."
                   if summary['observations'] == 0 else ""))
    if kind == "graphml":
        return f"GraphML written to {write_graphml(graph, out)}"
    summary = write_neo4j_csv(graph, out)
    return (f"Neo4j CSV: {summary['node_count']} nodes -> {summary['nodes']}, "
            f"{summary['edge_count']} edges -> {summary['edges']}\nImport with:\n  {summary['import_command']}")


def run_paper_view(spec: str, out, cells=None, max_cells=None) -> str:
    from rdflib import Graph

    path = resolve_paper_graph(spec, PROJECT_ROOT)
    stats = write_paper_view(Graph().parse(path), out, cells=cells, max_cells=max_cells)
    lines = [f"Paper view: {stats['triples']:,} triples -> {stats['nodes']} nodes, {stats['edges']} edges "
             f"({stats['cells_shown']}/{stats['cells_total']} cells) -> {stats['path']}"]
    if stats["possible_duplicate_cells"]:
        lines.append(f"  {stats['possible_duplicate_cells']} pair(s) of cells match when letter case is "
                     "ignored (red dashed edges): likely extraction duplicates.")
    if Path(out).suffix.lower() == ".dot":
        lines.append(f"  Render with: dot -Tpdf {out} -o {Path(out).with_suffix('.pdf')}")
    return "\n".join(lines)


def _backend_family(backend: str) -> str:
    backend = backend.lower()
    return backend if backend in {"ollama", "openrouter", "command", "claude-code"} else "hosted"


def apply_llm_overrides(backend=None, model=None, base_url=None, env=None) -> list[str]:
    """CLI flags beat .env, with the rule flows/alime_flow.resolve_llm_config uses.

    The model and base URL in .env belong to the backend written next to
    them: with ``A_LIME_LLM_BACKEND=ollama``, ``A_LIME_LLM_BASE_URL`` is the
    Ollama server, and sending an OpenAI request there fails with Ollama's
    "404 page not found". So switching ``--llm-backend`` to another kind of
    backend drops those .env values unless they are also given on the command
    line. Switching between openai and openai-compatible keeps them. Returns
    the names of the variables dropped.
    """
    env = os.environ if env is None else env
    dropped = []
    if backend:
        env_backend = env.get("A_LIME_LLM_BACKEND") or "openai-compatible"
        if _backend_family(backend) != _backend_family(env_backend):
            for name, explicit in (("A_LIME_LLM_MODEL", model), ("A_LIME_LLM_BASE_URL", base_url)):
                if not explicit and env.pop(name, None):
                    dropped.append(name)
        env["A_LIME_LLM_BACKEND"] = backend
    if model:
        env["A_LIME_LLM_MODEL"] = model
    if base_url:
        env["A_LIME_LLM_BASE_URL"] = base_url
    return dropped


def run_ask(question: str, corpus_path=None, store_dir=None) -> str:
    graph = open_corpus(corpus_path, root=PROJECT_ROOT, store_dir=store_dir)
    backend = os.getenv("A_LIME_LLM_BACKEND", "openai-compatible")
    model = os.getenv("A_LIME_LLM_MODEL") or {"ollama": "llama3.1", "openrouter": "openai/gpt-5-mini"}.get(backend, "gpt-4")
    try:
        answer = ask(question, graph)
    finally:
        graph.close()
    if not answer["sparql"] and answer["error"]:
        # Name the endpoint: a 404 from the wrong server says nothing on its own.
        endpoint = os.getenv("A_LIME_LLM_BASE_URL")
        if backend == "ollama":
            endpoint = endpoint or "http://localhost:11434"
        elif _backend_family(backend) == "hosted":
            endpoint = endpoint or "the OpenAI API"
        else:
            endpoint = None   # openrouter, command and claude-code have fixed targets
        raise SystemExit(f"{backend} / {model}" + (f" at {endpoint}" if endpoint else "")
                         + f": {answer['error']}\n"
                         "Use --list-queries to see the available offline queries.")
    lines = ([f"LLM: {backend} / {model}", f"SPARQL (attempt {answer['attempts']}):"]
             if answer["attempts"] else ["SPARQL (built-in electrolyte inventory):"])
    lines.extend([answer["sparql"].strip(), ""])
    if answer["error"]:
        raise SystemExit("\n".join([*lines, f"Error: {answer['error']}"]))
    elif not answer["rows"]:
        lines.append("(no rows) The query ran but nothing in the corpus matches. Check the SPARQL "
                     "above, or explore with --query papers / salts / solvents / materials / retention.")
    else:
        lines.append(format_table(answer["rows"]))
    return "\n".join(lines)


def format_diff(diff: dict) -> str:
    lines = []
    for key, title in (("added", "Added"), ("removed", "Removed"), ("re_extracted", "Re-extracted")):
        papers = diff[key]
        lines.append(f"{title}: {len(papers)}")
        for paper in papers:
            lines.append(f"  {paper.get('doi')}  published {paper.get('publication_date') or '?'}"
                         f"  extracted {paper.get('extracted_at') or '?'}")
    return "\n".join(lines)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__,
    )
    parser.add_argument("paths", nargs="*", metavar="JSON",
                        help="extracted_data.json files to build (default: every one found).")
    parser.add_argument("--merge", action="store_true",
                        help="After building, merge every per-paper graph into the corpus file.")
    parser.add_argument("--corpus", default=None,
                        help="Corpus file path (default data/alime_kg.ttl or $A_LIME_KG); "
                             "a snapshot's alime_kg.ttl.gz can be queried directly.")
    parser.add_argument("--snapshot", action="store_true",
                        help="With --merge, also freeze the corpus under data/kg_snapshots/<id>/ "
                             "with a manifest of its papers, dates and code version.")
    parser.add_argument("--list-snapshots", action="store_true", help="List the corpus snapshots.")
    parser.add_argument("--diff-snapshots", nargs=2, metavar=("OLD", "NEW"), default=None,
                        help="Papers added, removed and re-extracted between two snapshots "
                             "(ids or directories), with publication dates.")
    parser.add_argument("--store", metavar="DIR", default=None,
                        help="Persistent Oxigraph store directory (default $A_LIME_KG_STORE, none). "
                             "With --merge it is (re)loaded; queries, --ask, --validate and "
                             "--export read from it when it exists. Needs 'oxrdflib'.")
    parser.add_argument("--validate", action="store_true",
                        help="Run the SHACL shapes (ontology/alime-shapes.ttl) over the corpus. Needs 'pyshacl'.")
    parser.add_argument("--export", choices=["graphml", "neo4j", "observations"], default=None,
                        help="Export GraphML, Neo4j CSV, or unified observations (.jsonl/.csv).")
    parser.add_argument("--usable-only", action="store_true",
                        help="For observation exports, exclude flagged/rejected observations and rejected papers. "
                             "Unreviewed evidence and possible duplicates remain included.")
    parser.add_argument("--out", default=None,
                        help="Output .graphml, .jsonl or .csv file, or Neo4j directory, for --export.")
    parser.add_argument("--chord", nargs="?", const="", metavar="PAPER",
                        help="Draw the corpus or one paper (DOI, folder or Turtle file). "
                             "Use --out with .svg, .pdf, .png or .csv for pair counts.")
    parser.add_argument("--paper-view", metavar="PAPER", default=None,
                        help="Draw one paper's graph as a readable figure: a DOI, paper folder or "
                             "knowledge_graph.ttl. --out picks the format (.html, .dot or .json).")
    parser.add_argument("--cells", default=None,
                        help="For --paper-view: comma-separated cell hashes to keep (a worked example).")
    parser.add_argument("--max-cells", type=int, default=None,
                        help="For --paper-view: keep the N cells with the most observations.")
    parser.add_argument("--ask", metavar="QUESTION", default=None,
                        help="Ask in plain language. Simple electrolyte lists run offline. Other "
                             "questions use the configured text LLM. Prints the SPARQL and results.")
    llm_group = parser.add_argument_group("LLM for --ask (defaults come from .env)")
    llm_group.add_argument("--llm-backend", choices=["openai-compatible", "ollama", "openrouter", "command"],
                           default=None,
                           help="Text LLM backend; overrides A_LIME_LLM_BACKEND. Use 'ollama' for a local model, "
                                "'openrouter' for any OpenRouter model (OPENROUTER_API_KEY).")
    llm_group.add_argument("--llm-model", default=None,
                           help="Model name, e.g. 'llama3.1' (ollama), 'gpt-4o-mini', or 'openai/gpt-5-mini' "
                                "(openrouter); overrides A_LIME_LLM_MODEL.")
    llm_group.add_argument("--llm-base-url", default=None,
                           help="Ollama server URL (default http://localhost:11434) or an OpenAI-compatible "
                                "endpoint; overrides A_LIME_LLM_BASE_URL.")
    parser.add_argument("--fetch-emmo", action="store_true",
                        help="Download the EMMO domain-battery/electrochemistry modules to ontology/external/ "
                             "and pin their class IRIs into the alignment file.")
    parser.add_argument("--points", action="store_true",
                        help="Inline the raw (x, y) data points as alime:DataPoint nodes.")
    parser.add_argument("--jsonld", action="store_true",
                        help="Also write a JSON-LD serialisation next to each Turtle file.")
    parser.add_argument("--query", metavar="Q", default=None,
                        help="Run a SPARQL SELECT (canned name, .rq file, or inline text) "
                             "against the corpus instead of building.")
    parser.add_argument("--list-queries", action="store_true", help="Show the canned queries.")
    parser.add_argument("--ontology", action="store_true",
                        help="Only (re)write ontology/alime.ttl from the code's vocabularies.")
    parser.add_argument("--emmo-ttl", nargs="+", metavar="TTL", default=None,
                        help="Resolve EMMO class IRIs from these local Turtle files into "
                             "libs/kg/mappings/emmo_battery.json.")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.usable_only and args.export != "observations":
        raise SystemExit("--usable-only requires --export observations")

    if args.list_queries:
        for name, sparql in CANNED_QUERIES.items():
            print(f"── {name}\n{sparql.strip()}\n")
        return 0
    if args.list_snapshots:
        snapshots = list_snapshots()
        print(format_table(snapshots) if snapshots else "No snapshots yet (--merge --snapshot).")
        return 0
    if args.diff_snapshots:
        print(format_diff(diff_snapshots(*args.diff_snapshots)))
        return 0
    apply_llm_overrides(args.llm_backend, args.llm_model, args.llm_base_url)

    store_dir = resolve_store_dir(args.store)
    emmo_files = None
    if args.fetch_emmo:
        emmo_files = fetch_emmo()
        print(f"Fetched {len(emmo_files)} EMMO module(s) into ontology/external/")
    elif args.emmo_ttl:
        emmo_files = [Path(p) for p in args.emmo_ttl]
    if emmo_files is not None:
        outcome = resolve_emmo_mapping(emmo_files)
        print(f"Resolved {len(outcome['resolved'])} EMMO label(s); "
              f"unresolved: {', '.join(outcome['unresolved']) or 'none'}")
    if args.ontology or emmo_files is not None:
        print(f"Ontology written to {write_ontology()}")
        if not (args.paths or args.merge or args.query or args.validate or args.export or args.ask
                or args.paper_view or args.chord is not None):
            return 0
    if (args.cells or args.max_cells) and not args.paper_view:
        raise SystemExit("--cells / --max-cells need --paper-view")
    if args.chord is not None:
        from libs.kg.chord import graph_links, turtle_links, write_chord
        from libs.kg.corpus import resolve_corpus_path

        if not args.out:
            raise SystemExit("--chord needs --out (.svg, .pdf, .png or .csv).")
        if args.chord:
            path = resolve_paper_graph(args.chord, PROJECT_ROOT)
            label = path.parent.name if Path(args.chord).exists() else args.chord.removeprefix("https://doi.org/")
            counts = turtle_links(path)
        else:
            path = resolve_corpus_path(args.corpus)
            label = "Merged corpus"
            if (store_dir and store_dir.exists()) or not path.exists() or path.suffix == ".gz":
                counts = graph_links(open_corpus(args.corpus, root=PROJECT_ROOT, store_dir=store_dir))
            else:
                counts = turtle_links(path)
        write_chord(counts, args.out, f"A-LiME   /   {label}")
        print(f"Chord diagram: {sum(counts.values()):,} distinct links between groups -> {args.out}")
        return 0
    if args.paper_view:
        if not args.out:
            raise SystemExit("--paper-view needs --out (.html, .dot or .json).")
        cells = [c for c in (args.cells or "").split(",") if c.strip()] or None
        print(run_paper_view(args.paper_view, args.out, cells, args.max_cells))
        return 0
    if args.query:
        print(run_query(args.query, args.corpus, store_dir))
        return 0
    if args.ask:
        print(run_ask(args.ask, args.corpus, store_dir))
        return 0
    if args.export:
        if not args.out:
            raise SystemExit("--export needs --out (.graphml, .jsonl, .csv, or a directory for neo4j).")
        print(run_export(args.export, args.out, args.corpus, store_dir, args.usable_only))
        return 0
    if args.validate and not (args.paths or args.merge):
        text, conforms = run_validation(args.corpus, store_dir)
        print(text)
        return 0 if conforms else 2

    paths = [Path(p) for p in args.paths] if args.paths else find_extracted_json(PROJECT_ROOT)
    if not paths:
        print("No extracted_data.json files found.")
        return 1
    rows = backfill(paths, include_points=args.points, jsonld=args.jsonld)
    print(format_table(rows))
    failed = [r for r in rows if r["triples"] == 0 and r["graph"].startswith("FAILED")]
    print(f"\n{len(rows) - len(failed)} graph(s) written, {len(failed)} failed, "
          f"{sum(r['triples'] for r in rows)} triples.")

    conforms = True
    if args.merge:
        summary = build_corpus(PROJECT_ROOT, args.corpus, store_dir=store_dir,
                               snapshot=args.snapshot)
        print(f"Corpus: {summary['papers']} paper(s) ({summary['si_only']} from SI only), "
              f"{summary['triples']} triples -> {summary['path']}"
              + (f" (+ store {summary['store']})" if "store" in summary else ""))
        print(f"Observations: {summary['observations']} -> {summary['observations_path']}")
        if summary.get("reviews_applied"):
            print(f"Review decisions applied: {summary['reviews_applied']}")
        if summary.get("snapshot"):
            print(f"Snapshot {summary['snapshot']} -> {summary['snapshot_path']}")
    if args.validate:
        text, conforms = run_validation(args.corpus, store_dir)
        print(text)
    return 1 if failed else (0 if conforms else 2)


if __name__ == "__main__":
    sys.exit(main())
