"""Merge per-paper graphs into one corpus graph and query it.

Each paper's ``knowledge_graph.ttl`` is self-contained. Cross-paper facts
("which papers used LiTFSI in a lithium-metal cell?") come from loading them
into one graph: shared materials and chemicals have deterministic IRIs, so
they simply coincide. The merged graph is written to ``data/alime_kg.ttl``
next to the provenance database; it is a derived artifact and can always be
rebuilt with ``python build_knowledge_graph.py --merge``.

A paper whose manuscript could not be extracted may still have mined
supplementary information. Its SI graph is merged under the paper's DOI until
a main ``extracted_data.json`` exists; from then on the copy embedded there is
used instead, so no record is counted twice.

Two things are added at merge time rather than per paper:

* **Reviews.** A reviewer's decision about a paper or a single result lives
  in the ``reviews`` table of ``data/alime.db`` (``python -m
  libs.monitor.review``); ``apply_reviews`` writes the decision in force over
  the automatic ``alime:reviewStatus`` of that node.
* **Snapshots.** With ``snapshot=True`` the merged graph is also frozen under
  ``data/kg_snapshots/<id>/`` with a manifest (code version, every paper with
  its publication date, extraction time and JSON checksum). An answer can
  then name the snapshot it came from, and ``diff_snapshots`` says whether
  two answers differ because new papers were published or because older
  ones were ingested late.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCTERMS, PROV, RDF, SH, XSD

from libs.kg.ontology import (
    ALIME, PREFIXES, RES, bind_prefixes, build_ontology_graph, doi_safe, paper_iri, snapshot_iri,
)

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
KG_FILENAME = "knowledge_graph.ttl"
IMAGE_DIR_GLOB = "*_LMB_image"
SUPPLEMENTARY_DIR = Path("data") / "supplementary"
DEFAULT_CORPUS_PATH = PROJECT_ROOT / "data" / "alime_kg.ttl"
DEFAULT_SNAPSHOT_DIR = PROJECT_ROOT / "data" / "kg_snapshots"
SNAPSHOT_GRAPH = "alime_kg.ttl.gz"
SNAPSHOT_MANIFEST = "manifest.json"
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


def _main_json(root) -> list[Path]:
    return sorted(Path(root).glob(f"{IMAGE_DIR_GLOB}/*/extracted_data.json"))


def find_si_only_json(root=PROJECT_ROOT) -> list[Path]:
    """SI extractions of papers without a main ``extracted_data.json``.

    The acquisition manifest names the extraction in force for each document,
    so superseded output directories and documents without data are left out,
    as is a second copy of the same file (a manual import later downloaded).
    """
    root = Path(root)
    candidates = []
    for manifest_path in sorted((root / SUPPLEMENTARY_DIR).glob("*/manifest.json")):
        directory = manifest_path.parent
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        mined = set()
        for asset in manifest.get("assets") or []:
            extraction = asset.get("extraction") or {}
            if extraction.get("status") != "extracted" or not extraction.get("output_path"):
                continue
            output = directory / extraction["output_path"]
            content = asset.get("sha256") or asset.get("id")
            if manifest.get("doi") and output.is_file() and content not in mined:
                mined.add(content)
                candidates.append((str(manifest["doi"]).lower(), output))
    if not candidates:
        return []
    # Matched on the DOI inside the file: a rerun or a local PDF may use
    # another directory name. An unreadable main file still claims its name.
    extracted = set()
    for path in _main_json(root):
        extracted.add(path.parent.name.lower())
        try:
            extracted.add(str(json.loads(path.read_text(encoding="utf-8")).get("doi")).lower())
        except (OSError, ValueError, AttributeError):
            pass
    return [path for doi, path in candidates
            if doi not in extracted and doi_safe(doi) not in extracted]


def find_extracted_json(root=PROJECT_ROOT) -> list[Path]:
    """Every paper's ``extracted_data.json``: the main ones under the
    ``<provider>_LMB_image`` dirs, then the SI of papers that have no main one."""
    return _main_json(root) + find_si_only_json(root)


def find_paper_graphs(root=PROJECT_ROOT) -> list[Path]:
    """The graphs already built for :func:`find_extracted_json`'s papers."""
    main = sorted(Path(root).glob(f"{IMAGE_DIR_GLOB}/*/{KG_FILENAME}"))
    supplementary = [path.with_name(KG_FILENAME) for path in find_si_only_json(root)]
    return main + [path for path in supplementary if path.is_file()]


