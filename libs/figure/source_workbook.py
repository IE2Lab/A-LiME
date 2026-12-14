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
import math
import re
import unicodedata
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

import openpyxl
from libs.figure.cycling_axes import CAPACITY_PROPERTIES, capacity_description, capacity_unit, compatible_axis, unit_key

# Bump when a heuristic below changes, so cached ground_truth.json files
# written by an older parser are re-read from the workbooks.
PARSE_VERSION = 6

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
CAPACITY_QUANTITIES = CAPACITY_PROPERTIES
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
    source_columns: tuple[int, int] | None = None
    header_row: int | None = None
    source_rows: list[int] = field(default_factory=list)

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
    if isinstance(value, (int, float, str)):
        try:
            number = float(value.strip().replace(",", "") if isinstance(value, str) else value)
            return number if math.isfinite(number) else None
        except ValueError:
            return None
    return None


def _norm_name(value) -> str:
    """'Cycle Number (n)' -> 'cycle number'; 'Capacity / mAh g-1' -> 'capacity'."""
    text = unicodedata.normalize("NFKC", str(value))
    text = re.sub(r"\(.*?\)|\[.*?\]", "", text)
    text = text.split("/")[0] if re.search(r"\s/\s?", text) else text
    return re.sub(r"\s+", " ", text).strip().lower()


def _unit_in_name(value) -> str | None:
    """The unit an author folded into the header: 'Capacity (mAh/g)', 'Capacity / mAh g-1'."""
    text = unicodedata.normalize("NFKC", str(value))
    if "%" in text:
        return "%"
    m = re.search(r"[(\[]([^)\]]{1,24})[)\]]", text)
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
    compact = unit_key(value)
    return bool(compact) and bool(_UNIT_RE.match(compact))


def quantity_of(y_name: str, unit: str | None = None) -> str:
    name = y_name.lower()
    if re.fullmatch(r"\s*c\.?e\.?\s*%?\s*", name):
        return "coulombic_efficiency" if compatible_axis("efficiency", name, unit) else "other"
    for needle, quantity in _QUANTITY_RULES:
        if needle in name:
            family = ("capacity" if quantity in CAPACITY_QUANTITIES else
                      "retention" if quantity in RETENTION_QUANTITIES else "efficiency")
            if not compatible_axis(family, name, unit):
                return "other"
            if family == "capacity" and "capacity" not in name and not capacity_unit(unit):
                return "other"
            return capacity_description(name, unit)["property"] if family == "capacity" else quantity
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


def _rises_from_zero(rows: list[list], j: int, start: int, stop: int) -> bool:
    """A voltage profile's capacity axis: starts at 0 and only grows."""
    values = []
    for r in rows[start:stop]:
        v = _num(_cell(r, j))
        if v is not None:
            values.append(v)
            if len(values) == 5:
                break
    return len(values) >= 3 and abs(values[0]) < 1e-9 and all(b >= a for a, b in zip(values, values[1:]))


def _own_label(rows: list[list], j: int) -> str | None:
    """A series name written in column ``j`` itself, not carried from a neighbour."""
    for r in rows:
        v = _cell(r, j)
        if (isinstance(v, str) and v.strip() and len(v) < 100 and not _is_unit(v)
                and not _is_cycle_x(v) and not _PANEL_MARK_RE.match(v)
                and not re.match(r"\s*(fig|supplement)", v, re.I)):
            return v.strip()
    return None


