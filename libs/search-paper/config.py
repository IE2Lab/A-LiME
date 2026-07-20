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
        "zinc-air battery, sodium metal battery, liquid electrolyte",

    ],
    
    # Journals to search (top impact factor + others)
    # Leave empty [] to search ALL journals
    "journals": [


    ],
    
    # Year range
    "start_year": 2020,
    "end_year": 2026,
    
    # Results per topic
    "rows_per_topic": 100,
    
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
