"""Bring already-extracted papers up to the current extracted_data.json schema.

New extractions record these automatically; this script adds them to papers
extracted before they existed. No model is called and nothing is re-extracted:

* ``publication_date`` — from data/alime.db, else one OpenAlex/Crossref
  lookup by DOI (skip with ``--offline``);
* ``extracted_at`` — the JSON's modification time, when it was not recorded;
* ``cell_design`` — the paper-level cell-build scan of the experimental
  section, re-read from the paper's XML/PDF on disk;
* every figure series and table/text record completed from it: cell format,
  anode thickness, cathode loading, N/P ratio and electrolyte amount where
  the paper states one value, the configuration inferred from the
  electrodes, and 25 °C where no temperature is stated (each marked with
  ``"source"``). Figures in the pre-schema-4 layout are upgraded first.
* electrode composition and compatible crystal-system/space-group defaults
  from data/cathode_anode_list.csv, preserving explicit paper values, phase
  constraints, lookup provenance and already-extracted recipe metadata.

With --electrodes, also call the configured text LLM on local manuscript and
checksum-verified SI files to recover missing electrode metadata. Figures are
not re-digitized. Only --write updates the CSV and records source quotes.

Without ``--write`` it only reports what it would change. With ``--write``
the original JSON is kept once as ``extracted_data.pre-backfill.json`` and
the paper's knowledge_graph.ttl is rebuilt; add ``--merge`` to rebuild (and
snapshot) the corpus graph afterwards.

With --corrections, only two errors of earlier versions are repaired and
nothing else is filled in: missing titles are looked up by DOI, and battery
details copied onto bulk electrolyte properties are cleared, in SI documents
too. Originals are kept as ``*.pre-corrections.json``.

    python backfill_extracted_data.py                      # every paper, dry run
    python backfill_extracted_data.py --corrections --write
    python backfill_extracted_data.py 'wiley_LMB_image/*' --write
    python backfill_extracted_data.py --write --merge
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

BACKUP_NAME = "extracted_data.pre-backfill.json"
_LEGACY_KEYS = ("source", "target_panels", "method", "model")


def find_content_file(paper_dir: Path, provider: str | None, root: Path = PROJECT_ROOT) -> Path | None:
    """The XML or PDF the paper was extracted from, if it is still on disk.

    Elsevier/Springer XML sits at ``<provider>_LMB_xml/<doi_safe>.xml``; Wiley
    and Open Access PDFs in ``<provider>_LMB_{xml,pdf}/<doi_safe>/``. Older
    downloads spell the DOI with a dash instead of the underscore. Papers
    extracted from a local file keep it in their own output folder, which is
    searched last (see ``_own_content_file``).
    """
    stem = paper_dir.name
    stems = [stem, stem.replace("_", "-", 1)]
    bases = sorted(p for p in root.glob("*_LMB_*") if p.is_dir() and not p.name.endswith("_LMB_image"))
    if provider:
        bases.sort(key=lambda p: not p.name.startswith(f"{provider}_"))
    for suffix in (".xml", ".pdf"):
        for base in bases:
            for name in stems:
                direct = base / f"{name}{suffix}"
                if direct.is_file():
                    return direct
                nested = sorted((base / name).glob(f"*{suffix}")) if (base / name).is_dir() else []
                if nested:
                    return nested[0]
    return _own_content_file(paper_dir)


# Supplementary files that may sit next to a local paper: "mmc1.pdf",
# "..._SI.pdf", "d5dd00516g1.pdf" (RSC ESI).
_SUPPLEMENT_FILE = re.compile(r"(?:^|[\W_])(?:si|esi|supp\w*|mmc\d+)(?:$|[\W_])", re.IGNORECASE)


def _own_content_file(paper_dir: Path) -> Path | None:
    """The paper's XML/PDF in its own output folder, when that choice is unambiguous.

    A file named after the DOI or marked "main" wins; otherwise the folder
    must hold exactly one candidate, so an SI file is never read as the paper.
    """
    if not paper_dir.is_dir():
        return None
    suffix_of_doi = paper_dir.name.split("_", 1)[-1].lower()
    for suffix in (".xml", ".pdf"):
        files = sorted(p for p in paper_dir.glob(f"*{suffix}") if p.is_file())
        named = [p for p in files if p.stem.lower() in (suffix_of_doi, paper_dir.name.lower())
                 or re.search(r"(?:^|[\W_])main(?:$|[\W_])", p.stem, re.IGNORECASE)]
        if named:
            return named[0]
        others = [p for p in files if not _SUPPLEMENT_FILE.search(p.stem)]
        if len(others) == 1:
            return others[0]
    return None


def scan_from_source(paper_dir: Path, provider: str | None):
    """``(scan, note)``: the cell-design scan of the paper's text, or why there is none."""
    content = find_content_file(paper_dir, provider)
    if content is None:
        return None, "source XML/PDF not on disk"
    if not (paper_dir / "captions.json").exists():
        return None, "captions.json missing"
    from libs.Preprocess import Preprocessing
    from libs.records.finalize import scan_paper
    try:
        pp = Preprocessing(str(content), provider=provider or "openalex",
                           image_base_dir=paper_dir.parent, paper_image_dir=paper_dir)
    except Exception as e:
        return None, f"could not read {content.name}: {e}"
    return scan_paper(pp), f"read {content.relative_to(PROJECT_ROOT)}"


