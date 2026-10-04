"""Location metadata and URL handling; no model or search-pipeline imports."""

import json
from urllib.parse import urljoin, urldefrag, urlsplit


def locations_from(paper):
    raw = paper.get("article_locations") or []
    if isinstance(raw, str):
        raw = json.loads(raw)
    if not isinstance(raw, list):
        raise ValueError("article_locations must be a JSON list")
    return [loc for loc in raw if isinstance(loc, dict)]


def normalize_url(base, href):
    url = urldefrag(urljoin(base, href.strip()))[0]
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        return None
    return url


def article_pages(doi, paper):
    locations = locations_from(paper)
    pages = []
    primary = paper.get("publisher_landing_page")
    if isinstance(primary, str) and primary:
        pages.append(next((loc for loc in locations if loc.get("landing_page_url") == primary),
                          {"landing_page_url": primary, "version": None}))
    # The DOI resolver gives older CSVs a publisher page, even if the only
    # known PDF is a repository copy. No attachment URLs are guessed.
    pages.append({"landing_page_url": f"https://doi.org/{doi}", "version": None})
    pages.extend(locations)
    seen = set()
    out = []
    for loc in pages:
        raw = loc.get("landing_page_url")
        url = normalize_url("", raw) if isinstance(raw, str) else None
        if url and url not in seen:
            seen.add(url)
            out.append({**loc, "landing_page_url": url})
    return out
