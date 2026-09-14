"""Fetch the EMMO battery/electrochemistry domain modules and pin the alignment.

EMMO class IRIs are UUID-based (``battery_68ed592a_...``), so the alignment of
A-LiME classes to EMMO is kept as *labels* in ``mappings/emmo_battery.json``
and resolved against a local copy of the ontology once. ``fetch_emmo``
downloads the domain modules (following ``owl:imports`` within the EMMO
domain namespaces, skipping core EMMO which is large and holds none of the
battery terms); ``resolve_emmo_mapping`` in ``ontology`` then fills in the
IRIs. The downloaded files live in ``ontology/external/`` and are not
committed; the resolved JSON is.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from rdflib import Graph, OWL

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
EXTERNAL_DIR = PROJECT_ROOT / "ontology" / "external"
EMMO_ROOTS = {
    "battery.ttl": "https://raw.githubusercontent.com/emmo-repo/domain-battery/master/battery.ttl",
    "electrochemistry.ttl": "https://raw.githubusercontent.com/emmo-repo/domain-electrochemistry/master/electrochemistry.ttl",
}


def _download(url: str, target: Path) -> bool:
    """curl a Turtle document; returns False (and removes the file) on a 404 stub."""
    result = subprocess.run(
        ["curl", "-sSL", "-H", "Accept: text/turtle", "-o", str(target), url],
        capture_output=True, text=True,
    )
    if result.returncode != 0 or not target.exists() or target.stat().st_size < 100:
        target.unlink(missing_ok=True)
        return False
    return True


def fetch_emmo(target_dir: Path = EXTERNAL_DIR, roots: dict | None = None) -> list[Path]:
    """Download the EMMO domain modules; returns the Turtle files obtained."""
    target_dir.mkdir(parents=True, exist_ok=True)
    roots = roots or EMMO_ROOTS
    queue: list[Path] = []
    for name, url in roots.items():
        path = target_dir / name
        if path.exists() or _download(url, path):
            queue.append(path)
    seen: set[Path] = set()
    while queue:
        path = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        try:
            graph = Graph().parse(str(path), format="turtle")
        except Exception:
            continue
        for _, _, imported in graph.triples((None, OWL.imports, None)):
            iri = str(imported)
            if "/domain/" not in iri:
                continue   # core EMMO
            name = iri.rstrip("/").split("/")[-1] + ".ttl"
            out = target_dir / name
            if out.exists() or _download(iri, out):
                queue.append(out)
    return sorted(seen)


def local_emmo_files(target_dir: Path = EXTERNAL_DIR) -> list[Path]:
    return sorted(target_dir.glob("*.ttl")) if target_dir.exists() else []