def upgrade_legacy_figures(data: dict) -> int:
    """Map pre-schema-4 VLM figures onto the current per-series layout; return how many."""
    from libs.figure.vlm_digitizer import normalize_vlm_result
    upgraded = 0
    for key, entry in list((data.get("graph_digitization") or {}).items()):
        if not isinstance(entry, dict):
            continue
        version = entry.get("schema_version")
        if isinstance(version, int) and version >= 4:
            continue
        series = entry.get("series") or []
        is_ocr = entry.get("method") == "ocr" or "x_axis" in entry or any(
            isinstance(s, dict) and "points" in s and "data_points" not in s for s in series)
        if is_ocr:
            continue           # MatGD output has no cell description to complete
        result = normalize_vlm_result(entry)
        for field in _LEGACY_KEYS:
            if field in entry:
                result[field] = entry[field]
        data["graph_digitization"][key] = result
        upgraded += 1
    return upgraded


def count_filled(data) -> Counter:
    """Values the pipeline filled in (anything carrying a ``"source"``), by field."""
    counts: Counter = Counter()

    def walk(node, key=None):
        if isinstance(node, dict):
            if key is not None and node.get("source") in ("paper_text", "inferred", "default") \
                    and "value" in node:
                counts[key] += 1
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, list):
            for item in node:
                walk(item, key)

    for section in ("graph_digitization", "table_extraction", "text_measurements"):
        walk(data.get(section))
    return counts


