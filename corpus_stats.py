"""Histograms of what the corpus contains, from the extracted JSON on disk.

Runs offline: no model, no network. ``data/alime.db`` only tracks pipeline
status per DOI; the extracted content itself lives in each paper's
``extracted_data.json``, so this walks every one under the
``<provider>_LMB_image/`` directories, dedupes by DOI, and counts battery
chemistries, cathodes, anodes, electrolyte classes, solvents, salts,
additives and figures of merit at three levels - papers, figures, series.

Each successful run refreshes the interactive summary in the documentation.

    python corpus_stats.py                         # Markdown to stdout and HTML to docs/
    python corpus_stats.py --out reports/corpus_stats   # + stats.json, stats.md, index.html, one PNG per histogram
    python corpus_stats.py --top 15                # bars per histogram (default 20)
    python corpus_stats.py path/to/extracted_data.json ...   # just these files

Every figure schema on disk is read (``vlm_digitizer.SCHEMA_VERSION`` is
currently 8):

* ``schema_version`` 4 and newer - per-series chemistry / components /
  electrolyte. Series from version 5 on carry ``property_fom`` (panels
  too); for version 4 it is inferred from the panel's axis label/unit via
  ``normalize_property_fom``. Later versions add fields these histograms
  do not count, so they are read the same way.
* no ``schema_version`` (legacy) - only ``metadata.electrolyte_details`` and
  ``axes``; contributes solvents/salts/additives and an inferred FoM, but
  no chemistry or electrodes.
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from libs.figure.property_names import normalize_property_fom, normalize_x_quantity  # noqa: E402

DB_PATH = PROJECT_ROOT / "data" / "alime.db"
IMAGE_DIR_GLOB = "*_LMB_image/*/extracted_data.json"

LEVELS = ("papers", "figures", "series")

# Each histogram: (key, title, unit counted at the finest level).
HISTOGRAMS = (
    ("battery_chemistry", "Battery chemistry", "series"),
    ("cathode", "Cathode", "series"),
    ("anode", "Anode", "series"),
    ("electrolyte_class", "Electrolyte class (per formulation)", "series"),
    ("solvent_class", "Solvent class (per solvent mention)", "series"),
    ("solvent", "Solvent", "series"),
    ("salt", "Salt", "series"),
    ("additive", "Additive", "series"),
    ("property_fom", "Figure of merit (y-axis)", "series"),
    ("x_quantity", "Plotted against (x-axis)", "series"),
)


# --------------------------------------------------------------------------
# Solvent classification
# --------------------------------------------------------------------------

# Curated name table first: the SMILES on disk come from a lookup that fails
# often (see the ``smiles_lookup_failed`` issues) and is occasionally wrong
# ("EG" resolved to a peptide), so a known abbreviation beats its SMILES.
_SOLVENT_CLASSES = {
    "aqueous": [
        "h2o", "water", "d2o", "seawater", "sw", "di water", "deionized water",
        "deionised water", "aqueous",
    ],
    "carbonate": [
        "ec", "pc", "dmc", "emc", "dec", "fec", "vc", "dfec", "tfpc", "fpc",
        "ethylene carbonate", "propylene carbonate", "dimethyl carbonate",
        "diethyl carbonate", "ethyl methyl carbonate", "fluoroethylene carbonate",
        "vinylene carbonate",
    ],
    "ether": [
        "dme", "dee", "dol", "dox", "thf", "2-methf", "methf", "dipe", "dbe",
        "dpe", "mtbe", "cpme", "thp", "g1", "g2", "g3", "g4", "monoglyme",
        "diglyme", "triglyme", "tetraglyme", "tegdme", "degdme", "dimethoxyethane",
        "1,2-dimethoxyethane", "diethoxyethane", "1,2-diethoxyethane", "dioxolane",
        "1,3-dioxolane", "1,4-dioxane", "dioxane", "tetrahydrofuran",
        "ethylene glycol dimethyl ether", "diethyl ether", "dimethyl ether",
    ],
    "fluorinated ether": [
        "ttee", "btfe", "tte", "hfe", "f2eme", "f4mep", "f5mep", "fdmb", "fdmh",
        "tfee", "dfeme", "ote", "fem", "fdee", "tfe", "hfpm", "tfetfe",
    ],
    "sulfone/sulfoxide": [
        "dmso", "sulfolane", "tms", "sl", "ems", "dms", "dimethyl sulfoxide",
        "tetramethylene sulfone", "ethyl methyl sulfone",
    ],
    "nitrile": [
        "an", "acn", "mecn", "acetonitrile", "adn", "adiponitrile", "sn",
        "succinonitrile", "pn", "propionitrile", "gln", "glutaronitrile",
    ],
    "ester": [
        "ma", "ea", "mp", "ep", "mb", "eb", "methyl acetate", "ethyl acetate",
        "methyl propionate", "ethyl propionate", "methyl butyrate", "gbl",
        "γ-butyrolactone", "gamma-butyrolactone", "gvl", "mtfp", "fea",
    ],
    "phosphate": [
        "tep", "tmp", "tfp", "tftp", "tpp", "dmmp", "triethyl phosphate",
        "trimethyl phosphate", "tris(2,2,2-trifluoroethyl) phosphate",
    ],
    "amide": [
        "dmf", "dmac", "dma", "nmp", "dmi", "formamide", "dimethylformamide",
        "n,n-dimethylformamide", "dimethylacetamide",
    ],
    "alcohol/glycol": [
        "methanol", "meoh", "moh", "ethanol", "etoh", "eg", "ethylene glycol",
        "glycerol", "propylene glycol", "pg", "isopropanol", "ipa",
    ],
    "polymer": [
        "peo", "pvdf-hfp", "pvdf", "pan", "pmma", "pegda", "pva", "peg", "spe",
        "ppz", "pdol", "puda", "pvac", "ppc", "pvc", "pil",
        "poly(ethylene oxide)", "polyacrylonitrile", "polyethylene glycol",
    ],
}
_SOLVENT_LOOKUP = {name: cls for cls, names in _SOLVENT_CLASSES.items() for name in names}

# Spellings of the same solvent, folded for the per-solvent histogram only.
_SOLVENT_ALIASES = {
    "water": "H2O", "meoh": "methanol", "moh": "methanol", "etoh": "ethanol",
    "diglyme": "G2", "degdme": "G2", "triglyme": "G3", "tetraglyme": "G4", "tegdme": "G4",
    "monoglyme": "DME", "1,2-dimethoxyethane": "DME", "dimethoxyethane": "DME",
    "1,3-dioxolane": "DOL", "dioxolane": "DOL", "ethylene glycol": "EG",
    "ethylene carbonate": "EC", "propylene carbonate": "PC", "dimethyl carbonate": "DMC",
    "diethyl carbonate": "DEC", "ethyl methyl carbonate": "EMC",
    "fluoroethylene carbonate": "FEC", "dimethyl sulfoxide": "DMSO", "acetonitrile": "AN",
}

# Values the extractor emits when a paper gave nothing.
_PLACEHOLDERS = {"", "<not specified>", "not specified", "n/a", "na", "none", "null",
                 "unknown", "unspecified", "solvent", "salt", "additive", "-"}

_IONIC_LIQUID_RE = re.compile(
    r"emim|bmim|pmim|hmim|omim|pyr1\d|pip1\d|pyrr?\d|pip\d|n\d{4}|p\d{4}|"
    r"imidazolium|pyrrolidinium|piperidinium|ammonium|phosphonium|sulfonium|"
    r"\[[^\]]+\]\s*\[[^\]]+\]|ionic liquid|\bil\b",
    re.IGNORECASE,
)
_POLYMER_RE = re.compile(r"\bspe\b|\bgpe\b|\bpil\b|solid polymer|gel polymer|poly\(", re.IGNORECASE)
# "PDOL", "PPZ-8", "PEO-PI-DBDP": an upper-case acronym starting with P is
# poly-something in electrolyte papers (PC / PN / PG are caught by the table first).
_POLYMER_ACRONYM_RE = re.compile(r"^P[A-Z]{2,}")

_SMARTS = None


def _smarts():
    """Lazily compile the SMARTS patterns; RDKit is optional."""
    global _SMARTS
    if _SMARTS is None:
        try:
            from rdkit import Chem, RDLogger
            RDLogger.DisableLog("rdApp.*")
        except ImportError:
            _SMARTS = False
            return _SMARTS
        _SMARTS = [(cls, Chem.MolFromSmarts(s)) for cls, s in (
            ("carbonate", "[#6][OX2][CX3](=O)[OX2][#6]"),
            ("phosphate", "P(=O)(O)(O)O"),
            ("sulfone/sulfoxide", "[#6][SX4](=O)(=O)[#6]"),
            ("sulfone/sulfoxide", "[#6][SX3](=O)[#6]"),
            ("nitrile", "[CX2]#[NX1]"),
            ("amide", "[NX3][CX3](=O)"),
            ("ester", "[#6][CX3](=O)[OX2][#6]"),
            ("ether", "[#6][OX2;!$(O-C=O)][#6]"),
            ("alcohol/glycol", "[OX2H][CX4]"),
        )]
    return _SMARTS


def _class_from_smiles(smiles) -> str | None:
    patterns = _smarts()
    if not patterns or not isinstance(smiles, str) or not smiles.strip():
        return None
    from rdkit import Chem
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    if smiles.strip() in ("O", "[OH2]"):
        return "aqueous"
    if "+" in smiles and "-" in smiles:
        return "ionic liquid"
    for cls, patt in patterns:
        if mol.HasSubstructMatch(patt):
            if cls == "ether" and any(a.GetSymbol() == "F" for a in mol.GetAtoms()):
                return "fluorinated ether"
            return cls
    return None


def _solvent_key(name: str) -> str:
    key = name.strip().lower()
    key = re.sub(r"\s*\(.*?\)\s*", " ", key)          # "DME (dimethoxyethane)" -> "dme"
    key = re.sub(r"^\d+(\.\d+)?\s*(m|wt%|vol%|v/v|%)\s+", "", key)  # leading concentrations
    key = re.sub(r"\s+\d+$", "", key)                  # "PEG 200" -> "peg" (but "G2" stays)
    return key.strip(" -–—/,;:")


def classify_solvent(name, smiles=None) -> str:
    """Map one solvent mention onto a coarse class (ether, carbonate, ...)."""
    if not isinstance(name, str) or name.strip().lower() in _PLACEHOLDERS:
        return "unspecified"
    key = _solvent_key(name)
    if key in _SOLVENT_LOOKUP:
        return _SOLVENT_LOOKUP[key]
    # "EC/DMC", "EC:DEC" - a mixture written as one solvent.
    parts = [p.strip() for p in re.split(r"[/:+]", key) if p.strip()]
    if len(parts) > 1 and all(p in _SOLVENT_LOOKUP for p in parts):
        classes = {_SOLVENT_LOOKUP[p] for p in parts}
        return classes.pop() if len(classes) == 1 else " + ".join(sorted(classes))
    if _POLYMER_RE.search(name) or _POLYMER_ACRONYM_RE.match(name.strip()):
        return "polymer"
    if _IONIC_LIQUID_RE.search(name):
        return "ionic liquid"
    for word, cls in (("carbonate", "carbonate"), ("glyme", "ether"), ("ether", "ether"),
                      ("sulfone", "sulfone/sulfoxide"), ("nitrile", "nitrile"),
                      ("phosphate", "phosphate"), ("glycol", "alcohol/glycol"),
                      ("poly", "polymer")):
        if word in key:
            return cls
    return _class_from_smiles(smiles) or "other"


def classify_electrolyte(electrolyte: dict) -> str:
    """One label for a formulation from the classes of its solvents."""
    solvents = [s for s in electrolyte.get("solvents") or [] if _names([s])]
    classes = sorted({classify_solvent(s["name"], s.get("SMILES")) for s in solvents})
    if classes:
        return " + ".join(classes)
    salts = _names(electrolyte.get("salts"))
    if salts and all(_IONIC_LIQUID_RE.search(str(s)) for s in salts):
        return "ionic liquid (neat)"
    return "unspecified"


# --------------------------------------------------------------------------
# Loading and deduplication
# --------------------------------------------------------------------------

def normalize_doi(doi) -> str:
    """``10.1002-bte2.x`` / ``10.1002_bte2.x`` / ``10.1002/bte2.x`` -> one key."""
    doi = (doi or "").strip().lower()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi)
    return re.sub(r"^(10\.\d+)[_/-]", r"\1/", doi, count=1)


def db_status() -> tuple[dict[str, int], set[str]]:
    """Pipeline status counts and the output paths the DB points at."""
    if not DB_PATH.exists():
        return {}, set()
    conn = sqlite3.connect(DB_PATH)
    try:
        counts = dict(conn.execute("SELECT status, COUNT(*) FROM papers GROUP BY status"))
        tracked = {row[0] for row in conn.execute(
            "SELECT output_path FROM papers WHERE output_path IS NOT NULL")}
    finally:
        conn.close()
    return counts, tracked


def load_papers(paths: list[str], tracked: set[str]) -> list[dict]:
    """Read every file, keep one per DOI.

    Preference: the path the DB tracks, then the newest schema, then the
    most figures, then the newest file.
    """
    candidates: dict[str, list[tuple]] = collections.defaultdict(list)
    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"skip {path}: {exc}", file=sys.stderr)
            continue
        figures = data.get("graph_digitization") or {}
        versions = [f.get("schema_version") or 0 for f in figures.values() if isinstance(f, dict)]
        rank = (os.path.relpath(path) in tracked, max(versions, default=0),
                len(figures), os.path.getmtime(path))
        doi = normalize_doi(data.get("doi")) or path
        candidates[doi].append((rank, path, data))
    papers = []
    for doi, entries in candidates.items():
        entries.sort(key=lambda e: e[0], reverse=True)
        rank, path, data = entries[0]
        papers.append({"doi": doi, "path": os.path.relpath(path), "data": data,
                       "duplicates": [os.path.relpath(e[1]) for e in entries[1:]]})
    return sorted(papers, key=lambda p: p["doi"])


# --------------------------------------------------------------------------
# Walking one paper
# --------------------------------------------------------------------------

def _component_name(value) -> str | None:
    if isinstance(value, dict):
        value = value.get("name")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _names(items) -> list[str]:
    """Names of the listed chemicals, minus placeholders."""
    return [i["name"].strip() for i in items or []
            if isinstance(i, dict) and isinstance(i.get("name"), str)
            and i["name"].strip().lower() not in _PLACEHOLDERS]


def _solvent_label(name: str) -> str:
    return _SOLVENT_ALIASES.get(_solvent_key(name), name)


def _panel_fom(panel: dict) -> tuple[list[str], str | None]:
    """Canonical FoMs and x-quantity for a panel, inferring from axes if needed."""
    fom, _ = normalize_property_fom(panel.get("property_fom"), panel.get("y_label"), panel.get("y_unit"))
    xq = normalize_x_quantity(panel.get("x_quantity"), panel.get("x_label"), panel.get("x_unit"))
    return fom, xq


def iter_records(paper: dict):
    """Yield ``(figure_name, record)`` for every series of the paper.

    A record is a flat dict with list-valued fields, one per histogram key,
    so the counting loop below does not care which schema it came from.
    """
    figures = paper["data"].get("graph_digitization") or {}
    for fig_name, fig in figures.items():
        if not isinstance(fig, dict):
            continue
        version = fig.get("schema_version")
        panels = fig.get("panels") or {}
        panel_fom = {p: _panel_fom(pd) for p, pd in panels.items() if isinstance(pd, dict)}
        if not version:
            # Legacy: one axes block for the figure, electrolyte in metadata.
            axes = fig.get("axes") or {}
            fom, xq = _panel_fom({"y_label": axes.get("y_label"), "y_unit": axes.get("y_unit"),
                                  "x_label": axes.get("x_label"), "x_unit": axes.get("x_unit")})
            electrolyte = (fig.get("metadata") or {}).get("electrolyte_details") or {}
        for series in fig.get("series") or []:
            if not isinstance(series, dict):
                continue
            record = {key: [] for key, _, _ in HISTOGRAMS}
            record["schema_version"] = version
            if version:
                electrolyte = series.get("electrolyte") or {}
                components = series.get("cell_components") or {}
                record["battery_chemistry"] = list(series.get("battery_chemistry") or [])
                for key in ("cathode", "anode"):
                    name = _component_name(components.get(key))
                    if name:
                        record[key] = [name]
                fom, xq = panel_fom.get(series.get("panel"), ([], None))
                if series.get("property_fom"):
                    fom, _ = normalize_property_fom(series["property_fom"])
                if series.get("x_quantity"):
                    xq = normalize_x_quantity(series["x_quantity"]) or xq
            solvents = [s for s in electrolyte.get("solvents") or [] if _names([s])]
            record["solvent"] = [_solvent_label(n) for n in _names(solvents)]
            record["solvent_class"] = [classify_solvent(s["name"], s.get("SMILES")) for s in solvents]
            record["electrolyte_class"] = [classify_electrolyte(electrolyte)]
            record["salt"] = _names(electrolyte.get("salts"))
            record["additive"] = _names(electrolyte.get("additives"))
            record["property_fom"] = list(fom)
            record["x_quantity"] = [xq] if xq else []
            yield fig_name, record


# --------------------------------------------------------------------------
# Counting
# --------------------------------------------------------------------------

def compute_stats(papers: list[dict], status_counts: dict[str, int]) -> dict:
    counts = {key: {level: collections.Counter() for level in LEVELS} for key, _, _ in HISTOGRAMS}
    seen = {key: {"papers": set(), "figures": set()} for key, _, _ in HISTOGRAMS}
    schema_papers = collections.Counter()
    n_figures = n_series = 0
    per_paper = []

    for paper in papers:
        doi = paper["doi"]
        versions = set()
        fig_ids = set()
        series_here = 0
        for fig_name, record in iter_records(paper):
            fig_id = (doi, fig_name)
            fig_ids.add(fig_id)
            series_here += 1
            versions.add(record["schema_version"] or "legacy")
            for key, _, _ in HISTOGRAMS:
                for value in dict.fromkeys(record[key]):  # unique within the series
                    counts[key]["series"][value] += 1
                    if (fig_id, value) not in seen[key]["figures"]:
                        seen[key]["figures"].add((fig_id, value))
                        counts[key]["figures"][value] += 1
                    if (doi, value) not in seen[key]["papers"]:
                        seen[key]["papers"].add((doi, value))
                        counts[key]["papers"][value] += 1
        n_figures += len(fig_ids)
        n_series += series_here
        for v in versions or {"no figures"}:
            schema_papers[str(v)] += 1
        per_paper.append({"doi": doi, "path": paper["path"], "title": paper["data"].get("title"),
                          "provider": paper["data"].get("provider"), "figures": len(fig_ids),
                          "series": series_here, "schema": sorted(str(v) for v in versions),
                          "duplicates": paper["duplicates"]})

    def ordered(key):
        values = sorted(counts[key]["series"], key=lambda v: (-counts[key]["papers"][v], -counts[key]["series"][v], v))
        return {level: {v: counts[key][level][v] for v in values} for level in LEVELS}

    return {
        "corpus": {
            "papers": len(papers), "figures": n_figures, "series": n_series,
            "papers_by_schema": dict(schema_papers),
            "db_status": status_counts,
        },
        "histograms": {
            key: {"title": title, "unit": unit, **ordered(key)}
            for key, title, unit in HISTOGRAMS
        },
        "papers": per_paper,
    }


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

def render_markdown(stats: dict, top: int) -> str:
    c = stats["corpus"]
    lines = ["# Corpus statistics", "",
             f"**{c['papers']} papers**, {c['figures']} figures, {c['series']} series "
             f"(digitized curves), counted from `extracted_data.json` on disk.", ""]
    if c["db_status"]:
        lines.append("Pipeline status in `data/alime.db`: " + ", ".join(
            f"{k} {v}" for k, v in sorted(c["db_status"].items(), key=lambda kv: -kv[1])))
    lines.append("Papers by schema: " + ", ".join(
        f"{k} {v}" for k, v in sorted(c["papers_by_schema"].items())))
    lines.append("")
    for key, h in stats["histograms"].items():
        lines += [f"## {h['title']}", "", "| value | papers | figures | series |", "|---|---:|---:|---:|"]
        for value, n_papers in list(h["papers"].items())[:top]:
            lines.append(f"| {value} | {n_papers} | {h['figures'].get(value, 0)} | {h['series'].get(value, 0)} |")
        extra = len(h["papers"]) - top
        if extra > 0:
            lines.append(f"| … {extra} more | | | |")
        lines.append("")
    return "\n".join(lines)


_HTML = """<title>A-LiME Corpus Readout</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap">
<style>
  :root {
    color-scheme: light;
    --bg: #f7f8f7; --card: #ffffff; --ink: #15181a; --ink-2: #5a6169; --ink-3: #8a9198;
    --rule: #dfe3e0; --bar: #2a78d6; --bar-track: #eceeed; --accent-ink: #1c5cab;
    --sans: "IBM Plex Sans", "Helvetica Neue", Arial, sans-serif;
    --mono: "IBM Plex Mono", "SFMono-Regular", Menlo, Consolas, monospace;
  }
  @media (prefers-color-scheme: dark) {
    :root:not([data-theme="light"]) {
      color-scheme: dark;
      --bg: #161917; --card: #1d211f; --ink: #f2f3f1; --ink-2: #a6adb3; --ink-3: #6f777d;
      --rule: #2c312e; --bar: #3987e5; --bar-track: #262b29; --accent-ink: #86b6ef;
    }
  }
  :root[data-theme="dark"] {
    color-scheme: dark;
    --bg: #161917; --card: #1d211f; --ink: #f2f3f1; --ink-2: #a6adb3; --ink-3: #6f777d;
    --rule: #2c312e; --bar: #3987e5; --bar-track: #262b29; --accent-ink: #86b6ef;
  }
  body { background: var(--bg); color: var(--ink); font: 15px/1.5 var(--sans); }
  main { max-width: 1180px; margin: 0 auto; padding: 32px 24px 64px; display: grid; gap: 28px; }
  header { display: grid; gap: 6px; }
  h1 { font-size: 26px; font-weight: 600; letter-spacing: -0.01em; margin: 0; text-wrap: balance; }
  .sub { color: var(--ink-2); margin: 0; max-width: 68ch; }
  .totals { display: flex; flex-wrap: wrap; gap: 0; border-top: 1px solid var(--rule); border-bottom: 1px solid var(--rule); }
  .tile { flex: 1 1 140px; padding: 14px 18px 12px 0; margin-right: 18px; }
  .tile + .tile { border-left: 1px solid var(--rule); padding-left: 18px; }
  .tile .label { font-size: 11px; letter-spacing: 0.08em; text-transform: uppercase; color: var(--ink-2); }
  .tile .value { font-size: 30px; font-weight: 600; line-height: 1.15; }
  .tile .note { font-size: 12px; color: var(--ink-3); font-family: var(--mono); }
  .funnel { display: flex; flex-wrap: wrap; gap: 8px 22px; font-family: var(--mono); font-size: 13px; color: var(--ink-2); }
  .funnel b { color: var(--ink); font-weight: 500; }
  .controls { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
  .controls .hint { color: var(--ink-2); font-size: 14px; }
  .seg { display: inline-flex; border: 1px solid var(--rule); border-radius: 6px; overflow: hidden; }
  .seg label { padding: 6px 14px; font-size: 14px; cursor: pointer; color: var(--ink-2); }
  .seg input { position: absolute; opacity: 0; width: 0; height: 0; }
  .seg input:checked + span { color: var(--ink); background: var(--bar-track); font-weight: 500; }
  .seg input:focus-visible + span { outline: 2px solid var(--bar); outline-offset: -2px; }
  .seg label { position: relative; display: block; }
  .seg label span { display: block; margin: -6px -14px; padding: 6px 14px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(440px, 1fr)); gap: 20px; }
  @media (max-width: 520px) { .grid { grid-template-columns: 1fr; } }
  .card { background: var(--card); border: 1px solid var(--rule); border-radius: 8px; padding: 18px 20px 16px; display: grid; gap: 12px; align-content: start; }
  .card h2 { font-size: 16px; font-weight: 600; margin: 0; }
  .card .meta { font-size: 12px; color: var(--ink-3); font-family: var(--mono); }
  .rows { display: grid; gap: 7px; }
  .row { display: grid; grid-template-columns: minmax(120px, 42%) 1fr; align-items: center; gap: 12px; }
  .row .name { font-family: var(--mono); font-size: 12.5px; color: var(--ink); text-align: right; overflow-wrap: anywhere; line-height: 1.25; }
  .row .track { display: flex; align-items: center; gap: 8px; min-width: 0; }
  .row .bar { height: 14px; background: var(--bar); border-radius: 0 4px 4px 0; transition: width 240ms ease; min-width: 2px; }
  .row .n { font-family: var(--mono); font-size: 12.5px; color: var(--ink-2); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .row.zero .bar { background: var(--bar-track); }
  .more { font-size: 12px; color: var(--ink-3); }
  @media (prefers-reduced-motion: reduce) { .row .bar { transition: none; } }
  footer { color: var(--ink-3); font-size: 12px; font-family: var(--mono); }
</style>
<main>
  <header>
    <h1>A-LiME corpus readout</h1>
    <p class="sub">What the extracted papers contain, counted from every <code>extracted_data.json</code> on disk. Each value is counted once per paper, once per figure, or once per digitized series — switch the unit below.</p>
  </header>
  <section class="totals" id="totals"></section>
  <div class="funnel" id="funnel"></div>
  <div class="controls">
    <span class="hint">Count by</span>
    <div class="seg" role="radiogroup" aria-label="Counting unit">
      <label><input type="radio" name="level" value="papers" checked><span>Papers</span></label>
      <label><input type="radio" name="level" value="figures"><span>Figures</span></label>
      <label><input type="radio" name="level" value="series"><span>Series</span></label>
    </div>
  </div>
  <section class="grid" id="grid"></section>
  <footer id="foot"></footer>
</main>
<script id="stats" type="application/json">__STATS__</script>
<script>
(function () {
  var stats = JSON.parse(document.getElementById("stats").textContent);
  var TOP = __TOP__;
  var corpus = stats.corpus;
  var esc = function (s) { return String(s).replace(/[&<>"]/g, function (c) { return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]; }); };

  var totals = document.getElementById("totals");
  var schema = Object.keys(corpus.papers_by_schema).sort().map(function (k) { return "v" + k + " " + corpus.papers_by_schema[k]; }).join(" · ");
  totals.innerHTML = [
    ["Papers", corpus.papers, schema.replace(/vlegacy/, "legacy").replace(/vno figures/, "no figures")],
    ["Figures", corpus.figures, "with at least one digitized series"],
    ["Series", corpus.series, "digitized curves"]
  ].map(function (t) {
    return '<div class="tile"><div class="label">' + t[0] + '</div><div class="value">' + t[1].toLocaleString() + '</div><div class="note">' + esc(t[2]) + '</div></div>';
  }).join("");

  var funnel = document.getElementById("funnel");
  var st = corpus.db_status || {};
  var order = Object.keys(st).sort(function (a, b) { return st[b] - st[a]; });
  funnel.innerHTML = order.length
    ? '<span>alime.db</span>' + order.map(function (k) { return "<span><b>" + st[k] + "</b> " + esc(k) + "</span>"; }).join("")
    : "";

  var grid = document.getElementById("grid");
  var cards = [];
  Object.keys(stats.histograms).forEach(function (key) {
    var h = stats.histograms[key];
    var values = Object.keys(h.papers).slice(0, TOP);
    var card = document.createElement("article");
    card.className = "card";
    card.innerHTML = '<h2>' + esc(h.title) + '</h2><div class="meta"></div><div class="rows"></div><div class="more"></div>';
    var extra = Object.keys(h.papers).length - values.length;
    card.querySelector(".more").textContent = extra > 0 ? "+ " + extra + " more, see stats.md" : "";
    grid.appendChild(card);
    cards.push({ card: card, h: h, values: values });
  });

  function render(level) {
    cards.forEach(function (c) {
      var rows = c.card.querySelector(".rows");
      var max = Math.max.apply(null, c.values.map(function (v) { return c.h[level][v] || 0; }).concat([1]));
      c.card.querySelector(".meta").textContent = Object.keys(c.h.papers).length + " distinct values · counted per " + level.replace(/s$/, "");
      rows.innerHTML = c.values.map(function (v) {
        var n = c.h[level][v] || 0;
        var tip = v + " — " + (c.h.papers[v] || 0) + " papers, " + (c.h.figures[v] || 0) + " figures, " + (c.h.series[v] || 0) + " series";
        return '<div class="row' + (n ? "" : " zero") + '" title="' + esc(tip) + '"><div class="name">' + esc(v) + '</div>' +
               '<div class="track"><div class="bar" style="width:' + (100 * n / max).toFixed(1) + '%"></div><span class="n">' + n.toLocaleString() + '</span></div></div>';
      }).join("");
    });
  }
  document.querySelectorAll('input[name="level"]').forEach(function (r) {
    r.addEventListener("change", function () { render(r.value); });
  });
  render("papers");
  document.getElementById("foot").textContent = "generated " + __GENERATED__ + " · python corpus_stats.py --out <dir>";
})();
</script>
"""


def render_html(stats: dict, top: int) -> str:
    """Self-contained report page: totals, pipeline funnel, one card per histogram."""
    import datetime as dt
    payload = json.dumps(stats, ensure_ascii=False).replace("</", "<\\/")
    return (_HTML.replace("__STATS__", payload).replace("__TOP__", str(top))
            .replace("__GENERATED__", json.dumps(dt.date.today().isoformat())))


def plot_histograms(stats: dict, out_dir: Path, top: int) -> list[Path]:
    """One PNG per histogram: papers and series as two single-hue panels."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    surface, ink, ink_2, grid, bar = "#fcfcfb", "#0b0b0b", "#52514e", "#e5e4e0", "#2a78d6"
    plt.rcParams.update({"font.family": "sans-serif", "font.size": 10,
                         "axes.edgecolor": grid, "axes.labelcolor": ink_2,
                         "xtick.color": ink_2, "ytick.color": ink,
                         "figure.facecolor": surface, "axes.facecolor": surface})
    written = []
    for key, h in stats["histograms"].items():
        values = list(h["papers"].keys())[:top]
        if not values:
            continue
        levels = [("papers", "Papers"), ("series", "Series (curves)")]
        height = max(2.4, 0.34 * len(values) + 1.2)
        fig, axes = plt.subplots(1, len(levels), figsize=(11, height), sharey=True)
        for ax, (level, label) in zip(axes, levels):
            ys = range(len(values))[::-1]
            xs = [h[level].get(v, 0) for v in values]
            ax.barh(list(ys), xs, height=0.45, color=bar, linewidth=0)
            ax.set_yticks(list(ys), values)
            ax.set_title(label, loc="left", fontsize=11, color=ink)
            ax.set_xlim(0, max(xs) * 1.18 if max(xs) else 1)
            # Value at the tip carries the number; no grid, no x ticks.
            for y, x in zip(ys, xs):
                ax.text(x + max(xs) * 0.02, y, f"{x:,}", va="center", ha="left", color=ink_2, fontsize=9)
            for side in ("top", "right", "left"):
                ax.spines[side].set_visible(False)
            ax.set_xticks([])
            ax.tick_params(axis="y", length=0)
        fig.suptitle(h["title"], x=0.01, ha="left", fontsize=13, color=ink, fontweight="semibold")
        fig.tight_layout(rect=(0, 0, 1, 0.95))
        path = out_dir / f"{key}.png"
        fig.savefig(path, dpi=160)
        plt.close(fig)
        written.append(path)
    return written


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", help="extracted_data.json files (default: every one under *_LMB_image/)")
    parser.add_argument("--out", type=Path, help="directory for stats.json, stats.md and PNGs")
    parser.add_argument("--top", type=int, default=20, help="bars per histogram (default 20)")
    parser.add_argument("--no-plots", action="store_true", help="skip the PNGs")
    args = parser.parse_args(argv)

    paths = args.files or sorted(glob.glob(str(PROJECT_ROOT / IMAGE_DIR_GLOB)))
    if not paths:
        print("no extracted_data.json found", file=sys.stderr)
        return 1
    status_counts, tracked = db_status()
    papers = load_papers(paths, tracked)
    if not papers:
        print("no readable extracted_data.json found", file=sys.stderr)
        return 1
    stats = compute_stats(papers, status_counts)
    markdown = render_markdown(stats, args.top)
    html = render_html(stats, args.top)
    print(markdown)

    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "stats.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
        (args.out / "stats.md").write_text(markdown, encoding="utf-8")
        (args.out / "index.html").write_text(html, encoding="utf-8")
        written = [] if args.no_plots else plot_histograms(stats, args.out, args.top)
        print(f"\nwrote {args.out / 'stats.json'}, {args.out / 'stats.md'}, {args.out / 'index.html'}"
              + (f" and {len(written)} PNGs" if written else ""), file=sys.stderr)

    docs_report = PROJECT_ROOT / "docs" / "_static" / "corpus-stats" / "index.html"
    docs_report.parent.mkdir(parents=True, exist_ok=True)
    # A documentation build can read the last complete snapshot during a refresh.
    with TemporaryDirectory(dir=docs_report.parent, prefix=".") as staging:
        snapshot = Path(staging) / "index.html"
        snapshot.write_text(html, encoding="utf-8")
        snapshot.replace(docs_report)
    print(f"Updated {docs_report}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
