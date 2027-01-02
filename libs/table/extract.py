"""Find the tables in a paper and hand them over in one shape.

Three sources, two very different situations:

* **Elsevier XML** (``ce:table`` with a CALS ``tgroup``) and **JATS XML**
  (``table-wrap``) carry the table as markup. The cells are exact — there is
  nothing to recognise — so they are parsed deterministically into a row
  matrix here and read by a text model later.
* **PDF** (Wiley, OpenAlex, ``--pdf``) carries no table structure at all.
  PyMuPDF's ``find_tables`` is not usable on journal layouts: on a real
  two-column article it returns either three fragments of one table with the
  cells merged, or sixty-row "tables" that are just page text. What *is*
  reliable is the caption anchor — a ``Table 3.`` label block — followed by
  the shape of what comes after it. Table content is made of *short* blocks
  (a row is one or two lines, a wrapped cell is a fragment, a header cell
  may be a single word) sitting in the *same column* as the label; body
  prose is a tall multi-line block. Width says nothing: a table typeset
  inside one column of a two-column journal is exactly as wide as the prose
  beside it. The region is walked on height and column, then rendered to a
  PNG for a vision model, which also sees the superscript reference markers
  that the text layer fuses into the numbers ("78²¹" arrives as "7821").

Every source produces a :class:`TableSource`. Whether it carries ``rows`` or
an ``image_path`` is what decides which miner reads it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# I to XXXIX, in capitals: ECS, APS and IEEE journals number their tables so.
# The lookbehind rejects the empty match the optional parts would allow.
_ROMAN = r"X{0,3}(?:IX|IV|V?I{0,3})(?<=[IVX])"
# "TABLE 3", "Table 3.", "Table 3 |", "TABLE  3", "Table II." — the start of a
# label block. Group 3 is the separator after the number, group 4 the caption text.
TABLE_LABEL_RE = re.compile(
    r"^\s*(?i:Supplementary\s+)?(TABLE|Table|table)\s*([Ss]?\d+[A-Za-z]?|" + _ROMAN + r")\b\s*([.:|]?)\s*(.*)",
    re.DOTALL)
_OTHER_LABEL_RE = re.compile(r"^\s*(?:Supplementary\s+)?(FIGURE|Figure|fig\.|Fig\.|SCHEME|Scheme)\s*[Ss]?\d", re.IGNORECASE)
# A line of a table of contents, which names tables without being one:
# "Table S1-3 (page 52-59)", "Table S2 ........ 58". Matched after the number.
_CONTENTS_LINE_RE = re.compile(
    r"^(?:[-−–—]\s*[Ss]?\d+)?\s*(?:\(?\s*(?:pages?|pp?\.)\s*[Ss]?\d|\.{4,}|…{2,})")
# A numbered section heading: "3.3. Modification of Local Structures ...".
# Number and title share a line; "14 \nEthyl acetate" is a table row whose
# ID cell and name cell the text layer put in one block.
_HEADING_RE = re.compile(r"^[ \t]*\d+(?:\.\d+)*\.?[ \t]+[A-Z][A-Za-z]")
# A footnote under a table: "Note: ...", "aAt 1028 hPa.", "*Measured at ...".
# The marker is one lower-case letter or symbol glued to a capital or digit;
# a row that merely starts with two capitals ("PEO/LiTFSI") is not one.
_FOOTNOTE_RE = re.compile(r"^\s*(?:Note[s]?\s*:|Abbreviations?\s*:|[a-z*†‡§¶][A-Z0-9])")


def _is_footnote(text: str) -> bool:
    """A short note under a table — not a row whose name starts in lower case.

    "tFEP 1.00 2.96 2.96" opens like "aAt 1028 hPa." but is a row of numbers.
    """
    if not _FOOTNOTE_RE.match(text) or len(text) >= 400:
        return False
    cells = [c.strip() for c in text.split() if c.strip()]
    if len(cells) < 2:
        return False                 # one token: a SMILES ("c1coc(=O)o1") or a unit
    numeric = sum(1 for c in cells if _NUMERIC_CELL_RE.match(c))
    return numeric * 2 < len(cells) - 1

# Vertical layout thresholds, in points. A row is one or two lines of 7-9 pt
# type, but a group of sub-rows under one spanning cell ("PEO/LLZO" heading
# 0/20/50/80 wt%) arrives as a single block of four or five lines, and a
# 4-line block is also what a short paragraph looks like. So height only
# rejects what could never be a table (a full paragraph); anything under the
# ceiling is judged by ``_looks_like_prose`` instead.
_MAX_ROW_BLOCK_HEIGHT = 60.0
# Rows sit ~12 pt apart and a caption ~14 pt above its header; prose after a
# table starts after a larger gap.
_MAX_ROW_GAP = 30.0
# Two cells of one row are at least this far apart; words of a sentence are not.
_CELL_GAP = 6.0
# A double-spaced document (an SI written in Word) gives every caption line
# its own block, ~6-8 pt below the last, and leaves a wider gap (~25-40 pt)
# between the caption's last line and the column header.
_CAPTION_LINE_GAP = 10.0
_CAPTION_LINE_HEIGHT = 24.0
_MAX_CAPTION_GAP = 60.0
_SENTENCE_END_RE = re.compile(r"[.:;]\s*$")


@dataclass
class TableSource:
    """One table located in a paper, before anything has been mined from it."""

    number: str
    label: str
    caption: str = ""
    footnotes: str = ""
    rows: list[list[str]] | None = None
    image_path: Path | None = None
    page: int | None = None
    kind: str = "xml"                       # "xml" | "pdf"
    warnings: list[str] = field(default_factory=list)
    # A PDF table that runs on over following pages: one image per extra
    # page, each with the first page's caption and column header stitched
    # on top so it can be read on its own. ``pages`` lists every page.
    continuation_images: list[Path] = field(default_factory=list)
    pages: list[int] = field(default_factory=list)

    @property
    def images(self) -> list[Path]:
        """Every image of the table in page order (first page, then continuations)."""
        return ([self.image_path] if self.image_path else []) + list(self.continuation_images)

    def as_text(self, max_rows: int = 200) -> str:
        """The row matrix as a pipe table, for a text prompt. Empty for PDFs."""
        if not self.rows:
            return ""
        width = max(len(row) for row in self.rows)
        lines = []
        for row in self.rows[:max_rows]:
            padded = list(row) + [""] * (width - len(row))
            lines.append(" | ".join(cell.replace("|", "/") for cell in padded))
        if len(self.rows) > max_rows:
            lines.append(f"... ({len(self.rows) - max_rows} further rows omitted)")
        return "\n".join(lines)

    def provenance(self) -> dict:
        provenance = {"kind": "table", "label": self.label, "number": self.number,
                      "caption": self.caption, "footnotes": self.footnotes,
                      "page": self.page, "source_kind": self.kind,
                      "image": self.image_path.name if self.image_path else None}
        if self.continuation_images:
            provenance["pages"] = list(self.pages)
            provenance["images"] = [path.name for path in self.images]
        return provenance


# ── XML: Elsevier (CALS) and JATS ─────────────────────────────────────────

def _text(node) -> str:
    if node is None:
        return ""
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()


def _int_attr(node, *names, default=0) -> int:
    for name in names:
        raw = node.get(name)
        if raw is None:
            continue
        try:
            return int(str(raw).strip())
        except ValueError:
            continue
    return default


def _grid_from_rows(row_nodes, cell_names, colspan_of, rowspan_of) -> list[list[str]]:
    """Expand a list of row elements into a rectangular matrix.

    Merged cells are filled forward: a cell spanning three columns becomes
    three identical cells, and one spanning two rows is repeated on the row
    below. Table 4 of a typical review leans on this — one ``PEO/LLZO`` entry
    heads four filler-content rows, and without the fill those rows lose the
    material they belong to.
    """
    grid: list[list[str]] = []
    # column -> [rows still to fill, text]. Entries are created while a row is
    # being laid out and only start being consumed on the row *after* it.
    pending: dict[int, list] = {}

    for row_node in row_nodes:
        row: list[str] = []
        column = 0
        opened: set[int] = set()

        def put(index: int, value: str) -> None:
            while len(row) <= index:
                row.append("")
            row[index] = value

        def take_pending(index: int) -> bool:
            """Fill ``index`` from a span opened on an earlier row, if any."""
            entry = pending.get(index)
            if entry is None:
                return False
            put(index, entry[1])
            return True

        for cell in row_node.find_all(cell_names, recursive=False):
            while take_pending(column):
                column += 1
            text = _text(cell)
            extra_rows = max(0, rowspan_of(cell))
            for _ in range(max(1, colspan_of(cell))):
                put(column, text)
                if extra_rows:
                    pending[column] = [extra_rows, text]
                    opened.add(column)
                column += 1

        # Spans that reach past the row's last real cell.
        while take_pending(column):
            column += 1

        for index in list(pending):
            if index in opened:
                continue                      # opened on this row; starts next row
            pending[index][0] -= 1
            if pending[index][0] <= 0:
                del pending[index]

        grid.append(row)

    width = max((len(row) for row in grid), default=0)
    return [row + [""] * (width - len(row)) for row in grid]


def tables_from_elsevier_xml(path) -> list[TableSource]:
    """``ce:table`` elements of an Elsevier full-text XML."""
    with open(path, encoding="utf-8", errors="replace") as f:
        soup = BeautifulSoup(f, "lxml")

    def colspan(cell):
        # CALS spans columns by naming the first and last colspec. Without the
        # colspec list the width is unknowable, so a span counts as one cell.
        namest, nameend = cell.get("namest"), cell.get("nameend")
        if not namest or not nameend:
            return 1
        digits = re.findall(r"\d+", f"{namest}|{nameend}")
        if len(digits) == 2:
            return max(1, int(digits[1]) - int(digits[0]) + 1)
        return 1

    tables = []
    for node in soup.find_all("ce:table"):
        label = _text(node.find("ce:label")) or "Table"
        caption = _text(node.find("ce:caption"))
        footnotes = " ".join(
            _text(fn) for fn in node.find_all(["ce:table-footnote", "ce:legend", "ce:footnote"])
        ).strip()
        rows = _grid_from_rows(
            node.find_all("row"), ["entry"], colspan,
            lambda cell: _int_attr(cell, "morerows"),
        )
        if not rows:
            continue
        tables.append(TableSource(
            number=_number_from_label(label), label=label, caption=caption,
            footnotes=footnotes, rows=rows, kind="xml",
        ))
    return tables


def tables_from_jats_xml(path) -> list[TableSource]:
    """``table-wrap`` elements of a JATS (Springer Nature and friends) XML."""
    with open(path, encoding="utf-8", errors="replace") as f:
        soup = BeautifulSoup(f, "lxml")

    tables = []
    for node in soup.find_all("table-wrap"):
        label = _text(node.find("label")) or "Table"
        caption = _text(node.find("caption"))
        footnotes = _text(node.find("table-wrap-foot"))
        row_nodes = []
        for section in node.find_all(["thead", "tbody", "tfoot"]):
            row_nodes.extend(section.find_all("tr", recursive=False))
        if not row_nodes:
            row_nodes = node.find_all("tr")
        rows = _grid_from_rows(
            row_nodes, ["th", "td"],
            lambda cell: _int_attr(cell, "colspan", default=1),
            lambda cell: _int_attr(cell, "rowspan", default=1) - 1,
        )
        if not rows:
            continue
        tables.append(TableSource(
            number=_number_from_label(label), label=label, caption=caption,
            footnotes=footnotes, rows=rows, kind="xml",
        ))
    return tables


def _number_from_label(label: str) -> str:
    match = re.search(r"([Ss]?\d+[A-Za-z]?)", label or "")
    if match:
        return match.group(1)
    match = TABLE_LABEL_RE.match(label or "")          # "Table IV"
    return match.group(2) if match else (label or "?").strip()


# ── PDF: locate the table region and render it ────────────────────────────

def tables_from_pdf(pdf_path, output_dir, dpi: int = 200,
                    min_region_height: float = 40.0) -> list[TableSource]:
    """Locate each ``Table n`` region in a PDF and render it to a PNG.

    A label block counts as a caption when the text after the number is
    punctuation, a capitalised word, or nothing — "Table 1 provides an
    overview ..." in running prose starts with a lower-case verb and is
    rejected. From the caption the region is walked downwards through the
    blocks that share its column and are short enough to be rows, header
    cells, wrapped cell fragments or footnotes, and stops at the first tall
    prose block, the next figure/table label or section heading, or a gap
    wider than a row. A table that turns out to span both columns widens the
    walk as soon as one of its full-width rows is accepted, so side-by-side
    single-column tables stay apart and a full-width table is taken whole.

    A table that fills its page and whose rows run on over the next pages
    (no new caption, the same columns) is followed there: each further page
    is rendered with the first page's caption and column header stitched on
    top, and listed in ``continuation_images`` / ``pages``.
    """
    try:
        import pymupdf
    except ImportError:  # pragma: no cover - pymupdf is a hard dependency
        try:
            import fitz as pymupdf
        except ImportError:
            logger.error("PyMuPDF is not installed; PDF tables cannot be extracted.")
            return []

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    tables: list[TableSource] = []
    seen: set[str] = set()

    from libs.reader.pdf_glyphs import repair_molar_glyphs
    with pymupdf.open(str(pdf_path)) as doc:
        repair_molar_glyphs(doc)
        layouts: dict[int, tuple] = {}
        running = _running_texts(doc)

        def layout(page_index: int):
            if page_index not in layouts:
                layouts[page_index] = _page_layout(doc[page_index], running)
            return layouts[page_index]

        for page_index in range(len(doc)):
            page = doc[page_index]
            blocks, columns = layout(page_index)
            if not blocks:
                continue

            for index, block in enumerate(blocks):
                match = _caption_match(block[4])
                if not match:
                    continue
                number = match.group(2)
                continued = _CONTINUED_RE.match(match.group(4))
                if number in seen and not continued:
                    continue

                accepted, column = _walk_region(blocks, index, columns)
                if len(accepted) < 2:
                    continue                       # a caption with nothing under it
                top = block[1] - 4
                bottom = max(blocks[j][3] for j in accepted) + 4
                if bottom - top < min_region_height:
                    continue
                # "Table 1. Continued." repeats the column header, so its region
                # is one more page of the table already found, as it stands.
                head = next((t for t in tables if t.number == number), None) if continued else None
                if number in seen and head is None:
                    continue
                seen.add(number)

                caption_lines = _caption_lines(blocks, index)
                caption = re.sub(r"\s+", " ", " ".join(
                    [match.group(4), *(blocks[j][4] for j in caption_lines)])).strip()
                footnotes = " ".join(
                    re.sub(r"\s+", " ", blocks[j][4]).strip()
                    for j in accepted[1:]
                    if j not in caption_lines and _is_footnote(blocks[j][4])
                ).strip()

                left = min(blocks[j][0] for j in accepted) - 6
                right = max(blocks[j][2] for j in accepted) + 6
                rect = pymupdf.Rect(max(0, left), max(0, top),
                                    min(page.rect.width, right),
                                    min(page.rect.height, bottom))
                image_path = output_dir / f"Table{number}_p{page_index + 1}.png"
                try:
                    page.get_pixmap(clip=rect, dpi=dpi).save(str(image_path))
                except Exception as e:
                    logger.warning("Could not render table region on page %d: %s",
                                   page_index + 1, e)
                    continue
                if head is not None:
                    head.pages = [*(head.pages or [head.page]), page_index + 1]
                    head.continuation_images.append(image_path)
                    head.footnotes = " ".join(p for p in (head.footnotes, footnotes) if p)
                    head.warnings = [w for w in head.warnings if w != _CUT_OFF_WARNING]
                    logger.info("%s continues on page %d.", head.label, page_index + 1)
                    continue

                # Rows that run on over the following pages (no new caption,
                # the same columns) belong to this table: render each such
                # page with this page's caption and header stitched on top.
                region = (left, top, right, bottom)
                header_bottom = _header_bottom(blocks, index, region)
                continuation = _continuation_regions(
                    layout, len(doc), page_index, accepted, region,
                    max_gap=max(_MAX_ROW_GAP, 1.1 * _row_pitch(blocks, accepted)),
                    cells=lambda i, rect: _cells(doc[i], rect),
                    body=(left, header_bottom, right, bottom))
                continuation_images, pages = [], [page_index + 1]
                if continuation:
                    x0 = min([left] + [c[1][0] for c in continuation])
                    x1 = max([right] + [c[1][2] for c in continuation])
                    for next_index, next_region, next_accepted in continuation:
                        stitched = output_dir / f"Table{number}_p{next_index + 1}.png"
                        try:
                            _render_stitched(
                                pymupdf, page, (x0, top, x1, header_bottom),
                                doc[next_index], (x0, next_region[1], x1, next_region[3]),
                                stitched, dpi)
                        except Exception as e:
                            logger.warning("Could not render the continuation of %s on "
                                           "page %d: %s", number, next_index + 1, e)
                            break
                        continuation_images.append(stitched)
                        pages.append(next_index + 1)
                        next_blocks = layout(next_index)[0]
                        more = " ".join(
                            re.sub(r"\s+", " ", next_blocks[j][4]).strip()
                            for j in next_accepted
                            if _is_footnote(next_blocks[j][4])
                        ).strip()
                        footnotes = " ".join(part for part in (footnotes, more) if part)

                warnings = []
                last_page = pages[-1] - 1
                last_bottom = (continuation[len(continuation_images) - 1][1][3]
                               if continuation_images else bottom)
                if (last_bottom >= doc[last_page].rect.height - 40
                        and _continuation_regions(layout, len(doc), last_page,
                                                  None, None, probe=True)):
                    warnings.append(_CUT_OFF_WARNING)
                if continuation_images:
                    logger.info("Table %s continues over pages %s.", number,
                                ", ".join(str(p) for p in pages))
                tables.append(TableSource(
                    number=number, label=("Supplementary " if re.match(r"\s*Supplementary\b", block[4], re.I) else "") + f"Table {number}", caption=caption,
                    footnotes=footnotes, image_path=image_path,
                    page=page_index + 1, kind="pdf", warnings=warnings,
                    continuation_images=continuation_images,
                    pages=pages if continuation_images else [],
                ))

    return sorted(tables, key=lambda t: _sort_key(t.number))


# ── PDF: tables that run on over several pages ────────────────────────────

# The caption a journal prints over the rest of a table: "Table 1. Continued."
_CONTINUED_RE = re.compile(r"^\W*(?:continued|cont(?:\.|['’]d))\W*$", re.I)
_CUT_OFF_WARNING = ("The table region reaches the bottom of the page; it may "
                    "continue onto the next page, which is not captured.")
# The start of a new SI section, which no table row ever is.
_SECTION_START_RE = re.compile(
    r"^\s*(?:Supplementary\s+(?:Notes?|Methods?|Discussions?|References?|Figures?|Tables?)\b"
    r"|(?:References?|Bibliography|Acknowledge?ments?)\s*$"
    r"|Notes?\s+\d)", re.I)
# A running page number ("59") printed in the top or bottom margin. It is not
# table content, and left in it would make every table "continue" to it.
_PAGE_NUMBER_RE = re.compile(r"^\s*(?:(?:Page|p\.)\s*)?\d{1,4}(?:\s*(?:/|of)\s*\d{1,4})?\s*$", re.I)
# A table cell holding a number ("0.48", "-30.25", "--" for not available).
_NUMERIC_CELL_RE = re.compile(r"^[-−–+]?(?:\d+(?:[.,]\d+)?%?|--|—|–)$")
# The same SMILES-or-formula style token that rows of a structure table carry.
_DIGIT_RE = re.compile(r"\d")


def _running_key(block, height: float) -> tuple | None:
    """Identity of a page-edge block across pages, or ``None`` away from the edge.

    Digits are masked because a footer carries its page number ("8 of 22").
    Captions and blocks without words are never running text.
    """
    if not (block[3] < 0.08 * height or block[1] > 0.92 * height):
        return None
    text = re.sub(r"\s+", " ", block[4]).strip()
    if _caption_match(text) or not re.search(r"[A-Za-z]{4}", text):
        return None
    return block[1] > height / 2, re.sub(r"\d+", "#", text)


def _watermark_key(block) -> tuple | None:
    """Identity of a one-line block far taller than a line of text, or ``None``.

    A slanted "Just Accepted" across the page has a box hundreds of points
    high, and so has a "Downloaded from ..." notice printed up the margin.
    """
    text = block[4].strip()
    if "\n" in text or block[3] - block[1] <= _MAX_ROW_BLOCK_HEIGHT or not re.search(r"[A-Za-z]{4}", text):
        return None
    return "watermark", text, *(round(v) for v in block[:4])


def _running_texts(doc) -> set[tuple]:
    """Journal headers and footers: page-edge text printed on three or more pages.

    Watermarks repeated at one place count too (see ``_watermark_key``).

    A footer sits a row gap below a table that fills its page. Taken for a
    row, it makes the table look as if it ran on over the next page.
    """
    counts: dict[tuple, int] = {}
    for page in doc:
        height = page.rect.height
        keys = {key(b) for b in page.get_text("blocks") if b[6] == 0
                for key in (lambda b: _running_key(b, height), _watermark_key)}
        for key in keys - {None}:
            counts[key] = counts.get(key, 0) + 1
    return {key for key, n in counts.items() if n >= 3}


def _page_layout(page, running=frozenset()):
    """The page's text and image blocks in reading order, and its columns.

    Running page numbers in the margins and the ``running`` headers and
    footers (see ``_running_texts``) are dropped: they are never part of a
    table, and they sit right under the last row of a full page.
    """
    height = page.rect.height
    blocks = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
    blocks = [b for b in blocks
              if not (_PAGE_NUMBER_RE.match(b[4]) and (b[1] > 0.85 * height or b[3] < 0.12 * height))
              and _running_key(b, height) not in running and _watermark_key(b) not in running]
    # A searchable caption can sit above a raster-only table. Include
    # image geometry in the same caption-anchored walk; the VLM reads
    # the rendered region, so no OCR text is required here.
    image_rects = {tuple(info["bbox"]) for info in page.get_image_info()}
    for rect in image_rects:
        if rect[2] - rect[0] >= 40 and rect[3] - rect[1] >= 20:
            blocks.append((*rect, "", -1, 1))
    # An eighth field marks the blocks that hold cells side by side.
    rows = _side_by_side_blocks(page)
    blocks = [(*b[:7], b[6] == 0 and b[5] in rows) for b in blocks]
    blocks.sort(key=lambda b: (round(b[1], 1), b[0]))
    columns = _page_columns([b for b in blocks if b[6] == 0], page.rect.width)
    return blocks, columns


def _side_by_side_blocks(page) -> set[int]:
    """Numbers of the text blocks in which cells stand next to each other.

    PyMuPDF often returns a whole table row as one block. When its cells are
    phrases ("Soak Mg electrodes in the solution") the row has as many words
    and as few numbers as a paragraph, but its text lines share one baseline
    with clear gaps between them, which the lines of a paragraph never do.
    """
    lines: dict[tuple[int, int], list[float]] = {}
    for x0, y0, x1, y1, _word, block, line, _n in page.get_text("words"):
        box = lines.setdefault((block, line), [x0, y0, x1, y1])
        box[:] = min(box[0], x0), min(box[1], y0), max(box[2], x1), max(box[3], y1)
    by_block: dict[int, list[list[float]]] = {}
    for (block, _line), box in lines.items():
        by_block.setdefault(block, []).append(box)
    found = set()
    for block, boxes in by_block.items():
        for box in boxes:
            middle = (box[1] + box[3]) / 2
            level = sorted((b for b in boxes if b[1] < middle < b[3]), key=lambda b: b[0])
            gaps = [right[0] - left[2] for left, right in zip(level, level[1:])]
            if sum(gap >= _CELL_GAP for gap in gaps) >= 2:
                found.add(block)
                break
    return found


def _horizontal_overlap(a, b) -> float:
    """Overlap of two x-ranges as a share of the narrower one."""
    overlap = min(a[1], b[1]) - max(a[0], b[0])
    narrower = min(a[1] - a[0], b[1] - b[0])
    return overlap / narrower if narrower > 0 else 0.0


def _continuation_regions(layout, n_pages: int, page_index: int, accepted, region,
                          probe: bool = False, max_pages: int = 40,
                          max_gap: float = _MAX_ROW_GAP, cells=None, body=None):
    """The pages a table runs on to: ``[(page_index, (x0, y0, x1, y1), accepted)]``.

    A page continues the table when the table filled its own page to the end
    (nothing in its columns below it) and the next page *opens* with rows:
    its first block is no caption, figure label, heading or paragraph, and
    the rows it starts with lie in the same horizontal band as the table.
    Each continuation page is tested the same way for the page after it.
    ``max_gap`` is the largest vertical gap allowed between rows there; a
    table with a drawn structure in each row is far looser than a journal
    table, and its first page says how loose (see ``_row_pitch``).

    ``cells(page_index, rect)`` lists the text cells of a page region and
    ``body`` is the region of the table's rows on its first page: a page
    whose cells do not line up with those columns (a reference list, a
    two-column note) is not a continuation, whatever its position.

    With ``probe`` set only the next page is examined, and only for whether
    it opens with something that could be rows — used to decide whether a
    table that reaches the bottom of its last page may still be cut off.
    """
    found = []
    blocks, _ = layout(page_index)
    reference = cells(page_index, body) if cells is not None and body is not None else []
    if not probe:
        x_range = (region[0], region[2])
        taken = set(accepted)
        if any(b[1] > region[3] - 2 and _horizontal_overlap((b[0], b[2]), x_range) > 0.3
               for i, b in enumerate(blocks) if i not in taken):
            return found                       # the table ends on its own page
    for next_index in range(page_index + 1, min(n_pages, page_index + 1 + max_pages)):
        next_blocks, next_columns = layout(next_index)
        if not next_blocks:
            break
        first = next_blocks[0]
        if (_caption_match(first[4]) or _OTHER_LABEL_RE.match(first[4])
                or _HEADING_RE.match(first[4]) or _SECTION_START_RE.match(first[4])
                or (first[6] == 0 and (first[3] - first[1] > _MAX_ROW_BLOCK_HEIGHT
                                       or (_looks_like_prose(first[4]) and not _is_row(first))))):
            break
        if probe:
            return [(next_index, None, None)]
        # Walk the page from the top as if a caption sat just above it, in
        # the table's own horizontal band.
        anchor = (x_range[0], first[1], x_range[1], first[1], "", -2, 0)
        walked, _ = _walk_region([anchor, *next_blocks], 0, next_columns,
                                 span=x_range, max_gap=max_gap)
        rows = [j - 1 for j in walked[1:]]
        if not rows or not any(next_blocks[j][6] == 0 for j in rows):
            break
        y0 = min(next_blocks[j][1] for j in rows) - 4
        y1 = max(next_blocks[j][3] for j in rows) + 4
        x0 = min(next_blocks[j][0] for j in rows) - 6
        x1 = max(next_blocks[j][2] for j in rows) + 6
        # Same columns: the run-on rows sit inside the table's band, and
        # their cells line up with the columns of the rows on the first page.
        if _horizontal_overlap((x0, x1), x_range) < 0.8:
            break
        if reference and not _same_columns(reference, cells(next_index, (x0, y0, x1, y1))):
            break
        found.append((next_index, (x0, y0, x1, y1), rows))
        # Does the table run on once more? Only if it fills this page too.
        if any(b[1] > y1 - 2 and _horizontal_overlap((b[0], b[2]), x_range) > 0.3
               for i, b in enumerate(next_blocks) if i not in rows):
            break
    return found


def _cells(page, rect) -> list[tuple[float, float, float]]:
    """``(left, centre, right)`` of every text line inside ``rect`` of a page.

    One table cell is one line (or a few stacked lines) of the text layer,
    so the edges of these lines are where the table's columns are.
    """
    lines: dict[tuple[int, int], list[float]] = {}
    for word in page.get_text("words", clip=rect):
        key = (word[5], word[6])
        edges = lines.setdefault(key, [word[0], word[2]])
        edges[0], edges[1] = min(edges[0], word[0]), max(edges[1], word[2])
    return [(x0, (x0 + x1) / 2, x1) for x0, x1 in lines.values()]


def _same_columns(reference, cells, tolerance: float = 12.0, share: float = 0.6) -> bool:
    """Do most ``cells`` start, centre or end where a ``reference`` cell does?

    Cells are left-aligned, centred or right-aligned within their column, so
    a cell is in a known column when any one of its three edges matches.
    """
    if not cells:
        return False
    known = [sorted(cell[k] for cell in reference) for k in range(3)]

    def aligned(cell) -> bool:
        return any(any(abs(cell[k] - x) <= tolerance for x in known[k]) for k in range(3))

    return sum(1 for cell in cells if aligned(cell)) >= share * len(cells)


def _row_pitch(blocks, accepted) -> float:
    """Typical distance between the tops of consecutive rows, in points.

    Measured on the left-most column of the table (row labels / IDs), whose
    cells start one per row. 0 when there are too few rows to tell.
    """
    cells = [blocks[j] for j in accepted[1:] if blocks[j][6] == 0]
    if not cells:
        return 0.0
    left = min(b[0] for b in cells)
    tops = sorted(b[1] for b in cells if b[0] <= left + 15)
    starts = [tops[0]] if tops else []
    for top in tops[1:]:
        if top - starts[-1] > 3:
            starts.append(top)
    gaps = sorted(b - a for a, b in zip(starts, starts[1:]))
    return gaps[len(gaps) // 2] if len(gaps) >= 2 else 0.0


def _header_bottom(blocks, label_index: int, region) -> float:
    """Where the caption and column header of a table end, in points.

    The first *data* line is the first line below the caption in which at
    least half of the cells hold a number, or a structure/formula token
    with digits in it, sitting next to a number; the header ends at the gap
    above that line's row (a row can open with a text line, e.g. the
    compound name over its ID and SMILES). Without a data line the header
    is the caption alone. Every text block inside the rendered ``region``
    counts, not only those the region walk accepted: a header or first row
    can sit partly outside the column the walk started in.
    """
    label = blocks[label_index]
    inside = [j for j, b in enumerate(blocks)
              if j != label_index and b[6] == 0 and b[1] >= label[1]
              and region[0] <= (b[0] + b[2]) / 2 <= region[2] and b[3] <= region[3]]
    lines = []                                   # [y0, y1, [cells]]
    for j in sorted(inside, key=lambda j: blocks[j][1]):
        block = blocks[j]
        cells = [c.strip() for c in block[4].splitlines() if c.strip()]
        for line in lines:
            if block[1] < line[1] - 2 and block[3] > line[0] + 2:   # same visual line
                line[0], line[1] = min(line[0], block[1]), max(line[1], block[3])
                line[2].extend(cells)
                break
        else:
            lines.append([block[1], block[3], cells])
    lines.sort(key=lambda line: line[0])

    def is_data(cells) -> bool:
        if not cells:
            return False
        numeric = sum(1 for c in cells if _NUMERIC_CELL_RE.match(c))
        if numeric and numeric * 2 >= len(cells):
            return True
        # A structure table: "1 | C1COC(=O)O1" — an ID next to a SMILES.
        return bool(numeric) and any(_DIGIT_RE.search(c) and not _NUMERIC_CELL_RE.match(c)
                                     and " " not in c for c in cells)

    previous_bottom = label[3]
    for index, (y0, y1, cells) in enumerate(lines):
        if y0 <= label[3] + 1:
            previous_bottom = max(previous_bottom, y1)   # caption continuation
            continue
        if is_data(cells):
            start = y0
            # Lines touching this one from above belong to the same row.
            for back in range(index - 1, -1, -1):
                if start - lines[back][1] < 4 and lines[back][0] > label[3] + 1:
                    start = lines[back][0]
                else:
                    break
            header = [line for line in lines[:index] if line[1] <= start]
            bottom = max([previous_bottom] + [line[1] for line in header])
            return min(bottom + 3, start - 1) if start - bottom > 4 else bottom + 2
    return previous_bottom + 4


def _render_stitched(pymupdf, head_page, head_rect, body_page, body_rect,
                     path: Path, dpi: int) -> None:
    """Render ``head_rect`` of one page over ``body_rect`` of another, as one PNG.

    A thin grey rule separates the two, so a reader can tell the repeated
    header from the rows of the page being read.
    """
    from PIL import Image

    def render(page, rect):
        clip = pymupdf.Rect(max(0, rect[0]), max(0, rect[1]),
                            min(page.rect.width, rect[2]), min(page.rect.height, rect[3]))
        pixmap = page.get_pixmap(clip=clip, dpi=dpi)
        return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)

    head, body = render(head_page, head_rect), render(body_page, body_rect)
    gap = max(4, dpi // 25)
    width = max(head.width, body.width)
    stitched = Image.new("RGB", (width, head.height + gap + body.height), "white")
    stitched.paste(head, (0, 0))
    rule_y = head.height + gap // 2
    stitched.paste((150, 150, 150), (0, rule_y - 1, width, rule_y + 1))
    stitched.paste(body, (0, head.height + gap))
    stitched.save(str(path))


def _caption_match(text: str):
    """The label match if ``text`` starts a table caption, else ``None``.

    "Table 2. Composite ..." and "TABLE 1 Physicochemical ..." are captions;
    "Table 1 provides an overview ..." is prose that happens to begin a
    block, and is told apart by the lower-case word after the number, unless
    that word is all there is and says "continued". A table-of-contents line
    ("Table S1-3 (page 52-59)") is not a caption either: taken for one, it
    would claim the number and hide the real table further on.
    """
    match = TABLE_LABEL_RE.match(text)
    if not match:
        return None
    separator, rest = match.group(3), match.group(4).lstrip()
    if _CONTENTS_LINE_RE.match(rest):
        return None
    if separator or not rest or _CONTINUED_RE.match(rest):
        return match
    return match if not rest[0].islower() else None


def _sort_key(number: str):
    digits = re.match(r"(\d+)", number)
    if digits:
        return int(digits.group(1)), number
    if re.fullmatch(_ROMAN, number):
        values = [{"I": 1, "V": 5, "X": 10}[c] for c in number]
        return sum(-v if v < after else v for v, after in zip(values, values[1:] + [0])), number
    return 10**6, number


def _page_columns(blocks, page_width: float):
    """``(left, right, column_width)`` x-ranges of the page's two text columns.

    Derived from the body-text blocks (long ones), so a single-column page
    simply yields two halves that a table will be found to span.
    """
    # Long blocks are body text — except the rotated "Downloaded from ..."
    # sidebar some publishers print down the margin, which is taller than it
    # is wide and would drag the right margin (and so the column midpoint)
    # outwards.
    prose = [b for b in blocks
             if len(b[4]) > 120 and (b[2] - b[0]) > (b[3] - b[1])]
    if prose:
        margin_left = min(b[0] for b in prose)
        margin_right = max(b[2] for b in prose)
        widths = sorted(b[2] - b[0] for b in prose)
        column_width = widths[len(widths) // 2]
    else:
        margin_left, margin_right = page_width * 0.08, page_width * 0.92
        column_width = (margin_right - margin_left) / 2
    middle = (margin_left + margin_right) / 2
    return (margin_left, middle), (middle, margin_right), column_width


def _in_column(block, x0: float, x1: float) -> bool:
    """Does the block sit in the column ``[x0, x1]`` (or cover most of it)?"""
    overlap = min(block[2], x1) - max(block[0], x0)
    if overlap <= 0:
        return False
    width = block[2] - block[0]
    return overlap >= 0.4 * width or overlap >= 0.8 * (x1 - x0)


def _looks_like_prose(text: str) -> bool:
    """A number-poor run of many words is a paragraph, not table content.

    Rows, header cells and sub-row groups are short or full of numbers;
    "PEO/LLZO 0 wt% 20 wt% 50 wt% 80 wt%" is nine words, six with digits.
    A paragraph tail of fourteen words with none is prose.
    """
    words = text.split()
    if len(words) < 14:
        return False
    numeric = sum(1 for w in words if any(ch.isdigit() for ch in w))
    return numeric / len(words) < 0.1


def _is_row(block) -> bool:
    """Was the block seen to hold cells side by side (see ``_side_by_side_blocks``)?"""
    return len(block) > 7 and bool(block[7])


def _looks_like_stacked_cells(text: str) -> bool:
    """Several table rows that PyMuPDF merged into one tall block.

    Such a block lists one cell per line, so nearly every line is a few words
    and most carry a number ("0.47", "1.5–4.3", "100 cycles, 85%"). A
    paragraph in a journal column runs 8-11 words a line and is number-poor:
    on the review this was tuned on, no prose block had over 70% short lines,
    while the eight merged rows of its Table 1 (81 pt tall) had 100% short and
    81% numeric lines.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 8:
        return False
    short = sum(len(line.split()) <= 6 for line in lines)
    numeric = sum(any(ch.isdigit() for ch in line) for line in lines)
    return short >= 0.9 * len(lines) and numeric >= 0.5 * len(lines)


