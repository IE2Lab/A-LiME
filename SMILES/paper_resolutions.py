"""Paper-scoped name resolutions, written by the repair agent (``libs.repair``).

An abbreviation such as "G2" or "TFETHF" means whatever one paper's authors
defined it as, so its resolution is stored under that paper's DOI and never
applied to another paper. Only resolutions that passed the repair agent's
deterministic checks are stored here; each carries the quote from the paper
that defines the name.

File layout (``data/paper_name_resolutions.json``)::

    {"10.1002/batt.70496": {
        "G2": {"status": "resolved", "smiles": "COCCOCCOC",
               "full_name": "diglyme", "resolver": "pubchem:8150",
               "evidence": {"source": "main", "quote": "..."}, ...},
        "PVDF": {"status": "non_molecular", "kind": "polymer", ...}}}

``status`` is ``resolved`` (use ``smiles``) or ``non_molecular`` (the name
is a polymer, ceramic, mixture or similar, so no SMILES is expected and the
lookup no longer reports it as a failure).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = PROJECT_ROOT / "data" / "paper_name_resolutions.json"

_lock = threading.Lock()
_cache: tuple[Path, float, dict] | None = None


def resolutions_path() -> Path:
    override = os.getenv("A_LIME_NAME_RESOLUTIONS")
    return Path(override) if override else DEFAULT_PATH


def normalize_doi(doi) -> str | None:
    if not isinstance(doi, str) or not doi.strip():
        return None
    doi = doi.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.lower().startswith(prefix):
            doi = doi[len(prefix):]
    return doi.lower()


def load_all() -> dict:
    """The whole table, re-read only when the file changes."""
    global _cache
    path = resolutions_path()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    with _lock:
        if _cache and _cache[0] == path and _cache[1] == mtime:
            return _cache[2]
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        table = {normalize_doi(k): v for k, v in data.items() if normalize_doi(k) and isinstance(v, dict)}
        _cache = (path, mtime, table)
        return table


def lookup(doi, name) -> dict | None:
    """The stored resolution of ``name`` within paper ``doi``, if any."""
    key = normalize_doi(doi)
    if not key or not isinstance(name, str):
        return None
    entries = load_all().get(key) or {}
    if name in entries:
        return entries[name]
    folded = name.strip().lower()
    for stored, entry in entries.items():
        if stored.strip().lower() == folded:
            return entry
    return None


def save(updates: dict[str, dict[str, dict]]) -> Path:
    """Merge ``{doi: {name: entry}}`` into the table (atomic write)."""
    global _cache
    path = resolutions_path()
    with _lock:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        for doi, entries in updates.items():
            key = normalize_doi(doi)
            if not key:
                continue
            data.setdefault(key, {}).update(entries)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        os.replace(tmp, path)
        _cache = None
    return path


__all__ = ["load_all", "lookup", "normalize_doi", "resolutions_path", "save"]
