"""
Utility to detect the publisher/provider from a DOI string.

Uses DOI prefix heuristics (fast, no network) with an optional CrossRef API
fallback for ambiguous prefixes.
"""

import re
import requests
import logging

logger = logging.getLogger(__name__)

# ── DOI prefix → provider mapping ──────────────────────────────────────────
# Source: https://www.doi.org/the-community/existing-registration-agencies
_PREFIX_MAP = {
    # Elsevier (ScienceDirect, Cell Press, The Lancet, etc.)
    "10.1016": "elsevier",
    "10.1006": "elsevier",   # Academic Press / old Elsevier
    "10.1053": "elsevier",

    # Wiley (Wiley-VCH, Wiley-Blackwell, etc.)
    "10.1002": "wiley",
    "10.1111": "wiley",
    "10.1046": "wiley",
    "10.1196": "wiley",      # NY Academy of Sciences / Wiley

    # Springer Nature (Springer, Nature, BMC, Palgrave, etc.)
    "10.1007": "springer",
    "10.1038": "springer",   # Nature group
    "10.1057": "springer",   # Palgrave Macmillan
    "10.1186": "springer",   # BMC (BioMed Central)
    "10.1140": "springer",   # European Physical Journal / Springer
    "10.1365": "springer",
    "10.26778": "springer",
}


def _extract_prefix(doi: str) -> str:
    """Extract the registrant prefix from a DOI (e.g. '10.1016' from '10.1016/j.est.2023.108706')."""
    m = re.match(r"(10\.\d{4,6})", doi.strip())
    if not m:
        raise ValueError(f"Invalid DOI format: {doi!r}")
    return m.group(1)


def _crossref_lookup(doi: str) -> str | None:
    """
    Fallback: query the CrossRef API to identify the publisher.
    Returns a normalised provider key or None.
    """
    try:
        resp = requests.get(
            f"https://api.crossref.org/works/{doi}",
            headers={"User-Agent": "A-LiME/1.0 (mailto:alime@example.com)"},
            timeout=15,
        )
        resp.raise_for_status()
        publisher = resp.json()["message"].get("publisher", "").lower()

        if "elsevier" in publisher:
            return "elsevier"
        elif "wiley" in publisher:
            return "wiley"
        elif any(kw in publisher for kw in ("springer", "nature", "biomed central", "bmc")):
            return "springer"
        else:
            logger.warning("CrossRef returned unknown publisher: %s", publisher)
            return None
    except Exception as e:
        logger.warning("CrossRef lookup failed for %s: %s", doi, e)
        return None


def detect_provider(doi: str) -> str:
    """
    Detect the publisher for a given DOI.

    Returns one of: 'elsevier', 'wiley', 'springer'.
    Raises ValueError if the publisher cannot be determined.

    Parameters
    ----------
    doi : str
        A valid DOI string (e.g. ``'10.1016/j.est.2023.108706'``).
    """
    prefix = _extract_prefix(doi)
    provider = _PREFIX_MAP.get(prefix)

    if provider:
        logger.debug("DOI %s matched prefix %s → %s", doi, prefix, provider)
        return provider

    # Fallback to CrossRef for unknown prefixes
    logger.info("Unknown DOI prefix %s — trying CrossRef lookup", prefix)
    provider = _crossref_lookup(doi)

    if provider:
        return provider

    raise ValueError(
        f"Cannot determine publisher for DOI {doi!r} (prefix={prefix}). "
        "Please specify the provider manually."
    )
