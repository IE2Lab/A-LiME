import requests

headers = {
    "User-Agent": "A-LiME (your_email@example.com)"
}

def get_journal_info(journal_name):

    url = "https://api.openalex.org/sources"

    params = {
        "search": journal_name,
        "per-page": 20
    }

    response = requests.get(url, params=params, headers=headers)

    # response.raise_for_status()
    print(response.status_code)
    print(response.text[:500])
    data = response.json()

    for source in data["results"]:

        name = source["display_name"]

        if name.lower() == journal_name.lower():

            return {
                "name": name,
                "issn_l": source.get("issn_l"),
                "issn": source.get("issn", []),
                "openalex_id": source["id"]
            }

    return None


if __name__ == "__main__":

    journal = "Advanced Functional Materials"

    result = get_journal_info(journal)

    print(result)