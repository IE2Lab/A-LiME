"""Mirror the extracted content on disk into ``data/alime.db``.

``extracted_data.json`` and its siblings stay the source of truth; this
module copies what they hold into the store's content tables
(``extraction_files``, ``extraction_units``, ``extraction_records``,
``record_chemicals``, ``record_measurements``; see ``libs.monitor.store``) so
the corpus can be queried with SQL:

* every digitized figure series, table row and in-text statement, with its
  chemistry, electrodes, electrolyte class, figures of merit and full JSON;
* each record's solvents / salts / additives / fillers, classified by
  functional group and anion family;
* every measured value of the table and text rows;
* the Supplementary Information beyond those records: every SI file found
  (``supplementary_files``, from each ``manifest.json``), the facts mined
  from it to guide the main extraction (``supplementary_facts``) and the
  chemical structures recognised in figure images (``figure_structures``,
  main article too); figure captions come from each run's ``captions.json``.

What is read and how copies are merged is exactly ``corpus_stats.py``'s
(main article, SI runs, embedded SI copies, benchmark predictions; one copy
per figure / table / text block), so the database and the corpus report
always agree.

Kept up to date automatically: ``download_and_extract.run_download_and_extraction``
- the path every entry point takes (``download_and_extract.py``,
``run_search_and_extract.py``, ``flows/alime_flow.py``, the MCP server) -
syncs the paper it just processed, and the search script and the flow
re-sync the whole corpus at the end of each run, which also picks up files
edited by hand or by the backfill/repair scripts. To rebuild by hand::

    python -m libs.monitor.extractions sync             # everything on disk (+ papers from the registry)
    python -m libs.monitor.extractions sync --doi 10.1038/s41467-025-63902-4
    python -m libs.monitor.extractions status           # what the database holds

``sync`` without ``--doi`` also adds a ``papers`` row for every DOI in
``data/paper_registry.csv`` that has none (``--no-papers`` to skip), so
papers extracted with ``download_and_extract.py`` before it recorded runs
are known to the search flow. Existing rows are never changed.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import sys
from pathlib import Path

from .store import Store

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

_ROLES = (("solvent", "solvents"), ("salt", "salts"), ("additive", "additives"), ("filler", "fillers"))
# Where a registry ``output_path`` lives -> ``papers.provider``.
_PROVIDER_DIRS = {"elsevier_LMB_image": "elsevier", "springer_LMB_image": "springer",
                  "wiley_LMB_image": "wiley", "openalex_LMB_image": "openalex",
                  "local_LMB_image": "local", "benchmark_LMB_image": "benchmark"}


def _cs():
    """``corpus_stats`` (a top-level script) imported on first use."""
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    import corpus_stats
    return corpus_stats


def _store(store: Store | None) -> Store | None:
    if store is not None:
        return store
    from .issues import get_store
    return get_store()   # None when A_LIME_MONITOR=off


# --------------------------------------------------------------------------
# Rows
# --------------------------------------------------------------------------

def _json(value) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False)


def _float(value) -> float | None:
    """A plain number, else ``None`` (ranges, lists and prose stay in the JSON)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _text(value) -> str | None:
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text.strip() or None


def _first(values):
    return values[0] if values else None


# A structure established from the paper itself; the table's entry for the same
# abbreviation may be another compound ("MA": methyl acetate or malic acid).
_PAPER_SOURCES = {"paper_resolution", "repair", "figure_structure", "supplementary_structure",
                  "supplementary_name", "main_text_name"}


def chemical_rows(electrolyte: dict, doi: str) -> list[dict]:
    """``record_chemicals`` rows for one record's electrolyte."""
    cs = _cs()
    rows = []
    for role, key in _ROLES:
        for item in electrolyte.get(key) or []:
            if not cs._names([item]):
                continue
            name, smiles = item["name"].strip(), item.get("SMILES")
            if role == "solvent":
                label, cls, cation = cs._solvent_label(name), "; ".join(cs.classify_solvent(name, smiles, doi)), None
            elif role == "salt":
                label, cls, cation = cs._salt_label(name), cs.classify_salt(name, smiles, doi), cs.salt_cation(name, smiles, doi)
            else:
                label, cls, cation = name, None, None
            amount = item.get("concentration") if item.get("concentration") is not None else item.get("amount")
            rows.append({
                "role": role, "name": name, "label": label,
                "smiles": (item.get("smiles_source") in _PAPER_SOURCES
                           and cs.resolve_smiles(None, smiles, doi, solvent=role != "salt")
                           or cs.resolve_smiles(name, smiles, doi, solvent=role != "salt")),
                "class": cls, "cation": cation, "amount": _float(amount), "unit": _text(item.get("unit")),
            })
    return rows


