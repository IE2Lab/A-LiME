from sources.openalex import (
    search_papers
)

from sources.unpaywall import (
    enrich_papers
)

from resolver.pdf_resolver import (
    resolve_papers
)

from download.downloader import (
    download_papers
)

papers = search_papers(
    query="sodium ion batteries",
    start_date="2025-01-01",
    end_date="2025-12-31",
    max_results=10
)

papers = enrich_papers(
    papers
)

papers = resolve_papers(
    papers
)

results = download_papers(
    papers
)

print()

for paper in results:

    print(
        "\nTITLE:",
        paper["title"]
    )

    print(
        "STATUS:",
        paper["download_status"]
    )

    print(
        "REASON:",
        paper.get(
            "failure_reason"
        )
    )

    print(
        "URL:",
        paper.get(
            "resolved_pdf_url"
        )
    )