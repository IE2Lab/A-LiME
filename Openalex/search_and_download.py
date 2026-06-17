import requests


def search_crossref(
    topic: str,
    journals: list[str],
    max_results: int = 20
):
    """
    Search Crossref for papers matching a topic and journals.
    """

    url = "https://api.crossref.org/works"

    rows = min(max_results * 3, 100)

    params = {
        "query": topic,
        "rows": rows
    }

    print("\nRequest Parameters:")
    print(params)

    response = requests.get(
        url,
        params=params,
        timeout=30
    )

    print("Status Code:", response.status_code)

    response.raise_for_status()

    data = response.json()

    print("Crossref returned:",
          len(data["message"]["items"]),
          "items\n")

    papers = []

    journal_set = {
        journal.lower().strip()
        for journal in journals
    }

    print("Target Journals:")
    print(journal_set)
    print("\n" + "=" * 80)
    print("JOURNALS RETURNED BY CROSSREF")
    print("=" * 80)

    for item in data["message"]["items"]:

        journal_name = ""

        if item.get("container-title"):
            journal_name = item["container-title"][0]

    all_journals = set()

    for item in data["message"]["items"]:

        if item.get("container-title"):
            journal_name = item["container-title"][0]
            all_journals.add(journal_name)

    print("\nUnique Journals:")
    for j in sorted(all_journals):
        print(j)

        if journal_name.lower().strip() not in journal_set:
            continue

        title = ""

        if item.get("title"):
            title = item["title"][0]

        doi = item.get("DOI")

        year = None

        if "published" in item:
            try:
                year = item["published"]["date-parts"][0][0]
            except (KeyError, IndexError):
                pass

        paper = {
            "title": title,
            "doi": doi,
            "journal": journal_name,
            "year": year
        }

        papers.append(paper)

        if len(papers) >= max_results:
            break

    print("\n" + "=" * 80)
    print("MATCHING PAPERS FOUND:", len(papers))
    print("=" * 80)

    return papers


if __name__ == "__main__":

    print("Starting search...\n")

    papers = search_crossref(
        topic="perovskite solar cell",
        journals=[
            "Nature Energy",
            "Advanced Materials"
        ],
        max_results=50
    )

    print("\nResults:\n")

    for i, paper in enumerate(papers, start=1):
        print(f"\nPaper {i}")
        print("-" * 40)
        print("Title   :", paper["title"])
        print("DOI     :", paper["doi"])
        print("Journal :", paper["journal"])
        print("Year    :", paper["year"])