def parse_rows(rows: list[list], *, sheet: str, file: str, figure: int | None,
               panel: str | None, supplementary: bool) -> list[GTSeries]:
    """Extract every cycling block from one sheet's cell grid."""
    series: list[GTSeries] = []
    sheet_title = next((str(c).strip() for r in rows[:3] for c in r
                        if isinstance(c, str) and c.strip() and not _is_cycle_x(c)), None)
    header_rows = [i for i, r in enumerate(rows) if any(_is_cycle_x(c) for c in r)]
    for index, hi in enumerate(header_rows):
        header = rows[hi]
        xcols = [j for j, c in enumerate(header) if _is_cycle_x(c)]
        for k, xj in enumerate(xcols):
            # A later cycling header in this block starts a new experiment.
            stop = next((i for i in header_rows[index + 1:] if _is_cycle_x(_cell(rows[i], xj))), len(rows))
            end = xcols[k + 1] if k + 1 < len(xcols) else len(header)
            heading_panel = None
            above = rows[max(0, hi - 3):hi]
            for row in reversed(above):
                headings = [(j, parse_sheet_name(v)[1]) for j, v in enumerate(row)
                            if isinstance(v, str) and re.match(r"\s*fig", v, re.I)
                            and parse_sheet_name(v)[0] == figure and parse_sheet_name(v)[1]]
                left = [letter for j, letter in headings if j <= xj]
                if left:
                    heading_panel = left[-1]
                    end = min([end] + [j for j, _ in headings if j > xj])
                    break
            ycols = []
            # A merged header cell ("Discharge capacity" over EF51 | SEF541)
            # leaves the cells to its right blank: such a column takes the
            # header of the named column it follows.
            header_of: dict[int, int] = {}
            profile_x = None
            for j in range(xj + 1, end):
                c = header[j]
                if not isinstance(c, str) or not c.strip():
                    if ycols and ycols[-1] == j - 1:
                        header_of[j] = header_of.get(j - 1, j - 1)
                        ycols.append(j)
                    continue
                if _is_other_x(_norm_name(c)):
                    end = j
                    # "Specific capacity | Voltage" right after a cycling
                    # block is the axis pair of a voltage profile.
                    if (ycols and ycols[-1] == j - 1 and j - 1 not in header_of
                            and _norm_name(c) in {"voltage", "potential"}
                            and "capacity" in _norm_name(header[j - 1])):
                        profile_x = j - 1
                    break
                ycols.append(j)
            first_data = next((i for i in range(hi + 1, min(hi + 6, stop))
                               if _num(_cell(rows[i], xj)) is not None), None)
            if first_data is None:
                continue
            pre = rows[hi + 1:first_data]
            # A blank-headed column counts only if it names its own series;
            # otherwise it is a spacer or an unlabelled helper column.
            ycols = [j for j in ycols
                     if (j not in header_of or _own_label(pre + above, j))
                     and not (j == profile_x and _rises_from_zero(rows, j, first_data, stop))]
            if not ycols:
                continue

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
            block_panel, title = heading_panel, None
            for r in list(reversed(rows[max(0, hi - 3):hi])) + pre:
                for j in range(xj, end):
                    v = _cell(r, j)
                    if isinstance(v, str):
                        fig_num, letter, _ = parse_sheet_name(v)
                        if fig_num == figure and letter and len(v) < 120:
                            block_panel = letter
                            title = _SHEET_RE.sub("", v, count=1).strip(" .:-") or None
                            break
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

            # Some workbooks put sample names above the measured quantities.
            # A merged sample heading covers adjacent capacity/efficiency columns.
            if not labels:
                for row in reversed(above):
                    heading = _cell(row, xj)
                    carried = (heading.strip() if isinstance(heading, str)
                               and re.fullmatch(r"[A-Z][\w.+/()@-]{0,45}", heading.strip())
                               and heading.lower() not in {"name", "sample", "figure", "cycle"}
                               and not _is_cycle_x(heading) and not _is_unit(heading)
                               and not re.match(r"fig\.?\s*\d", heading, re.I)
                               and quantity_of(_norm_name(heading)) == "other" else None)
                    for j in ycols:
                        v = _cell(row, j)
                        if isinstance(v, str) and v.strip():
                            carried = (v.strip() if len(v) < 100 and not _is_unit(v)
                                       and not _is_cycle_x(v) and not _PANEL_MARK_RE.match(v)
                                       and not re.match(r"\s*(fig|supplement)", v, re.I)
                                       and v.strip().lower() not in {"x axis", "y axis", "name", "sample"}
                                       and quantity_of(_norm_name(v)) == "other" else None)
                        if carried:
                            labels[j] = carried
                    if labels:
                        break

            for j in ycols:
                pts = []
                row_numbers = []
                for row_number, r in enumerate(rows[first_data:stop], start=first_data + 1):
                    x, y = _num(_cell(r, xj)), _num(_cell(r, j))
                    if x is not None and y is not None:
                        pts.append((x, y))
                        row_numbers.append(row_number)
                if len(pts) < 2:
                    continue
                named = header_of.get(j, j)
                y_name = re.sub(r"\s+", " ", str(header[named])).strip()
                unit = units.get(j) or units.get(named) or _unit_in_name(header[named])
                suffix = re.search(r"[)\]]\s*[-–:]\s*(\S.*)$", y_name)
                if suffix:
                    labels.setdefault(j, suffix[1])
                quantity = quantity_of(_norm_name(y_name), unit)
                if quantity in CAPACITY_QUANTITIES:
                    quantity = capacity_description(y_name, unit, labels.get(j))["property"]
                series.append(GTSeries(
                    figure=figure, panel=block_panel or panel, supplementary=supplementary,
                    sheet=sheet, file=file, y_name=y_name, quantity=quantity,
                    label=labels.get(j) or title, title=title or sheet_title,
                    source_columns=(xj + 1, j + 1), header_row=hi + 1, source_rows=row_numbers, unit=unit, points=pts,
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


def workbook_document(path, doi):
    """Emit measured workbook rows with enough provenance to locate each cell."""
    figures = {}
    for s in parse_source_data(path):
        if s.quantity not in SCORED_QUANTITIES:
            continue
        label = ("FigureS" if s.supplementary else "Figure") + str(s.figure) if s.figure else s.sheet
        figure = figures.setdefault(label, {"method": "source_workbook", "schema_version": 8,
                                            "series": [], "panels": {}, "shared": {}, "warnings": []})
        panel = s.panel or "main"
        axes = figure["panels"].setdefault(panel, {"x_quantity": "cycle_number", "x_label": "Cycle number",
                                                   "property_fom": []})
        if s.quantity not in axes["property_fom"]:
            axes["property_fom"].append(s.quantity)
        capacity = capacity_description(s.y_name, s.unit, s.label) if s.quantity in CAPACITY_QUANTITIES else {}
        capacity.pop("property", None)
        figure["series"].append({
            "label": s.label, "panel": panel, "property_fom": [s.quantity],
            "x_quantity": "cycle_number", "y_label": s.y_name, "y_unit": s.unit,
            "coordinate_source": "source_workbook",
            **capacity,
            "source_cells": {"file": s.file, "sheet": s.sheet, "columns": s.source_columns, "header_row": s.header_row},
            "data_points": [{"x": x, "y": y, "row": row, "source": "source_workbook"}
                            for (x, y), row in zip(s.points, s.source_rows)],
        })
    return {"doi": doi, "provider": "supplementary", "sources": ["figures"], "graph_digitization": figures}


__all__ = [
    "GTSeries", "PARSE_VERSION", "parse_source_data", "parse_workbook_bytes", "parse_rows",
    "parse_sheet_name", "quantity_of", "SCORED_QUANTITIES", "CAPACITY_QUANTITIES",
    "EFFICIENCY_QUANTITIES", "RETENTION_QUANTITIES",
]
