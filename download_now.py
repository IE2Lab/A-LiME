import json
import requests
import pandas as pd

from pathlib import Path
from datetime import datetime

# =====================================
# CONFIG
# =====================================

CSV_FILE = "/home/sourabhsubhasish7/A-LiME/processed/open_access_papers.csv"

PAPERS_DIR = Path("papers")
OUTPUT_DIR = Path("outputs")

PAPERS_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/125.0 Safari/537.36"
    )
}

# =====================================
# LOAD CSV
# =====================================

print(f"\nReading: {CSV_FILE}")

df = pd.read_csv(CSV_FILE)

print(f"Found {len(df)} papers")

# =====================================
# DOWNLOAD LOOP
# =====================================

metadata = []
downloaded = []
failed = []

for index, row in df.iterrows():

    title = str(row.get("title", "")).strip()
    doi = str(row.get("doi", "")).strip()
    journal = str(row.get("journal", "")).strip()
    year = row.get("year")
    oa_url = str(row.get("oa_url", "")).strip()

    print(
        f"\n[{index+1}/{len(df)}] "
        f"{doi}"
    )

    record = {
        "title": title,
        "doi": doi,
        "journal": journal,
        "year": year,
        "oa_url": oa_url,
        "timestamp": datetime.now().isoformat()
    }

    if not oa_url or oa_url.lower() == "nan":

        record.update({
            "downloaded": False,
            "error": "No OA URL"
        })

        failed.append(record)
        metadata.append(record)

        print("No OA URL")
        continue

    try:

        response = requests.get(
            oa_url,
            headers=HEADERS,
            timeout=120,
            allow_redirects=True,
            stream=True
        )

        response.raise_for_status()

        content_type = (
            response.headers.get(
                "content-type",
                ""
            ).lower()
        )

        filename = (
            doi.replace("/", "_")
               .replace(":", "_")
               .replace("?", "_")
        ) + ".pdf"

        filepath = PAPERS_DIR / filename

        with open(filepath, "wb") as f:
            for chunk in response.iter_content(
                chunk_size=8192
            ):
                if chunk:
                    f.write(chunk)

        record.update({
            "downloaded": True,
            "file_path": str(filepath),
            "content_type": content_type,
            "error": None
        })

        downloaded.append(record)
        metadata.append(record)

        print(f"Downloaded -> {filename}")

    except Exception as e:

        record.update({
            "downloaded": False,
            "error": str(e)
        })

        failed.append(record)
        metadata.append(record)

        print(f"Failed -> {e}")

# =====================================
# SAVE OUTPUTS
# =====================================

metadata_file = OUTPUT_DIR / "metadata.json"
downloaded_file = OUTPUT_DIR / "downloaded.json"
failed_file = OUTPUT_DIR / "failed.json"

with open(metadata_file, "w", encoding="utf-8") as f:
    json.dump(
        metadata,
        f,
        indent=2,
        ensure_ascii=False
    )

with open(downloaded_file, "w", encoding="utf-8") as f:
    json.dump(
        downloaded,
        f,
        indent=2,
        ensure_ascii=False
    )

with open(failed_file, "w", encoding="utf-8") as f:
    json.dump(
        failed,
        f,
        indent=2,
        ensure_ascii=False
    )

# =====================================
# STATS
# =====================================

total = len(metadata)
success = len(downloaded)
failure = len(failed)

rate = (
    round(success * 100 / total, 2)
    if total
    else 0
)

print("\n" + "=" * 50)
print("DOWNLOAD SUMMARY")
print("=" * 50)

print(f"Total Papers : {total}")
print(f"Downloaded   : {success}")
print(f"Failed       : {failure}")
print(f"Success Rate : {rate}%")

print("\nSaved Files:")
print(metadata_file)
print(downloaded_file)
print(failed_file)

print(f"\nPDF Folder: {PAPERS_DIR}")
print("=" * 50)