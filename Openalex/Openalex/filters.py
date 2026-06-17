# filters.py


def filter_by_year(
    papers,
    min_year=None,
    max_year=None
):
    """
    Filter papers by year.
    """

    filtered = []

    for paper in papers:

        year = paper.get(
            "publication_year"
        )

        if year is None:
            continue

        if (
            min_year is not None
            and year < min_year
        ):
            continue

        if (
            max_year is not None
            and year > max_year
        ):
            continue

        filtered.append(
            paper
        )

    return filtered


def filter_by_citations(
    papers,
    min_citations=0
):
    """
    Filter papers by citation count.
    """

    filtered = []

    for paper in papers:

        citations = paper.get(
            "cited_by_count",
            0
        )

        if citations >= min_citations:
            filtered.append(
                paper
            )

    return filtered


def filter_open_access(
    papers
):
    """
    Keep only OA papers.
    """

    filtered = []

    for paper in papers:

        oa = (
            paper.get(
                "open_access",
                {}
            )
            .get(
                "is_oa",
                False
            )
        )

        if oa:
            filtered.append(
                paper
            )

    return filtered


def filter_by_language(
    papers,
    language="en"
):
    """
    Filter papers by language.
    """

    filtered = []

    for paper in papers:

        lang = paper.get(
            "language"
        )

        if lang == language:
            filtered.append(
                paper
            )

    return filtered


def remove_duplicates(
    papers
):
    """
    Remove duplicate papers
    using OpenAlex ID.
    """

    seen = set()

    unique = []

    for paper in papers:

        paper_id = paper.get(
            "id"
        )

        if paper_id in seen:
            continue

        seen.add(
            paper_id
        )

        unique.append(
            paper
        )

    return unique


def sort_by_citations(
    papers,
    descending=True
):
    """
    Sort papers by citation count.
    """

    return sorted(
        papers,
        key=lambda p: p.get(
            "cited_by_count",
            0
        ),
        reverse=descending
    )


def apply_filters(
    papers,
    min_year=None,
    max_year=None,
    min_citations=0,
    language=None,
    remove_dupes=True
):
    """
    Master filter pipeline.
    """

    papers = filter_open_access(
        papers
    )

    papers = filter_by_year(
        papers,
        min_year,
        max_year
    )

    papers = filter_by_citations(
        papers,
        min_citations
    )

    if language:

        papers = (
            filter_by_language(
                papers,
                language
            )
        )

    if remove_dupes:

        papers = (
            remove_duplicates(
                papers
            )
        )

    papers = (
        sort_by_citations(
            papers
        )
    )

    return papers
