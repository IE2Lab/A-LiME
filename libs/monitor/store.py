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

-- Extracted content, mirrored from the JSON on disk by
-- ``libs.monitor.extractions``. The files stay the source of truth: every
-- sync replaces a paper's rows wholesale, so these tables can always be
-- rebuilt (``python -m libs.monitor.extractions sync``). DOIs here are
-- lower-cased; join ``papers`` on ``lower(papers.doi)``.
--
-- Every file read for a paper: main article, SI run, benchmark prediction.
CREATE TABLE IF NOT EXISTS extraction_files (
    path        TEXT PRIMARY KEY,   -- repo-relative; "<file>#supplementary_extraction/<i>" for an embedded SI copy
    doi         TEXT NOT NULL,
    kind        TEXT NOT NULL,      -- main | supplementary | benchmark
    provider    TEXT,
    title       TEXT,
    mtime       REAL,
    used        INTEGER NOT NULL,   -- 1 when a unit below was taken from it (0: a duplicate)
    synced_at   TEXT NOT NULL
);

-- One figure, table or in-text block per paper, after merging duplicates.
CREATE TABLE IF NOT EXISTS extraction_units (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    doi            TEXT NOT NULL,
    origin         TEXT NOT NULL,   -- figure | table | text
    unit_key       TEXT NOT NULL,   -- Figure3, FigureS14, Table1, TableS2, Text, TextS
    label          TEXT,            -- as printed ("Supplementary Fig. 14", "Table S2")
    caption        TEXT,
    source_kind    TEXT NOT NULL,   -- main | supplementary | benchmark
    source_path    TEXT NOT NULL,
    schema_version INTEGER,
    method         TEXT,
    model          TEXT,
    n_records      INTEGER NOT NULL,
    meta           TEXT,            -- the unit's JSON without its series / rows
    UNIQUE (doi, origin, unit_key)
);

-- One digitized series, table row or in-text statement.
CREATE TABLE IF NOT EXISTS extraction_records (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    unit_id           INTEGER NOT NULL,
    doi               TEXT NOT NULL,
    origin            TEXT NOT NULL,
    unit_key          TEXT NOT NULL,
    record_index      INTEGER NOT NULL,
    label             TEXT,
    panel             TEXT,
    battery_chemistry TEXT,          -- JSON list
    cathode           TEXT,
    anode             TEXT,
    electrolyte_class TEXT,
    property_fom      TEXT,          -- JSON list
    x_quantity        TEXT,
    is_this_work      INTEGER,       -- rows: 0 = value quoted from another paper; NULL = not stated
    n_points          INTEGER,
    n_measurements    INTEGER,
    content           TEXT NOT NULL  -- the series / row JSON as on disk
);

-- Solvents, salts, additives and fillers of each record, classified.
CREATE TABLE IF NOT EXISTS record_chemicals (
    record_id  INTEGER NOT NULL,
    doi        TEXT NOT NULL,
    role       TEXT NOT NULL,        -- solvent | salt | additive | filler
    name       TEXT NOT NULL,
    label      TEXT,                 -- folded spelling (G2, LiFSI)
    smiles     TEXT,
    class      TEXT,                 -- solvent functional groups ("Carbonate; Ether") or salt anion class
    cation     TEXT,                 -- salts only
    amount     REAL,
    unit       TEXT
);

-- Measured values of table rows and in-text statements.
CREATE TABLE IF NOT EXISTS record_measurements (
    record_id          INTEGER NOT NULL,
    doi                TEXT NOT NULL,
    property_fom       TEXT,
    property_as_stated TEXT,
    value              REAL,
    unit               TEXT,
    canonical_value    REAL,
    canonical_unit     TEXT,
    value_as_stated    TEXT,
    qualifier          TEXT
);

-- Supplementary Information beyond its figure / table / text records
-- (those are in the tables above, ``source_kind = 'supplementary'``).
--
-- Every SI file found for a paper, from data/supplementary/<paper>/manifest.json.
CREATE TABLE IF NOT EXISTS supplementary_files (
    doi               TEXT NOT NULL,
    asset_id          TEXT NOT NULL,
    manifest_path     TEXT NOT NULL,
    label             TEXT,          -- as linked on the publisher page
    role              TEXT,          -- supplementary_information | source_data | supplementary_data | ...
    format            TEXT,
    status            TEXT,          -- downloaded | blocked | skipped_policy | superseded | too_large | ...
    url               TEXT,
    path              TEXT,          -- repo-relative local copy, when downloaded
    bytes             INTEGER,
    sha256            TEXT,
    downloaded_at     TEXT,
    last_error        TEXT,
    superseded_by     TEXT,
    members           TEXT,          -- JSON: files inside a downloaded bundle
    extraction_status TEXT,          -- of mining this file, when it was mined
    discovery_status  TEXT,          -- of the paper's SI discovery
    PRIMARY KEY (doi, asset_id)
);

