# config.py

from pathlib import Path


# =====================================================
# USER SETTINGS
# =====================================================

# Required for Unpaywall API
UNPAYWALL_EMAIL = "sourabhsubhasish7@gmail.com"


# =====================================================
# OPENALEX SETTINGS
# =====================================================

OPENALEX_BASE_URL = (
    "https://api.openalex.org/works"
)

OPENALEX_PER_PAGE = 200


# =====================================================
# DOWNLOAD SETTINGS
# =====================================================

MAX_WORKERS = 8

REQUEST_TIMEOUT = 60

MAX_RETRIES = 3


# =====================================================
# HTTP HEADERS
# =====================================================

HEADERS = {
    "User-Agent":
        "Mozilla/5.0",

    "Accept":
        "application/pdf,"
        "text/html,"
        "*/*",

    "Accept-Language":
        "en-US,en;q=0.9",

    "Referer":
        "https://scholar.google.com/"
}

# =====================================================
# DIRECTORIES
# =====================================================

BASE_DIR = Path(__file__).resolve().parent

OUTPUT_DIR = (
    BASE_DIR / "outputs"
)

PDF_DIR = (
    BASE_DIR / "papers"
)


# =====================================================
# PDF URL DETECTION
# =====================================================

PDF_PATTERNS = [

    ".pdf",

    "/pdf",

    "pdfdirect",

    "articlepdf",

    "/epdf/",

    "downloadpdf"
]
