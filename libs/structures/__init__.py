"""Local crystal structures and their provenance. No network or model calls."""

import hashlib
import json
from pathlib import Path, PurePosixPath

FORMATS = ("cif", "vasp", "poscar", "contcar")
SOURCES = "electrode_structure_sources.json"


def structure_id(digest, block):
    """Stable across imports, paths and electrode aliases."""
    return hashlib.sha256(f"{digest}:{block or ''}".encode()).hexdigest()


def reference_links(table, rows):
    """Only reviewed references shared by every compatible lookup row."""
    path = Path(table).with_name(SOURCES)
    if not rows or not path.is_file():
        return []
    links = []
    for item in json.loads(path.read_text()):
        key = item["lookup"]
        if not {"category", "composition", "structure_type", "space_group_no"} <= key.keys():
            continue
        if key["structure_type"] and all(all(r.get(k) == v for k, v in key.items()) for r in rows):
            links.append({"structure_id": structure_id(item["sha256"], item["block"]),
                          **{k: item[k] for k in ("material_id", "kind", "doi", "source")}})
    return links


def structure_format(filename):
    path = PurePosixPath(str(filename).replace("\\", "/").lower())
    suffix = path.suffix.lstrip(".")
    if suffix in FORMATS:
        return suffix
    if path.name in ("poscar", "contcar"):
        return path.name
    return None
