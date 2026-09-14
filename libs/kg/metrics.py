"""Scalar performance metrics derived from a digitized series.

The curve itself stays in the JSON; the graph carries the few numbers a
query actually filters on. Metrics are only derived when they mean
something: retention needs a capacity-like y plotted against cycle number
or time, a mean needs an efficiency-like y. Everything else gets the
point count and the x/y extents.
"""

from __future__ import annotations

import math

CAPACITY_LIKE = frozenset({
    "specific_capacity", "discharge_capacity", "charge_capacity",
    "areal_capacity", "volumetric_capacity",
    "specific_capacitance", "areal_capacitance", "volumetric_capacitance",
    "capacity_retention", "capacitance_retention",
})
EFFICIENCY_LIKE = frozenset({"coulombic_efficiency", "energy_efficiency", "voltage_efficiency"})
SEQUENTIAL_X = frozenset({"cycle_number", "time"})


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        try:
            number = float(value.replace(",", "").strip())
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def numeric_points(data_points) -> list[tuple[float, float]]:
    """``[{"x", "y"}, ...]`` or ``[[x, y], ...]`` -> finite ``(x, y)`` pairs, in x order."""
    points = []
    for raw in data_points or []:
        if isinstance(raw, dict):
            x, y = _number(raw.get("x")), _number(raw.get("y"))
        elif isinstance(raw, (list, tuple)) and len(raw) >= 2:
            x, y = _number(raw[0]), _number(raw[1])
        else:
            continue
        if x is not None and y is not None:
            points.append((x, y))
    points.sort(key=lambda p: p[0])
    return points


def series_metrics(points, x_quantity=None, property_fom=()) -> dict:
    """Derive ``pointCount``, extents and, when meaningful, initial/final/retention.

    ``points`` are ``(x, y)`` pairs as returned by ``numeric_points``.
    """
    metrics: dict = {"pointCount": len(points)}
    if not points:
        return metrics
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    metrics.update(xMin=min(xs), xMax=max(xs), yMin=min(ys), yMax=max(ys))

    if x_quantity not in SEQUENTIAL_X:
        return metrics
    fom = set(property_fom or ())
    if fom & CAPACITY_LIKE:
        initial, final = points[0][1], points[-1][1]
        metrics.update(initialValue=initial, finalValue=final)
        if initial > 0:
            metrics["retention"] = final / initial
        if x_quantity == "cycle_number":
            metrics["cycleCount"] = max(xs)
    if fom & EFFICIENCY_LIKE:
        metrics["meanValue"] = sum(ys) / len(ys)
        if x_quantity == "cycle_number":
            metrics.setdefault("cycleCount", max(xs))
    return metrics
