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
  reliable is the caption anchor — a ``TABLE 3`` label block, followed by
  full-width row blocks, followed by footnotes, followed by a gap back to
  column prose. That region is located here and rendered to a PNG for a
  vision model, which also sees the superscript reference markers that the
  text layer fuses into the numbers ("78²¹" arrives as "7821").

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
TABLE_LABEL_RE = re.compile(r"^\s*(TABLE|Table|table)\s*(\d+[A-Za-z]?)\b[.:|]?\s*(.*)", re.DOTALL)
_OTHER_LABEL_RE = re.compile(r"^\s*(FIGURE|Figure|fig\.|Fig\.|SCHEME|Scheme)\s*\d", re.IGNORECASE)
# A footnote under a table: "Note: ...", "aAt 1028 hPa.", "*Measured at ...".
_FOOTNOTE_RE = re.compile(r"^\s*(?:Note[s]?\s*:|Abbreviations?\s*:|[a-zA-Z*†‡§¶]\s*[A-Z0-9])")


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
    match = re.search(r"(\d+[A-Za-z]?)", label or "")
    return match.group(1) if match else (label or "?").strip()


# ── PDF: locate the table region and render it ────────────────────────────

def tables_from_pdf(pdf_path, output_dir, dpi: int = 200,
                    min_region_height: float = 40.0) -> list[TableSource]:
    """Locate each ``TABLE n`` region in a PDF and render it to a PNG.

    A label block only counts as a table when a wide block follows it within
    two blocks — otherwise "Table 1 provides an overview of ..." in running
    prose is mistaken for the table itself. The region then runs from the
    label down through the full-width row blocks and the footnotes beneath
    them, and stops at the first narrow prose block (or the next figure or
    table label).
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
            page_width = page.rect.width
            blocks = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
            blocks.sort(key=lambda b: (round(b[1], 1), b[0]))
            if not blocks:
                continue
            column_width = _column_width(blocks, page_width)
            wide = column_width * 1.3

            for index, block in enumerate(blocks):
                match = TABLE_LABEL_RE.match(block[4])
                if not match:
                    continue
                number = match.group(2)
                if number in seen:
                    continue
                following = blocks[index + 1:index + 3]
                if not any((b[2] - b[0]) > wide for b in following):
                    continue                       # an in-text "Table 3 shows ..."

                end_index = _region_end(blocks, index, wide)
                top = block[1] - 4
                bottom = blocks[end_index][3] + 4
                if bottom - top < min_region_height:
                    continue
                seen.add(number)

                caption = re.sub(r"\s+", " ", match.group(3)).strip()
                footnotes = " ".join(
                    re.sub(r"\s+", " ", b[4]).strip()
                    for b in blocks[index + 1:end_index + 1]
                    if _FOOTNOTE_RE.match(b[4]) and (b[2] - b[0]) <= wide
                ).strip()

                rect = pymupdf.Rect(0, max(0, top), page_width, min(page.rect.height, bottom))
                image_path = output_dir / f"Table{number}_p{page_index + 1}.png"
                try:
                    page.get_pixmap(clip=rect, dpi=dpi).save(str(image_path))
                except Exception as e:
                    logger.warning("Could not render table region on page %d: %s",
                                   page_index + 1, e)
                    continue

                warnings = []
                if bottom >= page.rect.height - 30:
                    warnings.append(
                        "The table region reaches the bottom of the page; it may "
                        "continue onto the next page, which is not captured."
                    )
                tables.append(TableSource(
                    number=number, label=f"Table {number}", caption=caption,
                    footnotes=footnotes, image_path=image_path,
                    page=page_index + 1, kind="pdf", warnings=warnings,
                ))

    return sorted(tables, key=lambda t: _sort_key(t.number))


def _sort_key(number: str):
    digits = re.match(r"(\d+)", number)
    return (int(digits.group(1)) if digits else 10**6, number)


def _column_width(blocks, page_width: float) -> float:
    """The typical body-text column width of a page, used as the "narrow" yardstick."""
    widths = sorted((b[2] - b[0]) for b in blocks if len(b[4]) > 120)
    if not widths:
        return page_width / 2
    return widths[len(widths) // 2]


def _region_end(blocks, label_index: int, wide: float) -> int:
    """Index of the last block belonging to the table that starts at ``label_index``."""
    end = label_index
    for index in range(label_index + 1, len(blocks)):
        block = blocks[index]
        text = block[4]
        if TABLE_LABEL_RE.match(text) or _OTHER_LABEL_RE.match(text):
            break
        is_wide = (block[2] - block[0]) > wide
        is_footnote = bool(_FOOTNOTE_RE.match(text)) and len(text) < 400
        if not (is_wide or is_footnote):
            if end > label_index:
                break
            # Nothing table-like yet: allow one intervening block (a stray
            # header or page number) before giving up.
            if index - label_index > 1:
                break
            continue
        end = index
    return end


# ── Dispatcher ────────────────────────────────────────────────────────────

def extract_tables(content_path, provider: str, output_dir) -> list[TableSource]:
    """Every table of one paper, chosen by how its content was delivered.

    ``content_path`` is the XML or PDF the pipeline already downloaded.
    Rendered table images (the PDF path) are written under ``output_dir``.
    """
    content_path = Path(content_path)
    suffix = content_path.suffix.lower()
    try:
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
