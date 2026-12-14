"""Match digitized series to Source Data series and measure the difference.

Two prediction routes are scored with the same code:

* ``digitizer`` — ``libs.figure.vlm_digitizer.digitize_figure_vlm`` run on
  the publisher's full-size figure PNG (what the model can do when handed a
  clean image and the caption);
* ``pipeline`` — the ``graph_digitization`` block of an ``extracted_data.json``
  written by the full pipeline (what actually reaches the database, after
  PDF figure recovery and CaptionMiner's panel selection).

Matching is per figure panel. A ground-truth curve and a predicted curve may
match only if they carry the same kind of quantity (capacity-like,
Coulombic efficiency, retention); among those the assignment minimises the
normalised point error, with a bonus for an exact legend-label match, and
a pair is kept only if it is plausibly the same curve.

Point errors are measured where the model put its points — the dense
ground truth is interpolated at the predicted x — because a VLM emits a
sparse sample of a 500-point curve, and interpolating *its* points onto the
authors' grid would penalise sparsity rather than wrong values. Coverage
(how much of the curve's x range the prediction spans) is reported
separately. Initial/final values and retention are compared at the
prediction's own first and last x for the same reason, and because a Source
Data column can run past the plotted axis.
"""

from __future__ import annotations

import json
import logging
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import mean, median
from functools import lru_cache

import numpy as np
from libs.figure.cycling_axes import capacity_unit, compatible_axis, printed_unit, unit_key
from libs.figure.property_names import normalize_x_quantity
from .fidelity import fidelity

from .parse import (CAPACITY_QUANTITIES, EFFICIENCY_QUANTITIES, PARSE_VERSION,
                    RETENTION_QUANTITIES, SCORED_QUANTITIES, GTSeries, parse_source_data)

logger = logging.getLogger(__name__)

# A pair whose normalised error exceeds this is not accepted as the same
# curve, whatever the legend says: the ground truth counts as missed and the
# prediction as spurious. A correct legend label attached to wrong numbers
# is still a wrong record.
MATCH_NMAE_LIMIT = 0.5
LABEL_BONUS = 0.15
# A matched curve is *correct* (a strict true positive) when its point error
# is within this tolerance and it spans most of the curve.
DEFAULT_TOLERANCE_PCT = 5.0
DEFAULT_MIN_COVERAGE = 0.8
_PIPELINE_KEY_RE = re.compile(r"fig(?:ure)?\s*_?(\d+)", re.IGNORECASE)


@dataclass
class PredSeries:
    figure: int
    panel: str | None
    label: str | None
    quantity: str            # capacity | efficiency | retention | other
    property_fom: list[str]
    points: list[tuple[float, float]]
    multi_fom: bool = False  # one series carrying several y quantities (dual axis collapsed)
    fragments: int = 1       # predicted series merged into this one (same label, same panel)
    unit: str | None = None
    axis: str | None = None
    sample: str | None = None
    x_quantity: str | None = None
    coordinate_source: str | None = None


def quantity_class(quantity: str) -> str:
    if quantity in CAPACITY_QUANTITIES:
        return "capacity"
    if quantity in EFFICIENCY_QUANTITIES:
        return "efficiency"
    if quantity in RETENTION_QUANTITIES:
        return "retention"
    return "other"


def _looks_like_efficiency(ys: list[float]) -> bool:
    return bool(ys) and min(ys) > 60 and max(ys) <= 102


def _series_quantity(foms: list[str], ys: list[float]) -> str:
    classes = [quantity_class(f) for f in foms if quantity_class(f) != "other"]
    if len(set(classes)) == 1:
        return classes[0]
    if "efficiency" in classes and _looks_like_efficiency(ys):
        return "efficiency"
    if "capacity" in classes:
        return "capacity"
    if "retention" in classes:
        return "retention"
    return "efficiency" if not foms and _looks_like_efficiency(ys) else "other"


def _points(raw) -> list[tuple[float, float]]:
    pts = []
    for p in raw or []:
        if isinstance(p, dict):
            x, y = p.get("x"), p.get("y")
        elif isinstance(p, (list, tuple)) and len(p) >= 2:
            x, y = p[0], p[1]
        else:
            continue
        if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool):
            if math.isfinite(x) and math.isfinite(y):
                pts.append((float(x), float(y)))
    return sorted(pts)


