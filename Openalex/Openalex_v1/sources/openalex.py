"""
Only searches paper and gets paper metadata
output metadata

"""


# sources/openalex.py

import time
import requests

from config import (
    OPENALEX_BASE_URL,
    OPENALEX_PER_PAGE,
    REQUEST_TIMEOUT
)


def build_filter_string(
    start_date=None,
    end_date=None,
    open_access=True
):
    """
    Build OpenAlex filter string.
    """

    filters = []

    if open_access:
        filters.append(
            "is_oa:true"
        )

    if start_date:
        filters.append(
            f"from_publication_date:{start_date}"
        )

    if end_date:
        filters.append(
            f"to_publication_date:{end_date}"
        )

    return ",".join(filters)


def fetch_page(
    query,
    cursor="*",
    start_date=None,
    end_date=None
):
    """
    Fetch one page from OpenAlex.
    """

    params = {
        "search": query,
        "filter": build_filter_string(
            start_date=start_date,
            end_date=end_date
        ),
        "per-page": OPENALEX_PER_PAGE,
        "cursor": cursor
    }

    response = requests.get(
        OPENALEX_BASE_URL,
        params=params,
        timeout=REQUEST_TIMEOUT
    )

    response.raise_for_status()

    return response.json()


def normalize_paper(
    work
):
    """
    Convert OpenAlex record into
    a standardized paper object.

    Every module in A-LiME
    should use this structure.
    """

    return {

        "title":
            work.get(
                "title"
            ),

        "doi":
            work.get(
                "doi"
            ),

        "openalex_id":
            work.get(
                "id"
            ),

        "publication_date":
            work.get(
                "publication_date"
            ),

        "publication_year":
            work.get(
                "publication_year"
            ),

        "cited_by_count":
            work.get(
                "cited_by_count",
                0
            ),

        "abstract":
            None,

        "pdf_url":
            None,

        "landing_url":
            None,

        "source":
            "openalex",

        "download_status":
            "pending"
    }


def search_papers(
    query,
    start_date,
    end_date,
    max_results=100
):
    """
    Search OpenAlex and return
    normalized paper objects.
    """

    papers = []

    cursor = "*"

    while len(papers) < max_results:

        data = fetch_page(
            query=query,
            cursor=cursor,
            start_date=start_date,
            end_date=end_date
        )

        results = data.get(
            "results",
            []
        )

        if not results:
            break

        for work in results:

            papers.append(
                normalize_paper(
                    work
                )
            )

            if (
                len(papers)
                >= max_results
            ):
                break

        cursor = (
            data.get(
                "meta",
                {}
            )
            .get(
                "next_cursor"
            )
        )

        if not cursor:
            break

        time.sleep(
            0.2
        )

    return papers


def get_work_by_id(
    openalex_id
):
    """
    Retrieve a single paper
    by OpenAlex ID.
    """

    response = requests.get(
        openalex_id,
        timeout=REQUEST_TIMEOUT
    )

    response.raise_for_status()

    return normalize_paper(
        response.json()
    )