def measurement_rows(row: dict) -> list[dict]:
    """``record_measurements`` rows for one table row or in-text statement."""
    cs = _cs()
    out = []
    for m in row.get("measurements") or []:
        if not isinstance(m, dict):
            continue
        fom, _ = cs.normalize_property_fom(m.get("property_fom"), m.get("property_as_stated"), m.get("unit"))
        out.append({
            "property_fom": ", ".join(fom) or None,
            "property_as_stated": _text(m.get("property_as_stated")),
            "value": _float(m.get("value")), "unit": _text(m.get("unit")),
            "canonical_value": _float(m.get("canonical_value")), "canonical_unit": _text(m.get("canonical_unit")),
            "value_as_stated": _text(m.get("value_as_stated")), "qualifier": _text(m.get("qualifier")),
        })
    return out


def unit_rows(origin: str, key: str, unit: dict, kind: str, path: str, doi: str) -> dict:
    """One ``extraction_units`` row, with its ``records`` (and their chemicals and measurements)."""
    cs = _cs()
    figure = origin == "figure"
    source = unit.get("source") if isinstance(unit.get("source"), dict) else {}
    items = [i for i in cs._unit_items(origin, unit) if isinstance(i, dict)]
    flats = cs._figure_records(unit, doi) if figure else cs._row_records(unit, doi)
    legacy = (unit.get("metadata") or {}).get("electrolyte_details") or {} if figure and not unit.get("schema_version") else None
    records = []
    for index, (item, flat) in enumerate(zip(items, flats)):
        electrolyte = legacy if legacy is not None else (item.get("electrolyte") or {})
        work = item.get("is_this_work")
        records.append({
            "origin": origin, "unit_key": key, "record_index": index,
            "label": _text(item.get("label")),
            "panel": _text(item.get("panel")) if figure else None,
            "battery_chemistry": _json(flat["battery_chemistry"]),
            "cathode": _first(flat["cathode"]), "anode": _first(flat["anode"]),
            "electrolyte_class": _first(flat["electrolyte_class"]),
            "property_fom": _json(flat["property_fom"]),
            "x_quantity": _first(flat["x_quantity"]),
            "is_this_work": None if figure or work is None else int(bool(work)),
            "n_points": len(item.get("data_points") or []) if figure else None,
            "n_measurements": None if figure else flat["measurements"],
            "content": _json(item),
            "chemicals": chemical_rows(electrolyte, doi),
            "measurements": [] if figure else measurement_rows(item),
        })
    label = (unit.get("original_label") or key) if figure else (source.get("label") or key)
    caption = unit.get("caption") if figure else source.get("caption")
    if figure and not caption:
        caption = figure_caption(path, unit.get("original_label"), key)
    return {
        "origin": origin, "unit_key": key, "label": _text(label),
        "caption": _text(caption),
        "source_kind": kind, "source_path": path,
        "schema_version": unit.get("schema_version") if isinstance(unit.get("schema_version"), int) else None,
        "method": _text(unit.get("method")), "model": _text(unit.get("model")),
        "n_records": len(records),
        "meta": _json({k: v for k, v in unit.items() if k not in ("series", "rows")}),
        "records": records,
    }


def _label_key(label) -> str:
    """``Figure 1`` / ``Fig. 1`` / ``Figure1`` -> ``fig1``; ``Supplementary Fig. 14`` -> ``supplementaryfig14``."""
    return re.sub(r"[\s.]+", "", str(label or "").lower()).replace("figure", "fig")


@functools.lru_cache(maxsize=256)
def _captions(path: str, mtime: float) -> dict[str, str]:
    try:
        entries = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    out = {}
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get("caption"):
            for name in (entry.get("original_label"), entry.get("label")):
                if name:
                    out.setdefault(_label_key(name), entry["caption"])
    return out


@functools.lru_cache(maxsize=256)
def _article_captions(path: str, mtime: float) -> dict[str, str]:
    article = _read(Path(path))
    figures = article.get("figures") if isinstance(article, dict) else None
    return {_label_key(f"fig{f['number']}"): f["caption"] for f in figures or []
            if isinstance(f, dict) and f.get("number") and f.get("caption")}


