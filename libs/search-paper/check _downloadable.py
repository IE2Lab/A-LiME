import os
import re
import requests
import pandas as pd
from pathlib import Path
from urllib.parse import urlparse

# ==========================
# CONFIG
# ==========================

CSV_FILE = "/home/sourabhsubhasish7/A-LiME/processed/open_access_papers.csv"
URL_COLUMN = "oa_url"

DOWNLOAD_DIR = Path("../downloaded_papers")
DOWNLOAD_DIR.mkdir(exist_ok=True)

FAILED = []

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/125.0 Safari/537.36"
    )
}


# ==========================
# HELPERS
# ==========================

def sanitize_filename(text):

    text = str(text)

    text = re.sub(r'[<>:"/\\|?*]', "_", text)

    return text[:150]


def is_pdf_response(response):

    content_type = response.headers.get(
        "Content-Type",
        ""
    ).lower()

    return "pdf" in content_type


def save_pdf(response, filepath):

    with open(filepath, "wb") as f:

        for chunk in response.iter_content(8192):

            if chunk:
                f.write(chunk)


# ==========================
# DOWNLOAD LOGIC
# ==========================

def download_from_url(url, idx):

    try:

        print(f"\n[{idx}] {url}")

        response = requests.get(
            url,
            headers=HEADERS,
            stream=True,
            timeout=60,
            allow_redirects=True
        )

        final_url = response.url

        print("Final URL:", final_url)

        if is_pdf_response(response):

            filename = f"paper_{idx}.pdf"

            filepath = DOWNLOAD_DIR / filename

            save_pdf(response, filepath)

            print("Downloaded:", filename)

            return True

        else:

            print(
                "Not a direct PDF "
                f"({response.headers.get('Content-Type')})"
            )

            FAILED.append(
                {
                    "index": idx,
                    "url": url,
                    "final_url": final_url
                }
            )

            return False

    except Exception as e:

        print("ERROR:", e)

        FAILED.append(
            {
                "index": idx,
                "url": url,
                "error": str(e)
            }
        )

        return False


# ==========================
# MAIN
# ==========================

def main():

    df = pd.read_csv(CSV_FILE)

    urls = (
        df[URL_COLUMN]
        .dropna()
        .astype(str)
        .tolist()
    )

    print(
        f"Found {len(urls)} URLs"
    )

    success = 0

    for idx, url in enumerate(urls):

        if download_from_url(url, idx):

            success += 1

    print("\n===================")
    print("Finished")
    print("===================")
    print("Success:", success)
    print("Failed :", len(FAILED))

    if FAILED:

        pd.DataFrame(
            FAILED
        ).to_csv(
            "failed_downloads.csv",
            index=False
        )

        print(
            "Saved failed_downloads.csv"
        )


if __name__ == "__main__":
    main()