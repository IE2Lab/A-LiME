import requests

def search_journal(topic, journal):
    url = "https://api.crossref.org/works"

    params = {
        "query": topic,
        "rows": 500
    }

    response = requests.get(url, params = params)

    data = response.json()

    count = 0

    for item in data["message"]["items"]:

        if not item.get("container-title"):
            continue

        journal_name = item["container-title"][0]

        if journal_name.lower() != journal.lower():
            continue

        title = item["title"][0] if item.get("title") else "No Title"

        doi = item.get("DOI", "No DOI")

        print("\n-------------------------")
        print("Title  :", title)
        print("Journal:", journal_name)
        print("DOI    :", doi)

        count += 1

    print(f"\nFound {count} papers")


if __name__ == "__main__":

    search_journal(
        topic="sodium ion battery",
        journal="Advanced Functional Materials"
    )   