def _walk_region(blocks, label_index: int, columns, span=None,
                 max_gap: float = _MAX_ROW_GAP):
    """Indices of the blocks making up the table under ``label_index``.

    Returns ``(indices, (x0, x1))`` — the accepted blocks, label first, and
    the column range they were found to occupy. The range starts as the
    column the label sits in and widens to whatever an accepted block spans,
    which is how a full-width table is recognised without any width
    threshold. ``span`` starts the walk at a known x-range instead (a table
    running on from the previous page already knows how wide it is).
    """
    label = blocks[label_index]
    (left, right), column_width = columns[:2], columns[2]
    x0, x1 = span if span else (left if label[0] < left[1] else right)
    # A caption that runs well into the other column belongs to a table set
    # across the page, whose centred header may touch neither column alone.
    if not span and label[0] < left[1] and label[2] > left[1] + 0.25 * (right[1] - right[0]):
        x0, x1 = min(x0, label[0]), max(x1, label[2])
    # A caption wrapped over one block per line is taken whole first, and
    # the table under it may then start after a double-spaced gap.
    caption = [] if span else _caption_lines(blocks, label_index)
    accepted = [label_index, *caption]
    last_y1 = max(blocks[j][3] for j in accepted)
    for j in caption:
        x0, x1 = min(x0, blocks[j][0]), max(x1, blocks[j][2])
    first_gap = max(max_gap, _MAX_CAPTION_GAP) if caption else max_gap

    for index in range(accepted[-1] + 1, len(blocks)):
        block = blocks[index]
        if not _in_column(block, x0, x1):
            continue
        text = block[4]
        if block[1] - last_y1 > (first_gap if len(accepted) == 1 + len(caption) else max_gap):
            break
        if (TABLE_LABEL_RE.match(text) or _OTHER_LABEL_RE.match(text)
                or _HEADING_RE.match(text)):
            break
        height = block[3] - block[1]
        is_footnote = _is_footnote(text)
        if not is_footnote and block[6] != 1:
            if ((height > _MAX_ROW_BLOCK_HEIGHT and not _looks_like_stacked_cells(text))
                    or (_looks_like_prose(text) and not _is_row(block))):
                break
        accepted.append(index)
        last_y1 = max(last_y1, block[3])
        x0, x1 = min(x0, block[0]), max(x1, block[2])

    if caption and len(accepted) == 1 + len(caption):
        return [label_index], (x0, x1)            # a caption with nothing under it
    return accepted, (x0, x1)


