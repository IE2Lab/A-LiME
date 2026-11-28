"""CLI: ``python -m benchmarks.source_data <collect|parse|digitize|score|report|export> ...``

Typical run, from the repository root::

    python -m benchmarks.source_data collect --discover 30          # or --dois 10.1038/s41467-...
    python -m benchmarks.source_data digitize --vlm-model ollama/qwen3.8:27b
    python -m benchmarks.source_data score    --vlm-model ollama/qwen3.8:27b
    python -m benchmarks.source_data report   --vlm-model ollama/qwen3.8:27b
    python -m benchmarks.source_data export   --vlm-model ollama/qwen3.8:27b   # -> benchmark_LMB_image/

``score --pipeline <image_dir>`` scores the full pipeline's
``extracted_data.json`` files instead (one directory per DOI, as the
pipeline writes them), which measures figure recovery and panel selection on
top of the digitizer.

``export`` wraps each paper's ``Fig*_vlm.json`` predictions into a
pipeline-style ``extracted_data.json`` under ``benchmark_LMB_image/<doi>/``
so ``corpus_stats.py`` and ``build_knowledge_graph.py`` see the benchmark
papers like any other. It is an export of the digitizer's output only: no
text extraction, and only the figures that had Source Data ground truth.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import sys
from pathlib import Path

from .collect import Session, collect_article, discover_dois, doi_slug
from .parse import SCORED_QUANTITIES
from .score import (fidelity_summary, load_digitizer_predictions, load_ground_truth, model_slug,
                    predictions_from_extracted_data, render_paper, render_summary,
                    score_paper, summarize)

ROOT = Path(__file__).resolve().parent
DEFAULT_DATA = ROOT / "data"
DEFAULT_RESULTS = ROOT / "results"
DEFAULT_EXPORT = ROOT.parent.parent / "benchmark_LMB_image"


def prediction_route(model, strategy):
    base = model_slug(model)
    return base if strategy == "whole" else f"{base}_{strategy}"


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
    from libs.supplementary.manifest import checksum, save

    vlm_model = normalize_vlm_model(args.vlm_model)
    slug = prediction_route(vlm_model, args.strategy)
    for paper_dir in _papers(args.data_dir, args.papers):
        record = json.loads((paper_dir / "article.json").read_text())
        out_dir = paper_dir / "pred" / slug
        out_dir.mkdir(parents=True, exist_ok=True)
        for fig in record["figures"]:
            n = fig["number"]
            if n not in record.get("figures_with_data", []) or not fig.get("file"):
                continue
            target = out_dir / f"Fig{n}_vlm.json"
            if args.strategy == "calibrated":
                from libs.figure.calibrated_trace import trace_figure
                panel_dir = paper_dir / "pred" / prediction_route(vlm_model, "panel")
                seed = panel_dir / target.name
                if not seed.is_file():
                    sys.exit(f"Missing panel extraction {seed}. Run digitize --strategy panel for this cohort first.")
                seed_hash = checksum(seed)
                if target.is_file() and not args.force and json.loads(target.read_text()).get("panel_sha256") == seed_hash:
                    print(f"{paper_dir.name} Fig{n}: cached")
                    continue
                result = trace_figure(paper_dir / fig["file"], json.loads(seed.read_text()), out_dir)
                result["panel_sha256"] = seed_hash
                save(target, result)
            else:
                if target.is_file() and not args.force:
                    print(f"{paper_dir.name} Fig{n}: cached")
                    continue
                context = "\n\n".join(record.get("context", {}).get(str(n), []) + record.get("methods", []))
                print(f"{paper_dir.name} Fig{n}: digitizing with {vlm_model} ...", flush=True)
                result = digitize_figure_vlm(paper_dir / fig["file"], out_dir, vlm_model=vlm_model,
                                             caption_text=f"{fig['title']} {fig['caption']}",
                                             context_text=context, panel_inventory=args.strategy != "whole",
                                             cycling_only=True)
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
            doi = json.loads((paper_dir / "article.json").read_text())["doi"]
            candidates = [p for p in Path(args.pipeline).glob("*/extracted_data.json")
                          if doi_slug(p.parent.name.replace("_", "/", 1)) == doi_slug(doi)
                          or p.parent.name == doi_slug(doi)]
            if not candidates:
                print(f"{doi}: no extracted_data.json under {args.pipeline}; skipped")
                continue
            preds = predictions_from_extracted_data(json.loads(candidates[0].read_text()))
            results.append(score_paper(load_ground_truth(paper_dir), preds, doi=doi))
    else:
        route = prediction_route(args.vlm_model, args.strategy)
        for paper_dir in _papers(args.data_dir, args.papers):
            doi = json.loads((paper_dir / "article.json").read_text())["doi"]
            preds = load_digitizer_predictions(paper_dir, route)
            if not preds and not (paper_dir / "pred" / route).exists():
                print(f"{doi}: no predictions for {route}; run `digitize` first")
                continue
            record = json.loads((paper_dir / "article.json").read_text())
            available = {f["number"] for f in record["figures"] if f.get("file")}
            results.append(score_paper(load_ground_truth(paper_dir), preds, doi=doi, figures_available=available))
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


def export_paper(paper_dir: Path, slug: str, out_root: Path) -> dict | None:
    """Wrap one paper's ``pred/<slug>/Fig*_vlm.json`` into an ``extracted_data.json``.

    Mirrors what ``download_and_extract.py`` writes: ``Figure<n>`` keys, the
    figure image copied beside the JSON as ``Figure<n>.png``, ``source`` and
    ``target_panels`` on each entry. Returns the document, or ``None`` when the
    paper has no predictions.
    """
    record = json.loads((paper_dir / "article.json").read_text())
    figures = {}
    for path in sorted((paper_dir / "pred" / slug).glob("Fig*_vlm.json")):
        m = re.match(r"Fig(\d+)_vlm\.json", path.name)
        if not m:
            continue
        n = int(m.group(1))
        entry = json.loads(path.read_text())
        panels = sorted({s.get("panel") for s in entry.get("series") or [] if s.get("panel")})
        figures[f"Figure{n}"] = {"target_panels": panels, "source": f"Figure{n}.png", **entry}
    if not figures:
        return None
    out_dir = out_root / paper_dir.name
    out_dir.mkdir(parents=True, exist_ok=True)
    for key in figures:
        image = paper_dir / f"Fig{key[len('Figure'):]}.png"
        if image.exists() and not (out_dir / f"{key}.png").exists():
            shutil.copy2(image, out_dir / f"{key}.png")
    extracted = {
        "doi": record["doi"], "provider": "benchmark", "title": record.get("title"),
        "sources": ["figures"],
        "benchmark": {"route": slug, "url": record.get("url"), "figures_with_data": record.get("figures_with_data", [])},
        "text_extraction": {},
        "graph_digitization": dict(sorted(figures.items(), key=lambda kv: int(kv[0][len("Figure"):]))),
    }
    (out_dir / "extracted_data.json").write_text(json.dumps(extracted, indent=1, ensure_ascii=False), encoding="utf-8")
    return extracted


def cmd_export(args):
    slug = prediction_route(args.vlm_model, args.strategy)
    store = None
    if args.register:
        from libs.monitor.store import Store
        store = Store()
    n_papers = n_figures = n_series = 0
    for paper_dir in _papers(args.data_dir, args.papers):
        extracted = export_paper(paper_dir, slug, args.out)
        if extracted is None:
            print(f"{paper_dir.name:32s} no predictions under pred/{slug}; skipped")
            continue
        figures = extracted["graph_digitization"]
        series = sum(len(f.get("series") or []) for f in figures.values())
        n_papers += 1; n_figures += len(figures); n_series += series
        print(f"{paper_dir.name:32s} {len(figures)} figures, {series:3d} series -> {args.out.name}/{paper_dir.name}/")
        if store:
            store.record_attempt(extracted["doi"], "extracted", provider="benchmark", title=extracted["title"],
                                 output_path=os.path.relpath(args.out / paper_dir.name / "extracted_data.json"))
    print(f"\n{n_papers} papers, {n_figures} figures, {n_series} series exported to {args.out}")


def cmd_report(args):
    route = "pipeline" if args.pipeline else prediction_route(args.vlm_model, args.strategy)
    path = Path(args.results_dir) / route / "summary.md"
    if not path.exists():
        sys.exit(f"No results at {path}; run `score` first")
    print(path.read_text())


def cmd_compare(args):
    """Keep paper, workbook, figure availability and thresholds fixed across routes."""
    from libs.supplementary.manifest import checksum, save
    papers = _papers(args.data_dir, args.papers)
    if not papers:
        sys.exit("No tabular papers found for comparison.")
    missing = {doi_slug(d) for d in args.papers or []} - {p.name for p in papers}
    if missing:
        sys.exit("Missing evaluation papers: " + ", ".join(sorted(missing)))
    summaries, pairings = {}, {}
    for strategy in ("whole", "panel", "calibrated"):
        route = prediction_route(args.vlm_model, strategy)
        results, refs = [], {}
        for paper in papers:
            record = json.loads((paper / "article.json").read_text())
            available = {f["number"] for f in record["figures"] if f.get("file")}
            for n in available & set(record["figures_with_data"]):
                cache = paper / "pred" / route / f"Fig{n}_vlm.json"
                if not cache.is_file():
                    sys.exit(f"Missing {route} Figure {n} for {paper.name}. Generate this route before comparison.")
                if strategy == "calibrated":
                    seed = paper / "pred" / prediction_route(args.vlm_model, "panel") / cache.name
                    if json.loads(cache.read_text()).get("panel_sha256") != checksum(seed):
                        sys.exit(f"Stale calibration for {paper.name} Figure {n}. Run digitize --strategy calibrated again.")
            scored = score_paper(load_ground_truth(paper), load_digitizer_predictions(paper, route),
                                 doi=record["doi"], figures_available=available)
            results.append(scored)
            for panel in scored["panels"]:
                for m in panel["matches"]:
                    g = m["gt"]
                    key = (paper.name, panel["figure"], g["file"], g["sheet"], g["header_row"], tuple(g["columns"] or ()))
                    if not m["review_pair"] and m["fidelity"]["status"] == "ok":
                        refs[key] = m
        summaries[strategy] = summarize(results)
        pairings[strategy] = refs
    common = set.intersection(*(set(refs) for refs in pairings.values()))
    paired = {k: fidelity_summary([refs[key] for key in sorted(common)]) for k, refs in pairings.items()}
    suffix = "_comparison" if args.papers else "_comparison_all"
    out = args.results_dir / (model_slug(args.vlm_model) + suffix)
    out.mkdir(parents=True, exist_ok=True)
    save(out / "comparison.json", {"papers": [p.name for p in papers], "routes": summaries,
                                   "common_reference_count": len(common), "common_reference_fidelity": paired})
    lines = ["# Cycling extraction comparison", "", "Evaluation papers: " + ", ".join(p.name for p in papers),
             "", "| Route | Matched / reference | Panel recall | Exact-property precision | Strict accuracy | Grid MAPE |",
             "|---|---:|---:|---:|---:|---:|"]
    def percentage(value):
        return f"{value:.1%}" if value is not None else "–"

    for k, s in summaries.items():
        error = s["fidelity"]["density"]["all"]["grid_mape"]
        lines.append(f"| {k} | {s['matched']}/{s['gt_series']} | {percentage(s['panel_recall'])} | "
                     f"{percentage(s['property_micro']['precision'])} | {percentage(s['strict']['accuracy'])} | "
                     f"{percentage(error / 100 if error is not None else None)} |")
    lines += ["", f"Density comparison on {len(common)} reference curves with unambiguous pairings and "
              "single-valued data in every route.", "",
              "| Route | Up to 6 points | Up to 24 points | All available points |", "|---|---:|---:|---:|"]
    for k, f in paired.items():
        row = [f["density"][budget]["grid_mape"] for budget in ("6", "24", "all")]
        lines.append("| " + " | ".join([k, *["–" if v is None else f"{v:.2f}%" for v in row]]) + " |")
    for k,s in summaries.items():
        lines.extend(["", render_summary(s, k)])
    (out / "comparison.md").write_text("\n".join(lines) + "\n")
    print(out / "comparison.md")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m benchmarks.source_data", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("compare", help="compare three saved extraction routes on identical papers")
    p.add_argument("--papers", nargs="+", help="evaluation DOIs (default: all tabular papers)")
    p.add_argument("--vlm-model", required=True)
    p.set_defaults(func=cmd_compare)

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
    p.add_argument("--strategy", choices=("whole", "panel", "calibrated"), default="panel")
    p.add_argument("--vlm-model", default=os.getenv("A_LIME_VLM_MODEL", "openai/gpt-4o"))
    p.add_argument("--papers", nargs="*")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_digitize)

    p = sub.add_parser("score", help="match predictions to ground truth and write results")
    p.add_argument("--strategy", choices=("whole", "panel", "calibrated"), default="panel")
    p.add_argument("--vlm-model", default=os.getenv("A_LIME_VLM_MODEL", "openai/gpt-4o"))
    p.add_argument("--pipeline", type=Path, help="score extracted_data.json files under this image dir instead")
    p.add_argument("--papers", nargs="*")
    p.add_argument("--tolerance", type=float, default=5.0,
                   help="max mean absolute %% error for a matched curve to count as correct (default 5)")
    p.add_argument("--min-coverage", type=float, default=0.8,
                   help="min fraction of the curve's x range a correct prediction must span (default 0.8)")
    p.set_defaults(func=cmd_score)

    p = sub.add_parser("export", help="write pipeline-style extracted_data.json files from the digitizer's predictions")
    p.add_argument("--strategy", choices=("whole", "panel", "calibrated"), default="panel")
    p.add_argument("--vlm-model", default=os.getenv("A_LIME_VLM_MODEL", "openai/gpt-4o"))
    p.add_argument("--out", type=Path, default=DEFAULT_EXPORT, help=f"image dir to write (default {DEFAULT_EXPORT.name}/)")
    p.add_argument("--papers", nargs="*")
    p.add_argument("--register", action="store_true",
                   help="also record each paper as 'extracted' in data/alime.db (a later search run will then skip it)")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("report", help="print the last summary")
    p.add_argument("--strategy", choices=("whole", "panel", "calibrated"), default="panel")
    p.add_argument("--vlm-model", default=os.getenv("A_LIME_VLM_MODEL", "openai/gpt-4o"))
    p.add_argument("--pipeline", action="store_true")
    p.set_defaults(func=cmd_report)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    args.func(args)


if __name__ == "__main__":
    main()
