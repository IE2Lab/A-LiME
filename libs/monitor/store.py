"""SQLite provenance store for automated A-LiME runs.

The store answers two questions that a periodic pipeline needs and the
one-shot scripts never had to:

1. "Have I already extracted this DOI?" — so a scheduled run only spends
   API quota and LLM tokens on genuinely new papers.
2. "What went wrong in this run?" — failures that the extraction code
   currently swallows (a SMILES lookup that returns nothing, a figure that
   would not digitize) are recorded as *issues* so the reporting agent can
   summarise them afterwards.

Everything lives in one file (``data/alime.db`` by default) so the whole
database is a single artifact you can copy, back up, or delete to force a
full re-extraction.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

# Anchored to the project root, not the process CWD: the search stage
# temporarily chdirs into libs/search-paper, and the database must not end up
# wherever the code happened to be standing.
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "alime.db"

# A paper is considered done — and therefore skipped on later runs — only in
# these terminal states. Everything else is worth another attempt.
TERMINAL_STATUSES = {"extracted", "no_target_figures", "unsupported_provider"}

# What a reviewer can decide about a paper or a single result. "flagged" is
# also what the knowledge graph assigns automatically to a result with a
# plausibility warning; "unreviewed" is the state of everything else.
REVIEW_STATUSES = ("accepted", "rejected", "flagged", "unreviewed")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    trigger      TEXT,
    searched     INTEGER DEFAULT 0,
    new_papers   INTEGER DEFAULT 0,
    extracted    INTEGER DEFAULT 0,
    skipped      INTEGER DEFAULT 0,
    failed       INTEGER DEFAULT 0,
    notes        TEXT
);

CREATE TABLE IF NOT EXISTS papers (
    doi            TEXT PRIMARY KEY,
    title          TEXT,
    provider       TEXT,
    search_provider TEXT,
    status         TEXT NOT NULL,
    output_path    TEXT,
    first_seen_at  TEXT NOT NULL,
    last_attempt_at TEXT,
    attempts       INTEGER NOT NULL DEFAULT 0,
    last_error     TEXT,
    run_id         INTEGER
);

CREATE TABLE IF NOT EXISTS issues (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id     INTEGER,
    doi        TEXT,
    kind       TEXT NOT NULL,
    severity   TEXT NOT NULL DEFAULT 'warning',
    message    TEXT NOT NULL,
    details    TEXT,
    created_at TEXT NOT NULL
);

-- Bibliographic facts about a paper, kept apart from ``papers`` so that
-- recording a date never registers a DOI the search flow would then skip.
CREATE TABLE IF NOT EXISTS paper_metadata (
    doi              TEXT PRIMARY KEY,
    publication_date TEXT,
    updated_at       TEXT NOT NULL
);

-- Human review decisions. ``target`` is a DOI (the whole paper) or the IRI
-- of one knowledge-graph node (a DataSeries or Measurement). Every decision
-- is kept; the latest one per target is the one in force.
CREATE TABLE IF NOT EXISTS reviews (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    target      TEXT NOT NULL,
    status      TEXT NOT NULL,
    note        TEXT,
    reviewer    TEXT,
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_reviews_target ON reviews (target);
CREATE INDEX IF NOT EXISTS idx_issues_run ON issues (run_id);
CREATE INDEX IF NOT EXISTS idx_issues_kind ON issues (kind);
CREATE INDEX IF NOT EXISTS idx_papers_status ON papers (status);
"""

