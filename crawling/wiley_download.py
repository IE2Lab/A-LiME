"""
Wiley download module for A-LiME.

Downloads PDFs via the Wiley TDM API, extracts embedded figures using
PyMuPDF (``fitz``), and extracts captions from PDF text using
``pdfminer.six``.
"""

import io
import os
import re
import logging
from pathlib import Path

import fitz  # PyMuPDF
from PIL import Image
from wiley_tdm import TDMClient
from wiley_tdm.download_result import DownloadStatus

from pdfminer.high_level import extract_text

logger = logging.getLogger(__name__)


class WileyDownloadError(Exception):
    """Raised when a Wiley download fails."""
    pass


def wiley_pdf_download(api_key: str, doi: str, output_dir: str | Path) -> Path:
    """
    Download a Wiley article as a PDF via the TDM API.

    Parameters
    ----------
    api_key : str
        Wiley TDM API token (UUID).
    doi : str
        DOI of the article.
    output_dir : str or Path
        Directory where the PDF will be saved.

    Returns
    -------
    Path
        Path to the downloaded PDF file.

    Raises
    ------
    WileyDownloadError
        If the download fails.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    client = TDMClient(api_token=api_key, download_dir=output_dir)
    result = client.download_pdf(doi)

    if result.status == DownloadStatus.SUCCESS:
        logger.info("Downloaded Wiley PDF: %s → %s", doi, result.path)
        return Path(result.path)
    else:
        raise WileyDownloadError(
            f"Wiley TDM download failed for {doi}: "
            f"status={result.status}, comment={result.comment}"
        )


def extract_figures_from_pdf(pdf_path: str | Path, output_dir: str | Path) -> list[Path]:
    """
    Extract embedded images from a PDF file using PyMuPDF (fitz).

    Uses PyMuPDF's ``page.get_images()`` to retrieve actual figure images
    rather than pdfminer's raw bitmap streams (which incorrectly extracts
    icons, logos, and decorative elements).

    Images are filtered by:
    - Minimum dimensions (width ≥ 200px AND height ≥ 200px)
    - Aspect ratio between 0.2 and 5.0 (rejects extreme aspect ratios)
    - Minimum byte size (≥ 5000 bytes raw data) to reject tiny icons

    Parameters
    ----------
    pdf_path : str or Path
        Path to the source PDF.
    output_dir : str or Path
        Directory where extracted images are saved (as ``Figure1.png``, etc.).

    Returns
    -------
    list[Path]
        Paths to the extracted PNG images.
    """
    pdf_path = Path(pdf_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    extracted = []
    img_counter = 0

    # Track already-seen xref IDs to avoid duplicating the same image
    # that appears on multiple pages (e.g. watermarks, headers).
    seen_xrefs = set()

    doc = fitz.open(str(pdf_path))
    try:
        for page_num in range(len(doc)):
            # Skip images on the title/cover page (page 0).
            # Wiley title pages embed decorative images (VIP badges,
            # open-access icons, journal logos) that are not scientific
            # figures and pollute the extraction numbering.
            if page_num == 0:
                logger.info("Skipping page 1 (title page) for image extraction.")
                continue

            page = doc[page_num]
            image_list = page.get_images(full=True)

            for img_info in image_list:
                xref = img_info[0]

                # Skip duplicate appearances of the same embedded image
                if xref in seen_xrefs:
                    continue
                seen_xrefs.add(xref)

                try:
                    base_image = doc.extract_image(xref)
                    if base_image is None:
                        continue

                    image_bytes = base_image["image"]
                    if len(image_bytes) < 5000:
                        # Skip very small images (icons, decoration)
                        continue

                    img = Image.open(io.BytesIO(image_bytes))
                    width, height = img.size

                    # --- Size filter ---
                    if width < 200 or height < 200:
                        continue

                    # --- Aspect ratio filter ---
                    aspect = width / height
                    if aspect < 0.2 or aspect > 5.0:
                        # Extreme aspect ratios are typically banners, bars, rules
                        continue

                    # --- Colour-uniformity check ---
                    # Logos / badges tend to have very few unique colours
                    # (<= 32) whereas scientific plots have many.
                    try:
                        small = img.convert("RGB").resize((64, 64))
                        colors = small.getcolors(maxcolors=256)
                        if colors is not None and len(colors) <= 16:
                            # Very few distinct colours → likely an icon / logo
                            continue
                    except Exception:
                        pass  # If colour check fails, keep the image

                    img_counter += 1
                    out_path = output_dir / f"Figure{img_counter}.png"
                    img.convert("RGBA").save(out_path, "PNG")
                    extracted.append(out_path)
                    logger.info(
                        "Extracted figure → %s (%dx%d, page %d)",
                        out_path, width, height, page_num + 1,
                    )

                except Exception as e:
                    logger.warning(
                        "Failed to extract image xref=%d from page %d: %s",
                        xref, page_num + 1, e,
                    )
                    continue
    finally:
        doc.close()

    logger.info("Extracted %d figure(s) from %s", len(extracted), pdf_path)
    return extracted


def extract_captions_from_pdf(pdf_path: str | Path) -> list[dict]:
    """
    Extract figure captions from PDF text using heuristic regex matching.

    Looks for patterns like ``Figure 1.``, ``Fig. 2:``, ``FIGURE 3`` followed
    by caption text.

    Parameters
    ----------
    pdf_path : str or Path
        Path to the PDF file.

    Returns
    -------
    list[dict]
        List of ``{'label': 'Figure 1', 'caption': '...'}`` dicts.
    """
    text = extract_text(str(pdf_path))

    # Pattern: "Figure N" or "Fig. N" followed by caption text until the next
    # figure label, a double newline, or end of text.
    pattern = re.compile(
        r'((?:Figure|Fig\.?)\s*(\d+))[.:\s]+'        # label + number
        r'(.*?)'                                       # caption text (lazy)
        r'(?=(?:Figure|Fig\.?)\s*\d+[.:\s]|\n\n|\Z)',  # lookahead: next figure or end
        re.IGNORECASE | re.DOTALL,
    )

    captions = []
    seen_numbers = set()
    for match in pattern.finditer(text):
        label = match.group(1).strip()
        fig_num = match.group(2)
        caption_text = match.group(3).strip()

        # Normalise label
        label = re.sub(r'\s+', ' ', label)

        # De-duplicate (same figure may appear in main text and references)
        if fig_num in seen_numbers:
            continue
        seen_numbers.add(fig_num)

        # Clean up caption text: collapse whitespace, trim
        caption_text = re.sub(r'\s+', ' ', caption_text).strip()
        if len(caption_text) > 2000:
            caption_text = caption_text[:2000] + '…'

        captions.append({
            'label': f'Figure {fig_num}',
            'caption': caption_text,
        })

    logger.info("Extracted %d caption(s) from %s", len(captions), pdf_path)
    return captions


def get_wiley_figure_info(pdf_path: str | Path) -> list[dict]:
    """
    Get figure metadata from a Wiley PDF in the same schema as
    ``elsevier_download.get_figure_info()``.

    Returns
    -------
    list[dict]
        ``[{'label': ..., 'locator': ..., 'caption': ..., 'mimetype': [...], 'quality': ...}]``
    """
    captions = extract_captions_from_pdf(pdf_path)

    figures = []
    for cap in captions:
        fig_num = re.search(r'\d+', cap['label'])
        locator = f"fig{fig_num.group()}" if fig_num else cap['label']

        figures.append({
            'label': cap['label'],
            'locator': locator,
            'caption': cap['caption'],
            'mimetype': ['image/png'],
            'quality': 'standard',
        })

    return figures
