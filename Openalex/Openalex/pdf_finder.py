# pdf_finder.py

import requests

from bs4 import BeautifulSoup
from urllib.parse import urljoin


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 "
        "(X11; Linux x86_64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
    )
}


def resolve_doi_url(url):

    try:

        response = requests.get(
            url,
            timeout=30,
            allow_redirects=True,
            headers=HEADERS
        )

        return response.url

    except Exception:

        return url


def find_pdf_from_landing_page(url):

    try:

        response = requests.get(
            url,
            timeout=30,
            headers=HEADERS
        )

        soup = BeautifulSoup(
            response.text,
            "html.parser"
        )

        # Look for PDF links

        for link in soup.find_all(
            "a",
            href=True
        ):

            href = link["href"]

            href_lower = href.lower()

            if any(
                keyword in href_lower
                for keyword in [
                    ".pdf",
                    "/pdf/",
                    "pdfdirect",
                    "/epdf/",
                    "downloadpdf"
                ]
            ):

                if href.startswith("http"):
                    return href

                return urljoin(
                    url,
                    href
                )

        # Meta tags sometimes contain PDF

        meta = soup.find(
            "meta",
            attrs={
                "name":
                "citation_pdf_url"
            }
        )

        if meta:

            pdf_url = meta.get(
                "content"
            )

            if pdf_url:
                return pdf_url

    except Exception:
        pass

    return None


def extract_openalex_locations(work):

    locations = []

    if work.get(
        "best_oa_location"
    ):

        locations.append(
            work[
                "best_oa_location"
            ]
        )

    if work.get(
        "primary_location"
    ):

        locations.append(
            work[
                "primary_location"
            ]
        )

    if work.get(
        "locations"
    ):

        locations.extend(
            work[
                "locations"
            ]
        )

    return locations


def get_best_download_url(work):

    locations = (
        extract_openalex_locations(
            work
        )
    )

    # ----------------------------------
    # Direct PDF URLs
    # ----------------------------------

    for location in locations:

        if not location:
            continue

        pdf_url = location.get(
            "pdf_url"
        )

        if pdf_url:
            return pdf_url

    # ----------------------------------
    # Landing Pages
    # ----------------------------------

    for location in locations:

        if not location:
            continue

        landing_page = (
            location.get(
                "landing_page_url"
            )
        )

        if not landing_page:
            continue

        pdf_url = (
            find_pdf_from_landing_page(
                landing_page
            )
        )

        if pdf_url:
            return pdf_url

    # ----------------------------------
    # DOI fallback
    # ----------------------------------

    doi = work.get("doi")

    if doi:

        resolved = (
            resolve_doi_url(
                doi
            )
        )

        pdf_url = (
            find_pdf_from_landing_page(
                resolved
            )
        )

        if pdf_url:
            return pdf_url

    return None
