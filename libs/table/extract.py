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

# "TABLE 3", "Table 3.", "Table 3 |", "TABLE  3" — the start of a label block.
# Group 3 is the separator after the number, group 4 the caption text.
TABLE_LABEL_RE = re.compile(
    r"^\s*(?i:Supplementary\s+)?(TABLE|Table|table)\s*([Ss]?\d+[A-Za-z]?)\b\s*([.:|]?)\s*(.*)", re.DOTALL)
_OTHER_LABEL_RE = re.compile(r"^\s*(?:Supplementary\s+)?(FIGURE|Figure|fig\.|Fig\.|SCHEME|Scheme)\s*[Ss]?\d", re.IGNORECASE)
# A numbered section heading: "3.3. Modification of Local Structures ...".
_HEADING_RE = re.compile(r"^\s*\d+(?:\.\d+)*\.?\s+[A-Z][A-Za-z]")
# A footnote under a table: "Note: ...", "aAt 1028 hPa.", "*Measured at ...".
# The marker is one lower-case letter or symbol glued to a capital or digit;
# a row that merely starts with two capitals ("PEO/LiTFSI") is not one.
_FOOTNOTE_RE = re.compile(r"^\s*(?:Note[s]?\s*:|Abbreviations?\s*:|[a-z*†‡§¶][A-Z0-9])")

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
        return {"kind": "table", "label": self.label, "number": self.number,
                "caption": self.caption, "footnotes": self.footnotes,
                "page": self.page, "source_kind": self.kind,
                "image": self.image_path.name if self.image_path else None}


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
    return match.group(1) if match else (label or "?").strip()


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

    with pymupdf.open(str(pdf_path)) as doc:
        for page_index in range(len(doc)):
            page = doc[page_index]
            blocks = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
            # A searchable caption can sit above a raster-only table. Include
            # image geometry in the same caption-anchored walk; the VLM reads
            # the rendered region, so no OCR text is required here.
            image_rects = {tuple(info["bbox"]) for info in page.get_image_info()}
            for rect in image_rects:
                if rect[2] - rect[0] >= 40 and rect[3] - rect[1] >= 20:
                    blocks.append((*rect, "", -1, 1))
            blocks.sort(key=lambda b: (round(b[1], 1), b[0]))
            if not blocks:
                continue
            columns = _page_columns([b for b in blocks if b[6] == 0], page.rect.width)

            for index, block in enumerate(blocks):
                match = _caption_match(block[4])
                if not match:
                    continue
                number = match.group(2)
                if number in seen:
                    continue

                accepted, column = _walk_region(blocks, index, columns)
                if len(accepted) < 2:
                    continue                       # a caption with nothing under it
                top = block[1] - 4
                bottom = max(blocks[j][3] for j in accepted) + 4
                if bottom - top < min_region_height:
                    continue
                seen.add(number)

                caption = re.sub(r"\s+", " ", match.group(4)).strip()
                footnotes = " ".join(
                    re.sub(r"\s+", " ", blocks[j][4]).strip()
                    for j in accepted[1:]
                    if _FOOTNOTE_RE.match(blocks[j][4]) and len(blocks[j][4]) < 400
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

                warnings = []
                if bottom >= page.rect.height - 40:
                    warnings.append(
                        "The table region reaches the bottom of the page; it may "
                        "continue onto the next page, which is not captured."
                    )
                tables.append(TableSource(
                    number=number, label=("Supplementary " if re.match(r"\s*Supplementary\b", block[4], re.I) else "") + f"Table {number}", caption=caption,
                    footnotes=footnotes, image_path=image_path,
                    page=page_index + 1, kind="pdf", warnings=warnings,
                ))

    return sorted(tables, key=lambda t: _sort_key(t.number))


def _caption_match(text: str):
    """The label match if ``text`` starts a table caption, else ``None``.

    "Table 2. Composite ..." and "TABLE 1 Physicochemical ..." are captions;
    "Table 1 provides an overview ..." is prose that happens to begin a
    block, and is told apart by the lower-case word after the number.
    """
    match = TABLE_LABEL_RE.match(text)
    if not match:
        return None
    separator, rest = match.group(3), match.group(4).lstrip()
    if separator or not rest:
        return match
    return match if not rest[0].islower() else None


def _sort_key(number: str):
    digits = re.match(r"(\d+)", number)
    return (int(digits.group(1)) if digits else 10**6, number)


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


def _walk_region(blocks, label_index: int, columns):
    """Indices of the blocks making up the table under ``label_index``.

    Returns ``(indices, (x0, x1))`` — the accepted blocks, label first, and
    the column range they were found to occupy. The range starts as the
    column the label sits in and widens to whatever an accepted block spans,
    which is how a full-width table is recognised without any width
    threshold.
    """
    label = blocks[label_index]
    (left, right), column_width = columns[:2], columns[2]
    x0, x1 = left if label[0] < left[1] else right
    accepted = [label_index]
    last_y1 = label[3]

    for index in range(label_index + 1, len(blocks)):
        block = blocks[index]
        if not _in_column(block, x0, x1):
            continue
        text = block[4]
        if block[1] - last_y1 > _MAX_ROW_GAP:
            break
        if (TABLE_LABEL_RE.match(text) or _OTHER_LABEL_RE.match(text)
                or _HEADING_RE.match(text)):
            break
        height = block[3] - block[1]
        is_footnote = bool(_FOOTNOTE_RE.match(text)) and len(text) < 400
        if not is_footnote and block[6] != 1:
            if height > _MAX_ROW_BLOCK_HEIGHT or _looks_like_prose(text):
                break
        accepted.append(index)
        last_y1 = max(last_y1, block[3])
        x0, x1 = min(x0, block[0]), max(x1, block[2])

    return accepted, (x0, x1)


# ── Dispatcher ────────────────────────────────────────────────────────────

def extract_tables(content_path, provider: str, output_dir) -> list[TableSource]:
    """Every table of one paper, chosen by how its content was delivered.

    ``content_path`` is the XML or PDF the pipeline already downloaded.
    Rendered table images (the PDF path) are written under ``output_dir``.
    """
    content_path = Path(content_path)
    suffix = content_path.suffix.lower()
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
                tables.append(TableSource(number=number, label=f'Table {number}',
                                          caption=previous if match else '', rows=block['rows'], kind='docx'))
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
