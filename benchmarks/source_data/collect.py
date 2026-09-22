"""Gather what the benchmark needs for one article: figures, captions, text, Source Data.

Only Nature Portfolio articles (``10.1038/…``) are supported: they are the
journals that require a Source Data workbook, and their article pages expose
everything at predictable places — full-size figure PNGs, structured
captions, and the workbook under a "Source data" heading. Open-access papers
only, so no credentials are involved; the pages are fetched politely (one
request every couple of seconds, identifying user agent).

Each article lands in ``<data_dir>/<doi slug>/``::

    article.json          title, figures (number, caption, image file), status
    Fig4.png, Fig6.png    publisher images, full resolution
    source_data/*.xlsx    the workbook(s); zips are extracted

``status`` says whether the paper is usable: ``tabular`` (cycling series were
read from the workbook and figure images exist), ``no_source_data`` (nothing
to download), ``no_tabular_sheets`` (a workbook, but no readable cycling data
— embedded Origin graphs are the usual cause), ``no_figure_images`` (the
article page has no HTML figures yet, typically a just-accepted manuscript)
or ``download_failed``.
"""

from __future__ import annotations

import io
import json
import logging
import re
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from .parse import SCORED_QUANTITIES, parse_source_data

logger = logging.getLogger(__name__)

USER_AGENT = "A-LiME source-data benchmark (research use; +https://github.com/) python-requests"
OPENALEX = "https://api.openalex.org/works"
NATURE_COMMUNICATIONS = "S64187185"
DEFAULT_QUERY = "lithium metal anode OR lithium metal battery OR lithium metal batteries"
_FIG_TITLE_RE = re.compile(r"Fig\.?\s*(\d+)", re.IGNORECASE)
_FIG_MENTION_RE = re.compile(r"\bFig(?:ure|\.)?\s*(\d+)", re.IGNORECASE)
_METHODS_CUES = ("electrolyte", "cell", "separator", "cathode", "anode", "assembled", "coin", "pouch")


def doi_slug(doi: str) -> str:
    return re.sub(r"[^A-Za-z0-9.\-]+", "_", doi.strip().lower().replace("https://doi.org/", ""))


def nature_url(doi: str) -> str:
    doi = doi.strip().lower().replace("https://doi.org/", "")
    if not doi.startswith("10.1038/"):
        raise ValueError(f"Only Nature Portfolio DOIs (10.1038/...) are supported, got {doi!r}")
    return "https://www.nature.com/articles/" + doi.split("/", 1)[1]


@dataclass
class Figure:
    number: int
    title: str
    caption: str
    image_url: str
    file: str | None = None


@dataclass
class Article:
    doi: str
    url: str
    title: str
    figures: list[Figure] = field(default_factory=list)
    source_data_urls: list[str] = field(default_factory=list)
    context: dict[str, list[str]] = field(default_factory=dict)
    methods: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "doi": self.doi, "url": self.url, "title": self.title,
            "figures": [vars(f) for f in self.figures],
            "source_data_urls": self.source_data_urls,
            "context": self.context, "methods": self.methods,
        }


class Session:
    """A polite HTTP session: one user agent, a pause between requests, retries."""

    def __init__(self, delay: float = 2.0, retries: int = 3, timeout: int = 120):
        self.http = requests.Session()
        self.http.headers["User-Agent"] = USER_AGENT
        self.delay, self.retries, self.timeout = delay, retries, timeout
        self._last = 0.0

    def get(self, url: str, **kwargs) -> requests.Response:
        for attempt in range(self.retries):
            wait = self.delay - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            try:
                resp = self.http.get(url, timeout=self.timeout, **kwargs)
                if resp.status_code < 500:
                    resp.raise_for_status()
                    return resp
                logger.warning("%s -> HTTP %s (attempt %d)", url, resp.status_code, attempt + 1)
            except requests.RequestException as e:
                logger.warning("%s failed (attempt %d): %s", url, attempt + 1, e)
            time.sleep(self.delay * (attempt + 1))
        raise RuntimeError(f"Could not fetch {url} after {self.retries} attempts")


# ── Discovery ────────────────────────────────────────────────────────────

def discover_dois(limit: int = 20, since: str = "2020-01-01", query: str = DEFAULT_QUERY,
                  source_id: str = NATURE_COMMUNICATIONS, mailto: str | None = None,
                  session: Session | None = None) -> list[str]:
    """DOIs of open-access articles in ``source_id`` matching ``query``, newest first."""
    session = session or Session(delay=0.5)
    dois: list[str] = []
    cursor = "*"
    while len(dois) < limit and cursor:
        params = {
            "filter": f"primary_location.source.id:{source_id},from_publication_date:{since},"
                      f"is_oa:true,title_and_abstract.search:{query}",
            "sort": "publication_date:desc", "per-page": min(50, limit - len(dois)),
            "cursor": cursor, "select": "doi",
        }
        if mailto:
            params["mailto"] = mailto
        body = session.get(OPENALEX, params=params).json()
        for work in body.get("results", []):
            if work.get("doi"):
                dois.append(work["doi"].replace("https://doi.org/", ""))
        cursor = body.get("meta", {}).get("next_cursor")
    return dois[:limit]


# ── Article page ─────────────────────────────────────────────────────────

