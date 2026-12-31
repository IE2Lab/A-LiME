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

from libs.reader.pdf import parse_ignoring_bad_info
from libs.reader.pdf_glyphs import (
    clean_pdf_text, install_pdfminer_hook, pymupdf_char_maps, repair_molar_glyphs,
    span_text,
)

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


# ---------------------------------------------------------------------------
# Figure and caption location
#
# A figure is found through its caption: the caption block ("Fig. 2 ...",
# "Figure 2. ...") fixes the figure number, the page, and the column, and the
# figure is the graphics (embedded images and vector drawings) stacked
# directly above it -- or below it, for journals that caption on top. Pairing
# by caption position rather than by page order is what keeps Figure N.png
# and caption N together: a paper mentions "Fig. 2a" in the text long before
# Fig. 2 appears, and a title-page figure is still a figure.
# ---------------------------------------------------------------------------

# Label, number, then: punctuation; the en/em space Springer sets after a
# caption label; a capitalised caption or "(a)"; a lone panel letter ("Fig. 3
# a Working ...", "Fig. 2 a, b are ..."); or nothing (the label stands in a
# block of its own). "Fig. 2a shows" and "Fig. 2 shows" are in-text
# references and do not match.
_CAPTION_START_RE = re.compile(
    r"^\s*(?i:(?:Supplementary\s+)?(?:F\s*I\s*G\s*U\s*R\s*E|Figure|Fig\.?))\s*([Ss]?\s*\d+)"
    r"(?:\s*[.:|]|[\u2002\u2003]|\s+(?=[A-Z(])|\s+[a-z](?=[,)]|\s+[A-Z])|\s*$)"
)
_MIN_GRAPHIC_PT = 3.0        # a drawing smaller than this in both directions is noise
_MIN_IMAGE_PT = (40.0, 25.0)  # badges, icons and logo strips are smaller
_STACK_GAP_PT = 40.0         # figure parts / caption separated by at most this
_BODY_TEXT_CHARS = 150       # a text block this long is prose, not a figure label
_MIN_FIGURE_PT = 40.0        # a figure is at least this big in both directions
_WATERMARK_PT = 30.0         # type this large, repeated in place, is a watermark
# Where a caption's run-on blocks stop: the next labelled float.
_FLOAT_LABEL_RE = re.compile(r"^\s*(?i:(?:Supplementary\s+)?(?:F\s*I\s*G\s*U\s*R\s*E|Figure|Fig\.?|Table|Scheme))\s*[Ss]?\s*\d")


def _block_text(block, char_maps):
    lines = []
    for line in block.get("lines", []):
        lines.append("".join(span_text(span, char_maps) for span in line["spans"]))
    return clean_pdf_text("\n".join(lines))


def _line_rect(line):
    """Where a text line is, in points.

    Fonts drawn for formulas declare line boxes several times taller than
    their letters: Cambria Math, which Word puts in whole paragraphs, makes a
    9.5 pt line 53 pt tall. Such a box covers the lines around it and the
    bottom of the figure above, so it is cut down to the letters.
    """
    rect = fitz.Rect(line["bbox"])
    size = max((span["size"] for span in line["spans"]), default=0.0)
    if tuple(line.get("dir", (1.0, 0.0))) != (1.0, 0.0) or rect.height <= 2.2 * size:
        return rect
    top = min(span["origin"][1] - 0.95 * span["size"] for span in line["spans"])
    bottom = max(span["origin"][1] + 0.3 * span["size"] for span in line["spans"])
    return fitz.Rect(rect.x0, max(rect.y0, top), rect.x1, min(rect.y1, bottom))


def _caption_line_count(lines):
    """How many of a caption block's ``[(rect, text)]`` lines are the caption.

    A full-width caption set closely above two-column text can come out in
    one block with the first lines of the left column. The caption's last
    line stops short and ends a sentence, and no line after it is more than
    about half as wide as the caption.
    """
    left, right = min(r.x0 for r, _ in lines), max(r.x1 for r, _ in lines)
    width = right - left
    for i in range(1, len(lines) - 2):
        rect, text = lines[i]
        if (rect.x1 < right - 0.1 * width and re.search(r"[.!?]\s*$", text)
                and all(r.x1 >= right - 0.1 * width for r, _ in lines[:i])
                and all(r.x1 <= left + 0.6 * width for r, _ in lines[i + 1:])):
            return i + 1
    return len(lines)


