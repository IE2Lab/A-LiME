"""
download_pdf
validate_pdf
parallel_download
"""


# download/downloader.py

import time
import requests

from concurrent.futures import (
    ThreadPoolExecutor,
    as_completed
)

from config import (
    PDF_DIR,
    HEADERS,
    MAX_RETRIES,
    MAX_WORKERS,
    REQUEST_TIMEOUT
)

from utils.utils import (
    sanitize_filename,
    is_pdf_content
)


def download_single_paper(
    paper
):
    """
    Download a single PDF.
    """

    pdf_url = paper.get(
        "resolved_pdf_url"
    )

    if not pdf_url:

        paper[
            "download_status"
        ] = "failed"

        paper[
            "failure_reason"
        ] = "no_resolved_pdf"

        return paper

    filename = (
        sanitize_filename(
            paper["title"]
        )
        + ".pdf"
    )

    pdf_path = (
        PDF_DIR
        / filename
    )

    for attempt in range(
        MAX_RETRIES
    ):

        try:

            response = requests.get(
                pdf_url,
                headers=HEADERS,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=True
            )

            print("\nURL:", pdf_url)
            print(
                "STATUS:",
                response.status_code
            )
            print(
                "CONTENT-TYPE:",
                response.headers.get(
                    "content-type"
                )
            )

            if (
                response.status_code
                != 200
            ):

                paper[
                    "failure_reason"
                ] = (
                    f"http_"
                    f"{response.status_code}"
                )

                continue

            content = (
                response.content
            )

            if not is_pdf_content(
                content,
                response.headers.get("content-type")
            ):

                paper[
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

            paper[
                "pdf_file"
            ] = str(
                pdf_path
            )

            paper[
                "download_status"
            ] = (
                "downloaded"
            )

            paper[
                "failure_reason"
            ] = None

            return paper

        except Exception as e:

            paper[
                "failure_reason"
            ] = str(e)

            time.sleep(2)

    paper[
        "download_status"
    ] = "failed"

    return paper


def download_papers(
    papers,
    workers=MAX_WORKERS
):
    """
    Parallel PDF downloads.
    """

    downloaded = []

    total = len(
        papers
    )

    with ThreadPoolExecutor(
        max_workers=workers
    ) as executor:

        futures = {

            executor.submit(
                download_single_paper,
                paper
            ): paper

            for paper in papers
        }

        completed = 0

        for future in as_completed(
            futures
        ):

            result = (
                future.result()
            )

            completed += 1

            status = result.get(
                "download_status"
            )

            if (
                status
                == "downloaded"
            ):

                print(
                    f"[{completed}/{total}] "
                    f"✓ Downloaded"
                )

            else:

                print(
                    f"[{completed}/{total}] "
                    f"✗ Failed"
                )

            downloaded.append(
                result
            )

    return downloaded

