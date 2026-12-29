"""Apply the separator, binder, current-collector and carbon name tables to extracted papers.

The tables are ``separator_list.csv``, ``binder_list.csv``,
``current_collector_list.csv`` and ``conductive_additive_list.csv`` in
``data/``. Every component's name is looked up again from its reported wording
(``as_stated``, never changed), and its grade is added as ``product``. No model
is called. Names the tables do not know go to the review list,
``data/component_review.csv``.

Without ``--write`` nothing is changed: every name change and the review list
are written to ``--report`` for inspection. With ``--write`` each changed file
keeps its original once as ``*.pre-components.json``, and the paper's graph and
its rows in ``data/alime.db`` are refreshed; add ``--merge`` to rebuild the
corpus graph.

    python update_component_names.py                        # every paper, dry run
    python update_component_names.py --write --merge
    python update_component_names.py --apply-review         # preview the decisions
    python update_component_names.py --apply-review --write # edit the tables, then update papers
"""

from __future__ import annotations

import argparse
import csv
import glob
import html
import json
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from libs.components import review  # noqa: E402

BACKUP = "pre-components"
DEFAULT_REPORT = PROJECT_ROOT / "reports" / "component_names"
CHANGE_COLUMNS = ("role", "as_stated", "old_name", "new_name", "product", "n_papers", "n_records", "dois")


def source_text(path: Path | None) -> list[str]:
    """A PDF's or XML's text, for the sentence shown beside a name; ``[]`` if it cannot be read."""
    if path is None or path.suffix.lower() not in (".pdf", ".xml") or not path.is_file():
        return []
    try:
        if path.suffix.lower() == ".pdf":
            import pymupdf
            with pymupdf.open(path) as document:
                return [" ".join(page.get_text() for page in document)]
        return [html.unescape(re.sub(r"<[^>]+>", " ", path.read_text(encoding="utf-8", errors="ignore")))]
    except Exception as e:
        print(f"Could not read {path.name} for quotes: {type(e).__name__}")
        return []


def collect_supplementary(manifest_path: Path) -> list[dict]:
    """Names to review in the SI extractions of one paper."""
    from libs.records.corrections import full_doi, supplementary_outputs
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    doi, reports = full_doi(manifest.get("doi") or ""), []
    sources = {a["id"]: a["path"] for a in manifest.get("assets") or [] if a.get("id") and a.get("path")}
    for output in supplementary_outputs(manifest_path, manifest) if doi else ():
        data = json.loads(output.read_text(encoding="utf-8"))
        found = review.collect(data, doi, prefix="SI ")
        if found:
            source = sources.get((data.get("source_document") or {}).get("asset_id"))
            review.add_quotes(found, source_text(manifest_path.parent / source if source else None))
            reports.append({"path": str(manifest_path), "doi": doi, "found": found})
    return reports


def process(job) -> list[dict]:
    """One paper or SI manifest, for a worker process."""
    from libs.records.corrections import Busy, correct_paper, correct_supplementary, full_doi
    kind, path, si_directories, write = job
    options = {"correct": review.normalize_document, "backup": BACKUP}
    try:
        if kind == "si":
            return correct_supplementary(path, write, superseded=True, **options) + collect_supplementary(Path(path))
        report = correct_paper(path, None, si_directories, write, **options)
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        doi = report["doi"] = full_doi(data.get("doi") or Path(path).parent.name)
        found = review.collect(data, doi)
        if found:
            from backfill_extracted_data import find_content_file
            review.add_quotes(found, source_text(find_content_file(Path(path).parent, data.get("provider"))))
        return [{**report, "found": found}]
    except Busy as e:
        return [{"path": str(path), "skipped": str(e)}]
    except Exception as e:
        return [{"path": str(path), "error": f"{type(e).__name__}: {e}"}]