-- Facts mined from the SI to guide the main extraction (context/<id>/context.json).
CREATE TABLE IF NOT EXISTS supplementary_facts (
    doi          TEXT NOT NULL,
    context_path TEXT NOT NULL,
    applied      INTEGER NOT NULL,   -- 1 when the main extraction was given this context
    kind         TEXT,               -- condition | alias | cell_design | electrode | ..._density
    target       TEXT,
    field        TEXT,
    value        TEXT,               -- JSON unless a plain string
    asset_id     TEXT,
    location     TEXT,               -- page / passage the evidence comes from
    quote        TEXT
);

-- Chemical structures recognised in figure images (structures/<figure>/results.json),
-- from the main article, SI extraction runs and SI context runs; duplicates dropped.
CREATE TABLE IF NOT EXISTS figure_structures (
    doi                 TEXT NOT NULL,
    source_kind         TEXT NOT NULL,   -- main | supplementary | supplementary_context
    results_path        TEXT NOT NULL,
    figure              TEXT,            -- the structures/<figure> directory
    molecule_id         TEXT,
    label               TEXT,
    page                INTEGER,
    raw_smiles          TEXT,
    canonical_smiles    TEXT,
    formula             TEXT,
    confidence          REAL,            -- minimum token score; uncalibrated
    detector_confidence REAL,
    valid               INTEGER,
    status              TEXT,
    needs_review        INTEGER,
    warnings            TEXT             -- JSON list
);

CREATE INDEX IF NOT EXISTS idx_supplementary_files_doi ON supplementary_files (doi);
CREATE INDEX IF NOT EXISTS idx_supplementary_facts_doi ON supplementary_facts (doi);
CREATE INDEX IF NOT EXISTS idx_figure_structures_doi ON figure_structures (doi);
CREATE INDEX IF NOT EXISTS idx_figure_structures_smiles ON figure_structures (canonical_smiles);
CREATE INDEX IF NOT EXISTS idx_extraction_files_doi ON extraction_files (doi);
CREATE INDEX IF NOT EXISTS idx_extraction_units_doi ON extraction_units (doi);
CREATE INDEX IF NOT EXISTS idx_extraction_records_doi ON extraction_records (doi);
CREATE INDEX IF NOT EXISTS idx_extraction_records_unit ON extraction_records (unit_id);
CREATE INDEX IF NOT EXISTS idx_record_chemicals_record ON record_chemicals (record_id);
CREATE INDEX IF NOT EXISTS idx_record_chemicals_label ON record_chemicals (role, label);
CREATE INDEX IF NOT EXISTS idx_record_measurements_record ON record_measurements (record_id);
CREATE INDEX IF NOT EXISTS idx_record_measurements_fom ON record_measurements (property_fom);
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


