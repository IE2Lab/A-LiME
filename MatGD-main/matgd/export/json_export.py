from __future__ import annotations

import json
from pathlib import Path

from matgd.models import GraphResult


def write_json(result: GraphResult, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
