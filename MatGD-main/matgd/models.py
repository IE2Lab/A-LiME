from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Axis:
    label: str | None = None
    unit: str | None = None
    scale: str = "normalized"
    tick_values: list[float] = field(default_factory=list)
    tick_pixels: list[float] = field(default_factory=list)


@dataclass
class Series:
    label: str | None
    color: tuple[int, int, int]
    points: list[tuple[float, float]]
    pixel_points: list[tuple[int, int]]
    confidence: float


@dataclass
class GraphResult:
    source: str
    bbox: tuple[int, int, int, int]
    data_bbox: tuple[int, int, int, int]
    x_axis: Axis
    y_axis: Axis
    series: list[Series]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
