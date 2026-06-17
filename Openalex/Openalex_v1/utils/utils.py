"""
create directory
sanitize file name
"""

# utils/utils.py

import re

from pathlib import Path

from config import (
    PDF_PATTERNS
)


def sanitize_filename(
    filename: str
) -> str:
    """
    Convert paper titles into
    filesystem-safe filenames.
    """

    filename = re.sub(
        r'[<>:"/\\|?*]',
        "_",
        filename
    )

    return filename[:150]


def create_directory(
    path
):
    """
    Create directory if it
    does not already exist.
    """

    Path(path).mkdir(
        parents=True,
        exist_ok=True
    )


def is_pdf_url(
    url
):
    """
    Check whether URL looks
    like a PDF endpoint.
    """

    if not url:
        return False

    url = url.lower()

    return any(
        pattern in url
        for pattern in PDF_PATTERNS
    )


def is_pdf_content(
    content,
    content_type=None
):
    """
    More tolerant PDF validation.
    """

    if content_type:

        content_type = (
            content_type.lower()
        )

        if "pdf" in content_type:
            return True

    if (
        b"%PDF"
        in content[:8192]
    ):
        return True

    return False


def safe_get(
    dictionary,
    key,
    default=None
):
    """
    Safe dictionary access.
    """

    return dictionary.get(
        key,
        default
    )


def print_separator():
    
    """
    Console formatting.
    """

    print(
        "=" * 60
    )
