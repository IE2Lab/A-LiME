"""Provenance tracking, failure reporting, and run reporting for A-LiME.

Three pieces that turn the one-shot extraction scripts into something safe to
run on a schedule:

- ``store``  — a SQLite record of which DOIs have been processed (so periodic
  runs skip work already done) and what went wrong.
- ``issues`` — ``report_issue()``, a one-liner for the extraction code to
  record failures it would otherwise only print.
- ``agent``  — an LLM agent that reads a run's issues and writes a triaged
  report saying what actually needs attention.
"""

from .issues import (
    ISSUE_KINDS,
    IssueKind,
    bind_store,
    current_doi,
    current_run_id,
    get_store,
    register_issue_kind,
    report_issue,
    run_context,
)
from .store import Store

__all__ = [
    "ISSUE_KINDS",
    "IssueKind",
    "Store",
    "bind_store",
    "current_doi",
    "current_run_id",
    "get_store",
    "register_issue_kind",
    "report_issue",
    "run_context",
]
