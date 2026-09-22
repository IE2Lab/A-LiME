"""CLI: ``python -m benchmarks.source_data <collect|parse|digitize|score|report> ...``

Typical run, from the repository root::

    python -m benchmarks.source_data collect --discover 30          # or --dois 10.1038/s41467-...
    python -m benchmarks.source_data digitize --vlm-model ollama/qwen3.8:27b
    python -m benchmarks.source_data score    --vlm-model ollama/qwen3.8:27b
    python -m benchmarks.source_data report   --vlm-model ollama/qwen3.8:27b

``score --pipeline <image_dir>`` scores the full pipeline's
``extracted_data.json`` files instead (one directory per DOI, as the
pipeline writes them), which measures figure recovery and panel selection on
top of the digitizer.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from .collect import Session, collect_article, discover_dois, doi_slug
from .parse import SCORED_QUANTITIES
from .score import (load_digitizer_predictions, load_ground_truth, model_slug,
                    predictions_from_extracted_data, render_paper, render_summary,
                    score_paper, summarize)

ROOT = Path(__file__).resolve().parent
DEFAULT_DATA = ROOT / "data"
DEFAULT_RESULTS = ROOT / "results"


def _papers(data_dir: Path, only: list[str] | None, status: str | None = "tabular") -> list[Path]:
    wanted = {doi_slug(d) for d in only} if only else None
    out = []
    for path in sorted(data_dir.glob("*/article.json")):
        record = json.loads(path.read_text())
        if wanted and path.parent.name not in wanted:
            continue
        if status and record.get("status") != status:
            continue
        out.append(path.parent)
    return out


def cmd_collect(args):
    session = Session(delay=args.delay)
    dois = list(args.dois or [])
    if args.discover:
        dois += discover_dois(limit=args.discover, since=args.since, query=args.query,
                              mailto=args.mailto, session=session)
    if not dois:
        sys.exit("Nothing to collect: pass --dois ... and/or --discover N")
    counts: dict[str, int] = {}
    for doi in dict.fromkeys(dois):
        record = collect_article(doi, args.data_dir, session=session, force=args.force)
        counts[record["status"]] = counts.get(record["status"], 0) + 1
        print(f"{record['status']:18s} {doi:32s} cycling series: {record.get('n_cycling_series', 0):3d}"
              f"  figures: {record.get('figures_with_data', [])}")
    print("\n" + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))


def cmd_parse(args):
    for paper_dir in _papers(args.data_dir, args.papers, status=None):
        if args.force:
            (paper_dir / "ground_truth.json").unlink(missing_ok=True)
        series = load_ground_truth(paper_dir)  # writes ground_truth.json
        scored = [s for s in series if s.quantity in SCORED_QUANTITIES and not s.supplementary and s.figure]
        print(f"{paper_dir.name:32s} {len(series):3d} series read, {len(scored):3d} scorable "
              f"in figures {sorted({s.figure for s in scored})}")
        if args.list:
            for s in scored:
                print(f"    Fig {s.figure}{s.panel or ''}: {s.label or s.title!r:40.40} {s.quantity:20s} "
                      f"{len(s.points):5d} pts  x∈[{s.points[0][0]:g}, {s.points[-1][0]:g}]")


def cmd_digitize(args):
    from libs.figure.vlm_digitizer import digitize_figure_vlm, normalize_vlm_model

    vlm_model = normalize_vlm_model(args.vlm_model)
    slug = model_slug(vlm_model)
    for paper_dir in _papers(args.data_dir, args.papers):
        record = json.loads((paper_dir / "article.json").read_text())
        out_dir = paper_dir / "pred" / slug
        out_dir.mkdir(parents=True, exist_ok=True)
        for fig in record["figures"]:
            n = fig["number"]
            if n not in record.get("figures_with_data", []) or not fig.get("file"):
                continue
            target = out_dir / f"Fig{n}_vlm.json"
            if target.exists() and not args.force:
                print(f"{paper_dir.name} Fig{n}: cached")
                continue
            context = "\n\n".join(record.get("context", {}).get(str(n), []) + record.get("methods", []))
            print(f"{paper_dir.name} Fig{n}: digitizing with {vlm_model} ...", flush=True)
            result = digitize_figure_vlm(paper_dir / fig["file"], out_dir, vlm_model=vlm_model,
                                         caption_text=f"{fig['title']} {fig['caption']}",
                                         context_text=context)
            if result is None:
                print(f"{paper_dir.name} Fig{n}: digitizer returned nothing")
            else:
                print(f"{paper_dir.name} Fig{n}: {len(result['series'])} series, "
                      f"{len(result.get('warnings', []))} warnings")


def cmd_score(args):
    results = []
    if args.pipeline:
        route = "pipeline"
        for paper_dir in _papers(args.data_dir, args.papers):
            gts = load_ground_truth(paper_dir)
            doi = json.loads((paper_dir / "article.json").read_text())["doi"]
            candidates = [p for p in Path(args.pipeline).glob("*/extracted_data.json")
                          if doi_slug(p.parent.name.replace("_", "/", 1)) == doi_slug(doi)
                          or p.parent.name == doi_slug(doi)]
            if not candidates:
                print(f"{doi}: no extracted_data.json under {args.pipeline}; skipped")
                continue
            preds = predictions_from_extracted_data(json.loads(candidates[0].read_text()))
            results.append(score_paper(gts, preds, doi=doi))
    else:
        route = model_slug(args.vlm_model)
        for paper_dir in _papers(args.data_dir, args.papers):
            gts = load_ground_truth(paper_dir)
            doi = json.loads((paper_dir / "article.json").read_text())["doi"]
            preds = load_digitizer_predictions(paper_dir, route)
            if not preds and not (paper_dir / "pred" / route).exists():
                print(f"{doi}: no predictions for {route}; run `digitize` first")
                continue
            record = json.loads((paper_dir / "article.json").read_text())
            available = {f["number"] for f in record["figures"] if f.get("file")}
            results.append(score_paper(gts, preds, doi=doi, figures_available=available))
    if not results:
        sys.exit("Nothing scored.")
    out_dir = Path(args.results_dir) / route
    out_dir.mkdir(parents=True, exist_ok=True)
    for r in results:
        (out_dir / f"{doi_slug(r['doi'])}.json").write_text(json.dumps(r, indent=1, ensure_ascii=False))
    summary = summarize(results, tolerance_pct=args.tolerance, min_coverage=args.min_coverage)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1))
    report = [render_summary(summary, f"Source-Data benchmark — {route}"), ""]
    report += [render_paper(r, args.tolerance, args.min_coverage) for r in results]
    (out_dir / "summary.md").write_text("\n\n".join(report))
    print("\n\n".join(report))
    print(f"\nWritten to {out_dir}")


def cmd_report(args):
    route = "pipeline" if args.pipeline else model_slug(args.vlm_model)
    path = Path(args.results_dir) / route / "summary.md"
    if not path.exists():
        sys.exit(f"No results at {path}; run `score` first")
    print(path.read_text())


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m benchmarks.source_data", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("collect", help="download figures and Source Data for articles")
    p.add_argument("--dois", nargs="*", help="Nature Portfolio DOIs (10.1038/...)")
    p.add_argument("--discover", type=int, default=0, help="also pull N DOIs from OpenAlex")
    p.add_argument("--since", default="2020-01-01")
    p.add_argument("--query", default="lithium metal anode OR lithium metal battery OR lithium metal batteries")
    p.add_argument("--mailto", default=os.getenv("OPENALEX_MAILTO"))
    p.add_argument("--delay", type=float, default=2.0, help="seconds between publisher requests")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_collect)

    p = sub.add_parser("parse", help="read the workbooks into ground_truth.json and list what is scorable")
    p.add_argument("--papers", nargs="*")
    p.add_argument("--list", action="store_true", help="print every scorable curve")
    p.add_argument("--force", action="store_true", help="re-read the workbooks even if ground_truth.json is current")
    p.set_defaults(func=cmd_parse)

    p = sub.add_parser("digitize", help="run the VLM digitizer on every figure that has ground truth")
    p.add_argument("--vlm-model", default=os.getenv("A_LIME_VLM_MODEL", "openai/gpt-4o"))
    p.add_argument("--papers", nargs="*")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_digitize)

    p = sub.add_parser("score", help="match predictions to ground truth and write results")
    p.add_argument("--vlm-model", default=os.getenv("A_LIME_VLM_MODEL", "openai/gpt-4o"))
    p.add_argument("--pipeline", type=Path, help="score extracted_data.json files under this image dir instead")
    p.add_argument("--papers", nargs="*")
    p.add_argument("--tolerance", type=float, default=5.0,
                   help="max mean absolute %% error for a matched curve to count as correct (default 5)")
    p.add_argument("--min-coverage", type=float, default=0.8,
                   help="min fraction of the curve's x range a correct prediction must span (default 0.8)")
    p.set_defaults(func=cmd_score)

    p = sub.add_parser("report", help="print the last summary")
    p.add_argument("--vlm-model", default=os.getenv("A_LIME_VLM_MODEL", "openai/gpt-4o"))
    p.add_argument("--pipeline", action="store_true")
    p.set_defaults(func=cmd_report)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    args.func(args)


if __name__ == "__main__":
    main()
