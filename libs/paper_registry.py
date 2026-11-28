"""One CSV listing every paper A-LiME has acquired or extracted, and how.

``data/paper_registry.csv`` is tracked in git (unlike ``data/alime.db``) and
holds one row per DOI, whichever entry point processed it:
``download_and_extract.py`` (DOI or ``--pdf``), ``run_search_and_extract.py``,
``flows/alime_flow.py``, the MCP server, or ``download_pdf.py``.

Every row is rebuilt from what is on disk — the ``extracted_data.json``, the
manuscript file and the supplementary manifest — so a live run and
``backfill_paper_registry.py`` describe a paper the same way. A live run adds
what only it knows: the entry point, the SI mode, the outcome status and
any error.

Columns
-------
doi, title, publication_date
manuscript_source   elsevier_tdm_xml | springer_tdm_xml | wiley_tdm_pdf |
                    openalex_oa_pdf | local_pdf | none (no main manuscript)
manuscript_file     repo-relative path (a file outside the repo: name only)
entry_point         download_and_extract | run_search_and_extract |
                    alime_flow | download_pdf | backfill (found on disk)
status              last outcome: extracted, no_target_figures,
                    no_data_extracted, failed, downloaded, si_only, no_output…
sources             data sources read, ``;``-separated
extracted_at, output_path
si_mode             off | download | extract (as last requested)
si_discovery        discovery status from the SI manifest
si_found            SI files eligible for download
si_downloaded       of those, downloaded (publisher, repository or bundle)
si_user_supplied    downloaded files that were supplied by hand (``--si``)
si_unavailable      blocked / failed / too large / not found / invalid
si_mined            SI files run through extraction
si_with_data        of those, files that yielded data
si_extraction       not_run | complete | partial | failed ('' = no SI)
si_manifest         repo-relative path of the SI manifest
attempts            live runs recorded for this DOI
first_recorded_at, last_updated_at, last_error, notes

Set ``A_LIME_PAPER_REGISTRY`` to write somewhere else (the tests do).
"""

from __future__ import annotations

import csv
import fcntl
import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY_PATH = PROJECT_ROOT / "data" / "paper_registry.csv"

COLUMNS = (
    "doi", "title", "publication_date",
    "manuscript_source", "manuscript_file", "entry_point", "status",
    "sources", "extracted_at", "output_path",
    "si_mode", "si_discovery", "si_found", "si_downloaded", "si_user_supplied",
    "si_unavailable", "si_mined", "si_with_data", "si_extraction", "si_manifest",
    "attempts", "first_recorded_at", "last_updated_at", "last_error", "notes",
)

PROVIDERS = ("elsevier", "springer", "wiley", "openalex", "local")
MANUSCRIPT_SOURCES = {
    "elsevier": "elsevier_tdm_xml", "springer": "springer_tdm_xml",
    "wiley": "wiley_tdm_pdf", "openalex": "openalex_oa_pdf", "local": "local_pdf",
}
_SI_UNAVAILABLE = ("blocked", "failed", "too_large", "not_found", "invalid_content")
_SI_MINED = ("extracted", "no_data_extracted", "no_target_figures")
# A download-only record never hides what an earlier extraction found.
_WEAK_STATUSES = {"downloaded"}


def registry_path() -> Path:
    env = os.getenv("A_LIME_PAPER_REGISTRY")
    return Path(env).expanduser() if env else DEFAULT_REGISTRY_PATH


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _stamp(value: str) -> str:
    """ISO timestamps at whole-second precision, so they sort and compare."""
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _key(doi: str) -> str:
    return (doi or "").strip().lower()


def safe_name(doi: str) -> str:
    return doi.replace("/", "_")


def _relative(path, root=PROJECT_ROOT) -> str:
    """Repo-relative path; a file outside the repo keeps only its name.

    The CSV is committed, so it must not carry home-directory paths.
    """
    if not path:
        return ""
    path = Path(path)
    if not path.is_absolute():
        return path.as_posix()
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return path.name


# ─── CSV persistence ──────────────────────────────────────────────────────

def load(path=None) -> dict[str, dict]:
    """Rows keyed by lower-cased DOI (missing file: empty)."""
    path = Path(path or registry_path())
    if not path.is_file():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        return {_key(row["doi"]): {c: row.get(c) or "" for c in COLUMNS}
                for row in csv.DictReader(handle) if row.get("doi")}


