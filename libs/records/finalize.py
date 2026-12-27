"""Paper-level completion of an ``extracted_data.json``.

Each extractor fills in what its own figure, table or sentence states. Some
facts are stated once for the whole paper instead — "CR2032 coin cells with
50 µm Li foil" in the experimental section — and some are a convention when
nothing is stated at all (room temperature). ``finalize_extracted`` applies
both to figure series and cell/formulation records of one paper. Standalone
chemical/material records retain their reported conditions without defaults:

* cell-design fields from the paper's experimental section, through
  ``libs.figure.cell_design.scan_cell_design`` (only where the paper states a
  single value, and only where it fits the cell's electrodes);
* the cell configuration inferred from the electrodes;
* 25 °C for an unstated temperature.

The cycle count of a retention ("after 500 cycles", "78.9% 200th") is also
stored as a number, ``cycle_number`` (``libs.records.cycles``).

Every filled value carries ``"source"`` (``paper_text``, ``inferred`` or
``default``). The function is idempotent, so the pipeline, the backfill
script and the knowledge-graph builder can all run it.
"""

from __future__ import annotations

from collections import Counter

from libs.figure.cell_design import (
    apply_condition_defaults, drop_borrowed_design, is_bulk_measurement, resolve_cell_design,
    scan_cell_design,
)
from libs.figure.vlm_digitizer import finalize_block
from libs.records.cycles import annotate_cycle_numbers
from libs.records.subjects import is_standalone


def scan_paper(pp) -> dict:
    """``scan_cell_design`` over a ``Preprocessing`` object's experimental section.

    Falls back to the whole body when no experimental section was found.
    """
    texts = getattr(pp, "experimental_texts", None) or getattr(pp, "texts", None) or []
    return scan_cell_design(texts)


def _series_x_quantity(series: dict, panels: dict):
    if isinstance(series.get("x_quantity"), str):
        return series["x_quantity"]
    panel = panels.get(series.get("panel")) if isinstance(panels, dict) else None
    return panel.get("x_quantity") if isinstance(panel, dict) else None


def _record_sets(extracted: dict):
    for record_set in extracted.get("table_extraction") or []:
        if isinstance(record_set, dict):
            yield record_set
    text = extracted.get("text_measurements")
    if isinstance(text, dict):
        yield text


def is_bulk_row(row: dict) -> bool:
    """A record of electrolyte properties only, not said to describe a cell."""
    properties = [m.get("property_fom") for m in row.get("measurements") or [] if isinstance(m, dict)]
    subject = row.get("subject") or {}
    if not isinstance(subject, dict):
        return False  # an older record's free-text subject does not say what it is
    return subject.get("type") != "cell" and is_bulk_measurement(row, properties)


def drop_borrowed_details(extracted: dict) -> Counter:
    """Clear battery-build fields earlier versions copied onto bulk electrolyte
    properties, in place, embedded SI documents included. Fills nothing."""
    dropped: Counter = Counter()
    for entry in (extracted.get("graph_digitization") or {}).values():
        if isinstance(entry, dict):
            panels = entry.get("panels") or {}
            for series in entry.get("series") or []:
                if isinstance(series, dict) and is_bulk_measurement(
                        series, series.get("property_fom"), _series_x_quantity(series, panels)):
                    dropped.update(drop_borrowed_design(series))
    for record_set in _record_sets(extracted):
        for row in record_set.get("rows") or []:
            if isinstance(row, dict) and is_bulk_row(row):
                dropped.update(drop_borrowed_design(row))
    for document in extracted.get("supplementary_extraction") or []:
        if isinstance(document, dict):
            dropped.update(drop_borrowed_details(document))
    return dropped


def finalize_extracted(extracted: dict, paper_scan: dict | None = None) -> Counter:
    """Complete every result of one paper in place; count the fields filled.

    ``paper_scan`` defaults to the paper-level ``cell_design`` already stored
    in ``extracted``. Figures in the legacy (pre-schema-4) layout are left to
    the knowledge-graph builder, which upgrades them first.
    """
    filled: Counter = Counter()
    if not isinstance(extracted, dict):
        return filled
    from libs.figure.electrodes import annotate_electrodes
    annotate_electrodes(extracted)
    scan = paper_scan if paper_scan is not None else extracted.get("cell_design")

    for entry in (extracted.get("graph_digitization") or {}).values():
        if not isinstance(entry, dict):
            continue
        version = entry.get("schema_version")
        if not (isinstance(version, int) and version >= 4):
            continue
        panels = entry.get("panels") or {}
        for series in entry.get("series") or []:
            if not isinstance(series, dict):
                continue
            filled.update(finalize_block(series, series.get("property_fom"),
                                         _series_x_quantity(series, panels), scan))

    for record_set in _record_sets(extracted):
        for row in record_set.get("rows") or []:
            if not isinstance(row, dict):
                continue
            if is_standalone(row):
                continue  # pure-substance conditions stay unknown when unstated
            # A row credited to another paper (a literature-comparison table)
            # describes that paper's cell: this paper's build does not apply.
            if (row.get("subject") or {}).get("type", "cell") == "cell" and row.get("is_this_work") is not False:
                design = row.get("cell_design")
                if not isinstance(design, dict):
                    design = row["cell_design"] = {}
                bulk = is_bulk_row(row)
                if bulk:
                    drop_borrowed_design(row)
                filled.update(resolve_cell_design(design, row.get("cell_components"), None if bulk else scan))
            for measurement in row.get("measurements") or []:
                if isinstance(measurement, dict):
                    conditions = measurement.get("conditions")
                    if not isinstance(conditions, dict):
                        conditions = measurement["conditions"] = {}
                    filled.update(apply_condition_defaults(
                        conditions, measurement.get("property_fom")))
    cycles = annotate_cycle_numbers(extracted)
    if cycles:
        filled["cycle_number"] = cycles
    return filled


__all__ = ["drop_borrowed_details", "finalize_extracted", "is_bulk_row", "scan_paper"]