def _norm_panel(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    m = re.search(r"([a-z])\s*$", text)
    if text == "main":
        return "main"
    return m.group(1) if m else text or None


def predictions_from_vlm_result(figure: int, result: dict) -> list[PredSeries]:
    """The digitizer's normalised result (schema 5, or the legacy layout) for one figure."""
    out = []
    if result.get("method") == "source_workbook":
        return out
    panels = {_norm_panel(k): v for k, v in (result.get("panels") or {}).items() if isinstance(v, dict)}
    for s in result.get("series") or []:
        if not isinstance(s, dict):
            continue
        pts = _points(s.get("data_points") or s.get("points"))
        if not pts:
            continue
        panel = _norm_panel(s.get("panel"))
        foms = s.get("property_fom") or (panels.get(panel) or {}).get("property_fom") or []
        if isinstance(foms, str):
            foms = [foms]
        ys = [y for _, y in pts]
        info = panels.get(panel) or {}
        axis = str(s.get("y_axis") or "left").lower()
        prefix = "y2" if axis == "right" else "y"
        unit = printed_unit(s.get("y_unit") or info.get(prefix + "_unit"), info.get(prefix + "_label"))
        xlabel = normalize_x_quantity(None, info.get("x_label"), info.get("x_unit"))
        xunit = normalize_x_quantity(None, None, info.get("x_unit"))
        x_quantity = normalize_x_quantity(s.get("x_quantity") or info.get("x_quantity"), info.get("x_label"))
        family = _series_quantity(list(foms), ys)
        if (x_quantity not in {None, "cycle_number"} or xlabel not in {None, "other", "cycle_number"}
                or xunit not in {None, "other", "cycle_number"}
                or not compatible_axis(family, info.get(prefix + "_label"), unit)):
            family = "other"
        out.append(PredSeries(figure=figure, panel=panel, label=s.get("label"),
                              quantity=family, property_fom=list(foms), unit=unit, axis=axis,
                              sample=s.get("sample_ref"), x_quantity=x_quantity,
                              coordinate_source=s.get("coordinate_source") or "vlm",
                              points=pts, multi_fom=len({quantity_class(f) for f in foms} - {"other"}) > 1))
    return out


def predictions_from_extracted_data(extracted: dict) -> list[PredSeries]:
    """The ``graph_digitization`` block of a pipeline ``extracted_data.json``."""
    out = []
    for key, fig in (extracted.get("graph_digitization") or {}).items():
        m = _PIPELINE_KEY_RE.search(str(key))
        if not m or not isinstance(fig, dict):
            continue
        out.extend(predictions_from_vlm_result(int(m.group(1)), fig))
    return out


# ── Metrics ──────────────────────────────────────────────────────────────

def _interp(gt: list[tuple[float, float]], xs):
    gx = np.array([x for x, _ in gt])
    gy = np.array([y for _, y in gt])
    return np.interp(np.asarray(xs, dtype=float), gx, gy)


def _scale(gt_points: list[tuple[float, float]], panel_scale: float | None) -> float:
    ys = [y for _, y in gt_points]
    spread = max(ys) - min(ys)
    magnitude = max(abs(v) for v in ys) if ys else 0.0
    return max(spread, panel_scale or 0.0, magnitude * 0.1, 1e-9)


def compare(gt: GTSeries, pred: PredSeries, panel_scale: float | None = None,
            visible: tuple[float, float] | None = None) -> dict:
    """Errors of ``pred`` against ``gt``; both are sorted by x.

    ``visible`` is the reviewed x range of the plot. Coverage is measured
    over the part of the workbook curve inside it, because a workbook often
    runs past the drawn axis.
    """
    g, p = sorted(gt.points), sorted(pred.points)
    gx0, gx1 = g[0][0], g[-1][0]
    lo, hi = gx0, gx1
    if visible is not None and min(gx1, visible[1]) > max(gx0, visible[0]):
        lo, hi = max(gx0, visible[0]), min(gx1, visible[1])
    px0, px1 = p[0][0], p[-1][0]
    inside = [(x, y) for x, y in p if gx0 - 1e-9 <= x <= gx1 + 1e-9]
    sample = inside or p
    px = [x for x, _ in sample]
    py = np.array([y for _, y in sample])
    gy = _interp(g, px)
    err = np.abs(py - gy)
    scale = _scale(g, panel_scale)
    nonzero = np.abs(gy) > 1e-9
    mape = float(np.mean(err[nonzero] / np.abs(gy[nonzero])) * 100) if nonzero.any() else None

    overlap = max(0.0, min(px1, hi) - max(px0, lo))
    coverage = overlap / (hi - lo) if hi > lo else 1.0
    g_at_first, g_at_last = float(_interp(g, [px0])[0]), float(_interp(g, [px1])[0])
    p_first, p_last = p[0][1], p[-1][1]

    def pct(a, b):
        return abs(a - b) / abs(b) * 100 if abs(b) > 1e-9 else None

    ret_gt = g_at_last / g_at_first if abs(g_at_first) > 1e-9 else None
    ret_pred = p_last / p_first if abs(p_first) > 1e-9 else None
    return {
        "point_mae": float(err.mean()),
        "point_mape": mape,
        "nmae": float(err.mean() / scale),
        "points_outside_gt_range": len(p) - len(inside),
        "x_coverage": coverage,
        "coverage_range": [lo, hi],
        "initial_gt": g_at_first, "initial_pred": p_first, "initial_err_pct": pct(p_first, g_at_first),
        "final_gt": g_at_last, "final_pred": p_last, "final_err_pct": pct(p_last, g_at_last),
        "retention_gt": ret_gt, "retention_pred": ret_pred,
        "retention_err_pp": (abs(ret_pred - ret_gt) * 100 if ret_gt is not None and ret_pred is not None else None),
        "cycles_gt": gx1, "cycles_pred": px1,
        "n_gt": len(g), "n_pred": len(p),
    }


def _label_key(text) -> str:
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", str(text or "")).lower())


def label_match(a, b) -> str:
    ka, kb = _label_key(a), _label_key(b)
    if not ka or not kb:
        return "none"
    if ka == kb:
        return "exact"
    if ka in kb or kb in ka:
        return "partial"
    return "different"


# ── Matching ─────────────────────────────────────────────────────────────

def _assign(cost: np.ndarray) -> list[tuple[int, int]]:
    try:
        from scipy.optimize import linear_sum_assignment
        rows, cols = linear_sum_assignment(cost)
        return list(zip(rows.tolist(), cols.tolist()))
    except ImportError:  # greedy fallback
        pairs, used_r, used_c = [], set(), set()
        for r, c in sorted(((r, c) for r in range(cost.shape[0]) for c in range(cost.shape[1])),
                           key=lambda rc: cost[rc]):
            if r not in used_r and c not in used_c:
                pairs.append((r, c)); used_r.add(r); used_c.add(c)
        return pairs


def match_panel(gts: list[GTSeries], preds: list[PredSeries]) -> tuple[list[dict], list[GTSeries], list[PredSeries]]:
    """Pair curves of one panel. Returns (matches, unmatched gt, unmatched pred).

    ``rejected_gt`` (the fourth item of ``match_panel_detailed``) maps each
    unmatched ground-truth curve that had a candidate of the right kind to
    why it stayed unmatched: ``rejected_implausible`` when no candidate was
    close enough (a badly read curve rather than a missing one), or
    ``candidate_matched_elsewhere`` when its plausible candidate went to
    another workbook curve.
    """
    matches, miss_gt, miss_pred, _ = match_panel_detailed(gts, preds)
    return matches, miss_gt, miss_pred


def match_panel_detailed(gts: list[GTSeries], preds: list[PredSeries], visible=None):
    if not gts or not preds:
        return [], list(gts), list(preds), set()
    cap_ranges = {}
    for g in gts:
        if quantity_class(g.quantity) == "capacity":
            cap_ranges.setdefault(unit_key(g.unit), []).extend(y for _, y in g.points)
    scales = {unit: max(ys) - min(ys) for unit, ys in cap_ranges.items()}
    big = 1e6
    cost = np.full((len(gts), len(preds)), big)
    detail: dict[tuple[int, int], dict] = {}
    for i, g in enumerate(gts):
        for j, p in enumerate(preds):
            if quantity_class(g.quantity) != p.quantity:
                continue
            gu, pu = capacity_unit(g.unit), capacity_unit(p.unit)
            if gu and pu and gu[0] != pu[0]:
                continue
            if g.unit and p.unit and not (gu and pu) and unit_key(g.unit) != unit_key(p.unit):
                continue
            factor = pu[1] / gu[1] if gu and pu else 1
            scaled = replace(p, points=[(x, y * factor) for x, y in p.points]) if factor != 1 else p
            m = compare(g, scaled, scales.get(unit_key(g.unit)) if p.quantity == "capacity" else None, visible)
            lm = label_match(g.label, p.label)
            sample_match = label_match(g.label, p.sample)
            if sample_match == "exact" or (sample_match == "partial" and lm != "exact"):
                lm = sample_match
            has_identity = any(label_match(g.label, candidate.label) == "exact" or
                               label_match(g.label, candidate.sample) == "exact"
                               for candidate in preds if candidate.quantity == p.quantity)
            if has_identity and lm != "exact":
                continue
            c = m["nmae"] - (LABEL_BONUS if lm == "exact" else LABEL_BONUS / 2 if lm == "partial" else 0)
            # A prediction spanning almost none of the curve is not that curve.
            if m["x_coverage"] < 0.05 and lm != "exact":
                c += 1.0
            detail[(i, j)] = dict(m, label_match=lm, unit_factor=factor)
            if m["nmae"] <= MATCH_NMAE_LIMIT and m["points_outside_gt_range"] < m["n_pred"]:
                cost[i, j] = c
    matches, used_g, used_p = [], set(), set()
    rejected: set[int] = set()
    for i, j in _assign(cost):
        if cost[i, j] >= big:
            continue
        m = detail[(i, j)]
        g, p = gts[i], preds[j]
        matches.append({
            "gt": {"label": g.label, "quantity": g.quantity, "y_name": g.y_name, "unit": g.unit, "sheet": g.sheet,
                   "file": g.file, "header_row": g.header_row, "columns": g.source_columns},
            "pred": {"label": p.label, "property_fom": p.property_fom, "multi_fom": p.multi_fom,
                     "fragments": p.fragments, "panel": p.panel, "axis": p.axis, "unit": p.unit,
                     "sample": p.sample, "coordinate_source": p.coordinate_source},
            "fidelity": fidelity(g.points, [(x, y*m["unit_factor"]) for x,y in p.points], visible),
            "review_pair": bool(g.panel is None or m["label_match"] == "different" or
                                (m["label_match"] == "none" and
                                 (np.count_nonzero(cost[i, :] < big) > 1 or np.count_nonzero(cost[:, j] < big) > 1))),
            "quantity_class": quantity_class(g.quantity), **m,
        })
        used_g.add(i); used_p.add(j)
    had_candidate = {i for (i, _j) in detail}
    rejected |= {i for i in had_candidate if i not in used_g}
    # A curve whose only plausible reading went to another workbook curve was
    # not misread: it lost the assignment (often an unplotted twin column).
    return (matches, [g for i, g in enumerate(gts) if i not in used_g],
            [p for j, p in enumerate(preds) if j not in used_p],
            {id(gts[i]): "candidate_matched_elsewhere" if np.any(cost[i, :] < big) else "rejected_implausible"
             for i in rejected})


def _panel_key(figure: int, panel: str | None) -> tuple[int, str | None]:
    return figure, panel


def merge_fragments(preds: list[PredSeries]) -> list[PredSeries]:
    """Fold predicted series that share a panel, label and quantity into one.

    A model reading a stepped plot ("60 °C, 50 °C, 40 °C ...") tends to emit
    one short series per step, all labelled "Discharge". The legend says
    that is one curve, and so does the knowledge graph, so score it as one.
    Unlabelled series are left alone: nothing says they are the same curve.
    """
    merged: dict[tuple, PredSeries] = {}
    order: list[tuple] = []
    for p in preds:
        key = (p.figure, p.panel, _label_key(p.label), p.quantity, p.axis, p.sample,
               tuple(p.property_fom), unit_key(p.unit))
        if not key[2]:
            key = key + (id(p),)
        if key in merged:
            m = merged[key]
            seen = {x for x, _ in m.points}
            m.points = sorted(m.points + [pt for pt in p.points if pt[0] not in seen])
            m.fragments += 1
            m.multi_fom = m.multi_fom or p.multi_fom
            m.property_fom = list(dict.fromkeys(m.property_fom + p.property_fom))
        else:
            merged[key] = PredSeries(**{**vars(p), "points": list(p.points)})
            order.append(key)
    return [merged[k] for k in order]


MISS_REASONS = ("figure_not_predicted", "panel_not_predicted", "dual_axis_collapsed",
                "rejected_implausible", "candidate_matched_elsewhere", "no_prediction_of_that_kind")


@lru_cache(maxsize=1)
def _reviewed_extents():
    return json.loads(Path(__file__).with_name("reviewed_panels.json").read_text())


# A reviewed workbook column that the figure does not draw (a charge column
# beside the plotted discharge column, an efficiency column for a
# capacity-only panel). It is neither ground truth nor a miss.
NOT_PLOTTED = "not_plotted"


def _names_absent_curve(p: PredSeries, absent: list[dict]) -> bool:
    """A prediction of a curve the figure draws but the workbook leaves out."""
    return any(p.quantity == a["family"] and
               {label_match(a["label"], p.label), label_match(a["label"], p.sample)} & {"exact", "partial"}
               for a in absent)


def score_paper(gts: list[GTSeries], preds: list[PredSeries], doi: str = "",
                figures_available: set[int] | None = None) -> dict:
    """Score every figure/panel that has ground truth.

    ``figures_available`` restricts scoring to figures the digitizer could
    have seen (those with an image on disk); ground truth in other figures
    is reported under ``figures_without_image`` and left out of recall, so
    the number measures the digitizer rather than the collector.

    Only cycling-type predictions (capacity, efficiency, retention) take part:
    a CV curve or voltage profile the model also read in that figure is not a
    spurious cycling curve.

    ``reviewed_panels.json`` corrects the workbook before scoring: a sheet's
    panel, a column's quantity or sample label, or ``not_plotted`` for a
    column the figure does not draw; ``absent`` lists curves the figure draws
    but the workbook omits, whose predictions are then neither matched nor
    spurious.
    """
    review = _reviewed_extents().get(doi, {})
    corrected = []
    for g in gts:
        if g.supplementary or not g.figure:
            continue
        entry = review.get("sheets", {}).get(g.sheet, {})
        column = str(g.source_columns[1]) if g.source_columns else ""
        corrected.append(replace(g, panel=entry.get("panel", g.panel),
                                 quantity=entry.get("y_columns", {}).get(column, g.quantity),
                                 label=entry.get("labels", {}).get(column, g.label)))
    n_not_plotted = sum(1 for g in corrected if g.quantity == NOT_PLOTTED
                        and (figures_available is None or g.figure in figures_available))
    gts = [g for g in corrected if g.quantity in SCORED_QUANTITIES]
    all_figures = sorted({g.figure for g in gts})
    without_image = ([f for f in all_figures if f not in figures_available]
                     if figures_available is not None else [])
    n_gt_no_image = sum(1 for g in gts if g.figure in without_image)
    gts = [g for g in gts if g.figure not in without_image]
    gt_by_panel: dict[tuple[int, str | None], list[GTSeries]] = {}
    for g in gts:
        gt_by_panel.setdefault(_panel_key(g.figure, g.panel), []).append(g)
    pred_by_fig: dict[int, list[PredSeries]] = {}
    n_pred_other = 0
    for p in merge_fragments(preds):
        if p.quantity == "other":
            n_pred_other += 1
            continue
        pred_by_fig.setdefault(p.figure, []).append(p)

    panels = []
    all_matches, n_gt, n_pred_in_gt_panels, n_unreferenced = [], 0, 0, 0
    reasons: dict[str, int] = {r: 0 for r in MISS_REASONS}
    for (figure, panel), panel_gts in sorted(gt_by_panel.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        fig_preds = pred_by_fig.get(figure, [])
        gt_panels = {key[1] for key in gt_by_panel if key[0] == figure}
        # A workbook block without a panel letter can use otherwise unassigned
        # curves. A prediction in a named reference panel belongs to that panel.
        panel_preds = [p for p in fig_preds
                       if p.panel == panel or (panel is None and p.panel not in gt_panels)
                       or (len(gt_panels) == 1 and p.panel in (None, "main"))]
        absent = review.get("absent", {}).get(f"{figure}{panel or ''}", {}).get("series", [])
        unreferenced = [p for p in panel_preds if _names_absent_curve(p, absent)]
        panel_preds = [p for p in panel_preds if not any(p is u for u in unreferenced)]
        n_unreferenced += len(unreferenced)
        visible = review.get("x_limits", {}).get(f"{figure}{panel or ''}")
        matches, miss_gt, miss_pred, rejected = match_panel_detailed(panel_gts, panel_preds, visible)
        n_gt += len(panel_gts)
        n_pred_in_gt_panels += len(panel_preds)
        all_matches.extend(matches)
        multi_in_panel = any(p.multi_fom for p in panel_preds)
        unmatched = []
        for g in miss_gt:
            if not fig_preds:
                reason = "figure_not_predicted"
            elif not panel_preds:
                reason = "panel_not_predicted"
            elif id(g) in rejected:
                reason = rejected[id(g)]
            elif quantity_class(g.quantity) == "efficiency" and multi_in_panel:
                reason = "dual_axis_collapsed"
            else:
                reason = "no_prediction_of_that_kind"
            reasons[reason] += 1
            unmatched.append({"label": g.label, "quantity": g.quantity, "reason": reason})
        panels.append({
            "figure": figure, "panel": panel, "n_gt": len(panel_gts), "n_pred": len(panel_preds),
            "n_matched": len(matches),
            "unmatched_gt": unmatched,
            "unmatched_pred": [{"label": p.label, "quantity": p.quantity, "property_fom": p.property_fom} for p in miss_pred],
            "unreferenced_pred": [{"label": p.label, "quantity": p.quantity, "property_fom": p.property_fom}
                                  for p in unreferenced],
            "matches": matches,
        })
    figures_with_gt = sorted({f for f, _ in gt_by_panel})
    return {
        "doi": doi,
        "figures_with_gt": figures_with_gt,
        "figures_without_image": without_image,
        "figures_predicted": sorted(f for f in pred_by_fig if f in figures_with_gt),
        "n_gt_series": n_gt,
        "n_gt_series_no_image": n_gt_no_image,
        "n_gt_series_not_plotted": n_not_plotted,
        "n_pred_without_reference": n_unreferenced,
        "n_pred_series_in_gt_panels": n_pred_in_gt_panels,
        "n_pred_other_quantity": n_pred_other,
        "n_matched": len(all_matches),
        "n_pred_multi_fom": sum(1 for p in preds if p.multi_fom and p.figure in figures_with_gt),
        "n_pred_fragments_merged": sum(p.fragments - 1 for ps in pred_by_fig.values() for p in ps),
        "miss_reasons": reasons,
        "panels": panels,
    }


# ── Aggregation ──────────────────────────────────────────────────────────

def is_correct(match: dict, tolerance_pct: float = DEFAULT_TOLERANCE_PCT,
               min_coverage: float = DEFAULT_MIN_COVERAGE) -> bool:
    """A matched curve counts as correctly extracted when its values are within
    ``tolerance_pct`` (mean absolute percentage error; the normalised error is
    used for curves whose ground truth is zero) and it covers at least
    ``min_coverage`` of the curve's x range."""
    if match["x_coverage"] < min_coverage:
        return False
    if match["point_mape"] is not None:
        return match["point_mape"] <= tolerance_pct
    return match["nmae"] <= tolerance_pct / 100


def _metrics(tp: int, n_gt: int, n_pred: int) -> dict:
    return {
        "tp": tp, "fp": n_pred - tp, "fn": n_gt - tp,
        "precision": tp / n_pred if n_pred else None,
        "recall": tp / n_gt if n_gt else None,
        "f1": 2 * tp / (n_gt + n_pred) if n_gt + n_pred else None,
    }


def strict_counts(matches: list[dict], n_gt: int, n_pred: int,
                  tolerance_pct: float, min_coverage: float) -> dict:
    """Record-level TP/FP/FN in the sense of Gou et al. (2024): a curve is a
    true positive only if it is entirely correct; a wrong or spurious
    prediction is a false positive; a missing or wrong curve is a false
    negative. ``accuracy`` is TP over every curve involved (ground truth ∪
    predicted), i.e. the fraction of the union that came out right."""
    tp = sum(1 for m in matches if is_correct(m, tolerance_pct, min_coverage))
    union = n_gt + n_pred - tp
    return {**_metrics(tp, n_gt, n_pred),
            "accuracy": tp / union if union else None,
            "accuracy_among_matched": tp / len(matches) if matches else None}


def _predicted_property(pred: dict, family: str) -> str:
    """Credit at most one declared property of the family assigned to the curve."""
    candidates = {f for f in pred.get("property_fom") or [] if quantity_class(f) == family}
    return candidates.pop() if len(candidates) == 1 else "unresolved"


# A generic capacity name ("capacity", "specific capacity") states no direction,
# so it does not contradict a charge or discharge reference, nor the reverse.
GENERIC_CAPACITY = frozenset({"capacity", "specific_capacity"})
DIRECTIONAL_CAPACITY = frozenset({"charge_capacity", "discharge_capacity"})


def _capacity_basis(prop: str, unit) -> str | None:
    parsed = capacity_unit(unit)
    if parsed:
        return parsed[0]
    return "mass" if prop == "specific_capacity" else None


def _same_property(actual: str, reported: str, actual_unit=None, reported_unit=None) -> bool:
    """True when the reported name is the reference property or a generic name for it.

    A generic name pairs with a directional one only when neither unit (nor the
    mass basis that "specific" implies) puts them on different bases."""
    if actual == reported:
        return True
    if not ((actual in GENERIC_CAPACITY and reported in DIRECTIONAL_CAPACITY) or
            (actual in DIRECTIONAL_CAPACITY and reported in GENERIC_CAPACITY)):
        return False
    a, r = _capacity_basis(actual, actual_unit), _capacity_basis(reported, reported_unit)
    return a is None or r is None or a == r


def _property_metrics(panels: list[dict], tolerance_pct: float, min_coverage: float) -> tuple[dict, dict]:
    gt, pred, tp = Counter(), Counter(), Counter()
    for panel in panels:
        gt.update(u["quantity"] for u in panel["unmatched_gt"])
        pred.update(_predicted_property(u, u["quantity"]) for u in panel["unmatched_pred"])
        for m in panel["matches"]:
            actual = m["gt"]["quantity"]
            reported = _predicted_property(m["pred"], m["quantity_class"])
            if _same_property(actual, reported, m["gt"].get("unit"), m["pred"].get("unit")):
                reported = actual
            gt[actual] += 1
            pred[reported] += 1
            if actual == reported and is_correct(m, tolerance_pct, min_coverage):
                tp[actual] += 1
    properties = sorted(SCORED_QUANTITIES)
    if pred["unresolved"]:
        properties.append("unresolved")
    return ({q: _metrics(tp[q], gt[q], pred[q]) for q in properties},
            _metrics(sum(tp.values()), sum(gt.values()), sum(pred.values())))


def _q(values, fn):
    vals = [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    return fn(vals) if vals else None


def fidelity_summary(matches):
    usable = [m for m in matches if m.get("fidelity", {}).get("status") == "ok"]
    summary = {"curves": len(usable), "unscorable": len(matches)-len(usable),
               "reviewed_extents": sum(m["fidelity"]["extent_source"] == "reviewed_axis" for m in usable),
               "pairs_for_review": sum(bool(m.get("review_pair")) for m in matches),
               "coordinate_sources": dict(Counter(m["pred"].get("coordinate_source") or "unknown" for m in matches)),
               "density": {}, "by_unit": {}}
    for mode in ("6", "24", "all"):
        readings = [m["fidelity"]["samples"][mode] for m in usable]
        summary["density"][mode] = {key: _q([s[key] for s in readings], median) for key in
                                    ("points", "grid_coverage", "grid_mape")}
    groups = {}
    for m in usable:
        unit = unit_key(m["gt"]["unit"])
        if unit:
            groups.setdefault(unit, []).append(m["fidelity"]["samples"]["all"])
    for unit, readings in groups.items():
        summary["by_unit"][unit] = {key: {"median": _q([r[key] for r in readings], median),
                                         "n": sum(r[key] is not None for r in readings)}
                                    for key in ("grid_mae", "initial_abs", "final_abs", "transition_mae", "near_zero_mae")}
    return summary


def common_reference_fidelity(runs: dict[str, list[dict]], *, require_grid_mape: bool = False) -> tuple[int, dict]:
    """Compare numeric fidelity on the same unambiguous workbook curves in every run."""
    pairings = {}
    for name, papers in runs.items():
        refs = {}
        for paper in papers:
            for panel in paper["panels"]:
                for match in panel["matches"]:
                    if match["review_pair"] or match["fidelity"]["status"] != "ok":
                        continue
                    if require_grid_mape and match["fidelity"]["samples"]["all"]["grid_mape"] is None:
                        continue
                    g = match["gt"]
                    key = (paper["doi"], panel["figure"], g["file"], g["sheet"], g["header_row"],
                           tuple(g["columns"] or ()))
                    refs[key] = match
        pairings[name] = refs
    common = set.intersection(*(set(refs) for refs in pairings.values()))
    return len(common), {name: fidelity_summary([refs[key] for key in common]) for name, refs in pairings.items()}


def summarize(papers: list[dict], tolerance_pct: float = DEFAULT_TOLERANCE_PCT,
              min_coverage: float = DEFAULT_MIN_COVERAGE) -> dict:
    """Corpus-level numbers from ``score_paper`` results.

    Two views: *detection* (was the curve found and plausibly read — matched
    ÷ ground truth / ÷ predicted) and *strict* (was it extracted correctly —
    see ``strict_counts``), overall and per quantity class.
    """
    matches = [m for p in papers for panel in p["panels"] for m in panel["matches"]]
    n_gt = sum(p["n_gt_series"] for p in papers)
    n_pred = sum(p["n_pred_series_in_gt_panels"] for p in papers)
    n_match = len(matches)
    panels = [panel for p in papers for panel in p["panels"]]
    gt_by_class = {q: sum(1 for m in matches if m["quantity_class"] == q)
                   + sum(1 for panel in panels for u in panel["unmatched_gt"] if quantity_class(u["quantity"]) == q)
                   for q in ("capacity", "efficiency", "retention")}
    pred_by_class = {q: sum(1 for m in matches if m["quantity_class"] == q)
                     + sum(1 for panel in panels for u in panel["unmatched_pred"] if u["quantity"] == q)
                     for q in ("capacity", "efficiency", "retention")}

    def block(ms, n_gt_q=None, n_pred_q=None):
        return {
            "n": len(ms),
            "strict": strict_counts(ms, n_gt_q if n_gt_q is not None else n_gt,
                                    n_pred_q if n_pred_q is not None else n_pred,
                                    tolerance_pct, min_coverage),
            "point_mape_median": _q([m["point_mape"] for m in ms], median),
            "point_mape_mean": _q([m["point_mape"] for m in ms], mean),
            "nmae_median": _q([m["nmae"] for m in ms], median),
            "within_5pct": _q([m["point_mape"] is not None and m["point_mape"] <= 5 for m in ms], mean),
            "within_10pct": _q([m["point_mape"] is not None and m["point_mape"] <= 10 for m in ms], mean),
            "initial_err_pct_median": _q([m["initial_err_pct"] for m in ms], median),
            "final_err_pct_median": _q([m["final_err_pct"] for m in ms], median),
            "retention_err_pp_median": _q([m["retention_err_pp"] for m in ms], median),
            "x_coverage_median": _q([m["x_coverage"] for m in ms], median),
            "label_exact_rate": _q([m["label_match"] == "exact" for m in ms], mean),
            "points_per_series_median": _q([m["n_pred"] for m in ms], median),
        }

    def total_if_recorded(key, measure=sum):
        if all(key in p for p in papers):
            return measure([p[key] for p in papers])
        return None

    detection = _metrics(n_match, n_gt, n_pred)
    by_property, property_micro = _property_metrics(panels, tolerance_pct, min_coverage)
    reasons = {r: sum(p.get("miss_reasons", {}).get(r, 0) for p in papers) for r in MISS_REASONS}
    unclassified = n_gt - n_match - sum(reasons.values())
    if unclassified > 0:
        reasons["cause_unrecorded"] = unclassified
    return {
        "papers": len(papers),
        "figures_with_gt": sum(len(p["figures_with_gt"]) for p in papers),
        "figures_without_image": total_if_recorded("figures_without_image", lambda groups: sum(map(len, groups))),
        "gt_series_no_image": total_if_recorded("n_gt_series_no_image"),
        "gt_series_not_plotted": total_if_recorded("n_gt_series_not_plotted"),
        "pred_series_without_reference": total_if_recorded("n_pred_without_reference"),
        "figures_predicted": sum(len(p["figures_predicted"]) for p in papers),
        "miss_reasons": reasons,
        "pred_series_other_quantity": total_if_recorded("n_pred_other_quantity"),
        "panels_with_gt": len(panels),
        "panel_recall": sum(bool(p["n_pred"]) for p in panels) / len(panels) if panels else None,
        "fidelity": fidelity_summary(matches),
        "panels_with_a_match": sum(1 for panel in panels if panel["n_matched"]),
        "gt_series": n_gt, "pred_series_in_gt_panels": n_pred, "matched": n_match,
        "series_recall": detection["recall"], "series_precision": detection["precision"],
        "series_f1": detection["f1"],
        "tolerance_pct": tolerance_pct, "min_coverage": min_coverage,
        "strict": strict_counts(matches, n_gt, n_pred, tolerance_pct, min_coverage),
        "by_property": by_property, "property_micro": property_micro,
        "pred_series_multi_fom": sum(p["n_pred_multi_fom"] for p in papers),
        "pred_fragments_merged": total_if_recorded("n_pred_fragments_merged"),
        "all": block(matches),
        "by_quantity": {q: block([m for m in matches if m["quantity_class"] == q], gt_by_class[q], pred_by_class[q])
                        for q in ("capacity", "efficiency", "retention")},
    }


def _fmt(v, pct=False, digits=1, suffix=""):
    if v is None:
        return "–"
    if isinstance(v, bool):
        return str(v)
    if pct:
        return f"{v * 100:.0f}%"
    return f"{v:.{digits}f}{suffix}"


def _property_table(summary: dict) -> list[str]:
    lines = [
        "### Per-property extraction",
        "",
        "Each true positive has the correct property label and passes the strict curve criteria. "
        "A generic capacity name (capacity, specific capacity) counts as the charge or discharge "
        "capacity it was paired with, unless the units put them on different bases. "
        "The micro-average pools curve counts across properties.",
        "",
        "| Property | Ground truth | Predicted | TP | FP | FN | Precision | Recall | F1 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for prop, row in [*summary["by_property"].items(), ("micro-average", summary["property_micro"])]:
        tp, fp, fn = row["tp"], row["fp"], row["fn"]
        rates = [f"{row[k]:.1%}" if row[k] is not None else "–" for k in ("precision", "recall", "f1")]
        name = prop.replace("_", " ").capitalize()
        lines.append(f"| {name} | {tp + fn} | {tp + fp} | {tp} | {fp} | {fn} | " + " | ".join(rates) + " |")
    return lines


def render_summary(summary: dict, title: str = "") -> str:
    s = summary
    st = s["strict"]
    lines = [f"## {title}" if title else "## Source-Data benchmark", ""]
    lines += [
        f"- papers: {s['papers']}, figures with ground truth: {s['figures_with_gt']} "
        f"(predicted for {s['figures_predicted']}), panels: {s['panels_with_gt']} "
        f"({s['panels_with_a_match']} with ≥1 matched curve)",
        f"- curves: {s['gt_series']} ground truth, {s['pred_series_in_gt_panels']} predicted in those panels, "
        f"{s['matched']} matched",
        f"- detection (matched, i.e. found and plausibly read): recall {_fmt(s['series_recall'], True)}, "
        f"precision {_fmt(s['series_precision'], True)}, F1 {_fmt(s['series_f1'], True)}",
        f"- strict (correct within {s['tolerance_pct']:g}% MAPE over ≥{s['min_coverage'] * 100:.0f}% of the curve): "
        f"TP {st['tp']}, FP {st['fp']}, FN {st['fn']} → precision {_fmt(st['precision'], True)}, "
        f"recall {_fmt(st['recall'], True)}, F1 {_fmt(st['f1'], True)}, "
        f"accuracy {_fmt(st['accuracy'], True)} (correct ÷ ground truth ∪ predicted); "
        f"{_fmt(st['accuracy_among_matched'], True)} of matched curves are correct",
        f"- predicted series carrying two y-quantities (dual axis collapsed): {s['pred_series_multi_fom']}; "
        f"same-label fragments merged before matching: {_fmt(s['pred_fragments_merged'], digits=0)}; "
        f"non-cycling series ignored: {_fmt(s['pred_series_other_quantity'], digits=0)}",
        "- misses by cause: " + ", ".join(
            f"{k.replace('_', ' ')} {v}" for k, v in s.get("miss_reasons", {}).items()),
        (f"- not benchmarkable (no figure image on disk): {_fmt(s['figures_without_image'], digits=0)} figure(s), "
         f"{_fmt(s['gt_series_no_image'], digits=0)} curve(s) — excluded from the numbers above"),
        (f"- reviewed exclusions (`reviewed_panels.json`): {_fmt(s.get('gt_series_not_plotted'), digits=0)} "
         f"workbook column(s) the figure does not draw; {_fmt(s.get('pred_series_without_reference'), digits=0)} "
         f"predicted curve(s) the figure draws but the workbook omits — excluded from the numbers above"),
        "",
        *_property_table(s),
        "",
        "### Curve-family results",
        "",
        "| quantity | GT | predicted | matched | correct (TP) | strict precision | strict recall | strict F1 | accuracy |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, b in [("all", s["all"])] + list(s["by_quantity"].items()):
        t = b["strict"]
        lines.append(
            f"| {name} | {t['tp'] + t['fn']} | {t['tp'] + t['fp']} | {b['n']} | {t['tp']} | "
            f"{_fmt(t['precision'], True)} | {_fmt(t['recall'], True)} | {_fmt(t['f1'], True)} | "
            f"{_fmt(t['accuracy'], True)} |")
    lines += [
        "",
        "Value errors over matched curves:",
        "",
        "| quantity | matched | median MAPE | ≤5% | ≤10% | median NMAE | initial err | final err | retention err (pp) | x coverage | label exact | pts/series |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, b in [("all", s["all"])] + list(s["by_quantity"].items()):
        lines.append(
            f"| {name} | {b['n']} | {_fmt(b['point_mape_median'], suffix='%')} | {_fmt(b['within_5pct'], True)} | "
            f"{_fmt(b['within_10pct'], True)} | {_fmt(b['nmae_median'], digits=3)} | "
            f"{_fmt(b['initial_err_pct_median'], suffix='%')} | {_fmt(b['final_err_pct_median'], suffix='%')} | "
            f"{_fmt(b['retention_err_pp_median'])} | {_fmt(b['x_coverage_median'], True)} | "
            f"{_fmt(b['label_exact_rate'], True)} | {_fmt(b['points_per_series_median'], digits=0)} |")
    if "fidelity" in s:
        f = s["fidelity"]
        lines += ["", "### Full-curve fidelity", "",
                  f"Panel recall {_fmt(s['panel_recall'], True)}. Fixed-grid scores available for {f['curves']} "
                  f"matches ({f['reviewed_extents']} with reviewed plot limits). {f['unscorable']} unscorable. "
                  f"{f['pairs_for_review']} pairings flagged for review.",
                  "", "| Point budget | Median points used | Median grid coverage | Median grid MAPE |",
                  "|---|---:|---:|---:|"]
        for mode, row in f["density"].items():
            lines.append(f"| {mode} | {_fmt(row['points'])} | {_fmt(row['grid_coverage'], True)} | "
                         f"{_fmt(row['grid_mape'], suffix='%')} |")
        lines += ["", "Median absolute errors in reference units. Parentheses give contributing curves.", "",
                  "| Unit | Grid | First | Last | Abrupt transitions | Near zero |", "|---|---:|---:|---:|---:|"]
        for unit, row in f["by_unit"].items():
            values = [f"{_fmt(v['median'], digits=3)} ({v['n']})" for v in row.values()]
            lines.append("| " + " | ".join([unit, *values]) + " |")
    return "\n".join(lines)


def render_paper(result: dict, tolerance_pct: float = DEFAULT_TOLERANCE_PCT,
                 min_coverage: float = DEFAULT_MIN_COVERAGE) -> str:
    matches = [m for panel in result["panels"] for m in panel["matches"]]
    n_ok = sum(1 for m in matches if is_correct(m, tolerance_pct, min_coverage))
    excluded = [f"{n} {what}" for n, what in ((result.get("n_gt_series_not_plotted"), "unplotted workbook column(s)"),
                                              (result.get("n_pred_without_reference"), "prediction(s) without a workbook column"))
                if n]
    lines = [f"### {result['doi']}  —  {result['n_matched']}/{result['n_gt_series']} curves matched, "
             f"{n_ok} correct, {len(result['figures_predicted'])}/{len(result['figures_with_gt'])} figures predicted"
             + (f" (excluded after review: {', '.join(excluded)})" if excluded else "")]
    lines.append("")
    lines.append("| fig | panel | GT label | curve family | prediction | curve ok | MAPE | NMAE | initial | final | ret. err (pp) | coverage | pts |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for panel in result["panels"]:
        for m in panel["matches"]:
            ok = "✓" if is_correct(m, tolerance_pct, min_coverage) else "✗"
            if m.get("review_pair"):
                ok += " (review pairing)"
            lines.append(
                f"| {panel['figure']} | {panel['panel'] or '–'} | {m['gt']['label'] or m['gt']['y_name']} | "
                f"{m['quantity_class']} | {m['pred']['label'] or '–'}{' ⚠dual' if m['pred']['multi_fom'] else ''}"
                f"{' (×' + str(m['pred']['fragments']) + ')' if m['pred'].get('fragments', 1) > 1 else ''} | {ok} | "
                f"{_fmt(m['point_mape'], suffix='%')} | {_fmt(m['nmae'], digits=3)} | "
                f"{_fmt(m['initial_gt'])}→{_fmt(m['initial_pred'])} | {_fmt(m['final_gt'])}→{_fmt(m['final_pred'])} | "
                f"{_fmt(m['retention_err_pp'])} | {_fmt(m['x_coverage'], True)} | {m['n_pred']} |")
        for u in panel["unmatched_gt"]:
            why = u.get("reason", "cause unrecorded").replace("_", " ")
            lines.append(f"| {panel['figure']} | {panel['panel'] or '–'} | {u['label'] or '–'} | "
                         f"{quantity_class(u['quantity'])} | **missing** ({why}) | | | | | | | | |")
        for u in panel["unmatched_pred"]:
            lines.append(f"| {panel['figure']} | {panel['panel'] or '–'} | – | {u['quantity']} | "
                         f"{u['label'] or '–'} (spurious) | | | | | | | | |")
        for u in panel.get("unreferenced_pred", []):
            lines.append(f"| {panel['figure']} | {panel['panel'] or '–'} | – | {u['quantity']} | "
                         f"{u['label'] or '–'} (not in workbook; excluded) | | | | | | | | |")
    return "\n".join(lines)


# ── Loading ground truth and predictions from a paper directory ──────────

def load_ground_truth(paper_dir: Path) -> list[GTSeries]:
    """Parse the paper's workbooks, or reuse ``ground_truth.json`` when it is current.

    Parsing a 40 MB Source Data workbook takes seconds; ``parse`` writes the
    result once and ``score`` reads that unless a workbook is newer.
    """
    record = json.loads((paper_dir / "article.json").read_text())
    files = [paper_dir / rel for rel in record.get("source_data_files", [])]
    cache = paper_dir / "ground_truth.json"
    if cache.exists() and all(f.exists() and f.stat().st_mtime <= cache.stat().st_mtime for f in files):
        try:
            cached = json.loads(cache.read_text())
            if cached.get("parse_version") == PARSE_VERSION:
                return [GTSeries.from_dict(d) for d in cached["series"]]
        except (KeyError, TypeError, ValueError) as e:
            logger.warning("Ignoring unreadable %s: %s", cache, e)
    out: list[GTSeries] = []
    for f in files:
        out.extend(parse_source_data(f))
    from libs.supplementary.manifest import save
    save(cache, {"doi": record.get("doi", paper_dir.name), "parse_version": PARSE_VERSION,
                 "series": [s.to_dict() for s in out]}, indent=None)
    return out


def load_digitizer_predictions(paper_dir: Path, model_slug: str) -> list[PredSeries]:
    out: list[PredSeries] = []
    for path in sorted((paper_dir / "pred" / model_slug).glob("Fig*_vlm.json")):
        m = re.match(r"Fig(\d+)_vlm\.json", path.name)
        if m:
            out.extend(predictions_from_vlm_result(int(m.group(1)), json.loads(path.read_text())))
    return out


def model_slug(vlm_model: str) -> str:
    return re.sub(r"[^A-Za-z0-9.]+", "_", vlm_model).strip("_")


__all__ = [
    "PredSeries", "compare", "match_panel", "match_panel_detailed", "merge_fragments", "score_paper",
    "summarize", "render_summary", "MISS_REASONS", "is_correct", "strict_counts",
    "DEFAULT_TOLERANCE_PCT", "DEFAULT_MIN_COVERAGE",
    "render_paper", "predictions_from_vlm_result", "predictions_from_extracted_data",
    "load_ground_truth", "load_digitizer_predictions", "model_slug", "label_match",
    "quantity_class", "MATCH_NMAE_LIMIT",
]
