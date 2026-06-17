"""
get best oa locations
input doi
output url
"""

# sources/unpaywall.py

import requests

from config import (
    UNPAYWALL_EMAIL,
    REQUEST_TIMEOUT
)

from utils.utils import (
    is_pdf_url
)


def clean_doi(
    doi
):
    """
    Convert DOI URL to DOI string.

    Example:

    https://doi.org/10.1000/xyz

    becomes

    10.1000/xyz
    """

    if not doi:
        return None

    doi = doi.strip()

    doi = doi.replace(
        "https://doi.org/",
        ""
    )

    doi = doi.replace(
        "http://doi.org/",
        ""
    )

    return doi


def get_best_oa_location(
    doi,
    email=None
):
    """
    Query Unpaywall.

    Returns:

    {
        "pdf_url": ...,
        "landing_url": ...,
        "source": "unpaywall"
    }
    """

    doi = clean_doi(
        doi
    )

    if not doi:
        return None

    if email is None:
        email = (
            UNPAYWALL_EMAIL
        )

    url = (
        f"https://api.unpaywall.org/v2/"
        f"{doi}"
        f"?email={email}"
    )

    try:

        response = requests.get(
            url,
            timeout=REQUEST_TIMEOUT
        )

        if (
            response.status_code
            != 200
        ):
            return None

        data = response.json()

        best = data.get(
            "best_oa_location"
        )

        if not best:
            return None

        pdf_url = best.get(
            "pdf_url"
        )

        landing_url = best.get(
            "url"
        )

        # -----------------
        # Direct PDF
        # -----------------

        if pdf_url:

            return {

                "pdf_url":
                    pdf_url,

                "landing_url":
                    None,

                "source":
                    "unpaywall"
            }

        # -----------------
        # Landing URL is
        # actually PDF
        # -----------------

        if is_pdf_url(
            landing_url
        ):

            return {

                "pdf_url":
                    landing_url,

                "landing_url":
                    None,

                "source":
                    "unpaywall"
            }

        # -----------------
        # Real landing page
        # -----------------

        return {

            "pdf_url":
                None,

            "landing_url":
                landing_url,

            "source":
                "unpaywall"
        }

    except Exception:

        return None


def enrich_paper(
    paper
):
    """
    Add Unpaywall data
    to standardized paper object.
    """

    doi = paper.get(
        "doi"
    )

    result = (
        get_best_oa_location(
            doi
        )
    )

    if not result:
        return paper

    paper[
        "pdf_url"
    ] = result.get(
        "pdf_url"
    )

    paper[
        "landing_url"
    ] = result.get(
        "landing_url"
    )

    paper[
        "source"
    ] = result.get(
        "source"
    )

    return paper


def enrich_papers(
    papers
):
    """
    Enrich multiple papers.
    """

    enriched = []

    total = len(
        papers
    )

    for idx, paper in enumerate(
        papers,
        start=1
    ):

        print(
            f"[{idx}/{total}] "
            f"Resolving DOI..."
        )

        enriched.append(
            enrich_paper(
                paper
            )
        )

    return enriched
