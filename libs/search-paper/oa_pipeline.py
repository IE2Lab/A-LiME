# ==========================
# OPEN ACCESS PAPER PIPELINE
# ==========================
# Complete solution: Search → Fetch → Check OA → Filter → Output

import requests
import hashlib
import json
import pandas as pd
import os
import re
import time
from datetime import datetime, timedelta
from config import CONFIG

try:
    from libs.monitor import report_issue
except Exception:  # standalone use, without the project root on sys.path
    def report_issue(*args, **kwargs):
        pass

# ==========================
# CONFIGURATION
# ==========================

TOPICS = CONFIG["topics"]
JOURNALS = set(CONFIG["journals"]) if CONFIG["journals"] else None
SEARCH_PROVIDER = CONFIG.get("search_provider", "crossref").lower()
START_YEAR = CONFIG["start_year"]
END_YEAR = CONFIG["end_year"]
ROWS_PER_TOPIC = CONFIG["rows_per_topic"]
SEARCH_MODE = CONFIG.get("search_mode", "backfill").lower()
LOOKBACK_DAYS = int(CONFIG.get("lookback_days", 30))
OPENALEX_API_KEY = CONFIG.get("openalex_api_key") or os.environ.get("OPENALEX_API_KEY")
OPENALEX_SEARCH_FIELDS = (CONFIG.get("openalex_search_fields") or "title_and_abstract").lower()
OPENALEX_TITLE_TERMS = (CONFIG.get("openalex_title_terms") or "").strip()
OPENALEX_EMAIL = CONFIG.get("openalex_email") or CONFIG.get("unpaywall_email")
UNPAYWALL_EMAIL = CONFIG["unpaywall_email"]
API_TIMEOUT = CONFIG["api_timeout"]
REQUEST_DELAY = CONFIG["request_delay"]
FILTER_ONLY_OA = CONFIG["filter_only_oa"]
OUTPUT_OA_CSV = CONFIG["output_oa_csv"]
OUTPUT_ALL_CSV = CONFIG["output_all_csv"]
OUTPUT_OA_DOIS = CONFIG["output_oa_dois"]
WORK_TYPES = list(CONFIG.get("work_types") or [])
EXCLUDE_TITLE_PATTERN = (
    re.compile(CONFIG["exclude_title_pattern"], re.IGNORECASE)
    if CONFIG.get("exclude_title_pattern") else None
)
RELEVANCE_FILTER = bool(CONFIG.get("relevance_filter", False))
RELEVANCE_THRESHOLD = float(CONFIG.get("relevance_threshold", 0.89))
RELEVANCE_CHEMISTRIES = CONFIG.get("relevance_chemistries") or None
OUTPUT_FILTER_CSV = CONFIG.get("output_filter_csv", "filtered_search_hits.csv")

# OpenAlex work types (https://help.openalex.org/data/work-types/) and the
# Crossref types they standardise. Only types with a Crossref counterpart are
# listed; ``work_types`` is written in OpenAlex names.
_CROSSREF_TYPES = {
    "article": "journal-article",
    "conference-paper": "proceedings-article",
    "preprint": "posted-content",
    "supplementary-materials": "component",
    "book": "book",
    "book-chapter": "book-chapter",
    "dataset": "dataset",
    "dissertation": "dissertation",
    "report": "report",
    "standard": "standard",
    "reference-entry": "reference-entry",
    "peer-review": "peer-review",
}

# ==========================
# FOLDERS
# ==========================

RAW_FOLDER = "raw_json"
PROCESSED_FOLDER = "processed"

os.makedirs(RAW_FOLDER, exist_ok=True)
os.makedirs(PROCESSED_FOLDER, exist_ok=True)

# ==========================
# LOGGING
# ==========================

def log_message(message, level="INFO"):
    """Print formatted log message with timestamp"""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] [{level}] {message}")

# ==========================
# PART 1: SEARCH PAPER INDEX
# ==========================

def _short(topic, limit=80):
    """A topic for log lines — boolean queries can run to a thousand chars."""
    return topic if len(topic) <= limit else topic[:limit - 1] + "…"


