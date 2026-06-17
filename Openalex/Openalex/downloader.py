# downloader.py

import time
import requests

from concurrent.futures import (
    ThreadPoolExecutor,
    as_completed
)

from pdf_finder import (
    get_best_download_url
)

from utils import (
    sanitize_filename,
    is_pdf_content
)


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 "
        "(X11; Linux x86_64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
    )
}


def download_single_pdf(
    work,
    pdf_dir,
    retries=3
):

    title = work.get(
        "title",
        "Untitled"
    )

    pdf_url = (
        get_best_download_url(
            work
        )
    )

    record = {
        "title": title,
        "openalex_id": work.get("id"),
        "doi": work.get("doi"),
        "pdf_url": pdf_url,
        "publication_date":
            work.get(
                "publication_date"
            ),
        "cited_by_count":
            work.get(
                "cited_by_count",
                0
            ),
        "download_status":
            "failed",
        "failure_reason":
            None
    }

    if not pdf_url:

        record[
            "download_status"
        ] = "failed"

        record[
            "failure_reason"
        ] = "no_pdf_found"

        return record

    filename = (
        sanitize_filename(
            title
        )
        + ".pdf"
    )

    pdf_path = (
        pdf_dir
        / filename
    )

    for attempt in range(
        retries
    ):

        try:

            response = requests.get(
                pdf_url,
                timeout=60,
                stream=True,
                allow_redirects=True,
                headers=HEADERS
            )

            if (
                response.status_code
                != 200
            ):

                record[
                    "failure_reason"
                ] = (
                    f"http_"
                    f"{response.status_code}"
                )

                continue

            content = (
                response.content
            )

            if (
                b"%PDF"
                not in content[:4096]
            ):

                record[
                    "failure_reason"
                ] = (
                    "invalid_pdf"
                )

                continue

            with open(
                pdf_path,
                "wb"
            ) as f:

                f.write(
                    content
                )

            record[
                "download_status"
            ] = (
                "downloaded"
            )

            record[
                "pdf_file"
            ] = str(
                pdf_path
            )

            return record

        except Exception as e:

            record[
                "failure_reason"
            ] = str(e)

            time.sleep(2)

    return record

def parallel_download(
    works,
    pdf_dir,
    max_workers=8
):
    """
    Download many PDFs
    concurrently.
    """

    downloaded = []

    with ThreadPoolExecutor(
        max_workers=max_workers
    ) as executor:

        futures = [

            executor.submit(
                download_single_pdf,
                work,
                pdf_dir
            )

            for work in works
        ]

        total = len(futures)

        completed = 0

        for future in (
            as_completed(
                futures
            )
        ):

            result = (
                future.result()
            )

            completed += 1

            status = result[
                "download_status"
            ]

            title = result[
                "title"
            ]

            if (
                status
                == "downloaded"
            ):

                print(
                    f"[{completed}/{total}] "
                    f"✓ {title}"
                )

            else:

                print(
                    f"[{completed}/{total}] "
                    f"✗ {title}"
                )

            downloaded.append(
                result
            )

    return downloaded
