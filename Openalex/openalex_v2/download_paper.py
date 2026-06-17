import requests
import pandas as pd
import time

# ==============================
# USER INPUT
# ==============================

topic = input("Topic: ").strip()

start_year = input("Start Year: ").strip()

end_year = input("End Year: ").strip()

max_papers = int(
    input("Maximum Papers: ")
)

# ==============================
# OPENALEX CONFIG
# ==============================

BASE_URL = "https://api.openalex.org/works"

papers = []

cursor = "*"

# ==============================
# SEARCH LOOP
# ==============================

while len(papers) < max_papers:

    params = {
        "search": topic,
        "filter": (
            f"from_publication_date:{start_year}-01-01,"
            f"to_publication_date:{end_year}-12-31,"
            "open_access.is_oa:true,"
            "has_content.pdf:true"
        ),
        "per-page": 200,
        "cursor": cursor
    }

    r = requests.get(
        BASE_URL,
        params=params,
        timeout=60
    )

    if r.status_code != 200:

        print("API Error")
        print(r.text)

        break

    data = r.json()

    results = data.get(
        "results",
        []
    )

    if not results:
        break

    for work in results:

        if len(papers) >= max_papers:
            break

        try:

            best_oa = work.get(
                "best_oa_location"
            )

            if not best_oa:
                continue

            pdf_url = best_oa.get(
                "pdf_url"
            )

            if not pdf_url:
                continue

            papers.append({

                "title":
                    work.get(
                        "title"
                    ),

                "doi":
                    work.get(
                        "doi"
                    ),

                "year":
                    work.get(
                        "publication_year"
                    ),

                "citations":
                    work.get(
                        "cited_by_count"
                    ),

                "journal":
                    (
                        work.get(
                            "primary_location"
                        ) or {}
                    ).get(
                        "source",
                        {}
                    ).get(
                        "display_name",
                        "Unknown"
                    ),

                "pdf_url":
                    pdf_url,

                "openalex_id":
                    work.get(
                        "id"
                    )
            })

        except Exception as e:

            print(
                "Skipping:",
                e
            )

    cursor = (
        data.get(
            "meta",
            {}
        ).get(
            "next_cursor"
        )
    )

    if not cursor:
        break

    print(
        f"Collected "
        f"{len(papers)} papers"
    )

    time.sleep(0.1)

# ==============================
# SAVE
# ==============================

df = pd.DataFrame(papers)

filename = (
    topic.replace(" ", "_")
    + "_pdf_papers.csv"
)

df.to_csv(
    filename,
    index=False
)

print("\n======================")
print("Finished")
print("======================")

print(
    "Papers Found:",
    len(df)
)

print(
    "CSV:",
    filename
)

print(
    "\nColumns:"
)

print(
    list(df.columns)
)