"""Reporting agent for A-LiME runs.

A scheduled pipeline produces a lot of log output that nobody reads. This agent
reads the *structured* record of a run instead — the issues collected via
``libs.monitor.report_issue`` plus the per-paper outcomes — and answers the only
question that matters after an unattended run: does anything need attention?

It works in two layers:

1. A deterministic digest (always produced): issues grouped by kind, affected
   DOIs, and the aggregated chemical names that failed SMILES conversion — the
   directly actionable list, since those are the names to add to
   ``libs/SMILES/smiles_dict.json``.
2. An LLM triage paragraph (best effort): the digest is handed to the text LLM
   already configured for the project (``libs.llm.build_text_llm``, so OpenAI or
   a local Ollama model — whatever ``A_LIME_LLM_*`` points at) which judges
   severity and suggests next steps. If no LLM is reachable the digest still
   stands on its own.

Usage
-----
>>> from libs.monitor.agent import report_run
>>> report = report_run(run_id=12)
>>> print(report.text)

Or from the command line, for the most recent run::

    python -m libs.monitor.agent
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .issues import ISSUE_KINDS, get_store
from .store import PROJECT_ROOT, Store

logger = logging.getLogger(__name__)

# Project-root anchored for the same reason as the database path: the search
# stage temporarily changes the working directory.
DEFAULT_REPORT_DIR = PROJECT_ROOT / "reports"

_TRIAGE_PROMPT = """\
You are the monitoring agent for A-LiME, an automated pipeline that mines \
battery-electrolyte data from scientific papers. A scheduled run just \
finished. Below is the structured record of what happened.

Your job: tell the researcher what — if anything — needs their attention.

Rules:
- Be specific and brief. At most 6 bullet points.
- Distinguish problems that mean the extracted data is WRONG or MISSING from \
routine noise (a paper genuinely having no cycling figures is normal).
- If several failures share one root cause, say so once rather than listing \
each occurrence.
- For failed SMILES conversions, name the specific chemicals worth adding to \
the manual mapping file, and skip the ones that are not real compounds.
- If nothing needs attention, say exactly that in one line. Do not invent \
problems to fill space.
- Plain text bullets only. No preamble, no headings, no closing summary.