def _insert(conn: sqlite3.Connection, table: str, row: dict) -> int:
    """INSERT one row from a dict (keys are trusted column names); returns its rowid."""
    columns = list(row)
    cur = conn.execute(
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
        [row[c] for c in columns],
    )
    return int(cur.lastrowid)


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

    def backlog(self, limit: int, max_attempts: int = 3, exclude=()) -> list[dict]:
        """Papers found by an earlier search that still await extraction.

        A run processes only what its own search returns, so a paper left over
        by ``--max-papers`` (or found by a one-off backfill search) would never
        come back once it falls outside the incremental window. This returns up
        to ``limit`` of them as ``{"doi", "title"}`` dicts: never-attempted
        ``discovered`` papers first, then ``failed`` ones with attempts left,
        oldest first within each (in the order a search
        found them). Papers that ran but yielded nothing
        (``no_data_extracted`` …) are left out: re-running them costs model
        calls for the same result. DOIs in ``exclude`` (case-insensitive) are
        skipped.
        """
        if limit <= 0:
            return []
        excluded = {d.strip().lower() for d in exclude if d}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT doi, title FROM papers "
                "WHERE status IN ('discovered', 'failed') AND attempts < ? "
                "ORDER BY attempts, first_seen_at, rowid",
                (max_attempts,),
            ).fetchall()
        papers = []
        for row in rows:
            if row["doi"].strip().lower() in excluded:
                continue
            papers.append({"doi": row["doi"], "title": row["title"], "backlog": True})
            if len(papers) >= limit:
                break
        return papers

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

    def import_paper(self, doi: str, status: str, *, title=None, provider=None, output_path=None,
                     attempts: int = 1, first_seen_at=None, last_attempt_at=None, last_error=None) -> bool:
        """Add a paper processed outside a tracked run; never touches an existing row.

        Returns whether a row was added. Used to backfill ``papers`` from
        ``data/paper_registry.csv``.
        """
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO papers (doi, title, provider, status, output_path, "
                "first_seen_at, last_attempt_at, attempts, last_error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (doi, title, provider, status, output_path, first_seen_at or _now(),
                 last_attempt_at, attempts, last_error),
            )
            return cur.rowcount > 0

    # ── Extracted content ────────────────────────────────────────────────

    _CONTENT_TABLES = ("record_measurements", "record_chemicals", "extraction_records",
                       "extraction_units", "extraction_files")
    # Written as plain rows by ``replace_paper_content(..., supplementary=...)``.
    SUPPLEMENTARY_TABLES = ("supplementary_files", "supplementary_facts", "figure_structures")

    def replace_paper_content(self, doi: str, files: list[dict], units: list[dict],
                              supplementary: dict[str, list[dict]] | None = None) -> dict[str, int]:
        """Replace everything stored for ``doi`` in one transaction.

        ``files`` are ``extraction_files`` rows; each of ``units`` is an
        ``extraction_units`` row plus ``records``, each an
        ``extraction_records`` row plus ``chemicals`` and ``measurements``;
        ``supplementary`` maps each of ``SUPPLEMENTARY_TABLES`` to its rows
        (see ``libs.monitor.extractions``). Empty inputs delete the paper's
        content. Returns the row counts written.
        """
        counts = dict.fromkeys(("files", "units", "records", "chemicals", "measurements",
                                *self.SUPPLEMENTARY_TABLES), 0)
        with self._connect() as conn:
            for table in self._CONTENT_TABLES + self.SUPPLEMENTARY_TABLES:
                conn.execute(f"DELETE FROM {table} WHERE doi = ?", (doi,))
            for table in self.SUPPLEMENTARY_TABLES:
                for row in (supplementary or {}).get(table) or []:
                    _insert(conn, table, {**row, "doi": doi})
                    counts[table] += 1
            for row in files:
                _insert(conn, "extraction_files", {**row, "doi": doi})
                counts["files"] += 1
            for unit in units:
                records = unit.get("records") or []
                unit_id = _insert(conn, "extraction_units", {k: v for k, v in unit.items() if k != "records"} | {"doi": doi})
                counts["units"] += 1
                for record in records:
                    fields = {k: v for k, v in record.items() if k not in ("chemicals", "measurements")}
                    record_id = _insert(conn, "extraction_records", fields | {"doi": doi, "unit_id": unit_id})
                    counts["records"] += 1
                    for table, key in (("record_chemicals", "chemicals"), ("record_measurements", "measurements")):
                        for row in record.get(key) or []:
                            _insert(conn, table, {**row, "doi": doi, "record_id": record_id})
                            counts[key] += 1
        return counts

    def content_dois(self) -> set[str]:
        """DOIs that have any extracted content stored."""
        with self._connect() as conn:
            return {row["doi"] for row in conn.execute(
                " UNION ".join(f"SELECT doi FROM {t}" for t in
                               ("extraction_files", "extraction_units") + self.SUPPLEMENTARY_TABLES))}

    def content_counts(self) -> dict[str, int]:
        """Rows per content table, plus papers / units / records broken down by origin."""
        with self._connect() as conn:
            counts = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                      for table in self._CONTENT_TABLES + self.SUPPLEMENTARY_TABLES}
            counts["papers"] = conn.execute("SELECT COUNT(DISTINCT doi) FROM extraction_units").fetchone()[0]
            for row in conn.execute("SELECT origin, COUNT(*) AS n, SUM(n_records) AS r "
                                    "FROM extraction_units GROUP BY origin"):
                counts[f"{row['origin']}_units"] = row["n"]
                counts[f"{row['origin']}_records"] = row["r"] or 0
        return counts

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
