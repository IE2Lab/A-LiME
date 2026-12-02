"""Categorical plot coordinates and sample boundaries (no model calls).

Expand a comparison into homogeneous sample series before the usual chemical
normalisation/enrichment. Keep the original curve label/index for plotting.
Never infer a formulation by parsing a category name or a warning sentence.
"""

from copy import deepcopy
import hashlib
import json


SAMPLE_FIELDS = ("battery_chemistry", "cell_components", "electrolyte",
                 "conditions", "cell_design")
CATEGORY_FIELDS = ("source_series_label", "source_series_index", "sample_ref",
                   "sample_metadata_status", "unresolved_sample_metadata",
                   "sample_warnings", "electrolyte_is_complete")


def category_label(point, panel):
    """Resolve only explicit labels/mappings; numeric positions are not labels."""
    value = point.get("x_category")
    if not isinstance(value, str) or not value.strip():
        value = point.get("x") if isinstance(point.get("x"), str) else None
    mapping = panel.get("x_categories")
    if value is None and isinstance(mapping, dict):
        value = mapping.get(str(point.get("x_index", point.get("x"))))
    return value.strip() if isinstance(value, str) and value.strip() else None


def expand_series(raw, panel, index):
    """Return per-sample raw series for a categorical axis, otherwise [raw].

``sample`` on a point supplies its metadata. Its electrolyte, when present,
is a complete formulation, so empty categories must not inherit alternatives
from the series/shared block. Multi-category metadata without point-specific
samples is retained for review, but never assigned to every sample. A series
with a single bar is one sample, so its own metadata stays with it even when
the bar's category label was not read.
    """
    points = raw.get("data_points") or []
    categorical = (panel.get("x_quantity") == "category"
                   or raw.get("x_quantity") == "category"
                   or any(isinstance(p, dict) and p.get("x_category") for p in points))
    if not categorical:
        return [raw]
    points = [p for p in points if isinstance(p, dict)]
    labels = [category_label(p, panel) for p in points]
    multiple = len(set(labels)) > 1 or (None in labels and len(points) > 1)
    # One bar per series (the legend names the sample): the series' own
    # metadata can only describe that bar, even when its x tick is unread.
    single = len(points) == 1
    out = []
    for position, (point, label) in enumerate(zip(points, labels), 1):
        series = deepcopy(raw)
        sample = point.get("sample")
        sample = sample if isinstance(sample, dict) else {}
        series["source_series_label"] = raw.get("source_series_label", raw.get("label", ""))
        series["source_series_index"] = raw.get("source_series_index", index)
        series["x_quantity"] = "category"
        series["sample_metadata_status"] = raw.get("sample_metadata_status", "specified")
        series["sample_warnings"] = list(raw.get("sample_warnings") or [])
        ambiguous = multiple or (label is None and not single)
        if ambiguous:
            # Metadata describing alternatives cannot be inherited as a mixture.
            series["unresolved_sample_metadata"] = {
                key: deepcopy(raw[key]) for key in SAMPLE_FIELDS if raw.get(key)
            }
            for key in ("battery_chemistry", "cell_components", "electrolyte", "cell_design"):
                series[key] = [] if key == "battery_chemistry" else {}
            series["electrolyte_is_complete"] = True
            if not sample or (raw.get("electrolyte") and "electrolyte" not in sample):
                series["sample_metadata_status"] = "unresolved"
                series["sample_warnings"].append(
                    "Category has no sample-specific metadata; the comparison's combined "
                    "composition was withheld and retained in unresolved_sample_metadata.")
        for key in SAMPLE_FIELDS:
            if key in sample:
                if key in ("conditions", "cell_design"):
                    series[key] = {**(series.get(key) or {}), **(sample[key] or {})}
                else:
                    series[key] = deepcopy(sample[key])
        if "electrolyte" in sample:
            series["electrolyte_is_complete"] = True
        if sample and ambiguous:
            # Keep only the unassigned fields for audit, not an apparent second recipe.
            series["unresolved_sample_metadata"] = {
                k: v for k, v in series["unresolved_sample_metadata"].items()
                if k not in sample and k not in ("conditions",)
            }
            if not series["unresolved_sample_metadata"]:
                series.pop("unresolved_sample_metadata")
        if label is None:
            if not single:
                series["sample_metadata_status"] = "unresolved"
            series["sample_warnings"].append(
                "Categorical x label is missing; numeric x is retained only as x_index.")
        numeric_x = point.get("x") if isinstance(point.get("x"), (int, float)) else None
        point_out = {k: deepcopy(v) for k, v in point.items() if k != "sample"}
        point_out.update(x=label, x_category=label,
                         x_index=point.get("x_index", numeric_x if numeric_x is not None else position))
        series["data_points"] = [point_out]
        # Stable across the two y axes when both describe the same sample.
        identity = {"panel": raw.get("panel"), "category": label,
                    **{k: series.get(k) for k in ("battery_chemistry", "cell_components", "electrolyte")}}
        if label is None:
            identity.update(series=index, position=position)
        digest = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
        series["sample_ref"] = point.get("sample_ref") or raw.get("sample_ref") or f"sample:{digest}"
        point_out["sample_ref"] = series["sample_ref"]
        series["label"] = label or raw.get("label", "")
        out.append(series)
    return out or [raw]
