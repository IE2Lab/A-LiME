"""When a paper was published, and when A-LiME read it.

"Current state of the art" needs both dates. The publication date says when
a result entered the literature; the extraction time says when it entered
*this* corpus. A corpus that keeps growing by backfill as well as by new
papers changes for both reasons, and only the pair tells them apart.

The publication date comes, in order, from the search hit that found the
paper (OpenAlex ``publication_date``, Crossref ``published``), from the
provenance database, and finally from one OpenAlex/Crossref lookup by DOI.
``fetch_title`` looks up the title of a paper read from a PDF the same way.
These lookups are the only network calls here; ``A_LIME_FETCH_METADATA=0``
switches them off (the test suite does).
"""

from __future__ import annotations

import html
import logging
import os
import re
from datetime import date, datetime, timezone

logger = logging.getLogger(__name__)

_ISO_RE = re.compile(r"^\s*(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?")
_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", re.IGNORECASE)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_date(value) -> str | None:
    """``"2024-03-05"`` / ``"2024-3"`` / ``2024`` / Crossref ``[[2024, 3, 5]]`` -> ISO text.

    The precision the source gave is kept: ``"2024-03-05"``, ``"2024-03"`` or
    ``"2024"``. Anything that is not a plausible date gives ``None``.
    """
    if isinstance(value, dict):
        value = value.get("date-parts") or value.get("date_parts")
    if isinstance(value, (list, tuple)):
        parts = value[0] if value and isinstance(value[0], (list, tuple)) else value
        parts = [int(p) for p in parts if isinstance(p, (int, str)) and str(p).isdigit()]
    elif isinstance(value, int) and not isinstance(value, bool):
        parts = [value]
    elif isinstance(value, (date, datetime)):
        parts = [value.year, value.month, value.day]
    elif isinstance(value, str):
        match = _ISO_RE.match(value)
        parts = [int(p) for p in match.groups() if p] if match else []
    else:
        parts = []
    if not parts or not (1800 <= parts[0] <= 2200):
        return None
    year, month, day = (parts + [None, None])[:3]
    if month is None or not 1 <= month <= 12:
        return f"{year:04d}"
    if day is None:
        return f"{year:04d}-{month:02d}"
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return f"{year:04d}-{month:02d}"


def crossref_publication_date(message: dict) -> str | None:
    """The earliest publication date of a Crossref work record."""
    for key in ("published", "published-online", "published-print", "issued", "created"):
        found = normalize_date((message or {}).get(key))
        if found:
            return found
    return None


def _clean_doi(doi: str) -> str:
    return _DOI_PREFIX_RE.sub("", (doi or "").strip())


def fetch_publication_date(doi: str, timeout: float = 10.0) -> str | None:
    """Look the date up by DOI: OpenAlex first, Crossref second. ``None`` on any failure."""
    if os.getenv("A_LIME_FETCH_METADATA", "1") == "0":
        return None
    doi = _clean_doi(doi)
    if not doi or "/" not in doi:
        return None            # a local PDF's file name is not a DOI
    try:
        import requests
    except ImportError:
        return None
    params = {}
    if os.getenv("OPENALEX_EMAIL"):
        params["mailto"] = os.getenv("OPENALEX_EMAIL")
    try:
        response = requests.get(f"https://api.openalex.org/works/https://doi.org/{doi}",
                                params=params, timeout=timeout)
        if response.ok:
            found = normalize_date(response.json().get("publication_date"))
            if found:
                return found
    except Exception as e:  # network, JSON: fall through to Crossref
        logger.info("OpenAlex date lookup failed for %s: %s", doi, e)
    try:
        response = requests.get(f"https://api.crossref.org/works/{doi}", timeout=timeout)
        if response.ok:
            return crossref_publication_date(response.json().get("message") or {})
    except Exception as e:
        logger.info("Crossref date lookup failed for %s: %s", doi, e)
    return None


def _clean_title(title) -> str | None:
    """A registry title without its markup: ``"Li<sub>2</sub>S"`` -> ``"Li2S"``."""
    if isinstance(title, (list, tuple)):
        title = title[0] if title else None
    if not isinstance(title, str):
        return None
    # Some records escape their markup: "Ni&lt;sub&gt;0.5&lt;/sub&gt;".
    text = html.unescape(re.sub(r"</?[A-Za-z][^>]*>", "", html.unescape(title)))
    return re.sub(r"\s+", " ", text).strip() or None


def fetch_title(doi: str, timeout: float = 10.0) -> str | None:
    """Look the title up by DOI: Crossref first, OpenAlex second. ``None`` on any failure.

    A PDF gives no reliable title of its own (its first page may be a
    repository cover sheet), so the publisher's registered one is used.
    """
    if os.getenv("A_LIME_FETCH_METADATA", "1") == "0":
        return None
    doi = _clean_doi(doi)
    if not doi or "/" not in doi:
        return None
    try:
        import requests
    except ImportError:
        return None
    for name, url, read in (
            ("Crossref", f"https://api.crossref.org/works/{doi}", lambda r: (r.get("message") or {}).get("title")),
            ("OpenAlex", f"https://api.openalex.org/works/https://doi.org/{doi}", lambda r: r.get("title"))):
        try:
            response = requests.get(url, timeout=timeout)
            found = _clean_title(read(response.json())) if response.ok else None
            if found:
                return found
        except Exception as e:  # network, JSON: try the next one
            logger.info("%s title lookup failed for %s: %s", name, doi, e)
    return None


def resolve_publication_date(doi: str, hint=None, store=None, fetch: bool = True) -> str | None:
    """The best publication date available for ``doi``; recorded in the store when found.

    ``hint`` is whatever the search hit carried. ``store`` is a
    ``libs.monitor.store.Store`` (opened on demand when ``None``).
    """
    found = normalize_date(hint)
    if store is None:
        try:
            from libs.monitor.store import Store
            store = Store()
        except Exception:
            store = None
    if not found and store is not None:
        try:
            found = normalize_date(store.get_publication_date(doi))
        except Exception:
            found = None
    if not found and fetch:
        found = fetch_publication_date(doi)
    if found and store is not None:
        try:
            store.set_publication_date(doi, found)
        except Exception as e:
            logger.info("Could not record the publication date of %s: %s", doi, e)
    return found


def publication_year(value) -> int | None:
    found = normalize_date(value)
    return int(found[:4]) if found else None


__all__ = ["crossref_publication_date", "fetch_publication_date", "fetch_title", "normalize_date",
           "now_iso", "publication_year", "resolve_publication_date"]
