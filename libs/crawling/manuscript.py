"""Shared publisher-first acquisition with OpenAlex and OA landing-page PDF fallbacks."""

import os
from urllib.parse import quote, urljoin, urlsplit

from bs4 import BeautifulSoup
import requests

from libs.supplementary import Policy
from libs.supplementary.download import Transport, validate_url
from libs.supplementary.models import AcquisitionError, normalize_doi

PUBLISHERS = {"elsevier", "wiley", "springer"}


class NoOpenAccessPDF(ValueError):
    """No usable open-access PDF location could be found for this DOI."""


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


def _openalex_work(doi):
    """The OpenAlex record of exactly this DOI, or None if it has none."""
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
        return None
    # Do not include the request URL (which can contain an API key) in errors.
    if not response.ok:
        raise requests.HTTPError(f"OpenAlex DOI lookup failed (HTTP {response.status_code})",
                                 response=response)
    work = response.json()
    returned_doi = str(work.get("doi") or "").removeprefix("https://doi.org/").removeprefix("http://doi.org/")
    if returned_doi.casefold() != doi.casefold():
        raise ValueError("OpenAlex returned a work with a different DOI")
    return work


def openalex_pdf_urls(doi):
    """Look up the exact DOI and return all OpenAlex OA PDF copies, best first."""
    work = _openalex_work(doi)
    if work is None:
        return []
    best = work.get("best_oa_location") or {}
    locations = [work.get("primary_location"), *(work.get("locations") or [])]
    return pdf_urls(best.get("pdf_url") if best.get("is_oa") is not False else None,
                    [loc.get("pdf_url") for loc in locations
                     if isinstance(loc, dict) and loc.get("is_oa")],
                    (work.get("open_access") or {}).get("oa_url"))


def _declared_pdf_urls(html, page_url, doi):
    """``citation_pdf_url`` links of a page that does not claim to be another DOI."""
    soup = BeautifulSoup(html, "html.parser")
    def meta(name):
        return [tag.get("content", "").strip() for tag in soup.find_all("meta", attrs={"name": name})]
    declared_dois = meta("citation_doi")
    try:
        if declared_dois and normalize_doi(doi) not in map(normalize_doi, declared_dois):
            return []
    except ValueError:
        return []
    return pdf_urls([urljoin(page_url, url) for url in meta("citation_pdf_url") if url])


def landing_page_pdf_urls(doi):
    """Yield PDF links declared by the landing pages of open-access copies.

    For works whose OA record has no ``pdf_url``. Only locations OpenAlex marks
    open access are visited, so a green-OA paper's paywalled publisher page is
    not. Pages and PDFs must be allowed by robots.txt. A transient page failure
    is raised once every location has been tried, so the retry layer sees it
    instead of a permanent "no PDF".
    """
    work = _openalex_work(doi) or {}
    locations = [work.get("best_oa_location"), work.get("primary_location"), *(work.get("locations") or [])]
    pages = dict.fromkeys(loc["landing_page_url"] for loc in locations
                          if isinstance(loc, dict) and loc.get("is_oa") and loc.get("landing_page_url"))
    if not pages:
        return
    transport, transient = Transport(Policy(), "data/supplementary"), None
    try:
        for page in pages:
            try:
                body, meta = transport.read(page)
                urls = _declared_pdf_urls(body.decode("utf-8", errors="replace"), meta["final_url"], doi)
            except AcquisitionError as exc:
                transient = exc if exc.retryable else transient
                print(f"Could not read OA landing page {page}: {exc}")
                continue
            for url in urls:
                try:
                    validate_url(url)
                    transport._check_robots(url)
                except AcquisitionError as exc:
                    transient = exc if exc.retryable else transient
                    print(f"Skipping {url}: {exc}")
                    continue
                yield url
    finally:
        transport.close()
    if transient is not None:
        raise transient


def acquire_manuscript(doi, api_keys, *, provider, publisher_download, openalex_download,
                       oa_urls=None):
    """Return (actual provider, callback result), falling back only on acquisition.

    Callbacks keep this policy shared by PDF-only and extraction entry points.
    Known OA links are tried first; failed/stale links trigger a fresh DOI lookup,
    then the PDF links declared by the landing pages of open-access copies.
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
        try:
            return "openalex", openalex_download(fresh)
        except Exception as exc:
            last_error = exc
    print("No working PDF link from OpenAlex; checking OA landing pages.")
    # Downstream, this is the same PDF route as any other OpenAlex location.
    for url in landing_page_pdf_urls(doi):
        if url in urls or url in fresh:
            continue
        try:
            return "openalex", openalex_download([url])
        except Exception as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    if publisher_error is not None:
        # A transient TDM outage can recover on retry even if no OA copy exists.
        raise publisher_error
    raise NoOpenAccessPDF(f"No Open Access PDF URL available from OpenAlex or OA landing pages for DOI {doi}")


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
