# ==========================
# OPEN ACCESS PAPER PIPELINE
# ==========================
# Complete solution: Search → Fetch → Check OA → Filter → Output

import requests
import json
import pandas as pd
import os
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
OPENALEX_EMAIL = CONFIG.get("openalex_email") or CONFIG.get("unpaywall_email")
UNPAYWALL_EMAIL = CONFIG["unpaywall_email"]
API_TIMEOUT = CONFIG["api_timeout"]
REQUEST_DELAY = CONFIG["request_delay"]
FILTER_ONLY_OA = CONFIG["filter_only_oa"]
OUTPUT_OA_CSV = CONFIG["output_oa_csv"]
OUTPUT_ALL_CSV = CONFIG["output_all_csv"]
OUTPUT_OA_DOIS = CONFIG["output_oa_dois"]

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

def _save_raw_json(topic, provider, data):
    """Save an API response for debugging without failing the search."""
    safe_topic = topic.replace(" ", "_").replace("/", "_")
    raw_json_path = os.path.join(RAW_FOLDER, f"{safe_topic}_{provider}.json")

    try:
        with open(raw_json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
    except IOError as e:
        log_message(f"Failed to save JSON: {str(e)}", "WARNING")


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

    # Same two modes as OpenAlex: a recent window sorted newest-first for
    # scheduled runs, relevance ranking for a one-off backfill.
    if SEARCH_MODE == "incremental":
        since = lookback_start_date()
        params["filter"] = f"from-pub-date:{since}"
        params["sort"] = "published"
        params["order"] = "desc"
        mode_note = f"published since {since} ({LOOKBACK_DAYS}d window), newest first"
    else:
        mode_note = f"{START_YEAR}-{END_YEAR} catalogue, ranked by relevance"

    try:
        log_message(f"Searching Crossref for: '{topic}' — {mode_note}")
        
        response = requests.get(
            url,
            params=params,
            timeout=API_TIMEOUT
        )
        
        response.raise_for_status()
        
    except requests.RequestException as e:
        log_message(f"Crossref search failed for '{topic}': {str(e)}", "ERROR")
        return []
    
    try:
        data = response.json()
    except json.JSONDecodeError:
        log_message(f"Invalid JSON from Crossref for '{topic}'", "ERROR")
        return []
    
    _save_raw_json(topic, "crossref", data)
    
    # Extract papers
    try:
        papers = data.get("message", {}).get("items", [])
    except:
        log_message(f"Could not extract papers for '{topic}'", "ERROR")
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
            "doi": doi,
            "publisher": publisher,
            "authors": authors_str,
            "is_oa": None,  # Will be filled by Unpaywall
            "oa_status": None,
            "oa_url": None
        })
    
    log_message(f"Found {len(results)} papers for '{topic}'")
    return results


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

    if mode == "incremental":
        since = lookback_start_date()
        return (
            f"from_publication_date:{since},has_doi:true",
            "publication_date:desc",
            f"published since {since} ({LOOKBACK_DAYS}d window), newest first",
        )

    if mode == "backfill":
        return (
            f"publication_year:{START_YEAR}-{END_YEAR},has_doi:true",
            None,  # relevance ranking, which is what backfill wants
            f"{START_YEAR}-{END_YEAR} catalogue, ranked by relevance",
        )

    raise ValueError(
        f"Unsupported search_mode '{mode}' in config.py. "
        "Use 'incremental' (periodic runs) or 'backfill' (seed the database)."
    )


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
    log_message(f"Searching OpenAlex for: '{topic}' — {description}")

    while len(papers) < ROWS_PER_TOPIC:
        params = {
            "search": topic,
            "filter": filter_string,
            "per_page": min(100, ROWS_PER_TOPIC - len(papers)),
            "page": page,
        }
        if sort_string:
            params["sort"] = sort_string
        if OPENALEX_API_KEY:
            params["api_key"] = OPENALEX_API_KEY
        if OPENALEX_EMAIL:
            params["mailto"] = OPENALEX_EMAIL

        try:
            response = requests.get(url, params=params, timeout=API_TIMEOUT)
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as e:
            log_message(f"OpenAlex search failed for '{topic}': {str(e)}", "ERROR")
            return []
        except (json.JSONDecodeError, ValueError):
            log_message(f"Invalid JSON from OpenAlex for '{topic}'", "ERROR")
            return []

        page_results = data.get("results", [])
        if not isinstance(page_results, list):
            log_message(f"Could not extract papers for '{topic}'", "ERROR")
            return []

        # Warn once if the cap is hiding part of the window. Results are sorted
        # newest-first, so the papers past the cap are the older ones — and they
        # will rank below newer papers on every subsequent run too, meaning they
        # are never picked up. Silent truncation would look like a healthy run.
        if page == 1:
            available = (data.get("meta") or {}).get("count")
            if isinstance(available, int) and available > ROWS_PER_TOPIC:
                message = (
                    f"'{topic}': {available} papers match this search but "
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
            "doi": doi,
            "publisher": source.get("host_organization_name") or "",
            "authors": "; ".join(author_names) if author_names else "Unknown",
            "is_oa": None,
            "oa_status": None,
            "oa_url": None,
        })

    log_message(f"Found {len(results)} papers for '{topic}'")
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
# PART 2: CHECK UNPAYWALL
# ==========================

def check_unpaywall(doi):
    """
    Check if a paper is open access using Unpaywall API.
    Returns (is_oa, oa_status, oa_url)
    """
    
    if not doi:
        return None, None, None
    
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
            return False, "not_found", None
        
        response.raise_for_status()
        
    except requests.RequestException as e:
        log_message(f"Unpaywall check failed for {doi}: {str(e)}", "WARNING")
        return None, "error", None
    
    try:
        data = response.json()
    except json.JSONDecodeError:
        return None, "error", None
    
    # Extract OA information
    is_oa = data.get("is_oa", False)
    
    oa_status = data.get("oa_status", "closed")
    
    # Get OA URL (preferred locations)
    oa_url = None
    if is_oa:
        best_oa_location = data.get("best_oa_location", {})
        if best_oa_location:
            # Prefer a direct PDF. ``url`` may point to a publisher landing
            # page, which cannot be consumed by the PDF extraction pipeline.
            oa_url = (
                best_oa_location.get("url_for_pdf")
                or best_oa_location.get("url")
                or ""
            )
    
    return is_oa, oa_status, oa_url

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
        is_oa, oa_status, oa_url = check_unpaywall(doi)
        
        # Update paper
        paper["is_oa"] = is_oa
        paper["oa_status"] = oa_status
        paper["oa_url"] = oa_url
        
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
        log_message(f"Topic {idx}/{len(TOPICS)}: '{topic}'")
        log_message("-" * 80)
        
        papers = search_papers(topic)
        all_papers.extend(papers)
        
        time.sleep(REQUEST_DELAY)
    
    if not all_papers:
        log_message("No papers found!", "ERROR")
        return []

    log_message(f"\n✓ Total papers found: {len(all_papers)}")
    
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
