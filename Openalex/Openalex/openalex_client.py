# openalex_client.py

import time
import requests


OPENALEX_URL = "https://api.openalex.org/works"


def build_filters(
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
    end_date=None,
    per_page=200
):
    """
    Fetch one page from OpenAlex.
    """

    params = {
        "search": query,
        "filter": build_filters(
            start_date,
            end_date
        ),
        "per-page": per_page,
        "cursor": cursor
    }

    response = requests.get(
        OPENALEX_URL,
        params=params,
        timeout=60
    )

    response.raise_for_status()

    return response.json()


def search_openalex(
    query,
    start_date,
    end_date,
    max_papers=100
):
    """
    Retrieve papers from OpenAlex
    using cursor pagination.
    """

    papers = []

    cursor = "*"

    while len(papers) < max_papers:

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

        papers.extend(results)

        cursor = data[
            "meta"
        ].get(
            "next_cursor"
        )

        print(
            f"Collected {len(papers)} papers..."
        )

        if not cursor:
            break

        time.sleep(0.2)

    return papers[:max_papers]


def get_work_by_id(work_id):
    """
    Retrieve a single OpenAlex work.

    Example:
        W123456789
    """

    url = (
        f"https://api.openalex.org/works/{work_id}"
    )

    response = requests.get(
        url,
        timeout=30
    )

    response.raise_for_status()

    return response.json()