def _caption_lines(blocks, label_index: int) -> list[int]:
    """Blocks continuing the caption at ``label_index``, one per wrapped line.

    A continuation line is a single line of text that sits within a line
    gap of the caption so far and either starts at the label's left edge or
    shares a visual line with the previous piece (inline math splits a line
    into several blocks). The caption ends at a line closing a sentence. A
    caption that PyMuPDF already reads as one block has no continuation: its
    column header sits farther down than a line gap.
    """
    label = blocks[label_index]
    match = TABLE_LABEL_RE.match(label[4])
    lines, previous = [], label
    for index in range(label_index + 1, len(blocks)):
        # "Table S1." alone on its line has not ended the caption yet.
        bare_label = previous is label and match and not match.group(4).strip()
        if _SENTENCE_END_RE.search(previous[4]) and not bare_label:
            break
        block = blocks[index]
        text = block[4].strip()
        # One line of text: not a cell list, an image or a page-high watermark.
        if (not text or "\n" in text or block[6] != 0
                or block[3] - block[1] > _CAPTION_LINE_HEIGHT):
            break
        if (TABLE_LABEL_RE.match(text) or _OTHER_LABEL_RE.match(text)
                or _HEADING_RE.match(text)):
            break
        same_line = block[1] < previous[3] - 2 and block[3] > previous[1] + 2
        next_line = (0 <= block[1] - previous[3] <= _CAPTION_LINE_GAP
                     and abs(block[0] - label[0]) <= 4)
        if not (same_line or next_line):
            break
        lines.append(index)
        previous = block
    return lines