def change_rows(reports) -> list[dict]:
    totals, papers = Counter(), defaultdict(set)
    for report in reports:
        for change, count in (report.get("dropped") or {}).items():
            totals[change] += count
            papers[change].add(report["doi"])
    return [{**dict(zip(CHANGE_COLUMNS, change)), "n_papers": len(papers[change]), "n_records": count,
             "dois": "; ".join(sorted(map(str, papers[change])))}
            for change, count in sorted(totals.items(), key=lambda c: (c[0][0], c[0][2] == c[0][3], c[0]))]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paper_dirs", nargs="*", help="Paper directories (globs allowed); default: all, and their SI")
    parser.add_argument("--write", action="store_true", help="Save the changes and the review list")
    parser.add_argument("--merge", action="store_true", help="With --write: rebuild data/alime_kg.ttl afterwards")
    parser.add_argument("--apply-review", action="store_true", help="First apply the review list's decisions to the tables")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT, help="Folder for changes.csv and review.csv")
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args(argv)

    if args.apply_review:
        actions, problems = review.apply_decisions(review.read_list(), write=args.write)
        print("\n".join(actions) or "No new decisions in the review list.")
        if problems:
            print("Tables not changed:\n  " + "\n  ".join(problems))
            return 1
        if not args.write:
            print("Dry run: tables not changed (--write).")
            return 0

    if args.paper_dirs:
        found = [Path(m) for pattern in args.paper_dirs for m in sorted(glob.glob(pattern))]
        paths = [p / "extracted_data.json" if p.is_dir() else p for p in found]
    else:
        paths = sorted(PROJECT_ROOT.glob("*_LMB_image/*/extracted_data.json"))
    paths = [p for p in paths if p.name == "extracted_data.json" and p.is_file()]
    if not paths:
        print("No extracted_data.json files found.")
        return 1

    from libs.monitor.extractions import supplementary_dirs, sync_paper
    from libs.records.corrections import full_doi
    main_jobs = []
    for path in paths:
        doi = full_doi(json.loads(path.read_text(encoding="utf-8")).get("doi") or path.parent.name)
        main_jobs.append(("main", path, supplementary_dirs(doi), args.write))
    manifests = [] if args.paper_dirs else sorted((PROJECT_ROOT / "data" / "supplementary").glob("*/manifest.json"))
    # Papers before SI files: both take a paper's SI lock.
    reports = []
    with ProcessPoolExecutor(args.jobs) as pool:
        for batch in (main_jobs, [("si", m, (), args.write) for m in manifests]):
            reports += [r for result in pool.map(process, batch) for r in result]

    for report in reports:
        for outcome in ("error", "skipped"):
            if outcome in report:
                print(f"{outcome.upper()} {report['path']}: {report[outcome]}")
    found_by_doi = defaultdict(dict)
    for report in reports:
        if "found" in report:       # the paper and each of its SI files
            review.add_found(found_by_doi[report["doi"]], report["found"])
    changes = change_rows(reports)
    if args.write:
        rows = review.update_list(found_by_doi)
        from libs.monitor.store import Store
        store, changed = Store(), defaultdict(list)
        for report in reports:
            if report.get("dropped"):
                changed[full_doi(report["doi"])].append(report["path"])
        for doi, files in sorted(changed.items()):
            sync_paper(doi, files, store=store)
    else:
        rows = review.merge(review.read_list(), found_by_doi)
    review._write_csv(args.report / "changes.csv", CHANGE_COLUMNS, changes)
    review.write_list(rows, args.report / "review.csv")

    renamed = [c for c in changes if c["old_name"] != c["new_name"]]
    print(f"\n{len(paths)} paper(s), {len(manifests)} SI manifest(s): "
          f"{sum(bool(r.get('dropped')) for r in reports)} file(s) to change, "
          f"{len(renamed)} name change(s), {len(changes) - len(renamed)} added grade(s) or categories, "
          f"{sum(not r['decision'] for r in rows.values())} name(s) to review.\nReport: {args.report}")
    if not args.write:
        print("Dry run: no extracted file, database, graph or table was changed (--write).")
    elif args.merge:
        from libs.kg import build_corpus, resolve_store_dir
        summary = build_corpus(PROJECT_ROOT, store_dir=resolve_store_dir(), snapshot=True)
        print(f"Corpus: {summary['papers']} paper(s), {summary['triples']} triples -> {summary['path']}")
    return 1 if any("error" in r for r in reports) else 0


if __name__ == "__main__":
    raise SystemExit(main())
