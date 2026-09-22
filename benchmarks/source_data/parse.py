"""Read a publisher Source Data workbook into ground-truth cycling series.

The workbooks are hand-made by authors, so there is no schema — but the
cycling-performance sheets follow a small number of habits, all seen in
Nature Communications lithium-metal papers:

* one sheet per panel (``Figure 4g``, ``Fig.6e``) or one per figure with
  ``(a). ...`` marker rows above each block;
* a header row naming the columns (``Cycle Number | Discharge Capacity |
  Coulombic Efficiency``), optionally followed by a units row (``mAh/g``,
  ``%``) and a series-label row (``GF-PPZ-16``); several blocks may sit side
  by side in the same header row, each starting with its own x column;
* numbers stored as text, a title row that also says "cycle", and more rows
  than the plotted axis shows.

Anything the parser cannot read is simply not ground truth: a sheet whose
"data" is an embedded Origin graph object yields no series, and the caller
records the workbook as unusable.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

import openpyxl

# Bump when a heuristic below changes, so cached ground_truth.json files
# written by an older parser are re-read from the workbooks.
PARSE_VERSION = 2

# Header names that mark the x column of a cycling block.
_CYCLE_X = frozenset({
    "cycle number", "cycle", "cycles", "cycle index", "cycle no", "cycle no.",
    "number of cycles", "cycle numbers", "cycle count", "cycle num", "n cycle",
    "cycle n", "cycle (n)", "cycling number", "cycle number (n)",
})
# Header names that begin a block of a different plot type; they end the
# run of y columns belonging to the cycling block to their left. Capacity is
# deliberately absent: it is the x of a voltage profile but the y of a
# cycling plot, and here the block already has a cycle-number x.
_OTHER_X = frozenset({
    "time", "voltage", "potential", "temperature",
    "current density", "current", "c-rate", "c rate", "rate",
    "zre", "z'", "z''", "-zim", "-z''", "frequency", "wavenumber", "2theta",
    "2θ", "binding energy", "raman shift", "distance", "elution time",
    "chemical shift", "1000/t", "strain", "extension", "depth", "energy",
})
_QUANTITY_RULES = (
    ("efficien", "coulombic_efficiency"),
    ("retention", "capacity_retention"),
    ("discharge", "discharge_capacity"),
    ("charge", "charge_capacity"),
    ("capacity", "specific_capacity"),
)
CAPACITY_QUANTITIES = frozenset({"discharge_capacity", "charge_capacity", "specific_capacity"})
EFFICIENCY_QUANTITIES = frozenset({"coulombic_efficiency"})
RETENTION_QUANTITIES = frozenset({"capacity_retention"})
SCORED_QUANTITIES = CAPACITY_QUANTITIES | EFFICIENCY_QUANTITIES | RETENTION_QUANTITIES

# "Supplementary Figure 2", "SI Fig 3", "S Fig. 3", "FigureS14", "Fig. S3",
# "FigS3" are all supplementary; "Figs. 3" is a plural main figure.
_SHEET_RE = re.compile(
    r"(?P<supp>supp[a-z]*\.?\s*|si\s*|s(?=\s*fig))?\s*fig(?:ure)?(?:s(?=\W))?\.?\s*"
    r"(?P<supp2>s(?=\s*\d))?\s*(?P<num>\d+)"
    r"\s*[-_ ]?\s*\(?(?P<panel>[a-z])?\)?(?![a-z0-9])",
    re.IGNORECASE,
)
_FILE_FIG_RE = re.compile(r"fig(?:ure)?\.?\s*_?(\d+)", re.IGNORECASE)
_PANEL_MARK_RE = re.compile(r"^\s*\(?([a-zA-Z])\)?\s*[.:)\-–]\s*(.*)$")
_UNIT_RE = re.compile(
    r"^(m?ah(/?g|g-?1|/?cm[23]|cm-?[23])?|%|v|h|hrs?|hours?|min|s|°c|℃|℉|c|k|"
    r"wh/?kg|wh/?l|w/?kg|w/?l|s/?cm|ms/?cm|scm-?1|ma(/?g|g-?1|/?cm2|cm-?2)?|"
    r"a/?g|ag-?1|mv|ω|ohm|au|a\.u\.|arb\.?units?|counts(/s)?|nm|cm-?1|ppm|ev|"
    r"mm|μm|um|n/m|pa·?s|mpa·?s|°|k-?1|mahg-?1|mahcm-?2|vvsli/li\+|vvs\.?li/li\+)$"
)
_UNIT_STRIP_RE = re.compile(r"[\s()\[\]^]")


@dataclass
class GTSeries:
    """One plotted curve as the authors supplied it."""

    figure: int | None
    panel: str | None
    supplementary: bool
    sheet: str
    file: str
    y_name: str
    quantity: str
    label: str | None = None
    title: str | None = None
    unit: str | None = None
    points: list[tuple[float, float]] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["points"] = [[x, y] for x, y in self.points]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "GTSeries":
        fields = {k: v for k, v in d.items() if k != "points"}
        return cls(points=[(float(x), float(y)) for x, y in d.get("points", [])], **fields)


def _num(value) -> float | None:
    """Cells are often text ('159.6307'); a label or unit cell is not a number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        try:
            return float(text)
        except ValueError:
            return None
    return None