def figure_caption(source_path: str, original_label, key: str) -> str | None:
    """A figure's caption from the ``captions.json`` beside the file it came from
    (a benchmark prediction: its paper's ``article.json``)."""
    if "#" in source_path:
        return None
    source = Path(source_path).resolve()
    if source.parent.parent.name == "pred":
        article = source.parents[2] / "article.json"
        if article.is_file():
            return _article_captions(str(article), article.stat().st_mtime).get(_label_key(key))
        return None
    captions_path = source.parent / "captions.json"
    if not captions_path.is_file():
        return None
    captions = _captions(str(captions_path), captions_path.stat().st_mtime)
    for name in (original_label, key):
        if name and _label_key(name) in captions:
            return captions[_label_key(name)]
    return None


def paper_rows(paper: dict, synced_at: str) -> tuple[list[dict], list[dict]]:
    """``(files, units)`` for ``Store.replace_paper_content`` from a ``corpus_stats.load_papers`` paper."""
    cs = _cs()
    doi = paper["doi"]
    files = [{"path": f["path"], "kind": f["kind"], "provider": _text(f.get("provider")), "title": f.get("title"),
              "mtime": f.get("mtime"), "used": int(bool(f.get("used"))), "synced_at": synced_at}
             for f in paper.get("files") or []]
    units = []
    for origin in cs.ORIGINS:
        for key, unit in (paper["units"].get(origin) or {}).items():
            if isinstance(unit, dict):
                units.append(unit_rows(origin, key, unit, paper["unit_kinds"][origin][key],
                                       paper["unit_paths"][origin][key], doi))
    return files, units


# --------------------------------------------------------------------------
# Supplementary Information
# --------------------------------------------------------------------------

def _safe(doi: str) -> str:
    return doi.strip().lower().replace("/", "_")


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _repo_path(path: Path) -> str:
    return os.path.relpath(path, _cs().PROJECT_ROOT)


def supplementary_dirs(doi: str) -> list[Path]:
    """``data/supplementary/<doi>--<hash>/`` directories of one paper."""
    root = _cs().PROJECT_ROOT / "data" / "supplementary"
    safe = _safe(doi)
    return sorted(d for d in root.glob("*") if d.is_dir() and d.name.lower().split("--")[0] == safe)


def file_rows(directory: Path) -> list[dict]:
    """``supplementary_files`` rows from one paper's ``manifest.json``."""
    manifest_path = directory / "manifest.json"
    manifest = _read(manifest_path)
    if not isinstance(manifest, dict):
        return []
    discovery = (manifest.get("discovery") or {}).get("status") if isinstance(manifest.get("discovery"), dict) else None
    rows = []
    for asset in manifest.get("assets") or []:
        if not isinstance(asset, dict) or not asset.get("id"):
            continue
        extraction = asset.get("extraction") if isinstance(asset.get("extraction"), dict) else {}
        local = directory / asset["path"] if asset.get("path") else None
        rows.append({
            "asset_id": asset["id"], "manifest_path": _repo_path(manifest_path),
            "label": _text(_first(asset.get("labels") or [])), "role": _text(asset.get("role")),
            "format": _text(asset.get("format") or asset.get("format_hint")), "status": _text(asset.get("status")),
            "url": _text(asset.get("final_url") or asset.get("current_url") or _first(asset.get("urls") or [])),
            "path": _repo_path(local) if local else None,
            "bytes": asset.get("bytes") if isinstance(asset.get("bytes"), int) else None,
            "sha256": _text(asset.get("sha256")), "downloaded_at": _text(asset.get("downloaded_at")),
            "last_error": _text(asset.get("last_error")), "superseded_by": _text(asset.get("superseded_by")),
            "members": _json(asset.get("members")) if asset.get("members") else None,
            "extraction_status": _text(extraction.get("status")), "discovery_status": _text(discovery),
        })
    return rows


def fact_rows(directory: Path, applied_fingerprints=frozenset()) -> list[dict]:
    """``supplementary_facts`` rows from every ``context/<id>/context.json`` of one paper."""
    rows = []
    for path in sorted(directory.glob("context/*/context.json")):
        context = _read(path)
        if not isinstance(context, dict):
            continue
        applied = int(bool(context.get("fingerprint")) and context.get("fingerprint") in applied_fingerprints)
        for fact in context.get("facts") or []:
            if not isinstance(fact, dict):
                continue
            evidence = fact.get("evidence") if isinstance(fact.get("evidence"), dict) else {}
            value = fact.get("value")
            rows.append({
                "context_path": _repo_path(path), "applied": applied,
                "kind": _text(fact.get("kind")), "target": _text(fact.get("target")), "field": _text(fact.get("field")),
                "value": value if isinstance(value, str) else _json(value),
                "asset_id": _text(evidence.get("asset_id")),
                "location": _text(evidence.get("location") or evidence.get("passage_id")),
                "quote": _text(evidence.get("quote")),
            })
    return rows


