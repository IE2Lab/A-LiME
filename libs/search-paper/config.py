# ==========================
# COMPLETE OA PAPER CONFIG
# ==========================
# Configuration for fetching papers and checking Open Access status

CONFIG = {
    # =====================
    # SEARCH SETTINGS
    # =====================

    # Paper index to search: "crossref" or "openalex"
    "search_provider": "openalex",

    # Optional OpenAlex credentials. A free API key increases the daily quota.
    # Prefer setting the OPENALEX_API_KEY environment variable instead of
    # putting a key in this file.
    "openalex_api_key": None,
    "openalex_email": "ritesh.kumar@tcgcrest.org",
    
    # Research topics
    "topics": [
        "ionic conductivity, liquid electrolyte",

    ],
    
    # Journals to search (top impact factor + others)
    # Leave empty [] to search ALL journals
    "journals": [


    ],
    
    # =====================
    # SEARCH MODE
    # =====================
    # How the result set is chosen. This matters a great deal for scheduled
    # runs — see docs/automation.md.
    #
    #   "incremental" — only papers published in the last `lookback_days`,
    #       newest first. This is what a periodic run needs.
    #
    #   "backfill" — the historical catalogue for the year range below, ranked
    #       by relevance. Use this once to seed the database, then switch back
    #       to "incremental".
    #
    # Why it matters: in backfill mode OpenAlex ranks by relevance, which has
    # no recency bias and is stable between runs. Left on "backfill", a weekly
    # job would re-fetch the same top-N papers forever and never see anything
    # new. (Measured on a battery topic: the relevance-ranked top 100 held 26
    # papers from 2020 and exactly 0 from the current year.)
    "search_mode": "incremental",

    # ── incremental mode ──
    # Rolling window, in days, ending today.
    #
    # Set this comfortably LARGER than your schedule interval, so a missed run
    # (laptop asleep, failed run) cannot open a permanent gap. Overlap is free:
    # papers already in data/alime.db are skipped without being re-downloaded.
    #   weekly schedule  -> 30
    #   monthly schedule -> 60-90
    #
    # This filters on *publication* date. Filtering on when OpenAlex indexed a
    # record (from_created_date) would be more precise, but that filter needs
    # a paid OpenAlex plan, so a generous overlap stands in for it.
    "lookback_days": 30,

    # ── backfill mode ──
    # Year range for the historical catalogue. Ignored in incremental mode.
    "start_year": 2020,
    "end_year": 2026,

    # Results per topic (per run). In incremental mode this is a safety cap,
    # not a target — the window itself decides how many papers come back.
    "rows_per_topic": 50,

    # =====================
    # UNPAYWALL SETTINGS
    # =====================
    
    # Your email (required for Unpaywall API)
    # Sign up: https://unpawebsitesandapps4pgmail/api
    "unpaywall_email": "ritesh.kumar@tcgcrest.org",  # CHANGE THIS!
    
    # API timeout
    "api_timeout": 30,
    "request_delay": 0.5,
    
    # =====================
    # OUTPUT SETTINGS
    # =====================
    
    # Output files
    "output_oa_csv": "open_access_papers.csv",
    "output_all_csv": "all_papers_checked.csv",
    "output_oa_dois": "oa_dois_only.txt",
    
    # Filter settings
    "filter_only_oa": True,  # Only show OA papers in final output
}