def backfill_paper(json_path: Path, store, offline: bool, write: bool, *, electrode_llm=None) -> dict:
    from libs.records.finalize import finalize_extracted
    from libs.records.paper_meta import fetch_publication_date, normalize_date

    paper_dir = json_path.parent
    data = json.loads(json_path.read_text(encoding="utf-8"))
    report = {"paper": f"{paper_dir.parent.name}/{paper_dir.name}"}
    doi = data.get("doi") or paper_dir.name
    if "/" not in doi and re.match(r"^10\.\d{4,9}[-_]", doi):
        # A local PDF named after its DOI ("10.1002-aenm.71422"): the first
        # separator stands for the slash.
        doi = re.sub(r"^(10\.\d{4,9})[-_]", r"\1/", doi)

    if not normalize_date(data.get("publication_date")):
        found = normalize_date(store.get_publication_date(doi)) if store else None
        if not found and not offline:
            found = fetch_publication_date(doi)
        if found:
            data["publication_date"] = found
            if write and store:
                store.set_publication_date(doi, found)
        report["published"] = found or "not found"
    else:
        report["published"] = data["publication_date"]

    if not data.get("extracted_at"):
        data["extracted_at"] = datetime.fromtimestamp(
            json_path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")

    if not isinstance(data.get("cell_design"), dict):
        scan, note = scan_from_source(paper_dir, data.get("provider"))
        if scan is not None:
            data["cell_design"] = scan
        report["design scan"] = note
    else:
        report["design scan"] = "already present"
    scan = data.get("cell_design") or {}
    report["paper-level design"] = ", ".join(
        f"{k}={v.get('value')}{' ' + v['unit'] if v.get('unit') else ''}"
        for k, v in (scan.get("fields") or {}).items()) or "-"
    if scan.get("ambiguous"):
        report["ambiguous"] = ", ".join(f"{k}: {'/'.join(map(str, v))}"
                                        for k, v in scan["ambiguous"].items())

    before = count_filled(data)
    upgraded = upgrade_legacy_figures(data)
    if electrode_llm is not None:
        from libs.figure.electrodes import scan_source
        context = {"facts": [], "diagnostics": []}
        content = find_content_file(paper_dir, data.get("provider"))
        sources = [(content, "main", "")] if content else []
        manifest_path = (data.get("supplementary_summary") or {}).get("manifest_path")
        if manifest_path and Path(manifest_path).is_file():
            from libs.supplementary.manifest import reusable
            from libs.supplementary.models import normalize_doi
            manifest_path = Path(manifest_path)
            manifest = json.loads(manifest_path.read_text())
            if normalize_doi(manifest["doi"]) != normalize_doi(doi):
                raise ValueError("SI manifest parent DOI mismatch")
            for asset in manifest.get("assets", []):
                if (asset.get("eligible") and asset.get("status") == "downloaded"
                        and asset.get("format") in {"pdf", "docx"}
                        and asset.get("parent_doi") == manifest["doi"]
                        and reusable(manifest_path.parent, asset)):
                    sources.append((manifest_path.parent / asset["path"], asset["id"], asset["sha256"]))
        for source, asset_id, sha256 in sources:
            try:
                result = scan_source(source, electrode_llm, asset_id=asset_id, sha256=sha256)
                context["facts"].extend(result["facts"])
                context["diagnostics"].extend(result["diagnostics"])
            except Exception as exc:
                context["diagnostics"].append({"asset_id": asset_id, "error": type(exc).__name__})
        if not sources:
            context["diagnostics"].append({"error": "No local manuscript or verified SI files"})
        data["electrode_context"] = context
        report["electrode scan"] = f"{len(context['facts'])} facts, {len(context['diagnostics'])} diagnostics"
    finalize_extracted(data)
    from libs.figure.electrodes import annotate_electrodes, iter_blocks
    annotate_electrodes(data, update_table=write)
    report["electrode compositions"] = sum(
        bool((block.get("cell_components") or {}).get(role, {}).get("composition"))
        for block in iter_blocks(data) for role in ("cathode", "anode")
        if isinstance((block.get("cell_components") or {}).get(role), dict))
    filled = count_filled(data) - before
    report["legacy figures upgraded"] = upgraded
    report["filled"] = ", ".join(f"{k} x{n}" for k, n in filled.most_common()) or "-"

    if write:
        backup = paper_dir / BACKUP_NAME
        if not backup.exists():
            shutil.copy2(json_path, backup)
        json_path.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")
        from libs.kg import write_paper_graph
        write_paper_graph(data, paper_dir)
    return report


def _correct(job):
    """One paper or SI manifest, for a worker process."""
    from libs.records.corrections import Busy, correct_paper, correct_supplementary
    kind, path, title, si_directories, write = job
    try:
        if kind == "si":
            return correct_supplementary(path, write)
        return [correct_paper(path, title, si_directories, write)]
    except Busy as e:
        return [{"path": str(path), "skipped": str(e)}]
    except Exception as e:
        return [{"path": str(path), "error": f"{type(e).__name__}: {e}"}]


def run_corrections(paths, *, supplementary: bool, write: bool, offline: bool, jobs: int = 3) -> int:
    from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
    from libs import paper_registry
    from libs.monitor.extractions import supplementary_dirs, sync_paper
    from libs.monitor.store import Store
    from libs.records.corrections import full_doi, lacks_title
    from libs.records.paper_meta import fetch_title

    dois, untitled = {}, set()
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        dois[path] = full_doi(data.get("doi") or path.parent.name)
        if lacks_title(data):
            untitled.add(dois[path])
    titles = {}
    if untitled and not offline:
        with ThreadPoolExecutor(3) as pool:
            titles = dict(zip(sorted(untitled), pool.map(fetch_title, sorted(untitled))))

    # Papers before SI files: both take a paper's SI lock.
    main_jobs = [("main", p, titles.get(d), supplementary_dirs(d), write) for p, d in dois.items()]
    manifests = sorted((PROJECT_ROOT / "data" / "supplementary").glob("*/manifest.json")) if supplementary else []
    reports = []
    with ProcessPoolExecutor(jobs) as pool:
        for batch in (main_jobs, [("si", m, None, (), write) for m in manifests]):
            reports += [r for result in pool.map(_correct, batch) for r in result]

    totals: Counter = Counter(untitled=len(untitled), titles_not_found=sum(not titles.get(d) for d in untitled))
    for report in reports:
        for outcome in ("error", "skipped"):
            if outcome in report:
                totals[outcome] += 1
                print(f"{outcome.upper()} {report['path']}: {report[outcome]}")
        if report.get("title"):
            totals["titles"] += 1
            print(f"TITLE {report['doi']}: {report['title']}")
        if report.get("dropped"):
            totals["files with borrowed details"] += 1
            totals["fields cleared"] += sum(report["dropped"].values())
            print(f"CLEAR {report['path']}: {report['dropped']}")
    for doi in sorted(d for d in untitled if not titles.get(d)):
        print(f"NO TITLE FOUND {doi}")

    if write:
        store, rows = Store(), paper_registry.load()
        # By the DOI as recorded: a local PDF may be listed as "10.1002-bte2.1",
        # in a folder of that name, which only its explicit path finds.
        files: dict[str, list[str]] = {}
        for report in reports:
            if report.get("title") or report.get("dropped"):
                files.setdefault(report["doi"], []).append(report["path"])
        for doi, changed in sorted(files.items()):
            title = titles.get(full_doi(doi))
            # Only papers already listed: a new row would queue one for extraction.
            if title and store.get_paper(doi):
                store.register_paper(doi, title=title)
            if title and not (rows.get(doi.lower()) or {"title": "-"})["title"]:
                paper_registry.update(doi, {"title": title})
            sync_paper(full_doi(doi), changed, store=store)
    print(f"\n{len(paths)} paper(s): " + ", ".join(f"{k} {v}" for k, v in totals.items())
          + ("" if write else ". Dry run: nothing written (--write)."))
    return 1 if totals["error"] else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog=__doc__)
    parser.add_argument("paper_dirs", nargs="*",
                        help="Paper directories (globs allowed); default: every *_LMB_image/* paper")
    parser.add_argument("--write", action="store_true",
                        help="Save the updated JSON (original kept once as "
                             f"{BACKUP_NAME}) and rebuild knowledge_graph.ttl")
    parser.add_argument("--offline", action="store_true",
                        help="Do not look publication dates up on OpenAlex/Crossref")
    parser.add_argument("--electrodes", action="store_true",
                        help="Scan local main/SI text with the configured LLM for electrode metadata")
    parser.add_argument("--corrections", action="store_true",
                        help="Only add missing titles and clear borrowed cell details; fill nothing in")
    parser.add_argument("--merge", action="store_true",
                        help="With --write: rebuild and snapshot data/alime_kg.ttl afterwards")
    args = parser.parse_args(argv)

    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env")
    electrode_llm = None
    if args.electrodes:
        from libs.llm import build_text_llm
        electrode_llm = build_text_llm()

    if args.paper_dirs:
        dirs = [Path(m) for pattern in args.paper_dirs for m in glob.glob(pattern)]
        paths = [d / "extracted_data.json" if d.is_dir() else d for d in dirs]
    else:
        paths = sorted(PROJECT_ROOT.glob("*_LMB_image/*/extracted_data.json"))
    paths = [p for p in paths if p.name == "extracted_data.json" and p.is_file()]
    if not paths:
        print("No extracted_data.json files found.")
        return 1
    if args.corrections:
        return run_corrections(paths, supplementary=not args.paper_dirs, write=args.write, offline=args.offline)

    try:
        from libs.monitor.store import Store
        store = Store()
    except Exception as e:
        print(f"Provenance database unavailable ({e}); dates come from the network only.")
        store = None

    totals: Counter = Counter()
    for path in paths:
        try:
            report = backfill_paper(path, store, args.offline, args.write, electrode_llm=electrode_llm)
        except Exception as e:
            report = {"paper": str(path.parent), "error": str(e)}
            totals["failed"] += 1
        print("\n".join([f"── {report.pop('paper')}"] + [f"   {k}: {v}" for k, v in report.items()]))
        totals["papers"] += 1
        totals["dated"] += report.get("published") not in (None, "not found")
    print(f"\n{totals['papers']} paper(s); {totals['dated']} with a publication date; "
          f"{totals['failed']} failed." + ("" if args.write else " Dry run: nothing written (--write)."))

    if args.write and args.merge:
        from libs.kg import build_corpus, resolve_store_dir
        summary = build_corpus(PROJECT_ROOT, store_dir=resolve_store_dir(), snapshot=True)
        print(f"Corpus: {summary['papers']} paper(s), {summary['triples']} triples -> "
              f"{summary['path']} (snapshot {summary.get('snapshot')})")
    return 1 if totals["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
