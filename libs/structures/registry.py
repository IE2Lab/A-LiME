"""Archive originals once and keep the evidence for every occurrence."""

import csv
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zipfile

from libs.SMILES.name_class import formula_counts
from libs.supplementary.manifest import checksum, locked, reusable, save
from . import FORMATS, SOURCES, structure_format, structure_id
from .parse import parse

DATA = Path(__file__).resolve().parents[2] / "data"
MAX_BYTES = 16 * 1024**2
MAX_ARCHIVE_BYTES = 128 * 1024**2
KINDS = ("supplementary", "refinement_table", "experimental_reference",
         "computational_reference", "generated_model")


def _compatible(model, row):
    """Screen candidates only. Composition and symmetry cannot establish identity."""
    if row.get("space_group") == "not_applicable" or model["symmetry_disagreement"]:
        return False
    group = row.get("space_group_no")
    if group and group != str(model["computed_symmetry"]["number"]):
        return False
    nominal = formula_counts(row["composition"])
    actual = model["cell_composition"]
    if not nominal or nominal.keys() != actual.keys() or min(nominal.values()) <= 0:
        return False
    # Allow small differences from printed occupancies, never round the source.
    n, a = sum(nominal.values()), sum(actual.values())
    return all(abs(nominal[k] / n - actual[k] / a) <= 0.001 for k in actual)


def _links(model, digest, block, table, reviews):
    matches = [r for r in table if _compatible(model, r)]
    links = []
    for item in reviews:
        if (item["sha256"], item["block"]) != (digest, block):
            continue
        lookup = item["lookup"]
        if not {"composition", "category", "structure_type", "space_group_no"} <= lookup.keys():
            raise ValueError("Incomplete reviewed lookup key")
        rows = [r for r in matches if all(r.get(k) == v for k, v in lookup.items())]
        if not rows or not lookup["structure_type"] or item["kind"] not in KINDS:
            raise ValueError("Reviewed structure conflicts with lookup or symmetry")
        links.append({**item, "aliases": sorted({r["abbr"] for r in rows if r["abbr"]})})
    candidates = [{k: r[k] for k in ("abbr", "category", "composition", "structure_type")}
                  for r in matches]
    return candidates, links


def _archive(path, data):
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(data)
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


class Registry:
    def __init__(self, root=DATA / "structures", *, table=DATA / "cathode_anode_list.csv",
                 reviews=DATA / SOURCES):
        self.root = Path(root)
        with Path(table).open(encoding="utf-8-sig", newline="") as stream:
            self.table = list(csv.DictReader(stream))
        self.reviews = json.loads(Path(reviews).read_text()) if reviews else []

    def _store(self, data, fmt, block, model, source):
        digest = hashlib.sha256(data).hexdigest()
        identity = structure_id(digest, block)
        raw = Path("raw") / f"{digest}.{fmt}"
        output = Path("models") / f"{identity}.json"
        candidates, links = _links(model, digest, block, self.table, self.reviews)
        index = self.root / "registry.json"
        with locked(self.root / ".lock"):
            registry = json.loads(index.read_text()) if index.exists() else {"version": 1, "structures": {}}
            previous = registry["structures"].get(identity, {})
            sources = previous.get("sources", [])
            if source not in sources:
                sources.append(source)
            _archive(self.root / raw, data)
            (self.root / output.parent).mkdir(exist_ok=True)
            save(self.root / output, {"structure_id": identity, **model})
            registry["structures"][identity] = {
                "sha256": digest, "block": block, "original": str(raw), "model": str(output),
                "cell_composition": model["cell_composition"], "site_count": len(model["sites"]),
                "reported_symmetry": model["reported_symmetry"], "computed_symmetry": model["computed_symmetry"],
                "symmetry_disagreement": model["symmetry_disagreement"],
                "sources": sources, "candidates": candidates, "reviewed_links": links,
            }
            save(index, registry)
        return identity

    def ingest(self, data, fmt, source):
        """One result per model or failed block. Identical bytes retain all sources."""
        if len(data) > MAX_BYTES or fmt not in FORMATS:
            raise ValueError("Unsupported or oversized structure")
        results = []
        for block, model, error in parse(data, fmt):
            result = {"block": block}
            if error:
                result["error"] = error
            else:
                result["structure_id"] = self._store(data, fmt, block, model, source)
            results.append(result)
        return results

    def file(self, path, source, *, fmt=None, formats=FORMATS):
        path = Path(path)
        fmt = fmt or ("zip" if path.suffix.lower() == ".zip" else structure_format(path.name))
        if fmt == "zip":
            return self._zip(path, source, formats)
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("Oversized structure")
        return self.ingest(path.read_bytes(), fmt, source)

    def _zip(self, path, source, formats):
        # Never extract member paths to disk or recurse into nested archives.
        results = []
        total = 0
        if "asset_sha256" not in source:
            source = {**source, "asset_sha256": checksum(path)}
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                fmt = structure_format(info.filename)
                if (not fmt or fmt not in formats or info.is_dir()
                        or info.filename.startswith("__MACOSX/")):
                    continue
                total += info.file_size
                if total > MAX_ARCHIVE_BYTES or len(results) >= 500:
                    results.append({"error": "Archive structure limit exceeded"})
                    break
                try:
                    if info.file_size > MAX_BYTES or info.file_size > 1000 * max(info.compress_size, 1):
                        raise ValueError("Oversized archive member")
                    data = archive.read(info)
                    items = self.ingest(data, fmt, {**source, "member": info.filename})
                except (ValueError, RuntimeError, IndexError, KeyError, ArithmeticError, zipfile.BadZipFile) as exc:
                    items = [{"error": type(exc).__name__}]
                results.extend({"member": info.filename, **r} for r in items)
        return results

    def asset(self, directory, doi, asset, *, formats=FORMATS):
        if asset.get("parent_doi") != doi or not reusable(directory, asset):
            raise ValueError("Supplement identity or checksum mismatch")
        source = {"doi": doi, "kind": "supplementary", "asset_id": asset["id"],
                  "asset_sha256": asset["sha256"], "license": asset.get("license"),
                  "filename": asset.get("original_filename")}
        return self.file(directory / asset["path"], source, fmt=asset["format"], formats=formats)