def _write(rows: dict[str, dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".paper_registry-", suffix=".csv", dir=path.parent)
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
            writer.writeheader()
            for key in sorted(rows):
                writer.writerow({c: rows[key].get(c, "") for c in COLUMNS})
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextmanager
def _locked(path: Path):
    """Serialize read-modify-write across concurrent extraction processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


_STAMPS = ("first_recorded_at", "last_updated_at")


def _merge(existing: dict | None, fields: dict, *, count_attempt: bool, stamp: str,
           fill_only: bool = False, clear=()) -> dict:
    """Merge ``fields`` into a row.

    Non-empty new values win (``fill_only``: only blank columns are filled);
    ``downloaded`` never replaces a real status; ``clear`` blanks columns.
    ``first_recorded_at`` keeps the earliest value seen; ``last_updated_at``
    moves to ``stamp`` (or the given value) only when the row changed.
    """
    before = dict(existing or {c: "" for c in COLUMNS})
    row = dict(before)
    for column, value in fields.items():
        if column not in COLUMNS or column in _STAMPS or value is None or value == "":
            continue
        if fill_only and row.get(column):
            continue
        if column == "status" and value in _WEAK_STATUSES and row.get("status") not in ("", *_WEAK_STATUSES):
            continue
        row[column] = str(value)
    for column in clear:
        row[column] = ""
    if count_attempt:
        row["attempts"] = str(int(row.get("attempts") or 0) + 1)
    if existing is not None and row == before:
        return row
    row["first_recorded_at"] = min(filter(None, [before.get("first_recorded_at"),
                                                fields.get("first_recorded_at")]), default=stamp)
    row["last_updated_at"] = max(filter(None, [before.get("last_updated_at"),
                                              fields.get("last_updated_at") or stamp]))
    return row


def update(doi: str, fields: dict, *, count_attempt: bool = False, clear=(), path=None) -> dict:
    """Merge ``fields`` into the DOI's row and save; returns the row."""
    path = Path(path or registry_path())
    stamp = _now()
    with _locked(path):
        rows = load(path)
        key = _key(doi)
        rows[key] = _merge(rows.get(key), {**fields, "doi": doi}, count_attempt=count_attempt,
                           stamp=stamp, clear=clear)
        _write(rows, path)
        return rows[key]


# ─── Describing a paper from disk ─────────────────────────────────────────

def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _manuscript_file(doi: str, provider: str, root: Path):
    """The manuscript a provider route leaves on disk, if any."""
    safe = safe_name(doi)
    candidates = {
        "elsevier": [root / "elsevier_LMB_xml" / f"{safe}.xml"],
        "springer": [root / "springer_LMB_xml" / f"{safe}.xml"],
        "wiley": [*sorted((root / "wiley_LMB_xml" / safe).glob("*.pdf")),
                  root / "wiley_LMB_xml" / f"{doi.replace('/', '-')}.pdf"],
        "openalex": [root / "openalex_LMB_pdf" / safe / f"{safe}.pdf",
                     *sorted((root / "openalex_LMB_pdf" / safe).glob("*.pdf"))],
        "local": sorted((root / "local_LMB_image" / safe).glob("*.pdf")),
    }.get(provider, [])
    return next((p for p in candidates if p.is_file()), None)


def _has_records(output: dict) -> bool:
    return any(output.get(k) for k in ("graph_digitization", "table_extraction",
                                       "text_measurements", "supplementary_extraction"))


def _si_manifest(doi: str, root: Path):
    from libs.supplementary.manifest import paper_directory
    path = paper_directory(root / "data" / "supplementary", doi) / "manifest.json"
    return path if path.is_file() else None


def si_fields(doi: str, root=PROJECT_ROOT, manifest_path=None) -> dict:
    """SI columns from the paper's supplementary manifest ({} when none)."""
    root = Path(root)
    path = Path(manifest_path) if manifest_path else _si_manifest(doi, root)
    manifest = _read_json(path) if path else None
    if not manifest:
        return {}
    assets = [a for a in manifest.get("assets", []) if a.get("eligible")]
    downloaded = [a for a in assets if a.get("status") == "downloaded"]
    mined = [a for a in downloaded if (a.get("extraction") or {}).get("status")]
    statuses = [a["extraction"]["status"] for a in mined]
    failed = sum(s == "failed" for s in statuses)
    if not mined:
        extraction = "not_run"
    elif failed:
        extraction = "failed" if failed == len(statuses) else "partial"
    else:
        extraction = "complete"
    return {
        "si_discovery": (manifest.get("discovery") or {}).get("status", "not_attempted"),
        "si_found": len(assets),
        "si_downloaded": len(downloaded),
        "si_user_supplied": sum(bool(a.get("manual")) for a in downloaded),
        "si_unavailable": sum(a.get("status") in _SI_UNAVAILABLE for a in assets),
        "si_mined": sum(s in _SI_MINED for s in statuses),
        "si_with_data": sum(s == "extracted" for s in statuses),
        "si_extraction": extraction,
        "si_manifest": _relative(path, root),
        "_si_created_at": manifest.get("created_at"),
        "_si_updated_at": manifest.get("updated_at"),
        "_si_title": manifest.get("title"),
        "_si_mode": manifest.get("mode"),
    }


def _output_dirs(doi: str, root: Path):
    """(provider, directory) for every provider folder this DOI has."""
    safe = safe_name(doi)
    return [(p, root / f"{p}_LMB_image" / safe) for p in PROVIDERS
            if (root / f"{p}_LMB_image" / safe).is_dir()]


def describe(doi: str, provider=None, output_path=None, root=PROJECT_ROOT) -> dict:
    """Registry fields for one DOI as found on disk.

    ``provider``/``output_path`` (from a live outcome) pick the main output;
    otherwise the newest ``extracted_data.json`` across provider folders wins.
    Provider folders without output are noted as earlier attempts.
    """
    root = Path(root)
    outputs = []
    for name, directory in _output_dirs(doi, root):
        path = directory / "extracted_data.json"
        data = _read_json(path) if path.is_file() else None
        outputs.append((name, path if data else None, data or {}))
    chosen = None
    if output_path and Path(output_path).is_file():
        data = _read_json(output_path) or {}
        chosen = (data.get("provider") or provider, Path(output_path), data)
    elif provider:
        chosen = next((o for o in outputs if o[0] == provider and o[1]), None) or (provider, None, {})
    else:
        with_data = [o for o in outputs if o[1]]
        chosen = max(with_data, key=lambda o: o[2].get("extracted_at") or "", default=None)
    fields = {}
    if chosen:
        name, path, data = chosen
        manuscript = _manuscript_file(doi, name, root)
        title = data.get("title")
        fields.update(
            manuscript_source=MANUSCRIPT_SOURCES.get(name, name or ""),
            manuscript_file=_relative(manuscript, root),
            title="" if title in (None, "N/A") else title,
            publication_date=data.get("publication_date"),
            extracted_at=data.get("extracted_at"),
            sources=";".join(data.get("sources") or []),
            output_path=_relative(path, root) if path else "",
        )
        if path:
            fields["status"] = "extracted" if _has_records(data) else "no_data_extracted"
            # Only an SI "extract" run attaches its summary to the main JSON.
            fields["_si_requested"] = "extract" if data.get("supplementary_summary") else ""
    others = sorted({n for n, p, _ in outputs if not p and (not chosen or n != chosen[0])})
    if others:
        fields["notes"] = "earlier attempt(s) without output: " + ", ".join(others)
    fields.update(si_fields(doi, root))
    return fields


def _public(fields: dict) -> dict:
    return {k: v for k, v in fields.items() if not k.startswith("_")}


# ─── Live recording ───────────────────────────────────────────────────────

def record_run(doi, outcome=None, *, entry_point, si_mode=None, local_pdf=None,
               error=None, title=None, path=None, root=PROJECT_ROOT) -> dict:
    """Record one pipeline run (successful or not) for ``doi``."""
    outcome = outcome or {}
    fields = _public(describe(doi, provider=outcome.get("provider"),
                              output_path=outcome.get("output_path"), root=root))
    if local_pdf:
        fields.update(manuscript_source="local_pdf", manuscript_file=_relative(local_pdf, root))
    outcome_title = outcome.get("title")
    fields.setdefault("title", "")
    if outcome_title and outcome_title != "N/A":
        fields["title"] = outcome_title
    elif not fields["title"] and title:
        fields["title"] = title
    if outcome.get("status"):
        fields["status"] = outcome["status"]
    if error is not None:
        fields.update(status="failed", last_error=f"{type(error).__name__}: {error}"[:300])
    fields.update(entry_point=entry_point, si_mode=si_mode)
    return update(doi, fields, count_attempt=True, path=path,
                  clear=("last_error",) if error is None else ())


def record_download(doi, provider, output_path, *, path=None, root=PROJECT_ROOT) -> dict:
    """Record a download-only acquisition (``download_pdf.py``)."""
    return update(doi, {
        "manuscript_source": MANUSCRIPT_SOURCES.get(provider, provider),
        "manuscript_file": _relative(output_path, root),
        "entry_point": "download_pdf", "status": "downloaded",
    }, count_attempt=True, path=path)


# ─── Backfill ─────────────────────────────────────────────────────────────

def discover_dois(root=PROJECT_ROOT, db_path=None) -> dict[str, dict]:
    """Every DOI on disk or in the run database, with database facts if any."""
    root = Path(root)
    found: dict[str, dict] = {}
    for provider in PROVIDERS:
        for directory in sorted(d for d in (root / f"{provider}_LMB_image").glob("*") if d.is_dir()):
            data = _read_json(directory / "extracted_data.json") or {}
            doi = data.get("doi") or directory.name.replace("_", "/", 1)
            found.setdefault(_key(doi), {"doi": doi})
    for manifest in sorted((root / "data" / "supplementary").glob("*/manifest.json")):
        doi = (_read_json(manifest) or {}).get("doi")
        if doi:
            found.setdefault(_key(doi), {"doi": doi})
    db_path = Path(db_path) if db_path else root / "data" / "alime.db"
    if db_path.is_file():
        try:
            with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as db:
                db.row_factory = sqlite3.Row
                for row in db.execute("SELECT doi, title, provider, status, attempts, "
                                      "last_error, first_seen_at, last_attempt_at FROM papers"):
                    entry = found.setdefault(_key(row["doi"]), {"doi": row["doi"]})
                    entry["db"] = dict(row)
        except sqlite3.Error as exc:
            print(f"Warning: could not read {db_path}: {exc}")
    return found


def backfill_fields(doi: str, db: dict | None = None, root=PROJECT_ROOT) -> dict:
    fields = describe(doi, root=root)
    if "status" not in fields:
        fields["status"] = ("si_only" if int(fields.get("si_with_data") or 0)
                            else "no_output")
        fields.setdefault("manuscript_source", "none")
    # The manifest stores only the acquisition mode ("download"); an SI
    # summary in the main JSON, or mined SI files, mean "extract".
    if fields.get("_si_requested") or fields.get("si_extraction") not in (None, "", "not_run"):
        fields["si_mode"] = "extract"
    elif fields.get("_si_mode"):
        fields["si_mode"] = fields["_si_mode"]
    elif fields.get("output_path"):
        fields["si_mode"] = "off"
    if not fields.get("title") and fields.get("_si_title"):
        fields["title"] = fields["_si_title"]
    stamps = [_stamp(s) for s in (fields.get("extracted_at"), fields.get("_si_created_at")) if s]
    if stamps:
        fields["first_recorded_at"] = min(stamps)
    latest = [_stamp(s) for s in (fields.get("extracted_at"), fields.get("_si_updated_at")) if s]
    if latest:
        fields["last_updated_at"] = max(latest)
    if db:
        fields["entry_point"] = "run_search_and_extract"
        if not fields.get("title") and db.get("title"):
            fields["title"] = db["title"]
        if fields["status"] == "no_output" and db.get("status"):
            fields["status"] = db["status"]
        if db.get("last_error"):
            fields["last_error"] = db["last_error"]
        fields["attempts"] = db.get("attempts")
        if db.get("first_seen_at"):
            fields["first_recorded_at"] = min(filter(None, [fields.get("first_recorded_at"),
                                                            _stamp(db["first_seen_at"])]))
    fields.setdefault("entry_point", "backfill")
    return _public(fields)


def _backfill_rows(rows: dict, papers: dict, root: Path, stamp: str) -> dict:
    """Merge disk facts into ``rows`` (in place).

    Rows a live run recorded only have blank columns filled: the live run
    saw the outcome first-hand. Backfilled rows are refreshed from disk.
    """
    for key, paper in sorted(papers.items()):
        fields = {**backfill_fields(paper["doi"], paper.get("db"), root), "doi": paper["doi"]}
        existing = rows.get(key)
        live = bool(existing and existing.get("entry_point") not in ("", "backfill"))
        if existing:
            fields.pop("attempts", None)
        rows[key] = _merge(existing, fields, count_attempt=False, stamp=stamp, fill_only=live)
        rows[key]["attempts"] = rows[key].get("attempts") or "1"
    return rows


def backfill(root=PROJECT_ROOT, path=None, db_path=None, dry_run=False) -> list[dict]:
    """Add/refresh a row for every paper found on disk; returns those rows.

    Idempotent; ``dry_run`` computes the rows without touching the CSV.
    """
    root = Path(root)
    path = Path(path or registry_path())
    papers = discover_dois(root, db_path)
    if dry_run:
        rows = _backfill_rows(load(path), papers, root, _now())
        return [rows[k] for k in sorted(papers)]
    with _locked(path):
        rows = _backfill_rows(load(path), papers, root, _now())
        _write(rows, path)
        return [rows[k] for k in sorted(papers)]