def _norm_name(value) -> str:
    """'Cycle Number (n)' -> 'cycle number'; 'Capacity / mAh g-1' -> 'capacity'."""
    text = str(value)
    text = re.sub(r"\(.*?\)|\[.*?\]", "", text)
    text = text.split("/")[0] if re.search(r"\s/\s?", text) else text
    return re.sub(r"\s+", " ", text).strip().lower()


def _unit_in_name(value) -> str | None:
    """The unit an author folded into the header: 'Capacity (mAh/g)', 'Capacity / mAh g-1'."""
    text = str(value)
    m = re.search(r"[(\[]([^)\]]{1,20})[)\]]\s*$", text)
    if m and _is_unit(m.group(1)):
        return m.group(1).strip()
    m = re.search(r"\s/\s?([^/]{1,20})$", text)
    if m and _is_unit(m.group(1)):
        return m.group(1).strip()
    return None


def _is_cycle_x(value) -> bool:
    return isinstance(value, str) and _norm_name(value) in _CYCLE_X


def _is_other_x(name: str) -> bool:
    return name in _OTHER_X


def _is_unit(value) -> bool:
    if not isinstance(value, str):
        return False
    compact = _UNIT_STRIP_RE.sub("", value.strip().lower())
    compact = compact.replace("−", "-").replace("⁻¹", "-1").replace("⁻²", "-2")
    return bool(compact) and bool(_UNIT_RE.match(compact))


def quantity_of(y_name: str) -> str:
    name = y_name.lower()
    for needle, quantity in _QUANTITY_RULES:
        if needle in name:
            return quantity
    return "other"


def parse_sheet_name(name: str) -> tuple[int | None, str | None, bool]:
    """'Figure 4g' -> (4, 'g', False); 'Supplementary Figure 2' -> (2, None, True); 'b' -> (None, 'b', False)."""
    m = _SHEET_RE.search(name)
    if m:
        panel = m.group("panel")
        return (int(m.group("num")), (panel.lower() if panel else None),
                bool(m.group("supp") or m.group("supp2")))
    bare = name.strip().lower()
    if re.fullmatch(r"\(?[a-z]\)?", bare):
        return None, bare.strip("()"), False
    return None, None, False


def _figure_from_filename(name: str) -> int | None:
    m = _FILE_FIG_RE.search(name)
    return int(m.group(1)) if m else None


def _sheet_rows(ws) -> list[list]:
    if hasattr(ws, "reset_dimensions"):
        # Read-only sheets trust the file's <dimension>, which is often stale.
        ws.reset_dimensions()
    return [list(r) for r in ws.iter_rows(values_only=True)]


def _cell(row: list, j: int):
    return row[j] if j < len(row) else None


