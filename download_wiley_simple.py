#!/usr/bin/env python3
"""Simple Wiley DOI HTML + image downloader.

Usage: python download_wiley_simple.py <DOI>
"""
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup


USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123 Safari/537.36"
HEADERS = {"User-Agent": USER_AGENT}


def _create_cloudscraper():
    try:
        import cloudscraper
        return cloudscraper.create_scraper()
    except Exception:
        return None


def resolve_doi(doi):
    url = f"https://doi.org/{doi}"
    try:
        # Try cloudscraper first if available
        scraper = _create_cloudscraper()
        if scraper is not None:
            try:
                resp = scraper.get(url, headers=HEADERS, allow_redirects=True, timeout=30)
                resp.raise_for_status()
                return resp
            except Exception:
                pass

        # Fallback to plain requests
        resp = requests.get(url, headers=HEADERS, allow_redirects=True, timeout=30)
        if resp.status_code in (403, 429, 503):
            # try one more time with cloudscraper if available
            scraper = _create_cloudscraper()
            if scraper is not None:
                resp = scraper.get(url, headers=HEADERS, allow_redirects=True, timeout=30)
        resp.raise_for_status()
        return resp
    except Exception as e:
        raise RuntimeError(f"DOI resolution failed: {e}")


def normalize_url(url, base_url):
    if not url:
        return None
    if url.startswith('//'):
        parsed = urlparse(base_url)
        return f"{parsed.scheme}:{url}"
    return urljoin(base_url, url)


def download_url_to(path: Path, url: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
        if resp.status_code in (403, 429, 503):
            scraper = _create_cloudscraper()
            if scraper:
                resp = scraper.get(url, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        with open(path, 'wb') as f:
            f.write(resp.content)
        return True
    except Exception:
        return False


def safe_name(doi: str):
    return re.sub(r'[^0-9A-Za-z_.-]+', '_', doi)


def main():
    if len(sys.argv) < 2:
        print('Usage: python download_wiley_simple.py <DOI>')
        sys.exit(1)

    doi = sys.argv[1].strip()
    print('Resolving DOI:', doi)
    resp = resolve_doi(doi)
    page_url = resp.url
    print('Final page URL:', page_url)

    html_dir = Path('wiley_LMB_html')
    img_dir_base = Path('wiley_LMB_image') / safe_name(doi)
    html_dir.mkdir(parents=True, exist_ok=True)
    img_dir_base.mkdir(parents=True, exist_ok=True)

    html_path = html_dir / f"{safe_name(doi)}.html"
    with open(html_path, 'w', encoding=resp.encoding or 'utf-8') as f:
        f.write(resp.text)

    soup = BeautifulSoup(resp.text, 'html.parser')
    imgs = soup.find_all('img')
    figures = []
    idx = 1
    for img in imgs:
        src = img.get('src') or img.get('data-src') or img.get('data-srcset') or img.get('srcset')
        if not src:
            continue
        # if srcset, pick last candidate
        if ',' in src:
            src = src.split(',')[-1].strip().split(' ')[0]
        image_url = normalize_url(src, page_url)
        if not image_url:
            continue
        # Heuristic: prefer images that look like figures (extensions or wiley domains)
        if not any(x in image_url.lower() for x in ('.png', '.jpg', '.jpeg', '.gif', 'wiley.com', 'onlinelibrary.wiley.com', 'cdn')):
            continue

        ext = Path(urlparse(image_url).path).suffix or '.png'
        out_name = f'Figure{idx}{ext}'
        out_path = img_dir_base / out_name
        ok = download_url_to(out_path, image_url)
        if ok:
            alt = img.get('alt') or ''
            caption = alt
            figures.append({'label': f'Figure {idx}', 'locator': out_name, 'caption': caption, 'image_url': image_url})
            print('Downloaded', image_url, '->', out_path)
            idx += 1

    # Save metadata and captions
    metadata = {'doi': doi, 'page_url': page_url, 'figures': figures}
    with open(img_dir_base / 'metadata.json', 'w', encoding='utf-8') as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)
    captions = [{'label': f['label'], 'caption': f['caption']} for f in figures]
    with open(img_dir_base / 'captions.json', 'w', encoding='utf-8') as f:
        json.dump(captions, f, indent=2, ensure_ascii=False)

    print('Saved HTML to', html_path)
    print('Saved images to', img_dir_base)
    print('Metadata saved to', img_dir_base / 'metadata.json')


if __name__ == '__main__':
    main()