def _full_size(img_url: str) -> str:
    url = "https:" + img_url if img_url.startswith("//") else img_url
    # /lw685/, /lw1200/, /m685/ ... are resized variants of the same object.
    return re.sub(r"/(lw|m|w)\d+(h\d+)?/", "/full/", url, count=1)


def parse_article_html(doi: str, url: str, html: str) -> Article:
    soup = BeautifulSoup(html, "lxml")
    title = (soup.find("h1") or soup.title).get_text(" ", strip=True) if (soup.find("h1") or soup.title) else doi
    article = Article(doi=doi, url=url, title=title)

    for fig in soup.find_all("figure"):
        head = fig.find("b") or fig.find("h3")
        img = fig.find("img")
        if head is None or img is None or not img.get("src"):
            continue
        m = _FIG_TITLE_RE.search(head.get_text(" ", strip=True))
        if not m:
            continue
        caption = " ".join(p.get_text(" ", strip=True) for p in fig.find_all("p"))
        article.figures.append(Figure(
            number=int(m.group(1)), title=head.get_text(" ", strip=True),
            caption=caption, image_url=_full_size(img["src"]),
        ))

    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        label = (a.get("data-track-label") or "").lower()
        text = a.get_text(" ", strip=True).lower()
        if "MOESM" in href and href.startswith("http") and ("source data" in label or "source data" in text):
            if href not in seen:
                seen.add(href)
                article.source_data_urls.append(href)

    paragraphs = [p.get_text(" ", strip=True) for p in soup.select("div.c-article-section__content p")]
    for text in paragraphs:
        for num in {int(n) for n in _FIG_MENTION_RE.findall(text)}:
            article.context.setdefault(str(num), []).append(text)
    for section in soup.select("section"):
        heading = section.find(["h2", "h3"])
        if heading and "methods" in heading.get_text(strip=True).lower():
            for p in section.select("p"):
                text = p.get_text(" ", strip=True)
                if any(cue in text.lower() for cue in _METHODS_CUES):
                    article.methods.append(text)
    return article


def _workbooks_from(blob: bytes, url: str) -> list[tuple[str, bytes]]:
    name = url.rsplit("/", 1)[-1]
    if name.lower().endswith(".zip"):
        out = []
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for member in z.namelist():
                if member.lower().endswith(".xlsx") and not Path(member).name.startswith("~$"):
                    out.append((Path(member).name, z.read(member)))
        return out
    if name.lower().endswith((".xlsx", ".xlsm")):
        return [(name, blob)]
    return []


def collect_article(doi: str, data_dir: str | Path, session: Session | None = None,
                    force: bool = False) -> dict:
    """Download one article's figures and Source Data; return the article record."""
    session = session or Session()
    paper_dir = Path(data_dir) / doi_slug(doi)
    record_path = paper_dir / "article.json"
    if record_path.exists() and not force:
        return json.loads(record_path.read_text())
    paper_dir.mkdir(parents=True, exist_ok=True)

    url = nature_url(doi)
    try:
        html = session.get(url).text
    except Exception as e:
        record = {"doi": doi, "url": url, "status": "download_failed", "error": str(e)}
        record_path.write_text(json.dumps(record, indent=2))
        return record
    article = parse_article_html(doi, url, html)
    record = article.to_dict()

    workbooks: list[tuple[str, bytes]] = []
    for sd_url in article.source_data_urls:
        try:
            workbooks.extend(_workbooks_from(session.get(sd_url).content, sd_url))
        except Exception as e:
            logger.warning("Source Data download failed for %s: %s", doi, e)
    sd_dir = paper_dir / "source_data"
    files = []
    for name, blob in workbooks:
        sd_dir.mkdir(exist_ok=True)
        (sd_dir / name).write_bytes(blob)
        files.append(str(Path("source_data") / name))
    record["source_data_files"] = files

    n_series = 0
    figures_with_data: set[int] = set()
    for rel in files:
        try:
            for s in parse_source_data(paper_dir / rel):
                if s.quantity in SCORED_QUANTITIES and not s.supplementary and s.figure:
                    n_series += 1
                    figures_with_data.add(s.figure)
        except Exception as e:
            logger.warning("Could not parse %s of %s: %s", rel, doi, e)
    record["n_cycling_series"] = n_series
    record["figures_with_data"] = sorted(figures_with_data)
    if not article.source_data_urls:
        record["status"] = "no_source_data"
    elif not files:
        record["status"] = "download_failed"
    elif n_series == 0:
        record["status"] = "no_tabular_sheets"
    else:
        record["status"] = "tabular"

    # Figures are only worth the bytes when there is something to score.
    if record["status"] == "tabular":
        for fig in record["figures"]:
            if fig["number"] not in figures_with_data:
                continue
            target = paper_dir / f"Fig{fig['number']}.png"
            if not target.exists() or force:
                try:
                    target.write_bytes(session.get(fig["image_url"]).content)
                except Exception as e:
                    logger.warning("Figure %d of %s failed: %s", fig["number"], doi, e)
                    continue
            fig["file"] = target.name
        if not any(f.get("file") for f in record["figures"]):
            # Freshly accepted articles are served as a PDF-only "unedited
            # manuscript" page with Source Data but no HTML figures.
            record["status"] = "no_figure_images"

    record_path.write_text(json.dumps(record, indent=2, ensure_ascii=False))
    return record


__all__ = ["Session", "Article", "Figure", "collect_article", "discover_dois",
           "parse_article_html", "doi_slug", "nature_url"]
