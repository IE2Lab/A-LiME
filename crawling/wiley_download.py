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

    if result.status in (DownloadStatus.SUCCESS, DownloadStatus.EXISTING_FILE):
        logger.info("Wiley PDF download result: %s → %s", result.status, result.path)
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

    candidate_images = []
    seen_xrefs = set()

    doc = fitz.open(str(pdf_path))
    try:
        for page_num in range(len(doc)):
            # Skip images on the title/cover page (page 0).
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
                    try:
                        small = img.convert("RGB").resize((64, 64))
                        colors = small.getcolors(maxcolors=256)
                        if colors is not None and len(colors) <= 16:
                            # Very few distinct colours → likely an icon / logo
                            continue
                    except Exception:
                        pass  # If colour check fails, keep the image

                    candidate_images.append({
                        'page': page_num,
                        'xref': xref,
                        'width': width,
                        'height': height,
                        'img': img
                    })
                except Exception as e:
                    logger.warning(
                        "Failed to extract image xref=%d from page %d: %s",
                        xref, page_num + 1, e,
                    )
                    continue

        # Extract captions page-by-page to match page numbers
        caption_pattern = re.compile(r'\b(?:Figure|Fig\.?)\s*(\d+)[.:\s\u200b-\u200d\ufeff]', re.IGNORECASE)
        captions = []
        seen_figs = set()
        for page_num in range(len(doc)):
            text = doc[page_num].get_text()
            text_clean = re.sub(r'\s+', ' ', text)
            matches = caption_pattern.findall(text_clean)
            for m in matches:
                try:
                    fig_num = int(m)
                    if fig_num not in seen_figs:
                        seen_figs.add(fig_num)
                        captions.append((page_num, fig_num))
                except ValueError:
                    pass

        extracted = []
        # If we successfully parsed figure captions and candidate images, use the closest page matching logic
        if captions and candidate_images:
            images_by_page = {}
            for img in candidate_images:
                images_by_page.setdefault(img['page'], []).append(img)

            fig_to_image = {}
            for cap_page, fig_num in sorted(captions):
                available_pages = [p for p, imgs in images_by_page.items() if imgs]
                if not available_pages:
                    break
                # Find closest image page
                closest_page = min(
                    available_pages,
                    key=lambda p: (abs(p - cap_page), 0 if p == cap_page else (1 if p < cap_page else 2))
                )
                
                # Heuristic: if the closest available image is more than 2 pages away, 
                # it's probably not the right image (e.g. the actual image wasn't extracted).
                if abs(closest_page - cap_page) > 2:
                    continue
                
                # If there are multiple images on the closest page, map them in order of appearance
                # and remove them from availability to prevent duplication.
                matched_img = images_by_page[closest_page].pop(0)
                fig_to_image[fig_num] = matched_img

            for fig_num, matched_img in sorted(fig_to_image.items()):
                out_path = output_dir / f"Figure{fig_num}.png"
                matched_img['img'].convert("RGBA").save(out_path, "PNG")
                extracted.append(out_path)
                logger.info(
                    "Extracted figure → %s (%dx%d, from page %d, matched via caption page %d)",
                    out_path.name, matched_img['width'], matched_img['height'], matched_img['page'] + 1,
                    [c[0] for c in captions if c[1] == fig_num][0] + 1
                )
        else:
            # Fallback to sequential naming
            for idx, c_img in enumerate(candidate_images):
                out_path = output_dir / f"Figure{idx + 1}.png"
                c_img['img'].convert("RGBA").save(out_path, "PNG")
                extracted.append(out_path)
                logger.info(
                    "Extracted fallback figure → %s (%dx%d, page %d)",
                    out_path.name, c_img['width'], c_img['height'], c_img['page'] + 1,
                )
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
    # We include F\s*I\s*G\s*U\s*R\s*E to catch spaced-out text in some Wiley PDFs.
    pattern = re.compile(
        r'^\s*((?:F\s*I\s*G\s*U\s*R\s*E|Figure|Fig\.?)\s*(\d+))[.:\s]+'      # label + number at start of line
        r'(.*?)'                                       # caption text (lazy)
        r'(?=\n\s*(?:F\s*I\s*G\s*U\s*R\s*E|Figure|Fig\.?)\s*\d+[.:\s]|\n\n|\Z)',  # lookahead: next figure or end
        re.IGNORECASE | re.DOTALL | re.MULTILINE,
    )

    captions_dict = {}
    for match in pattern.finditer(text):
        label = match.group(1).strip()
        fig_num = match.group(2)
        caption_text = match.group(3).strip()

        # Normalise label
        label = re.sub(r'\s+', ' ', label)

        # Clean up caption text: collapse whitespace, trim
        caption_text = re.sub(r'\s+', ' ', caption_text).strip()
        if len(caption_text) > 2000:
            caption_text = caption_text[:2000] + '…'

        # Check if the text snippet starts with a lowercase letter
        is_lower = bool(caption_text and caption_text[0].islower())

        # Prefer matches that start with an uppercase letter (likely true captions)
        # over those that start with a lowercase letter (likely in-text citations).
        # If both are uppercase (or both lowercase), prefer the longer text snippet.
        if fig_num in captions_dict:
            curr_is_lower = captions_dict[fig_num]['is_lower']
            if curr_is_lower and not is_lower:
                captions_dict[fig_num] = {'label': f'Figure {fig_num}', 'caption': caption_text, 'is_lower': is_lower}
            elif curr_is_lower == is_lower:
                if len(caption_text) > len(captions_dict[fig_num]['caption']):
                    captions_dict[fig_num] = {'label': f'Figure {fig_num}', 'caption': caption_text, 'is_lower': is_lower}
        else:
            captions_dict[fig_num] = {'label': f'Figure {fig_num}', 'caption': caption_text, 'is_lower': is_lower}

    # Sort numerically by figure number
    captions = [{'label': v['label'], 'caption': v['caption']} for k, v in sorted(captions_dict.items(), key=lambda item: int(item[0]))]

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
