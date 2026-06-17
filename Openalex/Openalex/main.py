# main.py

import argparse
from pathlib import Path

from openalex_client import (
    search_openalex
)

from filters import (
    apply_filters
)

from downloader import (
    parallel_download
)

from metadata import (
    save_metadata,
    save_downloaded,
    save_failed,
    generate_statistics
)

from utils import (
    create_directory
)


def main():

    parser = argparse.ArgumentParser(
        description=(
            "OpenAlex Open Access "
            "Paper Downloader"
        )
    )

    parser.add_argument(
        "--query",
        required=True,
        help="Search query"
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
        "--min-citations",
        type=int,
        default=0
    )

    parser.add_argument(
        "--language",
        default=None
    )

    parser.add_argument(
        "--workers",
        type=int,
        default=8
    )

    parser.add_argument(
        "--output-dir",
        default="outputs"
    )

    parser.add_argument(
        "--papers-dir",
        default="papers"
    )

    args = parser.parse_args()

    # --------------------
    # Create directories
    # --------------------

    create_directory(
        args.output_dir
    )

    create_directory(
        args.papers_dir
    )

    output_dir = Path(
        args.output_dir
    )

    papers_dir = Path(
        args.papers_dir
    )

    # --------------------
    # OpenAlex search
    # --------------------

    print(
        "\nSearching OpenAlex..."
    )

    papers = search_openalex(
        query=args.query,
        start_date=args.start_date,
        end_date=args.end_date,
        max_papers=args.max_papers
    )

    print(
        f"Retrieved "
        f"{len(papers)} papers"
    )

    # --------------------
    # Filtering
    # --------------------

    papers = apply_filters(
        papers,
        min_citations=
            args.min_citations,
        language=
            args.language
    )

    print(
        f"After filtering: "
        f"{len(papers)} papers"
    )

    if not papers:

        print(
            "No papers found."
        )

        return

    # --------------------
    # Download PDFs
    # --------------------

    print(
        "\nDownloading PDFs..."
    )

    records = parallel_download(
        works=papers,
        pdf_dir=papers_dir,
        max_workers=
            args.workers
    )

    # --------------------
    # Save metadata
    # --------------------

    metadata_file = (
        output_dir
        / "metadata.json"
    )

    downloaded_file = (
        output_dir
        / "downloaded.json"
    )

    failed_file = (
        output_dir
        / "failed.json"
    )

    save_metadata(
        records,
        metadata_file
    )

    save_downloaded(
        records,
        downloaded_file
    )

    save_failed(
        records,
        failed_file
    )

    # --------------------
    # Statistics
    # --------------------

    stats = (
        generate_statistics(
            records
        )
    )

    print("\n" + "=" * 50)

    print(
        "Download Summary"
    )

    print("=" * 50)

    print(
        f"Total Papers: "
        f"{stats['total_papers']}"
    )

    print(
        f"Downloaded: "
        f"{stats['downloaded']}"
    )

    print(
        f"Failed: "
        f"{stats['failed']}"
    )

    print(
        f"Success Rate: "
        f"{stats['success_rate']}%"
    )

    print("=" * 50)

    print(
        "\nFiles saved:"
    )

    print(
        metadata_file
    )

    print(
        downloaded_file
    )

    print(
        failed_file
    )

    print(
        f"\nPDFs stored in:"
    )

    print(
        papers_dir
    )


if __name__ == "__main__":
    main()