# Columns added after the first release. ``CREATE TABLE IF NOT EXISTS`` leaves
# an existing database untouched, so each is added on open if missing.
MIGRATIONS = (
    ("papers", "kg_path", "TEXT"),        # per-paper knowledge_graph.ttl
    ("papers", "kg_triples", "INTEGER"),  # its size, a cheap "did it build" signal
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def resolve_db_path(db_path: str | os.PathLike | None = None) -> Path:
    """Resolve the database location (env var ``A_LIME_DB`` wins over default)."""
    if db_path is not None:
        return Path(db_path)
    env = os.getenv("A_LIME_DB")
    return Path(env) if env else DEFAULT_DB_PATH


@dataclass
class PaperRecord:
    doi: str
    status: str
    title: str | None = None
    provider: str | None = None
    attempts: int = 0
    output_path: str | None = None
    last_error: str | None = None
    kg_path: str | None = None
    kg_triples: int | None = None
    last_attempt_at: str | None = None


class Store:
    """Thin SQLite wrapper. Safe to open once per process and reuse."""

    def __init__(self, db_path: str | os.PathLike | None = None):
        self.path = resolve_db_path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        # Concurrent Prefect task runs may write at the same time.
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            for table, column, col_type in MIGRATIONS:
                existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
                if column not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")

    # ── Runs ─────────────────────────────────────────────────────────────

    def start_run(self, trigger: str = "manual") -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO runs (started_at, trigger) VALUES (?, ?)",
                (_now(), trigger),
            )
            return int(cur.lastrowid)

    def finish_run(self, run_id: int, **counts) -> None:
        allowed = {"searched", "new_papers", "extracted", "skipped", "failed", "notes"}
        fields = {k: v for k, v in counts.items() if k in allowed}
        assignments = ", ".join(f"{k} = ?" for k in fields)
        sql = "UPDATE runs SET finished_at = ?" + (
            f", {assignments}" if assignments else ""
        ) + " WHERE id = ?"
        with self._connect() as conn:
            conn.execute(sql, (_now(), *fields.values(), run_id))

    # ── Papers ───────────────────────────────────────────────────────────

    def get_paper(self, doi: str) -> PaperRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT doi, title, provider, status, attempts, output_path, last_error, "
                "kg_path, kg_triples, last_attempt_at FROM papers WHERE doi = ?",
                (doi,),
            ).fetchone()
        if row is None:
            return None
        return PaperRecord(
            doi=row["doi"],
            status=row["status"],
            title=row["title"],
            provider=row["provider"],
            attempts=row["attempts"] or 0,
            output_path=row["output_path"],
            last_error=row["last_error"],
            kg_path=row["kg_path"],
            kg_triples=row["kg_triples"],
            last_attempt_at=row["last_attempt_at"],
        )

    def is_done(self, doi: str, max_attempts: int = 3) -> bool:
        """True when this DOI should be skipped by a periodic run.

        A paper is done if it reached a terminal status, or if it has already
        failed ``max_attempts`` times — retrying a paper forever (a dead OA
        URL, a paper behind a paywall despite the OA flag) is pure cost.
        """
        record = self.get_paper(doi)
        if record is None:
            return False
        if record.status in TERMINAL_STATUSES:
            return True
        return record.attempts >= max_attempts

    def filter_new(self, papers, max_attempts: int = 3):
        """Split search results into (to_process, already_done)."""
        to_process, already_done = [], []
        for paper in papers:
            doi = (paper.get("doi") or "").strip()
            if not doi:
                continue
            (already_done if self.is_done(doi, max_attempts) else to_process).append(paper)
        return to_process, already_done

    def register_paper(self, doi: str, title=None, provider=None,
                       search_provider=None, run_id=None, publication_date=None) -> None:
        """Insert a newly discovered paper, keeping any existing history."""
        if publication_date:
            self.set_publication_date(doi, publication_date)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO papers (doi, title, provider, search_provider, status, "
                "first_seen_at, run_id) VALUES (?, ?, ?, ?, 'discovered', ?, ?) "
                "ON CONFLICT(doi) DO UPDATE SET "
                "  title = COALESCE(excluded.title, papers.title), "
                "  provider = COALESCE(excluded.provider, papers.provider), "
                "  search_provider = COALESCE(excluded.search_provider, papers.search_provider)",
                (doi, title, provider, search_provider, _now(), run_id),
            )

    def record_attempt(self, doi: str, status: str, provider=None, title=None,
                       output_path=None, error=None, run_id=None,
                       kg_path=None, kg_triples=None) -> None:
        """Record the outcome of one extraction attempt for a DOI.

        ``kg_path`` / ``kg_triples`` describe the paper's knowledge graph when
        one was written; they are kept from an earlier attempt when omitted.
        """
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO papers (doi, title, provider, status, output_path, "
                "first_seen_at, last_attempt_at, attempts, last_error, run_id, "
                "kg_path, kg_triples) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?) "
                "ON CONFLICT(doi) DO UPDATE SET "
                "  status = excluded.status, "
                "  title = COALESCE(excluded.title, papers.title), "
                "  provider = COALESCE(excluded.provider, papers.provider), "
                "  output_path = COALESCE(excluded.output_path, papers.output_path), "
                "  last_attempt_at = excluded.last_attempt_at, "
                "  attempts = papers.attempts + 1, "
                "  last_error = excluded.last_error, "
                "  run_id = excluded.run_id, "
                "  kg_path = COALESCE(excluded.kg_path, papers.kg_path), "
                "  kg_triples = COALESCE(excluded.kg_triples, papers.kg_triples)",
                (doi, title, provider, status, output_path, _now(), _now(),
                 error, run_id, kg_path, kg_triples),
            )

    # ── Paper metadata ───────────────────────────────────────────────────

    def get_publication_date(self, doi: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT publication_date FROM paper_metadata WHERE doi = ?", (doi,)
            ).fetchone()
        return row["publication_date"] if row else None

    def set_publication_date(self, doi: str, publication_date: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO paper_metadata (doi, publication_date, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(doi) DO UPDATE SET publication_date = excluded.publication_date, "
                "  updated_at = excluded.updated_at",
                (doi, publication_date, _now()),
            )

    # ── Reviews ──────────────────────────────────────────────────────────

    def add_review(self, target: str, status: str, note=None, reviewer=None) -> None:
        """Record a review decision for a DOI or a knowledge-graph node IRI."""
        if status not in REVIEW_STATUSES:
            raise ValueError(f"Unknown review status {status!r}; choose from "
                             f"{', '.join(REVIEW_STATUSES)}")
        target = (target or "").strip()
        if not target:
            raise ValueError("A review needs a target (a DOI or a node IRI)")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO reviews (target, status, note, reviewer, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (target, status, note, reviewer, _now()),
            )

    def current_reviews(self) -> dict[str, dict]:
        """The decision in force for every reviewed target: ``{target: {status, note, ...}}``."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT target, status, note, reviewer, created_at FROM reviews ORDER BY id"
            ).fetchall()
        return {row["target"]: {"status": row["status"], "note": row["note"],
                                "reviewer": row["reviewer"], "created_at": row["created_at"]}
                for row in rows}

    def review_history(self, target: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, note, reviewer, created_at FROM reviews WHERE target = ? "
                "ORDER BY id", (target,),
            ).fetchall()
        return [dict(row) for row in rows]

    def counts_by_status(self) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS n FROM papers GROUP BY status"
            ).fetchall()
        return {row["status"]: row["n"] for row in rows}

    # ── Issues ───────────────────────────────────────────────────────────

    def add_issue(self, kind: str, message: str, doi=None, severity="warning",
                  details=None, run_id=None) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO issues (run_id, doi, kind, severity, message, details, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, doi, kind, severity, message,
                 json.dumps(details, ensure_ascii=False) if details else None,
                 _now()),
            )

    def issues_for_run(self, run_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT doi, kind, severity, message, details, created_at "
                "FROM issues WHERE run_id = ? ORDER BY id",
                (run_id,),
            ).fetchall()
        return [self._issue_row_to_dict(row) for row in rows]

    def recent_issues(self, limit: int = 200) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT doi, kind, severity, message, details, created_at "
                "FROM issues ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._issue_row_to_dict(row) for row in rows]

    @staticmethod
    def _issue_row_to_dict(row: sqlite3.Row) -> dict:
        details = row["details"]
        if details:
            try:
                details = json.loads(details)
            except json.JSONDecodeError:
                pass
        return {
            "doi": row["doi"],
            "kind": row["kind"],
            "severity": row["severity"],
            "message": row["message"],
            "details": details,
            "created_at": row["created_at"],
        }
