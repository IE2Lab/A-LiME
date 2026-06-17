import argparse
import json
import os
import re
import time
from pathlib import Path

import requests

OPENALEX_URL = "https://api.openalex.org/works"


def sanitize_filename(name):
    return re.sub(r'[<>:"/\\|?*]', "_", name)[:150]


def get_pdf_url(work):

    locations = []

    if work.get("best_oa_location"):
        locations.append(work["best_oa_location"])

    if work.get("primary_location"):
        locations.append(work["primary_location"])

    if work.get("locations"):
        locations.extend(work["locations"])

    for loc in locations:
        if loc and loc.get("pdf_url"):
            return loc["pdf_url"]

    return None


def download_pdf(url, filepath):
    try:
        r = requests.get(url, timeout=60, stream=True)

        content_type = r.headers.get("content-type", "").lower()

        if r.status_code != 200:
            return False

        if "pdf" not in content_type and not url.lower().endswith(".pdf"):
            return False

        with open(filepath, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                f.write(chunk)

        return True

    except Exception:
        return False


def search_openalex(
    query,
    start_date,
    end_date,
    max_papers
):
    papers = []
    cursor = "*"

    while len(papers) < max_papers:

        params = {
            "search": query,
            "filter": (
                f"is_oa:true,"
                f"from_publication_date:{start_date},"
                f"to_publication_date:{end_date}"
            ),
            "per-page": 200,
            "cursor": cursor
        }

        response = requests.get(
            OPENALEX_URL,
            params=params,
            timeout=60
        )

        response.raise_for_status()

        data = response.json()
        results = data.get("results", [])

        if not results:
            break

        papers.extend(results)

        cursor = data["meta"].get("next_cursor")

        if not cursor:
            break

        print(f"Collected {len(papers)} papers...")
        time.sleep(0.2)

    return papers[:max_papers]


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--query",
        required=True,
        help="Search topic"
    )

    parser.add_argument(
        "--start-date",
        required=True,
        help="YYYY-MM-DD"
    )

    parser.add_argument(
        "--end-date",
        required=True,
        help="YYYY-MM-DD"
    )

    parser.add_argument(
        "--max-papers",
        type=int,
        default=100
    )

    parser.add_argument(
        "--output-dir",
        default="papers"
    )

    parser.add_argument(
        "--download-pdf",
        action="store_true"
    )

    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    pdf_dir = output_dir / "pdfs"
    pdf_dir.mkdir(exist_ok=True)

    print("Searching OpenAlex...")

    works = search_openalex(
        args.query,
        args.start_date,
        args.end_date,
        args.max_papers
    )

    print(f"Found {len(works)} papers")

    metadata = []

    for idx, work in enumerate(works, start=1):

        title = work.get("title", "Untitled")
        year = work.get("publication_year")

        pdf_url = get_pdf_url(work)

        record = {
            "title": title,
            "year": year,
            "openalex_id": work.get("id"),
            "doi": work.get("doi"),
            "pdf_url": pdf_url,
            "cited_by_count": work.get("cited_by_count"),
            "publication_date": work.get("publication_date"),
        }

        metadata.append(record)

        print(f"[{idx}/{len(works)}] {title}")

        if args.download_pdf and pdf_url:

            filename = sanitize_filename(title) + ".pdf"
            pdf_path = pdf_dir / filename

            if not pdf_path.exists():

                success = download_pdf(
                    pdf_url,
                    pdf_path
                )

                if success:
                    print("   ✓ PDF downloaded")
                else:
                    print("   ✗ PDF unavailable")

    metadata_file = output_dir / "metadata.json"

    with open(metadata_file, "w", encoding="utf-8") as f:
        json.dump(
            metadata,
            f,
            ensure_ascii=False,
            indent=2
        )

    print("\nDone.")
    print(f"Metadata saved to {metadata_file}")
    print(f"PDFs saved to {pdf_dir}")


if __name__ == "__main__":
    main()