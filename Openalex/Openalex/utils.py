# utils.py

import re
from pathlib import Path


def sanitize_filename(name: str) -> str:
    """
    Convert a paper title into a safe filename.

    Removes characters not allowed by most operating systems.

    Example:
        "Paper: A Study?" -> "Paper_ A Study_"
    """

    return re.sub(r'[<>:"/\\|?*]', "_", name)[:150]


def create_directory(path):
    """
    Create directory if it does not exist.
    """

    Path(path).mkdir(
        parents=True,
        exist_ok=True
    )


def safe_get(dictionary, key, default=None):
    """
    Safely get value from dictionary.

    Avoids KeyError exceptions.
    """

    return dictionary.get(key, default)


def is_pdf_content(content: bytes) -> bool:
    """
    Check whether downloaded content
    looks like a PDF.

    PDFs start with:
        %PDF
    """

    return content.startswith(b"%PDF")