def build_si_only_graphs(root=PROJECT_ROOT) -> list[Path]:
    """Build the SI-only graphs that are missing or older than their JSON.

    The extraction flow writes a graph beside every main JSON but none for SI,
    which normally reaches the corpus inside the main one.
    """
    from libs.kg.builder import build_from_file

    built = []
    for path in find_si_only_json(root):
        graph_path = path.with_name(KG_FILENAME)
        if graph_path.is_file() and graph_path.stat().st_mtime >= path.stat().st_mtime:
            continue
        try:
            built.append(build_from_file(path)[0])
        except Exception as e:  # one bad file must not stop the merge
            logger.warning("SI-only graph not built for %s: %s", path, e)
    return built


def _parse(graph: Graph, path) -> Graph:
    """Parse Turtle, gzip-compressed or not (snapshots are stored compressed)."""
    path = Path(path)
    if path.suffix == ".gz":
        with gzip.open(path, "rb") as f:
            graph.parse(data=f.read(), format="turtle")
    else:
        graph.parse(str(path), format="turtle")
    return graph


def load_corpus(paths=None, root=PROJECT_ROOT, include_ontology=True) -> Graph:
    """Parse the given per-paper graphs (default: all found under ``root``)."""
    graph = build_ontology_graph() if include_ontology else bind_prefixes(Graph())
    for path in (paths if paths is not None else find_paper_graphs(root)):
        graph.parse(str(path), format="turtle")
    from libs.kg.observations import refresh_observations
    refresh_observations(graph)
    return graph


def write_corpus(graph: Graph, path=None) -> Path:
    path = resolve_corpus_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    graph.serialize(destination=str(path), format="turtle")
    return path


def _is_doi(target: str) -> bool:
    return target.startswith("10.") or target.lower().startswith(("doi:", "https://doi.org/"))


def apply_reviews(graph: Graph, reviews: dict) -> int:
    """Write each decision in force over the node's automatic status; return how many.

    ``reviews`` is ``Store.current_reviews()``: ``{target: {"status", "note"}}``,
    where a target is a DOI (the paper) or a node IRI (one series or
    measurement). A target that is not in the graph is skipped.
    """
    applied = 0
    for target, decision in (reviews or {}).items():
        if _is_doi(target):
            doi = target.split("doi.org/", 1)[-1].removeprefix("doi:")
            node = paper_iri(doi)
        else:
            node = URIRef(target)
        if (node, None, None) not in graph:
            continue
        graph.remove((node, ALIME.reviewStatus, None))
        graph.remove((node, ALIME.reviewNote, None))
        graph.add((node, ALIME.reviewStatus, Literal(decision["status"])))
        if (node, RDF.type, ALIME.Observation) in graph:
            graph.set((node, ALIME.observationReviewOverride, Literal(True)))
        if decision.get("note"):
            graph.add((node, ALIME.reviewNote, Literal(str(decision["note"]))))
        applied += 1
    return applied


def _stored_reviews() -> dict:
    try:
        from libs.monitor.store import Store
        return Store().current_reviews()
    except Exception:
        return {}


def code_version(root=PROJECT_ROOT) -> str:
    """``<short commit>`` of the checkout, ``+dirty`` with uncommitted source edits.

    Compiled ``.pyc`` files are tracked in this repository and change on every
    run, so they do not count as edits.
    """
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root,
                                capture_output=True, text=True, timeout=10).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no", "--", ".",
             ":(exclude)*.pyc"], cwd=root, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return "unknown"
    return (commit or "unknown") + ("+dirty" if dirty else "")


