"""Small, serializable acquisition contracts."""

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import re

from libs.structures import FORMATS as STRUCTURES

SCHEMA_VERSION = 1
MODES = ("off", "discover", "download")


def now():
    return datetime.now(timezone.utc).isoformat()


def normalize_doi(value):
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", str(value).strip(), flags=re.I)
    doi = re.sub(r"^doi:\s*", "", doi, flags=re.I).lower()
    if not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        raise ValueError("A valid DOI is required")
    return doi


@dataclass(frozen=True)
class Policy:
    roles: tuple[str, ...] = ("supplementary_information", "supplementary_data",
                              "source_data", "supplementary_methods")
    formats: tuple[str, ...] = ("pdf", "xlsx", "xlsm", "xls", "docx", "doc", "csv", "tsv", "txt", "zip",
                                *STRUCTURES)
    max_asset_bytes: int = 100 * 1024**2
    max_paper_bytes: int = 500 * 1024**2
    max_assets: int = 50
    max_pages: int = 5
    max_depth: int = 2
    max_api_pages: int = 3
    max_api_records: int = 25
    delay: float = 2.0
    attempts: int = 3
    connect_timeout: float = 15.0
    read_timeout: float = 60.0
    transfer_timeout: float = 300.0
    refresh_days: float = 7.0

    def __post_init__(self):
        for name in ("max_asset_bytes", "max_paper_bytes", "max_assets", "max_pages",
                     "max_api_pages", "max_api_records", "attempts", "connect_timeout", "read_timeout", "transfer_timeout"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        if self.delay < 0 or self.max_depth < 0 or self.refresh_days < 0:
            raise ValueError("delay, max_depth and refresh_days must be nonnegative")

    def to_dict(self):
        return asdict(self)


class AcquisitionError(Exception):
    """Sanitized failure: never includes a signed URL or request credentials."""

    def __init__(self, status, message, *, retryable=False, http_status=None, retry_after=0):
        super().__init__(message)
        self.status = status
        self.retryable = retryable
        self.http_status = http_status
        self.retry_after = retry_after