def parse_rows(rows: list[list], *, sheet: str, file: str, figure: int | None,
               panel: str | None, supplementary: bool) -> list[GTSeries]:
    """Extract every cycling block from one sheet's cell grid."""
    series: list[GTSeries] = []
    sheet_title = next((str(c).strip() for r in rows[:3] for c in r
                        if isinstance(c, str) and c.strip() and not _is_cycle_x(c)), None)
    header_rows = [i for i, r in enumerate(rows) if any(_is_cycle_x(c) for c in r)]
    for hi in header_rows:
        header = rows[hi]
        xcols = [j for j, c in enumerate(header) if _is_cycle_x(c)]
        for k, xj in enumerate(xcols):
            end = xcols[k + 1] if k + 1 < len(xcols) else len(header)
            ycols = []
            for j in range(xj + 1, end):
                c = header[j]
                if not isinstance(c, str) or not c.strip():
                    continue
                if _is_other_x(_norm_name(c)):
                    end = j
                    break
                ycols.append(j)
            if not ycols:
                continue
            first_data = next((i for i in range(hi + 1, min(hi + 6, len(rows)))
                               if _num(_cell(rows[i], xj)) is not None), None)
            if first_data is None:
                continue
            pre = rows[hi + 1:first_data]

            units: dict[int, str] = {}
            labels: dict[int, str] = {}
            for r in pre:
                for j in ycols:
                    v = _cell(r, j)
                    if not isinstance(v, str) or not v.strip():
                        continue
                    if _is_unit(v):
                        units.setdefault(j, v.strip())
                    elif not _PANEL_MARK_RE.match(v):
                        labels[j] = v.strip()
            # "(a). GF-PPZ-24" above or inside the block header names the
            # panel, and often the only series in it.
            block_panel, title = None, None
            for r in list(reversed(rows[max(0, hi - 3):hi])) + pre:
                for j in range(xj, end):
                    v = _cell(r, j)
                    if isinstance(v, str):
                        m = _PANEL_MARK_RE.match(v)
                        if m and len(v) < 120:
                            block_panel = m.group(1).lower()
                            title = m.group(2).strip() or None
                            break
                if block_panel:
                    break
            if len(set(labels.values())) == 1:
                # One label written once for the whole block ("GF-PPZ-16"
                # over the charge column only) applies to every column.
                only = next(iter(labels.values()))
                labels = {j: only for j in ycols}

            for j in ycols:
                pts = []
                for r in rows[first_data:]:
                    x, y = _num(_cell(r, xj)), _num(_cell(r, j))
                    if x is not None and y is not None:
                        pts.append((x, y))
                if len(pts) < 2:
                    continue
                y_name = re.sub(r"\s+", " ", str(header[j])).strip()
                series.append(GTSeries(
                    figure=figure, panel=block_panel or panel, supplementary=supplementary,
                    sheet=sheet, file=file, y_name=y_name, quantity=quantity_of(_norm_name(y_name)),
                    label=labels.get(j), title=title or sheet_title,
                    unit=units.get(j) or _unit_in_name(header[j]), points=pts,
                ))
    return series


def parse_workbook_bytes(data: bytes, file_name: str) -> list[GTSeries]:
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    file_figure = _figure_from_filename(file_name)
    out: list[GTSeries] = []
    for name in wb.sheetnames:
        figure, panel, supplementary = parse_sheet_name(name)
        if figure is None:
            figure = file_figure
        if "table" in name.lower():
            continue
        rows = _sheet_rows(wb[name])
        if not rows:
            continue
        out.extend(parse_rows(rows, sheet=name, file=file_name, figure=figure,
                              panel=panel, supplementary=supplementary))
    wb.close()
    return out


def parse_source_data(path: str | Path) -> list[GTSeries]:
    """Parse an ``.xlsx`` file or a ``.zip`` of them."""
    path = Path(path)
    if path.suffix.lower() == ".zip":
        out = []
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if name.lower().endswith(".xlsx") and not Path(name).name.startswith("~$"):
                    out.extend(parse_workbook_bytes(z.read(name), Path(name).name))
        return out
    return parse_workbook_bytes(path.read_bytes(), path.name)


__all__ = [
    "GTSeries", "PARSE_VERSION", "parse_source_data", "parse_workbook_bytes", "parse_rows",
    "parse_sheet_name", "quantity_of", "SCORED_QUANTITIES", "CAPACITY_QUANTITIES",
    "EFFICIENCY_QUANTITIES", "RETENTION_QUANTITIES",
]