def _paper_entry(graph_path: Path) -> dict:
    """What the manifest records about one paper: identity, dates, checksum."""
    entry = {"graph": str(graph_path)}
    source = graph_path.parent / "extracted_data.json"
    try:
        raw = source.read_bytes()
        data = json.loads(raw)
    except (OSError, ValueError):
        return entry
    entry.update({
        "doi": data.get("doi") or graph_path.parent.name,
        "provider": data.get("provider"),
        "publication_date": data.get("publication_date"),
        "extracted_at": data.get("extracted_at"),
        "json_sha1": hashlib.sha1(raw).hexdigest(),
    })
    return entry


def write_snapshot(graph: Graph, paths, snapshot_dir=None, root=PROJECT_ROOT,
                   snapshot_id: str | None = None) -> dict:
    """Freeze ``graph`` under ``<snapshot_dir>/<id>/`` and describe it; return the manifest.

    The graph gains an ``alime:CorpusSnapshot`` node naming the snapshot, so
    the corpus file written next says which snapshot it is identical to.
    """
    created = datetime.now(timezone.utc)
    snapshot_id = snapshot_id or created.strftime("%Y%m%dT%H%M%SZ")
    target = Path(snapshot_dir or DEFAULT_SNAPSHOT_DIR) / snapshot_id
    target.mkdir(parents=True, exist_ok=True)
    version = code_version(root)
    papers = [_paper_entry(Path(p)) for p in paths]

    node = snapshot_iri(snapshot_id)
    graph.add((node, RDF.type, ALIME.CorpusSnapshot))
    graph.add((node, ALIME.snapshotId, Literal(snapshot_id)))
    graph.add((node, DCTERMS.created, Literal(created.isoformat(timespec="seconds"),
                                              datatype=XSD.dateTime)))
    graph.add((node, ALIME.paperCount, Literal(len(papers))))
    graph.add((node, ALIME.codeVersion, Literal(version)))
    for paper in papers:
        if paper.get("doi"):
            graph.add((node, PROV.hadMember, paper_iri(paper["doi"])))

    with gzip.open(target / SNAPSHOT_GRAPH, "wb") as f:
        f.write(graph.serialize(format="turtle").encode("utf-8"))
    manifest = {
        "snapshot_id": snapshot_id,
        "created_at": created.isoformat(timespec="seconds"),
        "code_version": version,
        "triples": len(graph),
        "papers": papers,
    }
    with open(target / SNAPSHOT_MANIFEST, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    manifest["path"] = str(target)
    return manifest


def list_snapshots(snapshot_dir=None) -> list[dict]:
    """Every snapshot's manifest (without the paper list), oldest first."""
    found = []
    for manifest_path in sorted(Path(snapshot_dir or DEFAULT_SNAPSHOT_DIR).glob(f"*/{SNAPSHOT_MANIFEST}")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        found.append({"snapshot_id": manifest.get("snapshot_id"),
                      "created_at": manifest.get("created_at"),
                      "code_version": manifest.get("code_version"),
                      "papers": len(manifest.get("papers") or []),
                      "triples": manifest.get("triples"),
                      "path": str(manifest_path.parent / SNAPSHOT_GRAPH)})
    return found


def _load_manifest(snapshot, snapshot_dir=None) -> dict:
    path = Path(snapshot)
    if not path.exists():
        path = Path(snapshot_dir or DEFAULT_SNAPSHOT_DIR) / str(snapshot)
    if path.is_dir():
        path = path / SNAPSHOT_MANIFEST
    return json.loads(path.read_text(encoding="utf-8"))


def diff_snapshots(old, new, snapshot_dir=None) -> dict:
    """Papers added, removed and re-extracted between two snapshots.

    Each added paper keeps its publication date, which is what separates
    "the field produced a new result" (recent date) from "an older result was
    ingested late" (old date, new to the corpus).
    """
    before = {p.get("doi"): p for p in _load_manifest(old, snapshot_dir)["papers"] if p.get("doi")}
    after = {p.get("doi"): p for p in _load_manifest(new, snapshot_dir)["papers"] if p.get("doi")}
    added = [after[d] for d in sorted(set(after) - set(before))]
    removed = [before[d] for d in sorted(set(before) - set(after))]
    changed = [after[d] for d in sorted(set(after) & set(before))
               if after[d].get("json_sha1") != before[d].get("json_sha1")]
    return {"added": added, "removed": removed, "re_extracted": changed}


def build_corpus(root=PROJECT_ROOT, path=None, paths=None, store_dir=None,
                 validate: bool = False, reviews=None, snapshot: bool = False,
                 snapshot_dir=None) -> dict:
    """Merge every per-paper graph into the corpus file; return a summary.

    Papers with only supplementary data are included (``"si_only"`` in the
    summary counts them); their graphs are built here when needed.
    Review decisions (``reviews``, default: the ones in ``data/alime.db``)
    are applied over the automatic statuses. With ``snapshot`` the result is
    also frozen under ``snapshot_dir`` (see ``write_snapshot``). With
    ``store_dir`` the merged graph is also loaded (replacing whatever was
    there) into a persistent Oxigraph store; with ``validate`` the SHACL
    shapes are run and their summary included under ``"validation"``.
    """
    if paths is None:
        build_si_only_graphs(root)
        paths = find_paper_graphs(root)
    paths = list(paths)
    supplementary = Path(root) / SUPPLEMENTARY_DIR
    si_only = sum(Path(p).is_relative_to(supplementary) for p in paths)
    graph = load_corpus(paths, root=root)
    decisions = _stored_reviews() if reviews is None else reviews
    applied = apply_reviews(graph, decisions)
    from libs.kg.observations import refresh_observations, write_observations
    refresh_observations(graph, reviews=decisions)
    manifest = write_snapshot(graph, paths, snapshot_dir, root) if snapshot else None
    written = write_corpus(graph, path)
    summary = {"path": str(written), "papers": len(paths), "si_only": si_only,
               "triples": len(graph), "reviews_applied": applied}
    observation_path = written.with_name(written.stem + "_observations.jsonl")
    observation_summary = write_observations(graph, observation_path)
    summary["observations"] = observation_summary["observations"]
    summary["observations_path"] = str(observation_path)
    if manifest is not None:
        summary["snapshot"] = manifest["snapshot_id"]
        summary["snapshot_path"] = manifest["path"]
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
        return _parse(bind_prefixes(Graph()), corpus_path)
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


ELECTROLYTE_METALS = {"lithium": "Li", "sodium": "Na", "zinc": "Zn"}


def electrolyte_inventory_query(metals=()) -> str:
    """Group recipes after selecting matching entries, so each DOI supports the selection."""
    metal_column = metal_filter = ""
    if metals:
        values = []
        for metal in dict.fromkeys(metals):
            symbol = ELECTROLYTE_METALS[metal]
            # Element symbols are case sensitive (NaPF6 vs Nafion). Whole metal
            # names are case insensitive. The same pattern also matches [Zn+2].
            word = "".join(f"[{letter.upper()}{letter}]" for letter in metal)
            pattern = f"(^|[^A-Za-z])({symbol}([^a-z]|$)|{word}([^A-Za-z]|$))"
            values.append(f'("{metal}" "{pattern}")')
        metal_column = '(GROUP_CONCAT(DISTINCT ?metal; separator="; ") AS ?metals) '
        metal_filter = "VALUES (?metal ?pattern) { " + " ".join(values) + " }" + """
          FILTER (EXISTS {
            ?cell alime:hasElectrolyte ?entry ; alime:batteryChemistry ?chemistry .
            FILTER(STRSTARTS(STR(?chemistry), CONCAT(STR(chem:), ?metal, "-")))
          } || EXISTS {
            ?entry alime:hasSalt/(alime:asStated|alime:chemical/(rdfs:label|alime:smiles)) ?salt .
            FILTER(REGEX(STR(?salt), ?pattern))
          } || EXISTS {
            ?entry (alime:asStated|rdfs:label) ?name .
            FILTER(REGEX(STR(?name), ?pattern))
          })
        """
    return """
        SELECT ?electrolyte """ + metal_column + """(SUBSTR(GROUP_CONCAT(DISTINCT ?nameItem; separator=""), 3) AS ?reportedNames)
               (SUBSTR(GROUP_CONCAT(DISTINCT ?doiItem; separator=""), 3) AS ?dois) WHERE {
          {
            SELECT ?entry (GROUP_CONCAT(?part; separator=" + ") AS ?electrolyte) WHERE {
              {
                SELECT DISTINCT ?entry ?component ?part WHERE {
                  VALUES (?link ?role) { (alime:hasSalt "salt") (alime:hasSolvent "solvent")
                                         (alime:hasAdditive "additive") (alime:hasFiller "filler") }
                  ?entry ?link ?component .
                  { ?component alime:asStated ?name }
                  UNION {
                    ?component alime:chemical ?chemical . ?chemical rdfs:label ?name .
                    FILTER NOT EXISTS { ?component alime:asStated ?stated }
                    FILTER NOT EXISTS { ?chemical rdfs:label ?alias . FILTER(STR(?alias) < STR(?name)) }
                  }
                  OPTIONAL {
                    ?component alime:amount ?q .
                    OPTIONAL { ?q alime:value ?v }
                    OPTIONAL { ?q alime:minValue ?lo ; alime:maxValue ?hi }
                    OPTIONAL { ?q alime:asStated ?raw }
                    OPTIONAL { ?q alime:unitLabel ?unit }
                    BIND(COALESCE(STR(?v), CONCAT(STR(?lo), "–", STR(?hi)), STR(?raw)) AS ?amount)
                  }
                  BIND(CONCAT(?role, " ", STR(?name),
                       COALESCE(CONCAT(" (", ?amount, COALESCE(CONCAT(" ", ?unit), ""), ")"), "")) AS ?part)
                } ORDER BY ?entry ?part
              }
            } GROUP BY ?entry
          }
          UNION {
            ?entry a alime:Electrolyte ; (alime:asStated|rdfs:label) ?electrolyte .
            FILTER NOT EXISTS {
              ?entry (alime:hasSalt|alime:hasSolvent|alime:hasAdditive|alime:hasFiller)/
                     (alime:asStated|alime:chemical/rdfs:label) ?name
            }
          }
          """ + metal_filter + """
          OPTIONAL { ?entry (alime:asStated|rdfs:label) ?reported }
          OPTIONAL {
            ?entry (^alime:hasElectrolyte/^alime:hasCell|^alime:observationSubject/alime:inPaper|
                    alime:hasMeasurement/alime:fromTable/^alime:hasTable) ?paper .
            ?paper dcterms:identifier ?doi
          }
          FILTER (!BOUND(?paper) || NOT EXISTS { ?paper alime:reviewStatus "rejected" })
          FILTER NOT EXISTS { ?entry alime:reviewStatus ?status . FILTER(?status IN ("flagged", "rejected")) }
          BIND(COALESCE(CONCAT("; ", STR(?reported)), "") AS ?nameItem)
          BIND(COALESCE(CONCAT("; ", STR(?doi)), "") AS ?doiItem)
        } GROUP BY ?electrolyte ORDER BY ?electrolyte
    """


# Ready-made questions, runnable with ``build_knowledge_graph.py --query <name>``.
CANNED_QUERIES = {
    "observations": """
        SELECT ?doi ?observation ?property ?value ?unit ?kind ?source ?document ?locator WHERE {
          ?observation a alime:Observation ; alime:inPaper ?paper ; alime:measuresProperty/skos:notation ?property ;
            alime:value ?value ; alime:observationKind ?kind ; alime:extractionSource ?source ;
            alime:sourceDocument ?document ; alime:sourceLocator ?locator .
          ?paper dcterms:identifier ?doi .
          OPTIONAL { ?observation alime:unitLabel ?unit }
          FILTER NOT EXISTS { ?observation alime:reviewStatus ?status . FILTER(?status IN ("flagged", "rejected")) }
          FILTER NOT EXISTS { ?paper alime:reviewStatus "rejected" }
        } ORDER BY ?doi ?observation
    """,
    "observation_coverage": """
        SELECT ?doi ?documentRole ?source ?kind ?status (COUNT(DISTINCT ?observation) AS ?count) WHERE {
          ?observation a alime:Observation ; alime:inPaper ?paper ; alime:observationKind ?kind ;
            alime:extractionSource ?source ; alime:reviewStatus ?status ; alime:sourceDocument ?document .
          ?paper dcterms:identifier ?doi . ?document dcterms:type ?documentRole .
        } GROUP BY ?doi ?documentRole ?source ?kind ?status ORDER BY ?doi ?documentRole ?source ?kind ?status
    """,
    "observation_candidates": """
        SELECT ?doi ?observation ?relation ?other WHERE {
          ?observation a alime:Observation ; alime:inPaper/dcterms:identifier ?doi ; ?relation ?other .
          VALUES ?relation { alime:possibleDuplicateOf alime:possibleConflictWith }
          FILTER(STR(?observation) < STR(?other))
        } ORDER BY ?doi ?observation ?other
    """,
    "papers": """
        SELECT ?paper ?title (COUNT(DISTINCT ?series) AS ?series_count) WHERE {
          ?paper a alime:Paper ; alime:hasFigure/alime:hasSeries ?series .
          OPTIONAL { ?paper dcterms:title ?title }
        } GROUP BY ?paper ?title ORDER BY ?paper
    """,
    "electrolytes": electrolyte_inventory_query(),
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
    # Cycling results side by side with how each cell was built, so like is
    # compared with like. Flagged/rejected results and rejected papers are
    # left out; a temperature with a source was not stated (25 °C default).
    "comparable_cycling": """
        SELECT ?doi ?year ?label ?chemistry ?cycleCount ?retention ?format ?configuration
               ?anodeThickness_um ?npRatio ?electrolyteAmount ?electrolyteUnit
               ?temperature ?temperatureSource WHERE {
          ?series alime:retention ?retention ; rdfs:label ?label ; alime:testedCell ?cell .
          ?fig alime:hasSeries ?series . ?paper alime:hasFigure ?fig ; dcterms:identifier ?doi .
          FILTER NOT EXISTS { ?series alime:reviewStatus ?status . FILTER(?status IN ("flagged", "rejected")) }
          FILTER NOT EXISTS { ?paper alime:reviewStatus "rejected" }
          OPTIONAL { ?series alime:cycleCount ?cycleCount }
          OPTIONAL { ?paper alime:publicationYear ?year }
          OPTIONAL { ?cell alime:batteryChemistry/skos:notation ?chemistry }
          OPTIONAL { ?series alime:hasCellDesign ?design .
            OPTIONAL { ?design alime:cellFormat/skos:notation ?format }
            OPTIONAL { ?design alime:cellConfiguration/skos:notation ?configuration }
            OPTIONAL { ?design alime:anodeThickness/alime:value ?anodeThickness_um }
            OPTIONAL { ?design alime:npRatio/alime:value ?npRatio }
            OPTIONAL { ?design alime:electrolyteAmount ?amount .
                       ?amount alime:value ?electrolyteAmount ; alime:unitLabel ?electrolyteUnit } }
          OPTIONAL { ?series alime:underProtocol/alime:temperature ?t . ?t alime:value ?temperature .
                     OPTIONAL { ?t alime:valueSource ?temperatureSource } }
        } ORDER BY DESC(?cycleCount) DESC(?retention)
    """,
    "snapshots": """
        SELECT ?snapshot ?created ?papers ?code WHERE {
          ?s a alime:CorpusSnapshot ; alime:snapshotId ?snapshot ; dcterms:created ?created ;
             alime:paperCount ?papers ; alime:codeVersion ?code .
        } ORDER BY DESC(?created)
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