# ── Dispatcher ────────────────────────────────────────────────────────────

def extract_tables(content_path, provider: str, output_dir) -> list[TableSource]:
    """Every table of one paper, chosen by how its content was delivered.

    ``content_path`` is the XML or PDF the pipeline already downloaded.
    Rendered table images (the PDF path) are written under ``output_dir``.
    """
    content_path = Path(content_path)
    from libs.file_kind import document_kind
    suffix = '.' + (document_kind(content_path) or content_path.suffix.lower().lstrip('.'))
    try:
        if suffix == ".docx":
            from libs.supplementary.documents import read_docx
            blocks = read_docx(content_path)
            tables = []
            for index, block in enumerate(blocks):
                if block['kind'] != 'table':
                    continue
                previous = next((b['text'] for b in reversed(blocks[:index]) if b['text']), '')
                match = TABLE_LABEL_RE.match(previous)
                number = match.group(2) if match else str(len(tables) + 1)
                # Footnotes follow the table directly, each opening with its marker.
                footnotes = []
                for note in blocks[index + 1:]:
                    if note['kind'] != 'paragraph' or not note['text']:
                        break
                    if not (note.get('superscript_start') or _is_footnote(note['text'])):
                        break
                    footnotes.append(note['text'])
                tables.append(TableSource(number=number, label=f'Table {number}',
                                          caption=previous if match else '', footnotes='\n'.join(footnotes),
                                          rows=block['rows'], kind='docx'))
            return tables
        if suffix == ".pdf":
            return tables_from_pdf(content_path, Path(output_dir) / "tables")
        if suffix == ".xml":
            if provider == "elsevier":
                tables = tables_from_elsevier_xml(content_path)
                # A few Elsevier responses embed JATS instead of ce: markup.
                return tables or tables_from_jats_xml(content_path)
            return tables_from_jats_xml(content_path)
    except Exception as e:
        logger.warning("Table extraction failed for %s: %s", content_path, e)
        return []
    logger.warning("No table extractor for %s (provider %s)", content_path, provider)
    return []


__all__ = ["TableSource", "extract_tables", "tables_from_elsevier_xml",
           "tables_from_jats_xml", "tables_from_pdf"]
