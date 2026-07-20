from __future__ import annotations

from pathlib import Path

import pandas as pd

from matgd.models import GraphResult


def write_series_csvs(result: GraphResult, output_dir: Path, stem: str) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for index, series in enumerate(result.series):
        rows = [
            {
                "x": x,
                "y": y,
                "pixel_x": px,
                "pixel_y": py,
                "label": series.label or f"series_{index}",
                "color_r": series.color[0],
                "color_g": series.color[1],
                "color_b": series.color[2],
                "confidence": series.confidence,
            }
            for (x, y), (px, py) in zip(series.points, series.pixel_points)
        ]
        pd.DataFrame(rows).to_csv(output_dir / f"{stem}_series_{index}.csv", index=False)
