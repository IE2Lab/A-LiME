"""
Springer Nature download module for A-LiME.

Downloads JATS XML articles and extracts figure images from Springer Nature
journals using the ``springernature-api-client`` package.
"""

import os
import re
import logging
import requests
from io import BytesIO
from pathlib import Path
from bs4 import BeautifulSoup
from PIL import Image

import springernature_api_client.tdm as tdm

logger = logging.getLogger(__name__)


class SpringerDownloadError(Exception):
    """Raised when a Springer Nature download fails."""
    pass


def springer_text_download(api_key: str, doi: str, output: str = 'test.xml') -> str:
    """
    Download JATS XML for a Springer Nature article via the TDM API.

    Parameters
    ----------
    api_key : str
        Springer Nature API key.
    doi : str
        DOI of the article (e.g. ``'10.1007/s10008-020-04517-x'``).
    output : str
        Path to write the XML file.

    Returns
    -------
    str
        The raw XML content.
    """
    tdm_client = tdm.TDMAPI(api_key=api_key)

    # Query by DOI — the TDM API accepts ``doi:VALUE`` query syntax
    xml_content = tdm_client.search(q=f"doi:{doi}", p=1, s=1, fetch_all=False)

    if not xml_content or not xml_content.strip():
        raise SpringerDownloadError(
            f"TDM API returned empty content for DOI {doi}. "
            "The article may not be available via the TDM API."
        )

    with open(output, 'w', encoding='utf-8') as f:
        f.write(xml_content)

    logger.info("Saved Springer XML to %s", output)
    return xml_content


def get_springer_figure_info(file: str) -> list[dict]:
    """
    Extract figure metadata from a Springer Nature JATS XML file.

    Returns a list of dicts matching the Elsevier ``get_figure_info()`` schema::

        [{'label': 'Fig. 1', 'locator': 'Fig1', 'caption': '...',
          'mimetype': ['image/jpeg'], 'quality': 'standard',
          'graphic_url': 'https://...'}]

    Parameters
    ----------
    file : str
        Path to the JATS XML file.
    """
    captions = []
    with open(file, 'r', encoding='utf-8') as f:
        soup = BeautifulSoup(f, 'lxml')

    for fig in soup.find_all('fig'):
        try:
            # Label: <label>Fig. 1</label>
            label_tag = fig.find('label')
            label = label_tag.text.strip() if label_tag else ''

            # Caption: <caption><p>...</p></caption>
            caption_tag = fig.find('caption')
            caption = caption_tag.get_text(strip=True) if caption_tag else ''

            # Figure ID — used as a stable locator
            fig_id = fig.get('id', '')
            if not fig_id and label:
                # Synthesise from label: "Fig. 3" → "Fig3"
                fig_id = re.sub(r'[\s.]+', '', label)

            # Graphic element: <graphic xlink:href="..."/>
            graphic = fig.find('graphic')
            graphic_url = ''
            mimetype_str = 'image/jpeg'  # sensible default
            if graphic:
                graphic_url = graphic.get('xlink:href', '') or graphic.get('href', '')
                mt = graphic.get('mimetype', '')
                st = graphic.get('mime-subtype', '')
                if mt and st:
                    mimetype_str = f'{mt}/{st}'
                elif mt:
                    mimetype_str = mt

            captions.append({
                'label': label,
                'locator': fig_id,
                'caption': caption,
                'mimetype': [mimetype_str] if mimetype_str else [],
                'quality': 'standard',
                'graphic_url': graphic_url,
            })
        except Exception as e:
            logger.warning("Skipping figure element: %s", e)
            continue

    return captions


def springer_image_download(
    graphic_url: str,
    output: str = 'figure.jpg',
    timeout: int = 30,
) -> Image.Image | None:
    """
    Download a single figure image from a Springer Nature graphic URL.

    The ``graphic_url`` may be a relative path (e.g. ``MediaObjects/...``) or
    an absolute URL. Relative paths are resolved against the Springer static
    content CDN.

    Parameters
    ----------
    graphic_url : str
        URL or relative path extracted from ``<graphic xlink:href="...">``.
    output : str
        Local path to save the downloaded image.
    timeout : int
        HTTP timeout in seconds.

    Returns
    -------
    PIL.Image.Image or None
        The downloaded image, or None on failure.
    """
    if not graphic_url:
        logger.warning("No graphic URL provided — skipping download.")
        return None

    # Resolve relative URLs
    if not graphic_url.startswith(('http://', 'https://')):
        graphic_url = f"https://static-content.springer.com/{graphic_url}"

    try:
        resp = requests.get(graphic_url, timeout=timeout)
        resp.raise_for_status()
        img = Image.open(BytesIO(resp.content))
        img.save(output)
        logger.info("Saved Springer image to %s", output)
        return img
    except Exception as e:
        logger.warning("Failed to download Springer image from %s: %s", graphic_url, e)
        return None
