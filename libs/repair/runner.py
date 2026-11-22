"""Run the SMILES repair over the failures a pipeline run logged.

Reads ``smiles_lookup_failed`` issues from the monitor database, repairs each
distinct (paper, name) pair once, writes a JSON + Markdown report, and with
``write=True`` stores the verified results in
``data/paper_name_resolutions.json`` so the next extraction of that paper
resolves the name deterministically.
"""

from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from .agent import RepairResult, repair_name
from .corpus import PROJECT_ROOT, PaperCorpus

REPORT_DIR = PROJECT_ROOT / "reports" / "smiles_repair"


def collect_failures(store, run_ids=None, dois=None) -> tuple[dict[str, list[str]], dict]:
    """``({doi: [names]}, stats)`` from logged SMILES failures."""
    sql = "SELECT run_id, doi, details FROM issues WHERE kind = 'smiles_lookup_failed'"
    params: list = []
    if run_ids:
        sql += f" AND run_id IN ({','.join('?' * len(run_ids))})"
        params += list(run_ids)
    with store._connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    wanted = {d.lower() for d in dois} if dois else None
    by_doi: dict[str, list[str]] = defaultdict(list)
    stats = Counter()
    for row in rows:
        stats["issues"] += 1
        try:
            name = (json.loads(row["details"] or "{}") or {}).get("name")
        except json.JSONDecodeError:
            name = None
        if not isinstance(name, str) or not name.strip():
            stats["no_name"] += 1
            continue
        if not row["doi"]:
            stats["no_doi"] += 1
            continue
        if wanted and row["doi"].lower() not in wanted:
            continue
        if name not in by_doi[row["doi"]]:
            by_doi[row["doi"]].append(name)
    return dict(by_doi), dict(stats)


def latest_run_with_failures(store) -> int | None:
    with store._connect() as conn:
        row = conn.execute("SELECT MAX(run_id) AS r FROM issues WHERE kind = 'smiles_lookup_failed'").fetchone()
    return row["r"] if row else None


def output_path_for(store, doi: str) -> str | None:
    paper = store.get_paper(doi)
    return getattr(paper, "output_path", None) if paper else None


def repair_failures(failures: dict[str, list[str]], store=None, llm=None, max_steps: int = 6,
                    progress=print) -> list[RepairResult]:
    results: list[RepairResult] = []
    for doi, names in failures.items():
        corpus = PaperCorpus.load(doi, output_path_for(store, doi) if store else None)
        progress(f"{doi}: {len(names)} name(s); {len(corpus.passages)} passage(s)"
                 + (f" [{'; '.join(corpus.notes)}]" if corpus.notes else ""))
        for name in names:
            started = time.monotonic()
            try:
                result = repair_name(name, corpus, llm=llm, max_steps=max_steps)
            except Exception as exc:  # one bad name must not stop the batch
                result = RepairResult(doi=doi, name=name, notes=[f"repair crashed: {type(exc).__name__}: {exc}"])
            result.notes.extend(f"paper: {n}" for n in corpus.notes)
            progress(f"  {name!r}: {result.outcome} ({result.method or '-'}) "
                     f"{result.smiles or result.kind or ''} [{time.monotonic() - started:.1f}s]")
            results.append(result)
    return results


def save_accepted(results: list[RepairResult]) -> Path | None:
    from libs.SMILES import paper_resolutions
    updates: dict[str, dict] = defaultdict(dict)
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    for result in results:
        if result.accepted:
            updates[result.doi][result.name] = {**result.resolution_entry(), "verified_at": stamp}
    return paper_resolutions.save(updates) if updates else None


def load_report(path: str | Path) -> list[RepairResult]:
    """Results from a saved JSON report, so a reviewed dry run can be applied."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    fields = set(RepairResult.__dataclass_fields__)
    return [RepairResult(**{k: v for k, v in row.items() if k in fields}) for row in data.get("results") or []]


def summarize(results: list[RepairResult]) -> dict:
    by_outcome = Counter(r.outcome for r in results)
    by_method = Counter(f"{r.outcome}/{r.method}" for r in results if r.method)
    total = len(results)
    still_failing = total - by_outcome.get("already_resolved", 0)
    accepted = by_outcome.get("resolved", 0) + by_outcome.get("non_molecular", 0)
    return {"names": total, "by_outcome": dict(by_outcome), "by_method": dict(by_method),
            "still_failing_before_repair": still_failing, "accepted": accepted,
            "accepted_fraction": round(accepted / still_failing, 3) if still_failing else None}


def write_report(results: list[RepairResult], meta: dict, report_dir: Path = REPORT_DIR) -> tuple[Path, Path]:
    report_dir.mkdir(parents=True, exist_ok=True)
    tag = datetime.now().strftime("%Y%m%d-%H%M%S")
    label = meta.get("label") or "repair"
    summary = summarize(results)
    json_path = report_dir / f"{tag}_{label}.json"
    json_path.write_text(json.dumps({"meta": meta, "summary": summary,
                                     "results": [r.as_dict() for r in results]},
                                    indent=1, ensure_ascii=False), encoding="utf-8")
    md_path = report_dir / f"{tag}_{label}.md"
    md_path.write_text(_markdown(results, meta, summary), encoding="utf-8")
    return json_path, md_path


def _cell(text) -> str:
    return str(text or "").replace("|", "\\|").replace("\n", " ")[:220]


def _markdown(results: list[RepairResult], meta: dict, summary: dict) -> str:
    lines = [f"# SMILES repair: {meta.get('label', '')}", "",
             f"- Generated: {datetime.now().isoformat(timespec='seconds')}",
             f"- Model: {meta.get('model') or 'none (deterministic stages only)'}",
             f"- Distinct (paper, name) pairs: {summary['names']}",
             f"- Already resolving with the current lookup: {summary['by_outcome'].get('already_resolved', 0)}",
             f"- Accepted after verification: {summary['accepted']} of {summary['still_failing_before_repair']}"
             f" still failing ({summary['accepted_fraction']})", "",
             "| Outcome | Count |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(summary["by_outcome"].items())]
    lines += ["", "| Outcome / method | Count |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(summary["by_method"].items())]
    for outcome in ("resolved", "non_molecular", "needs_review", "unresolved", "already_resolved"):
        rows = [r for r in results if r.outcome == outcome]
        if not rows:
            continue
        lines += ["", f"## {outcome} ({len(rows)})", "",
                  "| DOI | Name | Method | Result | Full name | Evidence |", "|---|---|---|---|---|---|"]
        for r in rows:
            shown = r.smiles or r.kind or ""
            if r.components:
                shown += " = " + " + ".join(f"{c['name']}" for c in r.components)
            evidence = (f"({r.evidence.get('source')}) {r.evidence.get('quote')}" if r.evidence
                        else "; ".join(r.notes))
            lines.append(f"| {r.doi} | {_cell(r.name)} | {r.method or ''} | `{_cell(shown)}` | "
                         f"{_cell(r.full_name)} | {_cell(evidence)} |")
    return "\n".join(lines) + "\n"


__all__ = ["collect_failures", "latest_run_with_failures", "load_report", "repair_failures", "save_accepted",
           "summarize", "write_report"]
