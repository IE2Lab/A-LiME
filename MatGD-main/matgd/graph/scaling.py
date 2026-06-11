from __future__ import annotations

from matgd.models import Axis, Series
from matgd.ocr.axis_ocr import AxisCalibration


def apply_normalized_scaling(
    series: list[Series],
    data_bbox: tuple[int, int, int, int],
    x_range: tuple[float, float] | None = None,
    y_range: tuple[float, float] | None = None,
    x_calibration: AxisCalibration | None = None,
    y_calibration: AxisCalibration | None = None,
) -> tuple[Axis, Axis, list[Series]]:
    left, top, right, bottom = data_bbox
    width = max(1, right - left)
    height = max(1, bottom - top)

    for item in series:
        scaled = []
        for px, py in item.pixel_points:
            x = (px - left) / width
            y = 1.0 - ((py - top) / height)
            if x_calibration is not None:
                x = x_calibration.value_at(px)
            elif x_range is not None:
                x = x_range[0] + x * (x_range[1] - x_range[0])
            if y_calibration is not None:
                y = y_calibration.value_at(py)
            elif y_range is not None:
                y = y_range[0] + y * (y_range[1] - y_range[0])
            scaled.append((float(x), float(y)))
        item.points = scaled

    x_axis = Axis(
        scale="linear" if x_range is not None or x_calibration is not None else "normalized",
        tick_values=(
            x_calibration.tick_values
            if x_calibration is not None
            else list(x_range) if x_range is not None else []
        ),
        tick_pixels=x_calibration.tick_pixels if x_calibration is not None else [],
    )
    y_axis = Axis(
        scale="linear" if y_range is not None or y_calibration is not None else "normalized",
        tick_values=(
            y_calibration.tick_values
            if y_calibration is not None
            else list(y_range) if y_range is not None else []
        ),
        tick_pixels=y_calibration.tick_pixels if y_calibration is not None else [],
    )
    return x_axis, y_axis, series