RUN RECORD
{digest}
"""


@dataclass
class RunReport:
    run_id: int | None
    digest: str
    triage: str
    text: str
    issue_counts: dict[str, int] = field(default_factory=dict)
    smiles_failures: dict[str, int] = field(default_factory=dict)
    path: Path | None = None
    llm_used: bool = False

    @property
    def needs_attention(self) -> bool:
        """True when at least one issue of an *important* kind was recorded."""
        return any(
            ISSUE_KINDS[kind].important
            for kind in self.issue_counts
            if kind in ISSUE_KINDS
        )


def build_digest(issues: list[dict], paper_counts: dict[str, int] | None = None,
                 run_id: int | None = None) -> tuple[str, dict, dict]:
    """Aggregate a run's issues into a compact, readable digest.

    Returns ``(digest_text, issue_counts, smiles_failure_counts)``.
    """
    by_kind: dict[str, list[dict]] = defaultdict(list)
    for issue in issues:
        by_kind[issue["kind"]].append(issue)

    issue_counts = {kind: len(items) for kind, items in by_kind.items()}

    # The actionable aggregate: which chemical names failed, and how often.
    # Names the repair step resolved later in the same paper are no longer
    # actionable, so they drop out of the list.
    repaired = {(i.get("doi"), (i.get("details") or {}).get("name"))
                for i in by_kind.get("smiles_repaired", []) if isinstance(i.get("details"), dict)}
    smiles_failures = Counter()
    superseded = 0
    for issue in by_kind.get("smiles_lookup_failed", []):
        details = issue.get("details") or {}
        name = details.get("name") if isinstance(details, dict) else None
        if name and (issue.get("doi"), name) in repaired:
            superseded += 1
        elif name:
            smiles_failures[name] += 1

    # Supersede only an earlier warning for this exact candidate in this
    # paper. A later failure remains actionable; the issue log is unchanged.
    unit_status = {}
    for index, issue in enumerate(issues):
        details = issue.get('details') or {}
        candidate_id = details.get('candidate_id') if isinstance(details, dict) else None
        if candidate_id and issue['kind'] in {'unit_repaired', 'unit_repair_needs_review'}:
            unit_status[(issue.get('doi'), candidate_id)] = (index, issue['kind'])
    superseded_units = set()
    for index, issue in enumerate(issues):
        details = issue.get('details') or {}
        candidate_id = details.get('candidate_id') if isinstance(details, dict) else None
        latest = unit_status.get((issue.get('doi'), candidate_id))
        if issue['kind'] == 'unit_repair_needs_review' and latest and latest[1] == 'unit_repaired' and latest[0] > index:
            superseded_units.add(id(issue))

    lines: list[str] = []
    if run_id is not None:
        lines.append(f"Run id: {run_id}")
    lines.append(f"Generated: {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M %Z')}")

    if paper_counts:
        totals = ", ".join(f"{status}: {n}" for status, n in sorted(paper_counts.items()))
        lines.append(f"Papers in database by status — {totals}")

    if not issues:
        lines.append("\nNo issues recorded in this run.")
        return "\n".join(lines), issue_counts, dict(smiles_failures)

    lines.append(f"\nIssues recorded: {len(issues)}")

    # Most severe kinds first, then by frequency.
    severity_rank = {"error": 0, "warning": 1, "info": 2}

    def kind_sort_key(kind: str):
        spec = ISSUE_KINDS.get(kind)
        sev = spec.default_severity if spec else "warning"
        return (severity_rank.get(sev, 1), -len(by_kind[kind]))

    for kind in sorted(by_kind, key=kind_sort_key):
        items = by_kind[kind]
        spec = ISSUE_KINDS.get(kind)
        label = spec.label if spec else kind
        severity = spec.default_severity if spec else "warning"
        lines.append(f"\n[{severity.upper()}] {label} ({kind}) — {len(items)} occurrence(s)")
        if spec and spec.hint:
            lines.append(f"  context: {spec.hint}")

        affected = sorted({i["doi"] for i in items if i.get("doi")})
        if affected:
            shown = ", ".join(affected[:5])
            more = f" (+{len(affected) - 5} more)" if len(affected) > 5 else ""
            lines.append(f"  papers affected ({len(affected)}): {shown}{more}")

        if kind == "smiles_lookup_failed":
            if superseded:
                lines.append(f"  {superseded} of these were repaired later in the run (smiles_repaired)")
            lines.append("  unresolved chemical names (count):")
            for name, n in smiles_failures.most_common(25):
                lines.append(f"    - {name} ({n})")
            if len(smiles_failures) > 25:
                lines.append(f"    ... and {len(smiles_failures) - 25} more")
        elif kind == 'unit_repair_needs_review':
            active = [i for i in items if id(i) not in superseded_units]
            if len(active) < len(items):
                lines.append(f"  {len(items) - len(active)} repaired later for the matching candidate; {len(active)} unresolved occurrence(s)")
            for message in _sample_messages(active):
                lines.append(f"  - {message}")
        else:
            for message in _sample_messages(items):
                lines.append(f"  - {message}")

    return "\n".join(lines), issue_counts, dict(smiles_failures)


def _sample_messages(items: list[dict], limit: int = 5) -> list[str]:
    """Up to ``limit`` distinct messages, so the digest stays readable."""
    seen, out = set(), []
    for item in items:
        message = (item.get("message") or "").strip()
        if message and message not in seen:
            seen.add(message)
            out.append(message if len(message) <= 300 else message[:297] + "...")
        if len(out) >= limit:
            break
    remaining = len(items) - len(out)
    if remaining > 0:
        out.append(f"... and {remaining} more similar")
    return out


def triage_with_llm(digest: str) -> tuple[str, bool]:
    """Ask the configured text LLM what needs attention. Never raises.

    Returns ``(triage_text, llm_used)``.
    """
    try:
        from libs.llm import build_text_llm

        llm = build_text_llm()
        prompt = _TRIAGE_PROMPT.format(digest=digest)
        response = llm.predict(prompt)
        text = getattr(response, "content", response)
        text = (text or "").strip()
        if text:
            return text, True
        return "(The reporting model returned an empty response.)", False
    except Exception as e:
        logger.warning("Reporting agent could not reach the LLM: %s", e)
        return (f"(LLM triage unavailable: {e}. The digest above is complete "
                f"and was produced without the model.)"), False


def report_run(run_id: int | None = None, store: Store | None = None,
               use_llm: bool = True, report_dir: str | Path | None = None,
               write: bool = True) -> RunReport:
    """Produce the report for one run.

    Parameters
    ----------
    run_id : int or None
        Which run to report on. ``None`` falls back to the most recent issues
        regardless of run.
    store : Store or None
        Defaults to the process-wide store.
    use_llm : bool
        Set False for a digest-only report (no model call, no tokens spent).
    write : bool
        Write the report to ``report_dir`` (default ``reports/``).
    """
    store = store or get_store()
    if store is None:
        return RunReport(run_id=run_id, digest="", triage="",
                         text="Monitoring is disabled (A_LIME_MONITOR=off).")

    issues = store.issues_for_run(run_id) if run_id is not None else store.recent_issues()
    paper_counts = store.counts_by_status()

    digest, issue_counts, smiles_failures = build_digest(issues, paper_counts, run_id)

    if use_llm and issues:
        triage, llm_used = triage_with_llm(digest)
    else:
        triage = ("No issues recorded — nothing needs attention." if not issues
                  else "(LLM triage skipped.)")
        llm_used = False

    text = (
        "=" * 72 + "\n"
        f"A-LiME RUN REPORT{f' — run {run_id}' if run_id is not None else ''}\n"
        + "=" * 72 + "\n\n"
        "WHAT NEEDS ATTENTION\n"
        "--------------------\n"
        f"{triage}\n\n"
        "RUN DETAIL\n"
        "----------\n"
        f"{digest}\n"
    )

    report = RunReport(
        run_id=run_id,
        digest=digest,
        triage=triage,
        text=text,
        issue_counts=issue_counts,
        smiles_failures=smiles_failures,
        llm_used=llm_used,
    )

    if write:
        report.path = _write_report(report, report_dir)

    return report


def _write_report(report: RunReport, report_dir: str | Path | None) -> Path | None:
    directory = Path(report_dir) if report_dir else DEFAULT_REPORT_DIR
    try:
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        suffix = f"run-{report.run_id}" if report.run_id is not None else "latest"
        path = directory / f"{stamp}_{suffix}.md"
        path.write_text(report.text, encoding="utf-8")
        return path
    except Exception as e:
        logger.warning("Could not write run report: %s", e)
        return None


def _latest_run_id(store: Store) -> int | None:
    with store._connect() as conn:
        row = conn.execute("SELECT MAX(id) AS id FROM runs").fetchone()
    return row["id"] if row and row["id"] is not None else None


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    store = get_store()
    if store is None:
        print("Monitoring is disabled (A_LIME_MONITOR=off).")
        return

    run_id = _latest_run_id(store)
    report = report_run(run_id, store=store)
    print(report.text)
    if report.path:
        print(f"-> Report written to: {report.path}")


if __name__ == "__main__":
    main()
