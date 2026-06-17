import requests


def search_crossref(
    topic: str,
    journals: list[str],
    max_results: int = 20
) -> list[dict]:

    url = "https://api.crossref.org/works"

    papers = []

    for journal in journals:

        print(f"\nSearching journal: {journal}")

        params = {
            "query": topic,
            "filter": f"container-title:{journal}",
            "rows": max_results
        }

        response = requests.get(
            url,
            params=params,
            timeout=30
        )

        if response.status_code != 200:
            print(f"Failed for {journal}")
            continue

        data = response.json()

        items = data["message"]["items"]

        print(f"Returned {len(items)} records")

        for item in items:

            title = ""

            if item.get("title"):
                title = item["title"][0]

            doi = item.get("DOI")

            journal_name = ""

            if item.get("container-title"):
                journal_name = item["container-title"][0]

            year = None

            try:
                year = item["published"]["date-parts"][0][0]
            except:
                pass

            papers.append(
                {
                    "title": title,
                    "doi": doi,
                    "journal": journal_name,
                    "year": year
                }
            )

    return papers


if __name__ == "__main__":

    papers = search_crossref(
        topic="sodium ion battery",
        journals=[
            "Advance Functional Materials",
            "Advance Energy Materials",
            "Battery & SuperCaps"
            # "Nature Energy",
            # "Advanced Materials",
            # "Solar Energy Materials and Solar Cells"
        ],
        max_results=100
    )

    print("\nResults\n")

    for i, paper in enumerate(papers, start=1):

        print(f"\nPaper {i}")
        print("-" * 60)
        print("Title   :", paper["title"])
        print("DOI     :", paper["doi"])
        print("Journal :", paper["journal"])
        print("Year    :", paper["year"])