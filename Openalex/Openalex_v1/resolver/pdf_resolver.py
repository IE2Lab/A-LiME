"""
checks whether pdf or not and gets until we get pdf

"""

# resolver/pdf_resolver.py

import requests

from bs4 import BeautifulSoup
from urllib.parse import urljoin

from config import (
    HEADERS,
    REQUEST_TIMEOUT
)

from utils.utils import (
    is_pdf_url
)


def resolve_redirects(
    url
):
    """
    Resolve DOI redirects.

    Returns final URL.
    """

    try:

        response = requests.get(
            url,
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=True
        )

        return response.url

    except Exception:

        return url


def find_pdf_from_page(
    url
):
    """
    Attempt to discover PDF
    links from landing page.
    """

    try:

        response = requests.get(
            url,
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT
        )

        soup = BeautifulSoup(
            response.text,
            "html.parser"
        )

        # ------------------
        # citation_pdf_url
        # ------------------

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

        # ------------------
        # Search links
        # ------------------

        for link in soup.find_all(
            "a",
            href=True
        ):

            href = link["href"]

            if is_pdf_url(
                href
            ):

                if href.startswith(
                    "http"
                ):
                    return href

                return urljoin(
                    url,
                    href
                )

    except Exception:

        pass

    return None


def resolve_pdf(
    paper
):
    """
    Resolve best PDF URL.

    Updates paper object.
    """

    pdf_url = paper.get(
        "pdf_url"
    )

    landing_url = paper.get(
        "landing_url"
    )

    # ------------------
    # Direct PDF
    # ------------------

    if pdf_url:

        paper[
            "resolved_pdf_url"
        ] = pdf_url

        paper[
            "resolver_status"
        ] = "direct_pdf"

        return paper

    # ------------------
    # Landing Page
    # ------------------

    if landing_url:

        final_url = (
            resolve_redirects(
                landing_url
            )
        )

        # Direct PDF after redirect

        if is_pdf_url(
            final_url
        ):

            paper[
                "resolved_pdf_url"
            ] = final_url

            paper[
                "resolver_status"
            ] = (
                "redirect_pdf"
            )

            return paper

        discovered_pdf = (
            find_pdf_from_page(
                final_url
            )
        )

        if discovered_pdf:

            paper[
                "resolved_pdf_url"
            ] = (
                discovered_pdf
            )

            paper[
                "resolver_status"
            ] = (
                "scraped_pdf"
            )

            return paper

    # ------------------
    # Failed
    # ------------------

    paper[
        "resolved_pdf_url"
    ] = None

    paper[
        "resolver_status"
    ] = "unresolved"

    return paper


def resolve_papers(
    papers
):
    """
    Resolve PDFs for all papers.
    """

    resolved = []

    total = len(
        papers
    )

    for idx, paper in enumerate(
        papers,
        start=1
    ):

        print(
            f"[{idx}/{total}] "
            f"Resolving PDFs..."
        )

        resolved.append(
            resolve_pdf(
                paper
            )
        )

    return resolved
