"""Run the panel digitizer under controlled Ollama thinking settings."""

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
from time import monotonic

from libs.supplementary.manifest import checksum, save

from .collect import doi_slug
from .parse import GTSeries, SCORED_QUANTITIES
from .score import (common_reference_fidelity, load_ground_truth, model_slug,
                    predictions_from_vlm_result, score_paper, summarize)

PAPERS = ("10.1038/s41467-026-76953-y", "10.1038/s41467-026-77667-x")
LEVELS = ("low", "medium", "xhigh")


@dataclass
class EvaluationPaper:
    directory: Path
    article: dict
    figures: list[dict]
    truth: list[GTSeries]
    article_hash: str
    image_hashes: dict[int, str]


def digitize_source_figure(paper, record, fig, out_dir, model, *, panel_inventory, ollama_options=None):
    from libs.figure.vlm_digitizer import digitize_figure_vlm

    paragraphs = record.get("context", {}).get(str(fig["number"]), []) + record.get("methods", [])
    return digitize_figure_vlm(paper / fig["file"], out_dir, vlm_model=model,
                               caption_text=f"{fig['title']} {fig['caption']}", context_text="\n\n".join(paragraphs),
                               panel_inventory=panel_inventory, cycling_only=True, ollama_options=ollama_options)


def _cohort(data_dir):
    papers = {}
    for doi in PAPERS:
        paper = data_dir / doi_slug(doi)
        article = paper / "article.json"
        if not article.is_file():
            raise SystemExit(f"Missing {article}. Collect {doi} before comparing levels.")
        record = json.loads(article.read_text())
        numbers = set(record["figures_with_data"])
        figures = [f for f in record["figures"] if f["number"] in numbers and f.get("file")]
        if not numbers or {f["number"] for f in figures} != numbers:
            raise SystemExit(f"Incomplete figure set for {doi}. Check {article}.")
        images = {f["number"]: checksum(paper / f["file"]) for f in figures}
        truth = load_ground_truth(paper)
        if record.get("doi") != doi or not any(
            g.figure in images and not g.supplementary and g.quantity in SCORED_QUANTITIES for g in truth
        ):
            raise SystemExit(f"No matching scorable workbook data for {doi}. Check {article}.")
        papers[doi] = EvaluationPaper(paper, record, figures, truth, checksum(article), images)
    return papers


def _read_figure(paper, record, fig, directory, model, options, inputs, force):
    target = directory / f"Fig{fig['number']}_vlm.json"
    label = f"{options.think}  {record['doi']}  Fig{fig['number']}"
    if target.is_file() and not force:
        result = json.loads(target.read_text())
        if result.get("thinking_benchmark", {}).get("inputs") == inputs:
            print(f"{label}  cached", flush=True)
            return result
    print(f"{label}  extracting", flush=True)
    start = monotonic()
    result = digitize_source_figure(paper, record, fig, directory, model,
                                    panel_inventory=True, ollama_options=options)
    elapsed = monotonic() - start
    readable = result is not None
    if not readable:
        result = {"series": [], "warnings": ["No readable extraction after panel retries."]}
    result["thinking_benchmark"] = {"inputs": inputs, "seconds": elapsed, "readable": readable}
    directory.mkdir(parents=True, exist_ok=True)
    save(target, result)
    return result