def _block_font_size(block):
    sizes = sorted(span["size"] for line in block.get("lines", []) for span in line["spans"]
                   if span.get("text", "").strip())
    return sizes[len(sizes) // 2] if sizes else 0.0


def _page_text_blocks(page, char_maps):
    blocks = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        text = _block_text(block, char_maps)
        if text.strip():
            parts = [block]
            if len(block["lines"]) > 3 and _CAPTION_START_RE.match(text):
                kept = _caption_line_count([(_line_rect(line), "".join(s["text"] for s in line["spans"]))
                                            for line in block["lines"]])
                if kept < len(block["lines"]):
                    parts = [{**block, "lines": block["lines"][:kept]}, {**block, "lines": block["lines"][kept:]}]
            blocks += [_text_block(part, _block_text(part, char_maps), whole=len(parts) == 1) for part in parts]
            blocks[-1]["below_caption"] = len(parts) == 2
    return blocks


def _text_block(block, text, whole=True):
    rects = [_line_rect(line) for line in block["lines"]]
    # Where the visible text is: Word leaves blank lines in a block.
    ink = fitz.Rect()
    for line, line_rect in zip(block["lines"], rects):
        if any(span.get("text", "").strip() for span in line["spans"]):
            ink |= line_rect
    rect = fitz.Rect(block["bbox"])
    if not whole or any(r != fitz.Rect(line["bbox"]) for line, r in zip(block["lines"], rects)):
        rect = fitz.Rect(rects[0])
        for line_rect in rects[1:]:
            rect |= line_rect
    return {"rect": rect, "ink": ink, "text": text, "size": _block_font_size(block)}


def _drop_watermarks(pages):
    """``pages`` of text blocks without the watermark, e.g. "Just Accepted".

    A watermark is large type at the same place on three or more pages. Its
    box covers the middle of the page, so it would join any figure there.
    """
    def key(block):
        return block["text"].strip(), *(round(v) for v in block["rect"])

    counts = {}
    for blocks in pages:
        for k in {key(b) for b in blocks if b["size"] >= _WATERMARK_PT}:
            counts[k] = counts.get(k, 0) + 1
    return [[b for b in blocks if b["size"] < _WATERMARK_PT or counts[key(b)] < 3] for blocks in pages]


def _h_overlap(a, b, fraction=0.3):
    overlap = min(a.x1, b.x1) - max(a.x0, b.x0)
    return overlap > 0 and overlap >= fraction * min(a.width, b.width)


def _body_font_size(pages):
    """The size most of the document's prose is set in, or ``None`` without prose."""
    counts = {}
    for blocks in pages:
        for block in blocks:
            if len(block["text"]) >= _BODY_TEXT_CHARS:
                size = round(block["size"], 1)
                counts[size] = counts.get(size, 0) + len(block["text"])
    return max(counts, key=counts.get) if counts else None


def _next_column(rect, size, blocks):
    """The blocks continuing a caption set over two columns, top to bottom.

    Nature-family journals set the caption of a full-width figure as two
    balanced columns. The second starts level with the caption, in its font
    and at its width, and is no taller than it.
    """
    line = 1.5 * size
    column = [b for b in blocks
              if b["rect"].x0 >= rect.x1 - 2 and b["rect"].y0 >= rect.y0 - 3
              and b["rect"].y1 <= rect.y1 + line and abs(b["size"] - size) <= 0.6]
    column.sort(key=lambda b: (b["rect"].y0, b["rect"].x0))
    if not column or column[0]["rect"].y0 - rect.y0 > 3:
        return []
    first = column[0]["rect"]
    if first.x0 - rect.x1 > 3 * size or abs(first.width - rect.width) > 0.1 * rect.width:
        return []
    column = [b for b in column if _h_overlap(first, b["rect"], 0.5)]
    return [] if any(_FLOAT_LABEL_RE.match(b["text"]) for b in column) else column


def _wraps_onto(line, follower, margin, size, pitch=None):
    """True when ``follower`` is the next line of a double-spaced caption.

    Double-spaced manuscripts (most Word-made SI) come out with every line in
    a block of its own, further apart than the lines of a set caption. The
    prose below is spaced the same way, so the gap alone cannot tell the two
    apart; a line that stops short of ``margin`` although the follower's first
    word would have fitted is the caption's last.
    """
    rect, below = line["ink"], follower["ink"]
    if max(rect.height, below.height) > 1.6 * size or below.y0 - rect.y1 > 1.3 * size:
        return False
    if pitch is not None and abs((below.y0 - rect.y0) - pitch) > 0.25 * size:
        return False
    text = follower["text"].strip()
    first_word = below.width * len(text.split()[0]) / len(text)
    return rect.x1 + first_word > margin


def _find_captions(page_num, blocks, body_size=None):
    """The caption blocks among a page's text blocks, ``[{num, page, rect, text}]``.

    A caption that runs on into further blocks (same column, same font size,
    no gap) is joined back together, as is a double-spaced one whose lines
    are blocks of their own (:func:`_wraps_onto`). So is one that continues in the next
    column, when captions are set in a font size other than ``body_size``;
    otherwise prose that happens to be level with the caption looks the same.
    """
    captions = []
    for i, block in enumerate(blocks):
        match = _CAPTION_START_RE.match(block["text"])
        if not match:
            continue
        rect, text = fitz.Rect(block["rect"]), block["text"]
        last, pitch = block, None
        margin = max(b["rect"].x1 for b in blocks if _h_overlap(rect, b["rect"], 0.5))
        for follower in blocks[i + 1:]:
            gap = follower["rect"].y0 - rect.y1
            # Body text set in the caption's font: a finished sentence
            # followed by a new paragraph.
            starts_paragraph = (re.search(r"[.!?]\s*$", text)
                                and re.match(r"(?:\d+(?:\.\d+)*\.?\s+)?[A-Z]", follower["text"])
                                and len(follower["text"]) >= _BODY_TEXT_CHARS)
            close = -1.0 <= gap <= max(3.0, 0.8 * block["size"])
            wide = gap > 0 and not close and _wraps_onto(last, follower, margin, block["size"], pitch)
            if (starts_paragraph or follower.get("below_caption") or _FLOAT_LABEL_RE.match(follower["text"])
                    or not (close or wide)
                    or not _h_overlap(rect, follower["rect"], 0.5)
                    or abs(follower["size"] - block["size"]) > 0.6):
                break
            if wide:
                pitch = follower["ink"].y0 - last["ink"].y0
            last = follower
            rect |= follower["rect"]
            text += "\n" + follower["text"]
        if body_size is not None and abs(block["size"] - body_size) > 0.6:
            for follower in _next_column(rect, block["size"], blocks):
                rect |= follower["rect"]
                text += "\n" + follower["text"]
        caption_text = re.sub(r"\s+", " ", text[match.end():]).strip(" .:|")
        number = re.sub(r"\s+", "", match.group(1)).upper()
        captions.append({"num": number if number.startswith("S") else int(number), "page": page_num,
                         "original_label": block["text"][:match.end()].strip(" .:|"),
                         "rect": rect, "text": caption_text, "size": block["size"],
                         "last_x1": last["ink"].x1,
                         "ended": bool(re.search(r"[.!?)]\s*$", text)) or not caption_text})
    return captions


def _repeated_texts(pages):
    """Running headers and footers: the texts printed on three or more pages."""
    counts = {}
    for blocks in pages:
        for text in {re.sub(r"\d+", "#", b["text"].strip()) for b in blocks if len(b["text"].strip()) >= 8}:
            counts[text] = counts.get(text, 0) + 1
    return {text for text, n in counts.items() if n >= 3}


def _continue_on_next_page(caption, blocks, next_blocks, page_rect, running=frozenset()):
    """The rest of a caption cut off by the end of its page, or ``""``.

    The caption must be the last text in its column, break off in the middle
    of a sentence at the end of a full line, and the next page must open with
    text of the same size and position. Body text rarely passes: under a
    full-width caption it is a column, and it seldom starts mid-sentence
    where a caption stopped mid-sentence.
    """
    rect, size = caption["rect"], caption["size"]
    top, bottom = 0.08 * page_rect.height, 0.92 * page_rect.height
    if caption["ended"]:
        return ""
    blocks, next_blocks = ([b for b in page if re.sub(r"\d+", "#", b["text"].strip()) not in running]
                           for page in (blocks, next_blocks))
    margin = max([rect.x1] + [b["rect"].x1 for b in blocks if _h_overlap(rect, b["rect"], 0.5)])
    if (rect.width < 0.5 * page_rect.width or caption["last_x1"] < margin - 2 * size
            or any(b["rect"].y0 > rect.y1 - 1 and b["rect"].y0 < bottom and _h_overlap(rect, b["rect"], 0.1)
                   for b in blocks)):
        return ""
    # A header is a line of its own above the text, with a number or a title.
    body = sorted((b for b in next_blocks if not (b["rect"].y1 < top and len(b["text"].strip()) < 100)),
                  key=lambda b: (round(b["rect"].y0), b["rect"].x0))
    parts, last = [], None
    for block in body:
        r = block["rect"]
        if last is None:
            fits = (r.y0 < 0.15 * page_rect.height and abs(r.x0 - rect.x0) <= 2 * size
                    and (r.width >= 0.9 * rect.width or (r.height < 2 * size and block["text"].strip()[:1].islower())))
        else:
            fits = -1.0 <= r.y0 - last.y1 <= max(3.0, 0.8 * size) and not re.search(r"[.!?]\s*$", parts[-1])
        if not fits or abs(block["size"] - size) > 0.6 or _FLOAT_LABEL_RE.match(block["text"]):
            break
        parts.append(block["text"])
        last = r
    return re.sub(r"\s+", " ", " ".join(parts)).strip(" .:|")


def _page_graphics(page):
    """Rectangles of the images and vector drawings on ``page``."""
    graphics = []
    for info in page.get_image_info(xrefs=True):
        rect = fitz.Rect(info["bbox"]) & page.rect
        if rect.width >= _MIN_IMAGE_PT[0] and rect.height >= _MIN_IMAGE_PT[1]:
            graphics.append({"rect": rect, "px_per_pt": info["width"] / rect.width})
    try:
        # Plots can hold tens of thousands of paths; their clusters are what
        # matter, and there are only a handful per page.
        clusters = page.cluster_drawings()
    except Exception:          # malformed content streams
        clusters = []
    for rect in clusters:
        rect = fitz.Rect(rect) & page.rect
        if rect.width < _MIN_GRAPHIC_PT and rect.height < _MIN_GRAPHIC_PT:
            continue
        if rect.height < _MIN_GRAPHIC_PT and rect.width > 0.6 * page.rect.width:
            continue           # header/footer rule across the page
        graphics.append({"rect": rect, "px_per_pt": 0.0})
    return graphics


def _gap(a, b):
    """Empty space between two rectangles along the wider axis (0 if they touch)."""
    return max(0.0, b.x0 - a.x1, a.x0 - b.x1, b.y0 - a.y1, a.y0 - b.y1)


def _figure_region(caption, graphics, text_blocks, other_captions, page_rect):
    """The page region of the figure ``caption`` describes, and a render dpi.

    The figure is the graphics clustered against the caption: above it,
    else below it, else beside it (Springer sets captions in the margin
    next to the figure). A graphic's bounding box may overlap the caption
    block a little. Clustering stops at prose or at another caption, so two
    figures sharing a page stay apart. Returns ``(None, None)`` when nothing
    figure-sized touches the caption.
    """
    cap = caption["rect"]
    barriers = [b["rect"] for b in text_blocks
                if len(b["text"]) >= _BODY_TEXT_CHARS and not b["rect"].intersects(cap)]
    barriers += [c["rect"] for c in other_captions]
    # A side caption's figure ends where the next caption in its column starts.
    next_below = min((c["rect"].y0 for c in other_captions
                      if c["rect"].y0 > cap.y0 and _h_overlap(c["rect"], cap)), default=float("inf"))

    def separated(r, region):
        """True when prose or another caption lies in the gap between the two."""
        if r.y1 <= region.y0 or r.y0 >= region.y1:
            x0, x1 = max(r.x0, region.x0), min(r.x1, region.x1)
            if x0 >= x1:
                x0, x1 = min(r.x0, region.x0), max(r.x1, region.x1)
            y0, y1 = (r.y1, region.y0) if r.y1 <= region.y0 else (region.y1, r.y0)
        elif r.x1 <= region.x0 or r.x0 >= region.x1:
            y0, y1 = max(r.y0, region.y0), min(r.y1, region.y1)
            x0, x1 = (r.x1, region.x0) if r.x1 <= region.x0 else (region.x1, r.x0)
        else:
            return False
        band = fitz.Rect(x0, y0, x1, y1)
        return any(b.intersects(band) for b in barriers)

    def mid_y(r):
        return (r.y0 + r.y1) / 2

    sides = {
        "above": lambda r: _h_overlap(r, cap) and r.y0 < cap.y0 and mid_y(r) < cap.y0,
        "below": lambda r: _h_overlap(r, cap) and r.y1 > cap.y1 and mid_y(r) > cap.y1,
        "left": lambda r: r.x1 <= cap.x0 + 2 and r.y1 > cap.y0 - _STACK_GAP_PT and r.y0 < next_below,
        "right": lambda r: r.x0 >= cap.x1 - 2 and r.y1 > cap.y0 - _STACK_GAP_PT and r.y0 < next_below,
    }
    centre = fitz.Point((cap.x0 + cap.x1) / 2, (cap.y0 + cap.y1) / 2)
    framed = []
    page_area = page_rect.get_area()
    for g in graphics:
        r = g["rect"]
        if not r.contains(centre):
            framed.append(g)
        elif r.get_area() < 0.6 * page_area:
            # A panel drawn behind both figure and caption (Frontiers), or a
            # caption printed over the image's edge: keep the figure-sized
            # part on either side of the caption.
            for part in (fitz.Rect(r.x0, r.y0, r.x1, cap.y0), fitz.Rect(r.x0, cap.y1, r.x1, r.y1)):
                if part.height >= _MIN_FIGURE_PT:
                    framed.append({**g, "rect": part})
        # else: a page frame, not part of any one figure

    def clear_between(r):
        """True when no real text (a watermark is fine) lies between ``r`` and the caption."""
        y0, y1 = (r.y1, cap.y0) if r.y1 <= cap.y0 else (cap.y1, r.y0)
        band = fitz.Rect(max(r.x0, cap.x0), y0, min(r.x1, cap.x1), y1)
        return not any(len(b["text"].strip()) >= 40 and b["rect"].intersects(band)
                       for b in text_blocks)

    for side, on_side in sides.items():
        pool = [g for g in framed if on_side(g["rect"])]
        members, region = [], None
        grew = True
        while grew:
            grew = False
            for g in pool:
                if g in members:
                    continue
                anchor = region if region is not None else cap
                # A caption in the page margin can sit well away from its
                # figure; a narrow caption is what marks that layout.
                limit = _STACK_GAP_PT
                if region is None and side in ("left", "right") and cap.width < 0.3 * page_rect.width:
                    limit = page_rect.width
                elif region is None and side in ("above", "below") and clear_between(g["rect"]):
                    limit = page_rect.height / 3
                if _gap(g["rect"], anchor) <= limit and not separated(g["rect"], anchor):
                    members.append(g)
                    region = fitz.Rect(g["rect"]) if region is None else region | g["rect"]
                    grew = True
        # A section rule stacked against the figure is not part of it.
        solid = [g for g in members if g["rect"].height >= _MIN_GRAPHIC_PT]
        if solid:
            top = min(g["rect"].y0 for g in solid)
            bottom = max(g["rect"].y1 for g in solid)
            members = [g for g in members if g in solid or top <= g["rect"].y0 <= bottom]
        if not members:
            continue
        region = fitz.Rect(members[0]["rect"])
        for g in members[1:]:
            region |= g["rect"]
        if region.width < _MIN_FIGURE_PT or region.height < _MIN_FIGURE_PT:
            continue           # a rule, a logo strip or a footer, not a figure
        # Axis labels and legends set as text sit on or just outside the
        # graphics' bounding box.
        for block in text_blocks:
            r = block["rect"]
            if (len(block["text"]) < _BODY_TEXT_CHARS and not r.intersects(cap)
                    and r.intersects(region + (-8, -8, 8, 8))):
                region |= r
        if side == "above":
            region.y1 = min(region.y1, cap.y0)
        elif side == "below":
            region.y0 = max(region.y0, cap.y1)
        elif side == "right":
            region.x0 = max(region.x0, cap.x1)
        else:
            region.x1 = min(region.x1, cap.x0)
        dpi = max((g["px_per_pt"] * 72 for g in members), default=0.0)
        return region, int(min(600, max(200, dpi or 300)))
    return None, None


def _figure_sort_key(number):
    text = str(number)
    return (text.startswith("S"), int(re.search(r"\d+", text).group()))


def locate_figures(pdf_path: str | Path) -> list[dict]:
    """Captions of ``pdf_path`` with the page region of each figure.

    Returns ``[{num, page, rect, text, region, dpi}]`` sorted by figure
    number, one entry per number; ``region`` is ``None`` when no graphics
    were found next to the caption.
    """
    doc = fitz.open(str(pdf_path))
    try:
        repair_molar_glyphs(doc)
        char_maps = pymupdf_char_maps(doc)
        located = {}
        pages = _drop_watermarks([_page_text_blocks(page, char_maps) for page in doc])
        body_size = _body_font_size(pages)
        running = _repeated_texts(pages)
        for page_num, page in enumerate(doc):
            text_blocks = pages[page_num]
            page_captions = _find_captions(page_num, text_blocks, body_size)
            if not page_captions:
                continue
            graphics = _page_graphics(page)
            for caption in page_captions:
                others = [c for c in page_captions if c is not caption]
                region, dpi = _figure_region(caption, graphics, text_blocks, others, page.rect)
                if region is not None and page_num + 1 < len(pages):
                    rest = _continue_on_next_page(caption, text_blocks, pages[page_num + 1], page.rect, running)
                    if rest:
                        caption = {**caption, "text": f"{caption['text']} {rest}"}
                entry = {**caption, "region": region, "dpi": dpi}
                previous = located.get(caption["num"])
                # The same number can head more than one block (a caption
                # and an in-text reference that happens to look like one);
                # keep the one with a figure next to it, else the first.
                if previous is None or (previous["region"] is None and region is not None):
                    located[caption["num"]] = entry
        return [located[num] for num in sorted(located, key=_figure_sort_key)]
    finally:
        doc.close()


def extract_figures_from_pdf(pdf_path: str | Path, output_dir: str | Path) -> list[Path]:
    """
    Save each captioned figure of a PDF as ``Figure<N>.png``.

    ``N`` is the number in the figure's own caption, and the image is the
    page region holding the graphics next to that caption, rendered at the
    resolution of the embedded images (so multi-part figures, vector plots
    and text overlays come out whole). Images with no caption -- journal
    logos, badges, graphical abstracts -- are never saved, on any page.

    When the PDF yields no captions at all, embedded images are saved in
    page order instead (:func:`_extract_uncaptioned_images`).

    Parameters
    ----------
    pdf_path : str or Path
        Path to the source PDF.
    output_dir : str or Path
        Directory where extracted images are saved.

    Returns
    -------
    list[Path]
        Paths to the extracted PNG images.
    """
    pdf_path = Path(pdf_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    figures = locate_figures(pdf_path)
    if not figures:
        return _extract_uncaptioned_images(pdf_path, output_dir)

    extracted = []
    doc = fitz.open(str(pdf_path))
    try:
        for figure in figures:
            if figure["region"] is None:
                logger.warning("Figure %s: caption found on page %d but no graphics next to it.",
                               figure["num"], figure["page"] + 1)
                continue
            out_path = output_dir / f"Figure{figure['num']}.png"
            pixmap = doc[figure["page"]].get_pixmap(clip=figure["region"], dpi=figure["dpi"],
                                                    alpha=False)
            pixmap.save(str(out_path))
            extracted.append(out_path)
            logger.info("Extracted figure -> %s (%dx%d px, page %d, %d dpi)",
                        out_path.name, pixmap.width, pixmap.height,
                        figure["page"] + 1, figure["dpi"])
    finally:
        doc.close()

    logger.info("Extracted %d figure(s) from %s", len(extracted), pdf_path)
    return extracted


def _extract_uncaptioned_images(pdf_path: Path, output_dir: Path) -> list[Path]:
    """Fallback for PDFs without detectable captions: embedded images in order.

    With no caption to anchor on, the title page is skipped and small,
    extreme-aspect or few-colour images (logos, rules, icons) are rejected.
    """
    extracted = []
    seen_xrefs = set()
    doc = fitz.open(str(pdf_path))
    try:
        for page_num in range(1, len(doc)):
            for img_info in doc[page_num].get_images(full=True):
                xref = img_info[0]
                if xref in seen_xrefs:
                    continue
                seen_xrefs.add(xref)
                try:
                    base_image = doc.extract_image(xref)
                    if not base_image or len(base_image["image"]) < 5000:
                        continue
                    img = Image.open(io.BytesIO(base_image["image"]))
                    width, height = img.size
                    if width < 200 or height < 200 or not 0.2 <= width / height <= 5.0:
                        continue
                    try:
                        colors = img.convert("RGB").resize((64, 64)).getcolors(maxcolors=256)
                        if colors is not None and len(colors) <= 16:
                            continue
                    except Exception:
                        pass
                except Exception as e:
                    logger.warning("Failed to extract image xref=%d from page %d: %s",
                                   xref, page_num + 1, e)
                    continue
                out_path = output_dir / f"Figure{len(extracted) + 1}.png"
                img.convert("RGBA").save(out_path, "PNG")
                extracted.append(out_path)
                logger.info("Extracted fallback figure -> %s (%dx%d, page %d)",
                            out_path.name, width, height, page_num + 1)
    finally:
        doc.close()
    return extracted


def extract_captions_from_pdf(pdf_path: str | Path) -> list[dict]:
    """
    Extract figure captions from a PDF.

    Captions are read from their own text blocks (see :func:`locate_figures`),
    which keeps panel labels such as "(a)" that plain text extraction can
    drop when a caption shares lines with a figure. Falls back to regex
    matching over the plain text when no caption block is found.

    Returns
    -------
    list[dict]
        List of ``{'label': 'Figure 1', 'caption': '...'}`` dicts.
    """
    try:
        figures = locate_figures(pdf_path)
    except Exception as e:
        logger.warning("Caption block detection failed for %s: %s", pdf_path, e)
        figures = []
    if figures:
        captions = [{"label": f"Figure {f['num']}", "caption": f["text"][:2000], "original_label": f.get("original_label"), "page": f["page"] + 1} for f in figures]
        logger.info("Extracted %d caption(s) from %s", len(captions), pdf_path)
        return captions
    return _captions_from_plain_text(pdf_path)


def _captions_from_plain_text(pdf_path: str | Path) -> list[dict]:
    """Regex caption extraction over the whole text (pdfminer)."""
    install_pdfminer_hook()
    text = clean_pdf_text(parse_ignoring_bad_info(
        lambda data: extract_text(io.BytesIO(data)), Path(pdf_path).read_bytes()))

    # Pattern: "Figure N" or "Fig. N" followed by caption text until the next
    # figure label, a double newline, or end of text.
    # We include F\s*I\s*G\s*U\s*R\s*E to catch spaced-out text in some Wiley PDFs.
    pattern = re.compile(
        r'^\s*((?:Supplementary\s+)?(?:F\s*I\s*G\s*U\s*R\s*E|Figure|Fig\.?)\s*([Ss]?\s*\d+))[.:\s]+'      # label + number at start of line
        r'(.*?)'                                       # caption text (lazy)
        r'(?=\n\s*(?:Supplementary\s+)?(?:F\s*I\s*G\s*U\s*R\s*E|Figure|Fig\.?)\s*[Ss]?\s*\d+[.:\s]|\n\n|\Z)',  # lookahead: next figure or end
        re.IGNORECASE | re.DOTALL | re.MULTILINE,
    )

    captions_dict = {}
    for match in pattern.finditer(text):
        label = match.group(1).strip()
        fig_num = re.sub(r"\s+", "", match.group(2)).upper()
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
                captions_dict[fig_num] = {'label': f'Figure {fig_num}', 'caption': caption_text, 'is_lower': is_lower, 'original_label': label}
            elif curr_is_lower == is_lower:
                if len(caption_text) > len(captions_dict[fig_num]['caption']):
                    captions_dict[fig_num] = {'label': f'Figure {fig_num}', 'caption': caption_text, 'is_lower': is_lower, 'original_label': label}
        else:
            captions_dict[fig_num] = {'label': f'Figure {fig_num}', 'caption': caption_text, 'is_lower': is_lower, 'original_label': label}

    # Sort numerically by figure number
    captions = [{'label': v['label'], 'caption': v['caption'], 'original_label': v['original_label']} for k, v in sorted(captions_dict.items(), key=lambda item: _figure_sort_key(item[0]))]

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
        fig_num = re.search(r'[Ss]?\d+', cap['label'])
        locator = f"fig{fig_num.group()}" if fig_num else cap['label']

        figures.append({
            'label': cap['label'],
            'locator': locator,
            'caption': cap['caption'],
            'mimetype': ['image/png'],
            'quality': 'standard',
        })

    return figures
