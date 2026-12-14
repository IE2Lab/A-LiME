# ==========================
# COMPLETE OA PAPER CONFIG
# ==========================
# Configuration for fetching papers and checking Open Access status

# ── Building blocks for the OpenAlex topic query ──
# OpenAlex search syntax: words are ANDed, `OR` / `NOT` / parentheses group,
# "double quotes" match a phrase, words are stemmed (batteries = battery).
# The topic is matched against title + abstract (see openalex_search_fields).
#
# Measured on the live API (2026-09-15, 90-day window, newest 50):
#   "ionic conductivity, liquid electrolyte"  30/50 survive the filters
#   the query below                           47/50 survive, all electrolyte-
#                                             centric, no solid/polymer papers
_BATTERY = (
    '(battery OR batteries OR anode OR cathode OR "full cell" OR "half cell" OR "coin cell" OR "pouch cell"'
    'OR "symmetric cell")'
)
_LIQUID = (
    '(liquid OR solvent OR solvents OR "lithium salt" OR "sodium salt" OR salt '
    'OR additive OR additives OR "ionic liquid" OR "high-concentration" '
    'OR "localized high-concentration" OR carbonate OR ether OR diluent '
    'OR "salt concentration" OR aqueous OR "deep eutectic" OR solvation)'
)
# Electrolyte properties and battery figures of merit.
_FIGURES_OF_MERIT = (
    '("ionic conductivity" OR conductivity OR "Coulombic efficiency" '
    'OR "capacity retention" OR "cycling stability" OR "cycling performance" '
    'OR "cycle life" OR lifespan OR reversibility OR "transference number" '
    'OR viscosity OR "electrochemical stability" OR "stability window" '
    'OR "oxidative stability" OR "rate capability" OR "specific capacity" '
    'OR "energy density" OR "plating and stripping" OR "plating/stripping" '
    'OR "solvation structure")'
)
# Solid / polymer / gel electrolytes are out of scope. NOTE: never exclude
# "solid electrolyte" itself — stemming would also drop every paper that
# mentions the solid electrolyte interphase (SEI).
_NOT_SOLID = (
    'NOT ("all-solid-state" OR "solid-state battery" OR "solid-state electrolyte" '
    'OR "polymer electrolyte" OR "gel electrolyte" OR "gel polymer" '
    'OR "composite electrolyte" OR "composite solid" OR garnet OR LLZO OR NASICON '
    'OR "sulfide electrolyte" OR argyrodite OR "quasi-solid" OR hydrogel)'
)
LIQUID_ELECTROLYTE_QUERY = (
    f"electrolyte AND {_BATTERY} AND {_LIQUID} AND {_FIGURES_OF_MERIT} {_NOT_SOLID}"
)

CONFIG = {
    # Download and mine SI PDFs alongside new papers by default.
    # Standalone backfill: python -m libs.supplementary --csv <search CSV>
    "supplementary": {
        "mode": "extract",  # off / discover / download / extract
        "root": "data/supplementary",  # relative to the pipeline working directory
        "policy": {},  # overrides for libs.supplementary.Policy
    },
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
    
    # Research topics. Each entry is one OpenAlex search (boolean syntax
    # allowed, see the building blocks above). Results of all topics are
    # pooled; the same DOI is only ever extracted once.
    "topics": [
        LIQUID_ELECTROLYTE_QUERY,
    ],

    # Where the topic is matched. "title_and_abstract" (recommended) or
    # "all", which also searches the full text and pulls in every paper that
    # merely uses the same words somewhere in its body.
    "openalex_search_fields": "title_and_abstract",

    # Additionally require one of these words in the TITLE (OpenAlex boolean
    # syntax, without outer parentheses). This is what makes the result set
    # electrolyte-centric rather than "battery paper that mentions the
    # electrolyte": with it, 47/50 hits were electrolyte studies; without it,
    # separator/cathode papers came through and the volume doubled. "" = off.
    "openalex_title_terms": (
        'electrolyte OR electrolytes OR solvent OR solvents OR additive '
        'OR additives OR solvation OR "ionic liquid" OR salt OR salts OR diluent '
        'OR "deep eutectic" OR co-solvent OR cosolvent'
    ),
    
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
    #       by relevance. Use this once to seed the database. Rather than
    #       editing this setting, run the flow once with
    #       `--search-mode backfill` (it overrides this value for that run
    #       only); see "Seeding the database with older papers" in
    #       docs/automation.md.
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
    "start_year": 2000,
    "end_year": 2026,

    # Results per topic (per run). In incremental mode this is a safety cap,
    # not a target — the window itself decides how many papers come back.
    # The liquid-electrolyte query above returns ~8 papers/day, so a 30-day
    # window needs ~250; 50 would silently cap the run (a warning is logged).
    "rows_per_topic": 250,

    # =====================
    # SEARCH-HIT FILTERS
    # =====================
    # Three filters run on the search results before the Unpaywall check, so
    # unwanted papers cost neither API calls nor downloads. Every hit — kept
    # or dropped — is written to processed/filtered_search_hits.csv with a
    # drop_reason column, so the filters can be audited and re-tuned.

    # ── 1. Work type ──
    # OpenAlex work types to keep (https://help.openalex.org/data/work-types/).
    # Sent with the search request itself, so excluded types do not use up
    # rows_per_topic. Crossref searches use the equivalent Crossref types.
    # [] = keep every type.
    "work_types": ["article", "conference-paper", "preprint", "supplementary-materials"],

    # ── 2. Title pattern ──
    # OpenAlex only labels a work "review" when the publisher does; in a
    # sample of 150 hits all 42 review-like titles were typed "article". So
    # reviews, perspectives, roadmaps, comments, errata ... are also dropped
    # by title. Case-insensitive regex; every drop is logged. None = off.
    "exclude_title_pattern": (
        r"\b(reviews?|mini-?reviews?|overview|perspectives?|roadmap|outlook|"
        r"commentary|viewpoint|survey|tutorial|primer|editorial|highlights?|"
        r"comment on|reply to|response to|correction|corrigendum|erratum|"
        r"retraction|withdrawn|recent (advances|progress|developments|trends)|"
        r"advances in|progress in|state[- ]of[- ]the[- ]art|"
        r"challenges|strategies|opportunities|prospects)\b"
    ),

    # ── 3. Relevance (SPECTER2) ──
    # A keyword search returns many papers that merely share vocabulary with
    # the topic (catalysis, corrosion, cement ...). With this on, each hit's
    # title + abstract is embedded with SPECTER2 and compared with a prototype
    # paper per battery chemistry (see relevance.py); hits whose best match is
    # below the threshold are dropped.
    #
    # On 150 real OpenAlex hits, everything below 0.89 was off-topic and the
    # first battery paper scored 0.891 — so 0.89 removes the noise without
    # losing papers. Lower it (0.87) if a topic's papers are being dropped;
    # raise it (0.91) to be stricter.
    "relevance_filter": True,
    "relevance_threshold": 0.87, ## 0.89 initially

    # Restrict the gate to some chemistries (names from BATTERY_CHEMISTRIES,
    # e.g. ["lithium-metal", "lithium-ion"]). Empty = any battery chemistry.
    "relevance_chemistries": [],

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
    "output_filter_csv": "filtered_search_hits.csv",
    
    # Filter settings
    "filter_only_oa": True,  # Only show OA papers in final output
}
