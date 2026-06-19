import os
import time
import requests
import pandas as pd
from pathlib import Path

# ======================================
# CONFIG
# ======================================

CSV_FILE = "/home/sourabhsubhasish7/A-LiME/processed/open_access_papers.csv"
URL_COLUMN = "oa_url"

DOWNLOAD_DIR = Path("../downloaded_papers")
DOWNLOAD_DIR.mkdir(exist_ok=True)

HEADERS = {
    "User-Agent": "A-LiME Research Bot"
}

SUCCESS = []
FAILED = []


# ======================================
# HELPERS
# ======================================

def extract_doi(url):

    if pd.isna(url):
        return None

    url = str(url).strip()

    if "doi.org/" in url:
        return url.split("doi.org/")[-1]

    return None


def get_openalex_record(doi):

    try:

        api_url = (
            f"https://api.openalex.org/works/"
            f"https://doi.org/{doi}"
        )

        r = requests.get(
            api_url,
            headers=HEADERS,
            timeout=30
        )

        if r.status_code != 200:
            return None

        return r.json()

    except Exception:
        return None


def collect_pdf_urls(work):

    pdf_urls = []

    best = work.get("best_oa_location")

    if best:

        pdf_url = best.get("pdf_url")

        if pdf_url:
            pdf_urls.append(pdf_url)

        landing = best.get("landing_page_url")

        if landing:
            pdf_urls.append(landing)

    for loc in work.get("locations", []):

        pdf_url = loc.get("pdf_url")

        if pdf_url:
            pdf_urls.append(pdf_url)

        landing = loc.get("landing_page_url")

        if landing:
            pdf_urls.append(landing)

    # remove duplicates

    seen = set()
    cleaned = []

    for url in pdf_urls:

        if url not in seen:

            cleaned.append(url)
            seen.add(url)

    return cleaned


def try_download(url, filepath):

    try:

        r = requests.get(
            url,
            headers=HEADERS,
            timeout=60,
            stream=True,
            allow_redirects=True
        )

        if r.status_code != 200:
            return False

        content_type = (
            r.headers.get(
                "Content-Type",
                ""
            ).lower()
        )

        if (
            "pdf" in content_type
            or url.lower().endswith(".pdf")
        ):

            with open(filepath, "wb") as f:

                for chunk in r.iter_content(8192):

                    if chunk:
                        f.write(chunk)

            return True

        return False

    except Exception:

        return False


# ======================================
# MAIN
# ======================================

df = pd.read_csv(CSV_FILE)

for idx, row in df.iterrows():

    doi = extract_doi(
        row[URL_COLUMN]
    )

    if not doi:
        continue

    print(f"\n[{idx}] DOI: {doi}")

    work = get_openalex_record(doi)

    if not work:

        FAILED.append({
            "doi": doi,
            "reason": "OpenAlex lookup failed"
        })

        continue

    title = work.get(
        "title",
        "unknown"
    )

    urls = collect_pdf_urls(work)

    print(
        f"Found {len(urls)} candidate URLs"
    )

    downloaded = False

    for url in urls:

        filename = (
            DOWNLOAD_DIR
            / f"paper_{idx}.pdf"
        )

        print("Trying:", url)

        if try_download(
            url,
            filename
        ):

            SUCCESS.append({
                "doi": doi,
                "title": title,
                "download_url": url
            })

            downloaded = True

            print("Downloaded!")

            break

    if not downloaded:

        FAILED.append({
            "doi": doi,
            "title": title,
            "reason": "No downloadable PDF",
            "candidate_urls": str(urls)
        })

        print("Failed")

    time.sleep(0.2)

pd.DataFrame(
    SUCCESS
).to_csv(
    "successful_downloads.csv",
    index=False
)

pd.DataFrame(
    FAILED
).to_csv(
    "failed_downloads.csv",
    index=False
)

print("\n====================")
print("DONE")
print("====================")
print("Success:", len(SUCCESS))
print("Failed :", len(FAILED))