def _save_raw_json(topic, provider, data):
    """Save an API response for debugging without failing the search."""
    safe_topic = re.sub(r"[^A-Za-z0-9_-]+", "_", topic).strip("_")
    if len(safe_topic) > 60:  # keep file names readable and within limits
        digest = hashlib.sha1(topic.encode("utf-8")).hexdigest()[:8]
        safe_topic = f"{safe_topic[:60].rstrip('_')}_{digest}"
    raw_json_path = os.path.join(RAW_FOLDER, f"{safe_topic}_{provider}.json")

    try:
        with open(raw_json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
    except IOError as e:
        log_message(f"Failed to save JSON: {str(e)}", "WARNING")


def _allowed_types(provider):
    """Configured ``work_types`` in the vocabulary of ``provider``, or None."""
    if not WORK_TYPES:
        return None
    if provider == "openalex":
        return set(WORK_TYPES)
    return {_CROSSREF_TYPES[t] for t in WORK_TYPES if t in _CROSSREF_TYPES}


_JATS_TAG = re.compile(r"<[^>]+>")


def _strip_jats(abstract):
    """Crossref abstracts come as JATS XML (``<jats:p>…</jats:p>``)."""
    if not isinstance(abstract, str):
        return ""
    return re.sub(r"\s+", " ", _JATS_TAG.sub(" ", abstract)).strip()


def _abstract_from_inverted_index(inverted_index):
    """Rebuild plain text from OpenAlex's ``abstract_inverted_index``.

    OpenAlex ships abstracts as ``{word: [positions, ...]}``; placing every
    word back at its positions recovers the original order.
    """
    if not isinstance(inverted_index, dict) or not inverted_index:
        return ""
    positions = {}
    for word, indices in inverted_index.items():
        for index in indices or []:
            positions[index] = word
    return " ".join(positions[i] for i in sorted(positions))


def search_crossref(topic):
    """
    Search Crossref API for papers matching the given topic.
    Returns papers with DOIs.
    """
    
    url = "https://api.crossref.org/works"

    params = {
        "query": topic,
        "rows": ROWS_PER_TOPIC
    }
    filters = []

    # Same two modes as OpenAlex: a recent window sorted newest-first for
    # scheduled runs, relevance ranking for a one-off backfill.
    if SEARCH_MODE == "incremental":
        since = lookback_start_date()
        filters.append(f"from-pub-date:{since}")
        params["sort"] = "published"
        params["order"] = "desc"
        mode_note = f"published since {since} ({LOOKBACK_DAYS}d window), newest first"
    else:
        mode_note = f"{START_YEAR}-{END_YEAR} catalogue, ranked by relevance"

    # Repeating ``type:`` ORs the values on the Crossref API.
    filters.extend(f"type:{t}" for t in sorted(_allowed_types("crossref") or ()))
    if filters:
        params["filter"] = ",".join(filters)

    try:
        log_message(f"Searching Crossref for: '{_short(topic)}' — {mode_note}")
        
        response = requests.get(
            url,
            params=params,
            timeout=API_TIMEOUT
        )
        
        response.raise_for_status()
        
    except requests.RequestException as e:
        log_message(f"Crossref search failed for '{_short(topic)}': {str(e)}", "ERROR")
        return []
    
    try:
        data = response.json()
    except json.JSONDecodeError:
        log_message(f"Invalid JSON from Crossref for '{_short(topic)}'", "ERROR")
        return []
    
    _save_raw_json(topic, "crossref", data)
    
    # Extract papers
    try:
        papers = data.get("message", {}).get("items", [])
    except:
        log_message(f"Could not extract papers for '{_short(topic)}'", "ERROR")
        return []
    
    results = []
    
    for paper in papers:
        
        # Get journal
        container = paper.get("container-title", [])
        if not container:
            continue
        
        journal = container[0]
        
        # Filter by journal if specified
        if JOURNALS and journal not in JOURNALS:
            continue
        
        # Get year
        year = None
        try:
            if "published-print" in paper:
                year = paper["published-print"]["date-parts"][0][0]
            elif "published-online" in paper:
                year = paper["published-online"]["date-parts"][0][0]
            elif "created" in paper:
                year = paper["created"]["date-parts"][0][0]
        except (KeyError, IndexError, TypeError):
            continue
        
        if year is None:
            continue
        # Year range applies to backfill only — see the note in search_openalex.
        if SEARCH_MODE == "backfill" and not (START_YEAR <= year <= END_YEAR):
            continue
        
        # Get DOI (important!)
        doi = paper.get("DOI", "")
        if not doi:
            continue
        
        # Get metadata
        title = paper.get("title", [""])[0] if paper.get("title") else ""
        publisher = paper.get("publisher", "")
        
        authors = paper.get("author", [])
        author_names = []
        for author in authors[:3]:
            family = author.get("family", "")
            given = author.get("given", "")
            if family:
                author_names.append(f"{given} {family}".strip())
        authors_str = "; ".join(author_names) if author_names else "Unknown"
        
        results.append({
            "search_provider": "crossref",
            "topic": topic,
            "title": title,
            "journal": journal,
            "year": year,
            "publication_date": _crossref_date(paper),
            "doi": doi,
            "publisher": publisher,
            "authors": authors_str,
            "type": paper.get("type") or "",
            "abstract": _strip_jats(paper.get("abstract")),
            "is_oa": None,  # Will be filled by Unpaywall
            "oa_status": None,
            "oa_url": None
        })
    
    log_message(f"Found {len(results)} papers for '{_short(topic)}'")
    return results


def _crossref_date(paper):
    """The earliest publication date of a Crossref work as ISO text ("2024-03-05", "2024-03", "2024")."""
    for key in ("published", "published-online", "published-print", "issued", "created"):
        try:
            parts = [int(p) for p in paper[key]["date-parts"][0] if p is not None]
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if parts:
            return "-".join([f"{parts[0]:04d}", *(f"{p:02d}" for p in parts[1:3])])
    return None


def _normalize_doi(doi):
    """Return a bare DOI from either a DOI string or doi.org URL."""
    if not doi:
        return ""
    return doi.removeprefix("https://doi.org/").removeprefix("http://doi.org/")


def lookback_start_date(days=None, today=None):
    """First day of the rolling incremental window (inclusive)."""
    days = LOOKBACK_DAYS if days is None else days
    today = today or datetime.now().date()
    return (today - timedelta(days=days)).isoformat()


def _openalex_query(mode=None):
    """
    Build the OpenAlex filter and sort for the configured search mode.

    Returns ``(filter_string, sort_string_or_None, description)``.

    The sort is the load-bearing part. OpenAlex defaults to relevance ranking
    for a ``search`` query, which is stable between runs and has no recency
    bias — so a scheduled job left on relevance would re-fetch the same papers
    forever. Incremental mode sorts by publication date instead and restricts
    the window to the recent past.
    """
    mode = (mode or SEARCH_MODE).lower()

    # Restricting the work type in the request keeps excluded types from
    # using up rows_per_topic. ``|`` ORs the values on the OpenAlex API.
    type_filter = ",type:" + "|".join(WORK_TYPES) if WORK_TYPES else ""

    if mode == "incremental":
        since = lookback_start_date()
        return (
            f"from_publication_date:{since},has_doi:true{type_filter}",
            "publication_date:desc",
            f"published since {since} ({LOOKBACK_DAYS}d window), newest first",
        )

    if mode == "backfill":
        return (
            f"publication_year:{START_YEAR}-{END_YEAR},has_doi:true{type_filter}",
            None,  # relevance ranking, which is what backfill wants
            f"{START_YEAR}-{END_YEAR} catalogue, ranked by relevance",
        )

    raise ValueError(
        f"Unsupported search_mode '{mode}' in config.py. "
        "Use 'incremental' (periodic runs) or 'backfill' (seed the database)."
    )


def _openalex_search_params(topic, filter_string, sort_string):
    """
    Where the topic goes in an OpenAlex request.

    ``search=`` matches title, abstract *and full text*, which is how a
    battery query ends up returning cement and groundwater papers that merely
    use the same words somewhere in the body. With ``openalex_search_fields``
    set to ``"title_and_abstract"`` (the default) the topic becomes a
    ``title_and_abstract.search`` filter instead — boolean operators, quotes
    and parentheses work the same — and ``openalex_title_terms`` can further
    require a word in the title. Commas separate filters on the OpenAlex API,
    so any comma in the topic is replaced by a space in that mode.
    """
    params = {}
    filters = [filter_string]
    if OPENALEX_SEARCH_FIELDS == "title_and_abstract":
        if "," in topic:
            log_message("Commas have no meaning in a title/abstract search and "
                        "are replaced by spaces", "WARNING")
        filters.append("title_and_abstract.search:" + topic.replace(",", " "))
        if OPENALEX_TITLE_TERMS:
            filters.append(f"title.search:({OPENALEX_TITLE_TERMS})")
        # Without a ``search`` parameter OpenAlex needs the ranking asked for.
        sort_string = sort_string or "relevance_score:desc"
    elif OPENALEX_SEARCH_FIELDS == "all":
        params["search"] = topic
    else:
        raise ValueError(
            f"Unsupported openalex_search_fields '{OPENALEX_SEARCH_FIELDS}' in "
            f"config.py. Use 'title_and_abstract' or 'all'."
        )
    params["filter"] = ",".join(filters)
    if sort_string:
        params["sort"] = sort_string
    return params


def _article_locations(data, provider):
    """Retain landing pages separately from main-PDF candidates, CSV-safe JSON."""
    if provider == "openalex":
        raw = [data.get("primary_location"), data.get("best_oa_location")]
        raw.extend(data.get("locations") or [])
    else:
        raw = [data.get("best_oa_location")]
        raw.extend(data.get("oa_locations") or [])
    locations = []
    for loc in raw:
        if not loc:
            continue
        item = {
            "landing_page_url": loc.get("landing_page_url") if provider == "openalex" else loc.get("url_for_landing_page"),
            "pdf_url": loc.get("pdf_url") if provider == "openalex" else loc.get("url_for_pdf"),
            "source": loc.get("source") if provider == "openalex" else loc.get("host_type"),
            "is_oa": loc.get("is_oa") if provider == "openalex" else data.get("is_oa"),
            "version": loc.get("version"), "license": loc.get("license"), "provider": provider,
        }
        if item not in locations:
            locations.append(item)
    return locations


class OAResult(tuple):
    """Backward-compatible four-tuple plus already-fetched location metadata."""

    def __new__(cls, is_oa, status, url, urls, locations):
        result = super().__new__(cls, (is_oa, status, url, urls))
        result.locations = locations
        return result


def _openalex_pdf_urls(work):
    """Direct PDF links OpenAlex itself lists for a work, best first."""
    urls = []
    best = work.get("best_oa_location") or {}
    candidates = [best.get("pdf_url"), (work.get("open_access") or {}).get("oa_url")]
    candidates += [loc.get("pdf_url") for loc in (work.get("locations") or [])
                   if loc and loc.get("is_oa")]
    for url in candidates:
        url = (url or "").strip()
        if url and url not in urls:
            urls.append(url)
    return urls


def search_openalex(topic):
    """
    Search the OpenAlex Works API and return the same paper schema as Crossref.

    OpenAlex allows at most 100 results per page, so this function paginates
    until ROWS_PER_TOPIC results have been retrieved or no results remain.
    """
    url = "https://api.openalex.org/works"
    papers = []
    page = 1

    filter_string, sort_string, description = _openalex_query()
    log_message(f"Searching OpenAlex for: '{_short(topic)}' — {description}")

    while len(papers) < ROWS_PER_TOPIC:
        params = _openalex_search_params(topic, filter_string, sort_string)
        params["per_page"] = min(100, ROWS_PER_TOPIC - len(papers))
        params["page"] = page
        if OPENALEX_API_KEY:
            params["api_key"] = OPENALEX_API_KEY
        if OPENALEX_EMAIL:
            params["mailto"] = OPENALEX_EMAIL

        try:
            response = requests.get(url, params=params, timeout=API_TIMEOUT)
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as e:
            log_message(f"OpenAlex search failed for '{_short(topic)}': {str(e)}", "ERROR")
            return []
        except (json.JSONDecodeError, ValueError):
            log_message(f"Invalid JSON from OpenAlex for '{_short(topic)}'", "ERROR")
            return []

        page_results = data.get("results", [])
        if not isinstance(page_results, list):
            log_message(f"Could not extract papers for '{_short(topic)}'", "ERROR")
            return []

        # Warn once if the cap is hiding part of the window. Results are sorted
        # newest-first, so the papers past the cap are the older ones — and they
        # will rank below newer papers on every subsequent run too, meaning they
        # are never picked up. Silent truncation would look like a healthy run.
        if page == 1:
            available = (data.get("meta") or {}).get("count")
            if isinstance(available, int) and available > ROWS_PER_TOPIC:
                message = (
                    f"'{_short(topic)}': {available} papers match this search but "
                    f"rows_per_topic={ROWS_PER_TOPIC} caps the run at "
                    f"{ROWS_PER_TOPIC}. The {available - ROWS_PER_TOPIC} older "
                    f"paper(s) in the window will not be seen on this or any "
                    f"later run."
                )
                log_message(message, "WARNING")
                report_issue(
                    "search_window_truncated", message,
                    details={"topic": topic, "available": available,
                             "cap": ROWS_PER_TOPIC, "mode": SEARCH_MODE,
                             "lookback_days": LOOKBACK_DAYS},
                )

        papers.extend(page_results)
        if not page_results or len(page_results) < params["per_page"]:
            break

        page += 1

    _save_raw_json(topic, "openalex", {"results": papers})

    results = []
    for paper in papers:
        primary_location = paper.get("primary_location") or {}
        source = primary_location.get("source") or {}
        journal = source.get("display_name") or ""

        if not journal:
            continue
        if JOURNALS and journal not in JOURNALS:
            continue

        year = paper.get("publication_year")
        if not isinstance(year, int):
            continue
        # The year range belongs to backfill mode only. Applying it in
        # incremental mode would silently discard every result the moment
        # end_year fell behind the calendar — an empty run that looks healthy.
        if SEARCH_MODE == "backfill" and not (START_YEAR <= year <= END_YEAR):
            continue

        doi = _normalize_doi(paper.get("doi"))
        if not doi:
            continue

        author_names = []
        for authorship in (paper.get("authorships") or [])[:3]:
            author = authorship.get("author") or {}
            display_name = author.get("display_name")
            if display_name:
                author_names.append(display_name)

        results.append({
            "search_provider": "openalex",
            "topic": topic,
            "title": paper.get("display_name") or paper.get("title") or "",
            "journal": journal,
            "year": year,
            "publication_date": paper.get("publication_date") or str(year),
            "doi": doi,
            "publisher": source.get("host_organization_name") or "",
            "authors": "; ".join(author_names) if author_names else "Unknown",
            "type": paper.get("type") or "",
            "abstract": _abstract_from_inverted_index(paper.get("abstract_inverted_index")),
            "openalex_pdf_urls": " | ".join(_openalex_pdf_urls(paper)),
            "openalex_id": paper.get("id"),
            "publisher_landing_page": (paper.get("primary_location") or {}).get("landing_page_url"),
            "article_locations": json.dumps(_article_locations(paper, "openalex")),
            "is_oa": None,
            "oa_status": None,
            "oa_url": None,
        })

    log_message(f"Found {len(results)} papers for '{_short(topic)}'")
    return results


def search_papers(topic, provider=None):
    """Search for papers using the configured provider."""
    selected_provider = (provider or SEARCH_PROVIDER).lower()
    search_functions = {
        "crossref": search_crossref,
        "openalex": search_openalex,
    }

    try:
        search_function = search_functions[selected_provider]
    except KeyError as e:
        supported = ", ".join(sorted(search_functions))
        raise ValueError(
            f"Unsupported search provider '{selected_provider}'. Choose: {supported}"
        ) from e

    return search_function(topic)

# ==========================
# PART 1b: FILTER SEARCH HITS
# ==========================

def exclusion_reason(paper):
    """
    Why a search hit should be dropped before any API call, or None.

    Two cheap checks: the work type must be one of ``work_types`` (a safety
    net — the search request already asks for those types), and the title
    must not match ``exclude_title_pattern``. The latter exists because
    OpenAlex tags most reviews as ``article``.
    """
    allowed = _allowed_types(paper.get("search_provider"))
    paper_type = paper.get("type") or ""
    if allowed is not None and paper_type and paper_type not in allowed:
        return f"type:{paper_type}"
    if EXCLUDE_TITLE_PATTERN is not None:
        match = EXCLUDE_TITLE_PATTERN.search(paper.get("title") or "")
        if match:
            return f"title:{match.group(0).lower()}"
    return None


def filter_relevant_papers(all_papers, threshold=None, chemistries=None):
    """
    Drop search hits that do not read like battery papers.

    Scores title + abstract against a prototype paper per battery chemistry
    with SPECTER2 (see relevance.py) and keeps papers whose best match reaches
    ``threshold``. Every paper is annotated with ``relevance_score`` and
    ``relevance_chemistry``; dropped ones also get a ``drop_reason``.
    """
    if not all_papers:
        return []

    import relevance  # deferred: pulls in torch/transformers

    threshold = RELEVANCE_THRESHOLD if threshold is None else threshold
    chemistries = RELEVANCE_CHEMISTRIES if chemistries is None else chemistries

    without_abstract = sum(1 for p in all_papers if not (p.get("abstract") or "").strip())
    log_message(f"Scoring {len(all_papers)} papers for relevance "
                f"(threshold {threshold:.2f}, "
                f"{'all chemistries' if not chemistries else ', '.join(chemistries)})")
    if without_abstract:
        log_message(f"{without_abstract} paper(s) have no abstract and are "
                    f"scored on the title alone", "WARNING")

    kept, dropped = relevance.filter_relevant(all_papers, threshold, chemistries)
    for paper in dropped:
        paper["drop_reason"] = f"relevance:{paper['relevance_score']:.3f}<{threshold:.2f}"

    log_message(f"✓ Relevant: {len(kept)}   ✗ Dropped: {len(dropped)}")
    for paper in dropped:
        log_message(f"  dropped {paper['relevance_score']:.3f}  {paper.get('title', '')[:80]}")
    return kept


def filter_search_hits(all_papers):
    """
    STEP 1b: drop hits by work type, then title pattern, then relevance.

    Every hit — kept or dropped — is written with its ``drop_reason`` (empty
    when kept) and relevance score to ``processed/filtered_search_hits.csv``,
    so the filters can be audited and the threshold re-tuned.
    """
    if not all_papers:
        return []

    kept = []
    for paper in all_papers:
        reason = exclusion_reason(paper)
        paper["drop_reason"] = reason or ""
        if reason is None:
            kept.append(paper)

    excluded = len(all_papers) - len(kept)
    if WORK_TYPES or EXCLUDE_TITLE_PATTERN is not None:
        log_message(f"\nWork type / title filter: kept {len(kept)}, dropped {excluded}")
        for paper in all_papers:
            if paper["drop_reason"]:
                log_message(f"  dropped [{paper['drop_reason']}]  {paper.get('title', '')[:80]}")

    if RELEVANCE_FILTER and kept:
        kept = filter_relevant_papers(kept)

    csv_path = os.path.join(PROCESSED_FOLDER, OUTPUT_FILTER_CSV)
    df = pd.DataFrame(all_papers)
    df["kept"] = df["drop_reason"] == ""
    if "relevance_score" in df.columns:
        df = df.sort_values(["kept", "relevance_score"], ascending=[True, True])
    else:
        df = df.sort_values("kept")
    df.to_csv(csv_path, index=False, encoding="utf-8")
    log_message(f"✓ Search hits after filtering: {len(kept)} of {len(all_papers)} "
                f"(all hits with drop reasons in {csv_path})")
    return kept

# ==========================
# PART 2: CHECK UNPAYWALL
# ==========================

def _oa_pdf_locations(data):
    """
    Every PDF URL Unpaywall lists for a work, best location first.

    Direct PDF links (``url_for_pdf``) come before bare location URLs, and
    repository copies (PMC, arXiv, institutional) are kept alongside the
    publisher's: a publisher site may refuse programmatic downloads while a
    repository copy of the same paper downloads fine.
    """
    locations = []
    best = data.get("best_oa_location") or {}
    if best:
        locations.append(best)
    locations.extend(loc for loc in (data.get("oa_locations") or []) if loc)

    urls = []
    for key in ("url_for_pdf", "url"):
        for loc in locations:
            url = (loc.get(key) or "").strip()
            if url and url not in urls:
                urls.append(url)
    return urls


def check_unpaywall(doi):
    """
    Check if a paper is open access using Unpaywall API.
    Returns (is_oa, oa_status, oa_url, oa_urls) — ``oa_url`` is the best
    location, ``oa_urls`` every location Unpaywall knows (see
    ``_oa_pdf_locations``).
    """
    
    if not doi:
        return None, None, None, []
    
    url = f"https://api.unpaywall.org/v2/{doi}"
    
    params = {
        "email": UNPAYWALL_EMAIL
    }
    
    try:
        response = requests.get(
            url,
            params=params,
            timeout=API_TIMEOUT
        )
        
        if response.status_code == 404:
            return False, "not_found", None, []
        
        response.raise_for_status()
        
    except requests.RequestException as e:
        log_message(f"Unpaywall check failed for {doi}: {str(e)}", "WARNING")
        return None, "error", None, []
    
    try:
        data = response.json()
    except json.JSONDecodeError:
        return None, "error", None, []
    
    # Extract OA information
    is_oa = data.get("is_oa", False)
    
    oa_status = data.get("oa_status", "closed")
    
    # Every OA location, direct PDFs first. ``url`` may point to a publisher
    # landing page, which cannot be consumed by the PDF extraction pipeline.
    oa_urls = _oa_pdf_locations(data) if is_oa else []
    oa_url = oa_urls[0] if oa_urls else None
    
    return OAResult(is_oa, oa_status, oa_url, oa_urls, _article_locations(data, "unpaywall"))

# ==========================
# PART 3: PROCESS ALL PAPERS
# ==========================

def process_all_papers(all_papers):
    """
    Check OA status for all papers using Unpaywall.
    """
    
    log_message(f"\nChecking Unpaywall for {len(all_papers)} papers...")
    log_message("This may take a few minutes...\n")
    
    for idx, paper in enumerate(all_papers, 1):
        
        doi = paper["doi"]
        
        # Check with Unpaywall
        oa_result = check_unpaywall(doi)
        is_oa, oa_status, oa_url, oa_urls = oa_result
        locations = json.loads(paper.get("article_locations") or "[]")
        for location in getattr(oa_result, "locations", []):
            if location not in locations:
                locations.append(location)
        paper["article_locations"] = json.dumps(locations)
        
        # Update paper. OpenAlex's own PDF links go after Unpaywall's as
        # further candidates — the two services do not always list the same
        # locations.
        for url in (paper.get("openalex_pdf_urls") or "").split(" | "):
            if url and url not in oa_urls:
                oa_urls.append(url)
        paper["is_oa"] = is_oa
        paper["oa_status"] = oa_status
        paper["oa_url"] = oa_url or (oa_urls[0] if oa_urls and is_oa else None)
        paper["oa_urls"] = " | ".join(oa_urls)
        
        # Progress
        if idx % 10 == 0:
            oa_count = sum(1 for p in all_papers[:idx] if p["is_oa"])
            log_message(f"Progress: {idx}/{len(all_papers)} | OA: {oa_count}")
        
        # Rate limiting
        time.sleep(REQUEST_DELAY)
    
    return all_papers

# ==========================
# MAIN EXECUTION
# ==========================

def main():
    """Main execution function"""
    
    log_message("=" * 80)
    log_message("OPEN ACCESS PAPER PIPELINE")
    log_message("=" * 80)
    log_message("")
    log_message(f"STEP 1: Search {SEARCH_PROVIDER.title()} for papers")
    log_message("STEP 1b: Drop unwanted work types, review-like titles"
                + (" and off-topic papers (SPECTER2)" if RELEVANCE_FILTER else ""))
    log_message("STEP 2: Check Unpaywall for Open Access status")
    log_message("STEP 3: Filter and output results")
    log_message("")
    if SEARCH_MODE == "incremental":
        log_message(f"Mode: INCREMENTAL — papers published since "
                    f"{lookback_start_date()} ({LOOKBACK_DAYS}-day window)")
    else:
        log_message(f"Mode: BACKFILL — {START_YEAR}-{END_YEAR} catalogue by "
                    f"relevance. Switch search_mode to 'incremental' in "
                    f"config.py for scheduled runs.")
    log_message("")
    
    # =====================
    # STEP 1: SEARCH
    # =====================
    
    all_papers = []
    
    for idx, topic in enumerate(TOPICS, 1):
        log_message("-" * 80)
        log_message(f"Topic {idx}/{len(TOPICS)}: '{_short(topic)}'")
        log_message("-" * 80)
        
        papers = search_papers(topic)
        all_papers.extend(papers)
        
        time.sleep(REQUEST_DELAY)
    
    if not all_papers:
        log_message("No papers found!", "ERROR")
        return []

    log_message(f"\n✓ Total papers found: {len(all_papers)}")

    # =====================
    # STEP 1b: FILTER HITS
    # =====================

    all_papers = filter_search_hits(all_papers)
    if not all_papers:
        log_message("No papers left after filtering!", "ERROR")
        return []
    
    # =====================
    # STEP 2: CHECK OA
    # =====================
    
    all_papers = process_all_papers(all_papers)
    
    oa_papers = [p for p in all_papers if p["is_oa"]]
    closed_papers = [p for p in all_papers if not p["is_oa"]]
    error_papers = [p for p in all_papers if p["is_oa"] is None]
    
    log_message(f"\n{'=' * 80}")
    log_message("OPEN ACCESS STATUS")
    log_message(f"{'=' * 80}")
    log_message(f"✓ Open Access: {len(oa_papers)}")
    log_message(f"✗ Closed Access: {len(closed_papers)}")
    log_message(f"? Unknown/Error: {len(error_papers)}")
    
    # =====================
    # STEP 3: SAVE RESULTS
    # =====================
    
    log_message(f"\n{'=' * 80}")
    log_message("SAVING RESULTS")
    log_message(f"{'=' * 80}\n")
    
    # Save all papers (with OA status)
    df_all = pd.DataFrame(all_papers)
    df_all = df_all.sort_values(by=["year", "journal"], ascending=[False, True])
    
    all_csv_path = os.path.join(PROCESSED_FOLDER, OUTPUT_ALL_CSV)
    df_all.to_csv(all_csv_path, index=False, encoding="utf-8")
    log_message(f"✓ All papers CSV: {all_csv_path}")
    
    # Save only OA papers
    if oa_papers:
        df_oa = pd.DataFrame(oa_papers)
        df_oa = df_oa.sort_values(by=["year", "journal"], ascending=[False, True])
        
        oa_csv_path = os.path.join(PROCESSED_FOLDER, OUTPUT_OA_CSV)
        df_oa.to_csv(oa_csv_path, index=False, encoding="utf-8")
        log_message(f"✓ OA papers CSV: {oa_csv_path}")
        
        # Save OA DOIs only
        oa_dois_path = os.path.join(PROCESSED_FOLDER, OUTPUT_OA_DOIS)
        with open(oa_dois_path, "w", encoding="utf-8") as f:
            for doi in df_oa["doi"]:
                f.write(f"{doi}\n")
        log_message(f"✓ OA DOIs list: {oa_dois_path}")
    
    # =====================
    # STATISTICS
    # =====================
    
    log_message(f"\n{'=' * 80}")
    log_message("STATISTICS")
    log_message(f"{'=' * 80}\n")
    
    log_message("OA Status Summary:")
    for status in df_all["oa_status"].unique():
        count = len(df_all[df_all["oa_status"] == status])
        log_message(f"  {status}: {count}")
    
    if oa_papers:
        log_message("\nOA Papers by Journal:")
        for journal, count in df_oa["journal"].value_counts().items():
            log_message(f"  {journal}: {count}")
        
        log_message("\nOA Papers by Year:")
        for year, count in df_oa["year"].value_counts().sort_index(ascending=False).items():
            log_message(f"  {year}: {count}")
    
    log_message(f"\n{'=' * 80}")
    log_message("✓ PROCESS COMPLETED")
    log_message(f"{'=' * 80}\n")

    # Return all checked papers (each dict carries is_oa/oa_status/doi/...)
    # so callers can route them onward without re-reading the CSV.
    return all_papers

# ==========================
# RUN
# ==========================

if __name__ == "__main__":
    main()