def structure_rows(results_files: list[tuple[str, Path]]) -> list[dict]:
    """``figure_structures`` rows from ``(source_kind, results.json)`` pairs, in order of preference.

    The same molecule recognised twice (an SI figure processed for the
    context and again for extraction) is kept once: same source image, page,
    box and SMILES.
    """
    rows, seen = [], set()
    for kind, path in results_files:
        document = _read(path)
        if not isinstance(document, dict):
            continue
        for result in document.get("results") or []:
            if not isinstance(result, dict):
                continue
            box = result.get("box_pixels")
            key = (document.get("source_sha256"), result.get("page"),
                   tuple(box) if isinstance(box, list) else box, result.get("canonical_smiles"))
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                "source_kind": kind, "results_path": _repo_path(path), "figure": path.parent.name,
                "molecule_id": _text(result.get("id")), "label": _text(result.get("label")),
                "page": result.get("page") if isinstance(result.get("page"), int) else None,
                "raw_smiles": _text(result.get("raw_smiles")), "canonical_smiles": _text(result.get("canonical_smiles")),
                "formula": _text(result.get("formula")),
                "confidence": _float(result.get("confidence")),
                "detector_confidence": _float(result.get("detector_confidence")),
                "valid": None if result.get("valid") is None else int(bool(result.get("valid"))),
                "status": _text(result.get("status")),
                "needs_review": None if result.get("needs_review") is None else int(bool(result.get("needs_review"))),
                "warnings": _json(result.get("warnings") or []),
            })
    return rows


def supplementary_rows(doi: str, paper: dict | None = None) -> dict[str, list[dict]]:
    """Rows for ``Store.SUPPLEMENTARY_TABLES`` of one paper.

    ``paper`` (from ``corpus_stats.load_papers``) supplies the main-article
    folders, whose recognised structures are included, and the SI context
    fingerprints its extraction was given.
    """
    directories = supplementary_dirs(doi)
    main_files = [Path(f["path"]).resolve() for f in (paper or {}).get("files") or []
                  if f["kind"] == "main" and "#" not in f["path"]]
    applied = frozenset(f.get("context_fingerprint") for f in (paper or {}).get("files") or []
                        if f.get("context_fingerprint"))
    results = [("main", p) for f in main_files for p in sorted(f.parent.glob("structures/*/results.json"))]
    for d in directories:
        results += [("supplementary", p) for p in sorted(d.glob("extraction/*/structures/*/results.json"))]
    for d in directories:
        results += [("supplementary_context", p) for p in sorted(d.glob("context/*/*/structures/*/results.json"))]
    files = {}
    for d in directories:
        for row in file_rows(d):
            files.setdefault(row["asset_id"], row)
    return {
        "supplementary_files": list(files.values()),
        "supplementary_facts": [row for d in directories for row in fact_rows(d, applied)],
        "figure_structures": structure_rows(results),
    }


def supplementary_dois() -> set[str]:
    """DOIs that have a ``data/supplementary/`` directory with a manifest."""
    cs = _cs()
    dois = set()
    for manifest in (cs.PROJECT_ROOT / "data" / "supplementary").glob("*/manifest.json"):
        doc = _read(manifest)
        doi = doc.get("doi") if isinstance(doc, dict) else None
        dois.add(cs.normalize_doi(doi or manifest.parent.name.split("--")[0]))
    return dois


# --------------------------------------------------------------------------
# Syncing
# --------------------------------------------------------------------------


def paths_for_doi(doi: str, extra_paths=(), **discover) -> list[str]:
    """The extraction files of one paper: those under a directory named after
    the DOI (``10.1038_x``, ``10.1038_x--<hash>``), plus ``extra_paths``."""
    cs = _cs()
    safe = _safe(doi)
    paths = [p for p in cs.discover_paths(**discover)
             if any(part.lower().split("--")[0] == safe for part in Path(p).relative_to(cs.PROJECT_ROOT).parts)]
    for extra in extra_paths:
        candidate = Path(extra)
        if not candidate.is_absolute():
            candidate = cs.PROJECT_ROOT / candidate
        if candidate.is_file() and str(candidate) not in paths:
            paths.append(str(candidate))
    return sorted(paths)