def _report(model, levels, common_count, common_fidelity):
    def pct(value, scale=100):
        return "—" if value is None else f"{value * scale:.2f}%"

    options = levels["medium"]["options"]
    lines = ["# Thinking-level comparison", "",
             f"Panel extraction with `{model}`, seed {options['seed']}, temperature {options['temperature']}, "
             f"context {options['num_ctx']} tokens and output limit {options['num_predict']} tokens.", ""]
    for cohort in ("Both papers", *PAPERS):
        lines.extend([f"## {cohort}", "",
                      "| Level | Matched / reference | Panel recall | Curve recall | Exact-property precision | Strict accuracy | Grid MAPE |",
                      "|---|---:|---:|---:|---:|---:|---:|"])
        for level, run in levels.items():
            s = run["summary"] if cohort == "Both papers" else run["papers"][cohort]
            error = s["fidelity"]["density"]["all"]["grid_mape"]
            lines.append(f"| {level} | {s['matched']}/{s['gt_series']} | {pct(s['panel_recall'])} | "
                         f"{pct(s['series_recall'])} | {pct(s['property_micro']['precision'])} | "
                         f"{pct(s['strict']['accuracy'])} | {pct(error, 1)} |")
        lines.append("")
    lines.extend([f"Median grid MAPE on the same {common_count} unambiguously matched workbook curves. "
                  "Time sums the original figure extraction durations, including retries.", "",
                  "| Level | Paired grid MAPE | Readable figures / attempted | Extraction seconds |",
                  "|---|---:|---:|---:|"])
    for level, run in levels.items():
        error = common_fidelity[level]["density"]["all"]["grid_mape"]
        figures = run["figures"]
        readable = sum(f["readable"] for f in figures)
        seconds = sum(f["seconds"] for f in figures)
        lines.append(f"| {level} | {pct(error, 1)} | {readable}/{len(figures)} | {seconds:.1f} |")
    return "\n".join(lines) + "\n"


def cmd_compare_thinking(args):
    from libs.figure.vlm_digitizer import (DEFAULT_OLLAMA_NUM_CTX, DEFAULT_VLM_NUM_PREDICT,
                                           OllamaVisionOptions, normalize_vlm_model, ollama_model_info)
    from requests import RequestException

    model = normalize_vlm_model(args.vlm_model)
    if not model.startswith(("ollama/", "ollama_chat/")):
        raise SystemExit("compare-thinking requires an Ollama vision model.")
    papers = _cohort(args.data_dir)
    try:
        info = ollama_model_info(model.split("/", 1)[1])
    except RequestException as exc:
        raise SystemExit(f"Could not check {model} with Ollama /api/show: {exc}") from exc
    values = (info.get("thinking") or {}).get("values", [])
    if "vision" not in info.get("capabilities", []) or not all(level in values for level in LEVELS):
        raise SystemExit(f"{model} must advertise vision and all of {LEVELS}. Ollama reported thinking values {values}.")
    out = args.results_dir / f"{model_slug(model)}_thinking"
    settings = {"model": model, "model_modified_at": info.get("modified_at"), "strategy": "panel",
                "panel_crop": os.getenv("A_LIME_PANEL_CROP", "on"), "unit_repair": os.getenv("A_LIME_UNIT_REPAIR", "off")}
    fixed = {"num_ctx": int(os.getenv("A_LIME_OLLAMA_NUM_CTX", DEFAULT_OLLAMA_NUM_CTX)),
             "num_predict": int(os.getenv("A_LIME_VLM_NUM_PREDICT", DEFAULT_VLM_NUM_PREDICT)), "seed": 42}
    levels, scores = {}, {}
    for level in LEVELS:
        options = OllamaVisionOptions(think=level, **fixed)
        per_paper, stats = {}, []
        for doi, paper in papers.items():
            predictions = []
            directory = out / "predictions" / level / paper.directory.name
            for fig in paper.figures:
                number = fig["number"]
                inputs = {**settings, **asdict(options), "image_sha256": paper.image_hashes[number],
                          "article_sha256": paper.article_hash}
                result = _read_figure(paper.directory, paper.article, fig, directory, model, options, inputs, args.force)
                predictions.extend(predictions_from_vlm_result(number, result))
                meta = result["thinking_benchmark"]
                stats.append({"doi": doi, "figure": number, "seconds": meta["seconds"], "readable": meta["readable"]})
            per_paper[doi] = score_paper(paper.truth, predictions, doi=doi, figures_available=set(paper.image_hashes))
        scores[level] = list(per_paper.values())
        levels[level] = {"options": asdict(options), "figures": stats, "summary": summarize(scores[level]),
                         "papers": {doi: summarize([score]) for doi, score in per_paper.items()}}
    count, paired = common_reference_fidelity(scores, require_grid_mape=True)
    save(out / "comparison.json", {"settings": settings, "papers": list(papers), "levels": levels,
                                   "common_reference_count": count, "common_reference_fidelity": paired})
    report = _report(model, levels, count, paired)
    (out / "comparison.md").write_text(report)
    print(f"\n{report}\nWritten to {out}")
