"""Shared publisher-first acquisition with OpenAlex DOI/PDF fallback."""

import os
from urllib.parse import quote, urlsplit

import requests

PUBLISHERS = {"elsevier", "wiley", "springer"}


class NoOpenAccessPDF(ValueError):
    """OpenAlex has no usable open-access PDF location for this DOI."""


def pdf_urls(*values):
    """Deduplicate supplied candidate links, excluding DOI landing pages."""
    urls = []
    for value in values:
        candidates = value if isinstance(value, (list, tuple)) else str(value or "").split(" | ")
        for url in candidates:
            if not isinstance(url, str):
                continue
            url = url.strip()
            parsed = urlsplit(url)
            if (parsed.scheme in {"http", "https"} and parsed.hostname
                    and parsed.hostname.lower() not in {"doi.org", "dx.doi.org"}
                    and url not in urls):
                urls.append(url)
    return urls


def openalex_pdf_urls(doi):
    """Look up the exact DOI and return all OpenAlex OA PDF copies, best first."""
    params = {}
    if os.getenv("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    if os.getenv("OPENALEX_EMAIL"):
        params["mailto"] = os.environ["OPENALEX_EMAIL"]
    try:
        response = requests.get(
            "https://api.openalex.org/works/https://doi.org/" + quote(doi, safe=""),
            params=params, timeout=30,
        )
    except requests.RequestException:
        # Request exceptions can expose query credentials in their URL.
        raise requests.ConnectionError("OpenAlex DOI lookup could not be reached") from None
    if response.status_code == 404:
        return []
    # Do not include the request URL (which can contain an API key) in errors.
    if not response.ok:
        raise requests.HTTPError(f"OpenAlex DOI lookup failed (HTTP {response.status_code})",
                                 response=response)
    work = response.json()
    returned_doi = str(work.get("doi") or "").removeprefix("https://doi.org/").removeprefix("http://doi.org/")
    if returned_doi.casefold() != doi.casefold():
        raise ValueError("OpenAlex returned a work with a different DOI")
    best = work.get("best_oa_location") or {}
    locations = [work.get("primary_location"), *(work.get("locations") or [])]
    return pdf_urls(best.get("pdf_url") if best.get("is_oa") is not False else None,
                    [loc.get("pdf_url") for loc in locations
                     if isinstance(loc, dict) and loc.get("is_oa")],
                    (work.get("open_access") or {}).get("oa_url"))


def acquire_manuscript(doi, api_keys, *, provider, publisher_download, openalex_download,
                       oa_urls=None):
    """Return (actual provider, callback result), falling back only on acquisition.

    Callbacks keep this policy shared by PDF-only and extraction entry points.
    Known OA links are tried first; failed/stale links trigger a fresh DOI lookup.
    Errors escape after fallback exhaustion so scheduled tasks can retry.
    """
    publisher_error = None
    if provider in PUBLISHERS:
        if api_keys.get(provider):
            try:
                return provider, publisher_download(provider, api_keys[provider])
            except Exception as exc:
                publisher_error = exc
                print(f"{provider} manuscript download failed ({type(exc).__name__}); trying OpenAlex.")
        else:
            print(f"No API key configured for '{provider}'; trying OpenAlex.")
    elif provider != "openalex":
        raise ValueError(f"Unsupported manuscript provider: {provider}")

    urls = pdf_urls(oa_urls)
    last_error = None
    if urls:
        try:
            return "openalex", openalex_download(urls)
        except Exception as exc:
            last_error = exc
            print("Known OA locations failed; refreshing links from OpenAlex.")
    fresh = [url for url in openalex_pdf_urls(doi) if url not in urls]
    if fresh:
        return "openalex", openalex_download(fresh)
    if last_error is not None:
        raise last_error
    if publisher_error is not None:
        # A transient TDM outage can recover on retry even if no OA copy exists.
        raise publisher_error
    raise NoOpenAccessPDF(f"No Open Access PDF URL available from OpenAlex for DOI {doi}")


def fetch_pdf(url, pdf_path):
    """Stream ``url`` to ``pdf_path``; raise if it is not a PDF."""
    response = requests.get(
        url,
        headers={"User-Agent": "A-LiME Research Bot"},
        timeout=60,
        stream=True,
        allow_redirects=True,
    )
    response.raise_for_status()

    chunks = response.iter_content(chunk_size=8192)
    first_chunk = next((chunk for chunk in chunks if chunk), b"")
    content_type = response.headers.get("Content-Type", "").lower()
    if "pdf" not in content_type and b"%PDF" not in first_chunk[:1024]:
        raise ValueError(
            f"OA URL did not return a PDF (Content-Type: {content_type or 'unknown'})"
        )

    with open(pdf_path, "wb") as f:
        f.write(first_chunk)
        for chunk in chunks:
            if chunk:
                f.write(chunk)