def _tracked(store: Store) -> set[str]:
    with store._connect() as conn:
        return {row[0] for row in conn.execute("SELECT output_path FROM papers WHERE output_path IS NOT NULL")}


def sync_paper(doi: str, extra_paths=(), store: Store | None = None) -> dict | None:
    """Replace one paper's content in the database with what is on disk now.

    ``extra_paths`` adds files the DOI-named directories would miss (a
    local PDF extracted under its file stem). A paper with nothing left on
    disk loses its content rows. Returns the row counts, or ``None`` when
    monitoring is off.
    """
    store = _store(store)
    if store is None:
        return None
    cs = _cs()
    from .store import _now
    key = cs.normalize_doi(doi)
    papers = [p for p in cs.load_papers(paths_for_doi(doi, extra_paths), _tracked(store)) if p["doi"] == key]
    paper = papers[0] if papers else None
    files, units = paper_rows(paper, _now()) if paper else ([], [])
    return store.replace_paper_content(key, files, units, supplementary_rows(key, paper))


def sync_all(store: Store | None = None, **discover) -> dict | None:
    """Re-sync every paper on disk and drop papers that are no longer there.

    ``discover`` is passed to ``corpus_stats.discover_paths``
    (``supplementary``, ``benchmark_run``). Returns totals, or ``None`` when
    monitoring is off.
    """
    store = _store(store)
    if store is None:
        return None
    cs = _cs()
    from .store import _now
    stamp = _now()
    papers = {p["doi"]: p for p in cs.load_papers(cs.discover_paths(**discover), _tracked(store))}
    if discover.get("supplementary", True):
        papers.update({doi: None for doi in supplementary_dois() if doi not in papers})
    totals = dict.fromkeys(("papers", "files", "units", "records", "chemicals", "measurements",
                            *Store.SUPPLEMENTARY_TABLES, "removed"), 0)
    for doi, paper in papers.items():
        files, units = paper_rows(paper, stamp) if paper else ([], [])
        si = supplementary_rows(doi, paper) if discover.get("supplementary", True) else None
        for name, n in store.replace_paper_content(doi, files, units, si).items():
            totals[name] += n
        totals["papers"] += 1
    for gone in store.content_dois() - set(papers):
        store.replace_paper_content(gone, [], [])
        totals["removed"] += 1
    return totals


def backfill_papers(store: Store | None = None, registry_path=None) -> list[str]:
    """Add a ``papers`` row for every registry DOI the database does not know.

    Status, title, output path, attempts and timestamps come from
    ``data/paper_registry.csv``; a DOI already in ``papers`` is left alone.
    Returns the DOIs added.
    """
    store = _store(store)
    if store is None:
        return []
    from libs import paper_registry
    added = []
    for row in paper_registry.load(registry_path).values():
        doi, status = (row.get("doi") or "").strip(), (row.get("status") or "").strip()
        if not doi or not status:
            continue
        output_path = row.get("output_path") or None
        provider = _PROVIDER_DIRS.get(Path(output_path).parts[0]) if output_path else None
        try:
            attempts = max(1, int(row.get("attempts") or 1))
        except ValueError:
            attempts = 1
        if store.import_paper(doi, status, title=row.get("title") or None, provider=provider,
                              output_path=output_path, attempts=attempts,
                              first_seen_at=row.get("first_recorded_at") or None,
                              last_attempt_at=row.get("last_updated_at") or None,
                              last_error=row.get("last_error") or None):
            added.append(doi)
    return added


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("sync", help="copy the extracted content on disk into the database")
    p.add_argument("--doi", action="append", help="only this paper (repeatable)")
    p.add_argument("--no-papers", action="store_true",
                   help="do not add papers rows from data/paper_registry.csv")
    p.add_argument("--db", help="database file (default: A_LIME_DB or data/alime.db)")
    s = sub.add_parser("status", help="row counts of the content tables")
    s.add_argument("--db", help="database file (default: A_LIME_DB or data/alime.db)")
    args = parser.parse_args(argv)

    store = Store(args.db)
    if args.command == "status":
        print(json.dumps({"database": str(store.path), **store.content_counts(),
                          "papers_by_status": store.counts_by_status()}, indent=2))
        return 0
    if args.doi:
        for doi in args.doi:
            print(f"{doi}: {sync_paper(doi, store=store)}")
    else:
        print(json.dumps({"database": str(store.path), **sync_all(store=store)}, indent=2))
        if not args.no_papers:
            added = backfill_papers(store)
            print(f"papers rows added from the registry: {len(added)}" + (f" ({', '.join(added)})" if added else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
