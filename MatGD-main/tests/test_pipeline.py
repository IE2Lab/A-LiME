from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from matgd.pipeline import extract_graph


def test_extract_graph_detects_synthetic_line(tmp_path: Path) -> None:
    image = np.full((300, 420, 3), 255, dtype=np.uint8)
    cv2.line(image, (60, 250), (380, 250), (0, 0, 0), 2)
    cv2.line(image, (60, 30), (60, 250), (0, 0, 0), 2)
    cv2.line(image, (70, 230), (360, 70), (220, 40, 40), 3)
    path = tmp_path / "line.png"
    cv2.imwrite(str(path), cv2.cvtColor(image, cv2.COLOR_RGB2BGR))

    result = extract_graph(path, min_cluster_pixels=10)

    assert result.series
    assert len(result.series[0].points) > 10
    assert result.x_axis.scale == "normalized"
    assert result.y_axis.scale == "normalized"


def test_extract_graph_detects_marker_series(tmp_path: Path) -> None:
    image = np.full((360, 520, 3), 255, dtype=np.uint8)
    cv2.rectangle(image, (70, 30), (480, 310), (0, 0, 0), 2)
    red_points = [(100, 280), (150, 245), (220, 210), (300, 180), (400, 150)]
    black_points = [(100, 245), (150, 210), (220, 165), (310, 125), (430, 90)]
    for start, end in zip(red_points, red_points[1:]):
        cv2.line(image, start, end, (230, 30, 30), 3)
    for point in red_points:
        cv2.circle(image, point, 10, (230, 30, 30), -1)
    for start, end in zip(black_points, black_points[1:]):
        cv2.line(image, start, end, (0, 0, 0), 3)
    for x, y in black_points:
        cv2.rectangle(image, (x - 9, y - 9), (x + 9, y + 9), (0, 0, 0), -1)

    path = tmp_path / "markers.png"
    cv2.imwrite(str(path), cv2.cvtColor(image, cv2.COLOR_RGB2BGR))

    result = extract_graph(
        path,
        method="markers",
        x_range=(0, 10),
        y_range=(0, 100),
        reject_legend=False,
    )

    labels = {series.label: len(series.points) for series in result.series}
    assert labels["red_markers"] == 5
    assert labels["black_markers"] == 5
    assert result.x_axis.scale == "linear"
    assert result.y_axis.scale == "linear"
