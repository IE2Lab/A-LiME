import pandas as pd
import requests
from pathlib import Path
import re

df = pd.read_csv(
    "/home/sourabhsubhasish7/A-LiME/Openalex/openalex_v2/sodium_ion_battery_pdf_papers.csv"
)

DOWNLOAD_DIR = Path("papers")
DOWNLOAD_DIR.mkdir(exist_ok=True)

headers = {
    "User-Agent": (
        "Mozilla/5.0 "
        "(X11; Linux x86_64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/125.0 Safari/537.36"
    )
}


def clean_filename(name):
    return re.sub(r'[<>:"/\\|?*]', "_", str(name))[:150]


for i, row in df.iterrows():

    pdf_url = str(row["pdf_url"])

    title = clean_filename(row["title"])

    if pdf_url == "nan" or not pdf_url:
        print("Skipping empty URL")
        continue

    print(f"\n[{i}]")
    print("Title:", title)
    print("URL:", pdf_url)

    try:

        response = requests.get(
            pdf_url,
            headers=headers,
            timeout=60,
            allow_redirects=True,
            stream=True
        )

        print("Status:", response.status_code)
        print("Type:", response.headers.get("Content-Type"))

        if response.status_code != 200:
            continue

        filepath = DOWNLOAD_DIR / f"{title}.pdf"

        with open(filepath, "wb") as f:
            for chunk in response.iter_content(8192):
                if chunk:
                    f.write(chunk)

        print("Saved:", filepath)

    except Exception as e:

        print("FAILED")
        print(e)