# ==========================
# COMPLETE OA PAPER CONFIG
# ==========================
# Configuration for fetching papers and checking Open Access status

CONFIG = {
    # =====================
    # SEARCH SETTINGS
    # =====================
    
    # Research topics
    "topics": [
        # "lithium sulfur battery",
        "liquid electrolye", 
        "sodium metal battery",

    ],
    
    # Journals to search (top impact factor + others)
    # Leave empty [] to search ALL journals
    "journals": [


    ],
    
    # Year range
    "start_year": 2021,
    "end_year": 2025,
    
    # Results per topic
    "rows_per_topic": 500,
    
    # =====================
    # UNPAYWALL SETTINGS
    # =====================
    
    # Your email (required for Unpaywall API)
    # Sign up: https://unpawebsitesandapps4pgmail/api
    "unpaywall_email": "websitesandapps4@gmail.com",  # CHANGE THIS!
    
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
