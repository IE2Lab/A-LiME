"""Measurement-record view of normalized categorical figures.

Generate this view after enrichment/finalization so conditions and sample
composition cannot become stale copies of the figure. Numeric curves retain
their existing representation.
"""

from copy import deepcopy

from libs.records.schema import normalize_measurement


def categorical_series_record(series, panel, row_index=0):
    """One homogeneous categorical series -> the table/text row structure."""
    if series.get("x_quantity") != "category":
        return None
    properties = series.get("property_fom") or []
    if len(properties) != 1 or properties[0] == "other":
        return None  # Never attach an ambiguous dual-axis value to a property.
    axis = "y2" if series.get("y_axis") == "right" else "y"
    row = {k: deepcopy(series.get(k)) for k in (
        "label", "battery_chemistry", "battery_chemistry_as_stated", "cell_components",
        "electrolyte", "conditions", "cell_design", "sample_ref", "sample_metadata_status",
        "molar_composition")}
    row.update(row_index=row_index, cited_reference=None, is_this_work=None, measurements=[])
    for point_index, point in enumerate(series.get("data_points") or []):
        if not isinstance(point, dict):
            continue
        measurement = normalize_measurement({
            "property_fom": properties[0], "property_as_stated": panel.get(f"{axis}_label"),
            "value": point.get("y"), "unit": panel.get(f"{axis}_unit"),
            "conditions": series.get("conditions"),
        })
        if measurement is None:
            continue
        measurement.update(x_category=point.get("x_category"), x_index=point.get("x_index"),
                           sample_ref=series.get("sample_ref"), point_index=point_index,
                           value_source="digitized")
        if measurement["canonical_value"] is None and point.get("canonical_y") is not None:
            # A bar of a solubility chart, already converted to a mole fraction.
            measurement.update(canonical_value=point["canonical_y"],
                               canonical_unit=point.get("canonical_unit"),
                               solubility=deepcopy(series.get("solubility")))
        measurement["warnings"] += list(series.get("sample_warnings") or [])
        row["measurements"].append(measurement)
    return row if row["measurements"] else None


def figure_measurement_records(figure, source=None):
    """Return a serializable record set, with figure/series/point provenance."""
    rows = []
    for index, series in enumerate(figure.get("series") or []):
        panel = (figure.get("panels") or {}).get(series.get("panel")) or {}
        row = categorical_series_record(series, panel, index)
        if row is not None:
            row["source"] = {**(source or {}), "kind": "figure", "panel": series.get("panel"),
                             "series_index": index,
                             "source_series_index": series.get("source_series_index"),
                             "source_series_label": series.get("source_series_label")}
            rows.append(row)
    return {"source": {**(source or {}), "kind": "figure"}, "rows": rows,
            "warnings": deepcopy(figure.get("warnings") or [])}
