import re
import json
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from PIL import Image
from io import BytesIO

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123 Safari/537.36"
HEADERS = {"User-Agent": USER_AGENT}


def _create_cloudscraper():
    try:
        import cloudscraper
        return cloudscraper.create_scraper()
    except Exception:
        return None


def _normalize_url(url, base_url):
    if not url:
        return None
    if url.startswith('//'):
        parsed = urlparse(base_url)
        return f"{parsed.scheme}:{url}"
    return urljoin(base_url, url)


def _is_asset_unwanted(url):
    lower = url.lower()
    unwanted_tokens = ('logo', 'spinner', 'pdf-icon', 'banner', 'footer', 'sprite', 'hub-assets', 'cover', 'favicon')
    return any(tok in lower for tok in unwanted_tokens)


def _download_binary(url, timeout=30, headers=None):
    headers = headers or HEADERS
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        if resp.status_code in (403, 429, 503):
            scraper = _create_cloudscraper()
            if scraper is not None:
                resp = scraper.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        return resp.content, resp.headers.get('Content-Type')
    except Exception:
        return None, None


def download_wiley_paper(doi, output_html_path, image_dir_path):
    """Resolve DOI, save HTML, try to download PDF and main figure images.

    Returns metadata dict with saved files.
    """
    url = f'https://doi.org/{doi}'
    scraper = _create_cloudscraper()
    resp = None
    # Try cloudscraper first if available
    if scraper is not None:
        try:
            resp = scraper.get(url, headers=HEADERS, allow_redirects=True, timeout=30)
        except Exception:
            resp = None

    # If cloudscraper returned an error status, try plain requests
    if resp is None or (hasattr(resp, 'status_code') and resp.status_code in (403, 429, 503)):
        try:
            resp = requests.get(url, headers=HEADERS, allow_redirects=True, timeout=30)
        except Exception:
            resp = None

    # If requests returned an error, try cloudscraper as a fallback
    if resp is None or (hasattr(resp, 'status_code') and resp.status_code in (403, 429, 503)):
        if scraper is not None:
            try:
                resp = scraper.get(url, headers=HEADERS, allow_redirects=True, timeout=30)
            except Exception:
                resp = None

    if resp is None:
        raise RuntimeError('Failed to resolve DOI URL')
    resp.raise_for_status()

    final_url = resp.url
    html = resp.text

    output_html_path = Path(output_html_path)
    output_html_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_html_path, 'w', encoding=resp.encoding or 'utf-8') as f:
        f.write(html)

    soup = BeautifulSoup(html, 'html.parser')

    # Try to find article PDF link
    pdf_link = None
    for a in soup.find_all('a', href=True):
        href = a['href']
        if 'pdf' in href.lower() or href.lower().endswith('.pdf'):
            pdf_link = _normalize_url(href, final_url)
            break

    saved_pdf = None
    if pdf_link:
        content, ctype = _download_binary(pdf_link)
        if content:
            p = Path(image_dir_path) / 'paper.pdf'
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, 'wb') as f:
                f.write(content)
            saved_pdf = str(p.name)

    # Find figure containers
    figures = []
    # Prefer <figure> tags
    fig_nodes = soup.find_all('figure')
    if not fig_nodes:
        # common Wiley classes for article content
        candidates = soup.find_all('div', class_=lambda v: v and ('figure' in ' '.join(v).lower() or 'fig' in ' '.join(v).lower() or 'article' in ' '.join(v).lower()))
        fig_nodes = candidates

    # Collect image urls
    imgs = []
    for fig in fig_nodes:
        img = fig.find('img')
        if img:
            src = img.get('src') or img.get('data-src') or img.get('srcset')
            if src and ',' in src:
                src = src.split(',')[-1].strip().split(' ')[0]
            urln = _normalize_url(src, final_url)
            if urln and not _is_asset_unwanted(urln):
                imgs.append((img, urln))

    # Fallback: scan all img tags
    if not imgs:
        for img in soup.find_all('img'):
            src = img.get('src') or img.get('data-src') or img.get('srcset')
            if not src:
                continue
            if ',' in src:
                src = src.split(',')[-1].strip().split(' ')[0]
            urln = _normalize_url(src, final_url)
            if not urln:
                continue
            if _is_asset_unwanted(urln):
                continue
            # prefer images with figure-like alt or class
            alt = (img.get('alt') or '').lower()
            cls = ' '.join(img.get('class') or []).lower()
            if 'figure' in alt or 'figure' in cls or '/figure' in urln or 'figure' in urln or 'media' in urln or 'mediaobject' in urln or 'media.springernature' in urln:
                imgs.append((img, urln))

    # Download images and filter tiny assets
    saved_images = []
    image_dir = Path(image_dir_path)
    image_dir.mkdir(parents=True, exist_ok=True)
    idx = 1
    for img_tag, image_url in imgs:
        content, ctype = _download_binary(image_url)
        if not content:
            continue
        # filter very small (likely icons)
        if len(content) < 3000:
            continue
        # try to save as png
        ext = '.png'
        try:
            im = Image.open(BytesIO(content))
            outname = f'Figure{idx}{ext}'
            outpath = image_dir / outname
            im.convert('RGBA').save(outpath, 'PNG')
        except Exception:
            outname = f'Figure{idx}' + Path(urlparse(image_url).path).suffix
            outpath = image_dir / outname
            with open(outpath, 'wb') as f:
                f.write(content)

        caption = img_tag.get('alt') or ''
        saved_images.append({'label': f'Figure {idx}', 'locator': outname, 'caption': caption, 'image_url': image_url})
        idx += 1

    # Save metadata and captions
    metadata = {'doi': doi, 'page_url': final_url, 'pdf': saved_pdf, 'figures': saved_images}
    with open(image_dir / 'metadata.json', 'w', encoding='utf-8') as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)
    captions = [{'label': it['label'], 'caption': it['caption']} for it in saved_images]
    with open(image_dir / 'captions.json', 'w', encoding='utf-8') as f:
        json.dump(captions, f, indent=2, ensure_ascii=False)

    return metadata
