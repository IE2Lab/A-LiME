"""Track changes in A-LiME's main and supplementary extractions, offline.

    python corpus_growth.py
    python corpus_growth.py --out reports/my_growth

First use reconstructs approximate dates from surviving documents. Subsequent
refreshes preserve that baseline and record signed changes in observed totals.
"""
from __future__ import annotations

import argparse
from base64 import b64encode
import csv
import fcntl
from functools import cache
from io import BytesIO
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

import corpus_stats as cs
from libs.monitor.figure_export import export_script

TEMPLATE = Path(__file__).parent / "libs" / "monitor" / "corpus_growth.html"
LOGO = Path(__file__).parent / "docs" / "img" / "a-lime-logo.png"


@cache
def logo_data_uri():
    """Embed the documentation logo at a size suitable for a dashboard header."""
    with Image.open(LOGO) as image:
        image = image.crop(image.getbbox())
        image.thumbnail((240, 156), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        image.save(buffer, format="PNG", optimize=True)
    return "data:image/png;base64," + b64encode(buffer.getvalue()).decode("ascii")


# Prefixes are estimates. Never use the download route (e.g. OpenAlex) as publisher.
PREFIXES = {
    "10.1039": "RSC", "10.1021": "ACS", "10.1088": "IOP", "10.1149": "ECS",
    "10.1038": "Springer Nature", "10.1007": "Springer Nature", "10.1186": "Springer Nature",
    "10.1002": "Wiley", "10.1111": "Wiley", "10.1016": "Elsevier", "10.3390": "MDPI",
    "10.26599": "Tsinghua University Press", "10.21203": "Research Square",
    "10.1126": "AAAS", "10.1103": "APS", "10.1063": "AIP", "10.1109": "IEEE",
    "10.3389": "Frontiers", "10.1080": "Taylor & Francis",
}
ALIASES = {
    "RSC": ("Royal Society of Chemistry", "Royal Society of Chemistry (RSC)"),
    "ACS": ("American Chemical Society", "American Chemical Society (ACS)"),
    "Springer Nature": ("Springer", "Springer Nature Switzerland AG", "Nature Portfolio",
                        "Springer Science and Business Media LLC", "Springer-Verlag"),
    "Wiley": ("John Wiley & Sons", "Wiley-VCH", "John Wiley & Sons, Inc."),
    "IOP": ("IOP Publishing", "IOP Publishing Ltd"),
    "ECS": ("The Electrochemical Society", "Electrochemical Society"),
    "Elsevier": ("Elsevier BV", "Elsevier Ltd", "Elsevier B.V."),
    "MDPI": ("Multidisciplinary Digital Publishing Institute", "MDPI AG"),
}
NAMES = {v.casefold(): name for name, variants in ALIASES.items() for v in (name, *variants)}
DIMENSIONS = {"publisher": "Publisher", **{k: title for k, title, _ in cs.HISTOGRAMS}}
# Histories created before the first extension had no dimension list.
ORIGINAL_DIMENSIONS = set(DIMENSIONS) - {"separator", "binder", "current_collector", "cell_format",
                                          "conductive_additive"}
# Sparse rows: (document kind, origin, dimension, label) -> [papers, units, records].
Key = tuple[str, str, str, str]
Counts = dict[Key, list[int]]


def publisher(doi, files, metadata):
    for source, name in [("document", f.get("publisher")) for f in files] + [
            ("search", metadata.get(doi))]:
        if isinstance(name, str) and name.strip().casefold() not in ("", "unknown", "n/a", "none"):
            return NAMES.get(name.strip().casefold(), name.strip()), source
    normalized = cs.normalize_doi(doi)
    if normalized.startswith("10.15826/chimtech."):
        return "Ural Federal University", "DOI prefix"
    if normalized.startswith("10.71267/mencom."):
        return "Mendeleev Communications", "DOI prefix"
    prefix = normalized.partition("/")[0]
    return (PREFIXES[prefix], "DOI prefix") if prefix in PREFIXES else ("Unknown", "unmapped")


def search_metadata(root, history):
    # The OpenAlex export is refreshed on each search. Keep earlier matches.
    names = history.setdefault("metadata", {})
    path = root / "libs/search-paper/processed/all_papers_checked.csv"
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                if row.get("doi") and row.get("publisher"):
                    names[cs.normalize_doi(row["doi"])] = row["publisher"]
    return names


def day(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return ""
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).date().isoformat()


def si_dates(root):
    """Some SI workbooks have only a manifest timestamp. Match by asset for embedded copies."""
    dates = {}
    for path in (root / "data/supplementary").glob("*/manifest.json"):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        doi = cs.normalize_doi(manifest.get("doi"))
        for asset in manifest.get("assets", []):
            extraction = asset.get("extraction") or {}
            if asset.get("id") and extraction.get("output_path"):
                date = day(extraction.get("at"))
                dates[str((path.parent / extraction["output_path"]).resolve())] = date
                dates[doi, asset["id"]] = date
    return dates


def aggregate(papers, metadata, dates):
    """Count each label once per record, unit and DOI, in every applicable view."""
    daily = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    audit = []
    for paper in papers:
        doi = paper["doi"]
        files = {f["path"]: f for f in paper["files"]}
        name, method = publisher(doi, files.values(), metadata)
        days = {}
        for path, f in files.items():
            date = day(f["extracted_at"])
            if not date and f["kind"] == "supplementary":
                if "#supplementary_extraction[" in path:
                    date = dates.get((doi, f["asset_id"]), "")
                else:
                    date = dates.get(str(Path(path).resolve()), "")
            days[path] = date

        # Sort by winning document date. A paper that gains an SI table later
        # counts once in the combined view, and once in each relevant slice.
        def date_of(item):
            origin, key, _ = item
            return days[paper["unit_paths"][origin][key]]

        seen_paper, seen_unit = set(), set()
        records = sorted(cs.iter_records(paper), key=lambda item: date_of(item) or "9999")
        for origin, key, record in records:
            kind = paper["unit_kinds"][origin][key]
            counts = daily[date_of((origin, key, record))]
            labels = [("total", "All"), ("publisher", name)]
            for dim, _, _ in cs.HISTOGRAMS:
                if origin in cs.HISTOGRAM_ORIGINS.get(dim, cs.ORIGINS):
                    labels.extend((dim, str(v)) for v in dict.fromkeys(record[dim]))
            for scope in ("all", kind):
                for view in ("all", origin):
                    for dim, value in labels:
                        group = (scope, view, dim, value)
                        unit = (origin, key, group)
                        bucket = counts[group]
                        bucket[0] += group not in seen_paper
                        bucket[1] += unit not in seen_unit
                        bucket[2] += 1
                        seen_paper.add(group)
                        seen_unit.add(unit)
        audit.append((doi, name, method, len(records)))
    return daily, audit


def add(counts: Counts, key: Key, values):
    bucket = counts.setdefault(key, [0, 0, 0])
    for i, v in enumerate(values):
        bucket[i] += v


def checkpoint(history, daily, stamp, run_id=None):
    """Freeze the initial reconstruction. Later frames store net changes, including corrections."""
    frames = history["frames"]
    # Populate new histograms on the existing estimated dates. Keep previously
    # observed counts intact, including dimensions which had zero matches.
    missing = set(DIMENSIONS).difference(history.get("dimensions", ORIGINAL_DIMENSIONS))
    if frames and missing:
        for frame in frames:
            if frame["type"] == "estimate":
                counts = daily.get(frame["at"], {})
                frame["rows"].extend([*k, *v] for k, v in sorted(counts.items()) if k[2] in missing)
    history["dimensions"] = list(DIMENSIONS)
    previous: Counts = {}
    for frame in frames:
        for *key, p, u, r in frame["rows"]:
            add(previous, tuple(key), [p, u, r])
    current: Counts = {}
    initial = not frames
    for date, counts in sorted(daily.items()):
        for key, values in counts.items():
            add(current, key, values)
        if initial:
            frames.append({"at": date, "type": "estimate",
                           "rows": [[*k, *v] for k, v in sorted(counts.items())]})
    delta = []
    if not initial:
        for key in sorted(current.keys() | previous.keys()):
            change = [a - b for a, b in zip(current.get(key, (0, 0, 0)), previous.get(key, (0, 0, 0)))]
            if any(change):
                delta.append([*key, *change])
    if initial or delta or (run_id is not None and frames[-1].get("run") != run_id):
        frames.append({"at": stamp, "type": "baseline" if initial else "snapshot",
                       "run": run_id, "rows": delta})
    return current


def publisher_rows(counts):
    yield ["Publisher", "Document", "Papers", "Figures", "Series", "Tables", "Table rows",
           "Text blocks", "Text statements", "Records"]
    for scope, view, dim, name in sorted(counts):
        if view == "all" and dim == "publisher":
            p, _, r = counts[scope, view, dim, name]
            row = [name, scope, p]
            for origin in cs.ORIGINS:
                row.extend(counts.get((scope, origin, dim, name), [0, 0, 0])[1:])
            yield [*row, r]


def refresh(out=None, run_id=None):
    root = Path(cs.PROJECT_ROOT)
    docs_report = root / "docs/_static/corpus-growth/index.html" if out is None else None
    out = Path(out) if out else root / "reports/corpus_growth"
    out.mkdir(parents=True, exist_ok=True)
    with (out / ".lock").open("a") as lock, TemporaryDirectory(dir=out) as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = out / "history.json"
        history = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"frames": []}
        paths = [p for p in cs.discover_paths(benchmark_run=None)
                 if "benchmark_LMB_image" not in Path(p).parts]
        papers = cs.load_papers(paths, cs.db_status()[1], include_benchmarks=False, strict=True)
        metadata = search_metadata(root, history)
        history["metadata"] = {p["doi"]: metadata[p["doi"]] for p in papers if p["doi"] in metadata}
        needs_dates = not history["frames"] or set(DIMENSIONS).difference(history.get("dimensions", ()))
        daily, audit = aggregate(papers, metadata, si_dates(root) if needs_dates else {})
        if not daily:
            raise ValueError("No extracted records. Keeping the previous report.")
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        counts = checkpoint(history, daily, stamp, run_id)
        stage = Path(tmp)
        (stage / "history.json").write_text(json.dumps(history, separators=(",", ":")), encoding="utf-8")
        payload = {"dimensions": DIMENSIONS, "frames": history["frames"], "documents": len(papers),
                   "inferred": sum(method == "DOI prefix" and n > 0 for _, _, method, n in audit)}
        data = json.dumps(payload, separators=(",", ":")).replace("<", r"\u003c")
        labels = (row[3] for f in history["frames"] for row in f["rows"])
        html = TEMPLATE.read_text(encoding="utf-8").replace("__EXPORT_SCRIPT__", export_script(labels))
        html = html.replace("__LOGO__", logo_data_uri()).replace("__PAYLOAD__", data)
        (stage / "index.html").write_text(html, encoding="utf-8")
        with (stage / "publishers.csv").open("w", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerows(publisher_rows(counts))
        with (stage / "papers.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["DOI", "Publisher", "Attribution", "Records"])
            writer.writerows(audit)
        for name in ("history.json", "papers.csv", "publishers.csv", "index.html"):
            (stage / name).replace(out / name)
        if docs_report is not None:
            docs_report.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=docs_report.parent, prefix=".") as staging:
                snapshot = Path(staging) / "index.html"
                snapshot.write_text(html, encoding="utf-8")
                snapshot.replace(docs_report)
        return out / "index.html"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, help="report and history directory (default reports/corpus_growth)")
    args = parser.parse_args(argv)
    try:
        print(refresh(args.out))
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Cannot refresh corpus growth: {exc}\n")


if __name__ == "__main__":
    main()
