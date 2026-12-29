"""Histograms of what the corpus contains, from the extracted JSON on disk.

Runs offline: no model, no network. ``data/alime.db`` tracks pipeline status
per DOI; the extracted content itself lives in each paper's
``extracted_data.json``. This walks every extraction on disk (see
``discover_paths``), merges the copies of one paper, and counts battery
chemistries, cathodes, anodes, separators, binders, conductive additives,
current collectors, electrolyte classes, solvents, salts, salt
anion families and cations, additives, figures of merit and x quantities.

What is read, per paper (``load_papers``):

* the main article: ``<provider>_LMB_image/<doi>/extracted_data.json``;
* Supplementary Information: each SI run under
  ``data/supplementary/<doi>--<hash>/extraction/<run>/extracted_data.json``,
  and the SI copies embedded in the main file's ``supplementary_extraction``
  (addressed as ``<path>#supplementary_extraction[<i>]``);
* benchmark predictions: ``benchmarks/source_data/data/<doi>/pred/<run>/Fig*_vlm.json``
  (``BENCHMARK_RUN`` by default) and the exported ``benchmark_LMB_image/``.

Copies of one figure, table or text block are merged into one unit: the
newest schema wins, then the copy with more records, then the file
``data/alime.db`` tracks, then main over SI over benchmark, then the newest
file. Records come from figure series, table rows and in-text statements;
``libs.monitor.extractions`` mirrors exactly these into the database.

Each successful run refreshes the interactive summary in the documentation.

    python corpus_stats.py                         # Markdown to stdout and HTML to docs/
    python corpus_stats.py --out reports/corpus_stats   # + stats.json, stats.md, index.html, one PNG per histogram
    python corpus_stats.py --out reports/corpus_stats --format pdf png --dpi 600
    python corpus_stats.py --top 15                # bars per histogram (default 20)
    python corpus_stats.py --exclude-cited         # leave out rows the paper cites from other work
    python corpus_stats.py path/to/extracted_data.json ...   # just these files

Figure schemas: ``schema_version`` 4 and newer carry per-series chemistry,
components and electrolyte (``property_fom`` from version 5; for version 4
it is inferred from the panel axes). Legacy figures (no ``schema_version``)
only have ``metadata.electrolyte_details`` and ``axes``.
"""

from __future__ import annotations

import argparse
import collections
import functools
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

from libs.figure.cell_design import parse_cell_format  # noqa: E402
from libs.components.names import SOLID_ELECTROLYTE, resolve_component, UNSPECIFIED as UNNAMED_MATERIAL  # noqa: E402
from libs.figure.component_names import normalize_component  # noqa: E402
from libs.figure.property_names import normalize_property_fom, normalize_x_quantity  # noqa: E402
from libs.monitor.figure_export import export_script  # noqa: E402
from libs.records.subjects import is_standalone  # noqa: E402

DB_PATH = PROJECT_ROOT / "data" / "alime.db"
IMAGE_DIR_GLOB = "*_LMB_image/*/extracted_data.json"
SUPPLEMENTARY_GLOB = "data/supplementary/*/extraction/*/extracted_data.json"
BENCHMARK_DATA = Path("benchmarks") / "source_data" / "data"
# Prediction run read from the Source Data benchmark by default: the slug of
# ``python -m benchmarks.source_data export``'s default model.
BENCHMARK_RUN = "ollama_qwen3.8_27b"

ORIGINS = ("figure", "table", "text")
SOURCE_KINDS = ("main", "supplementary", "benchmark")
_KIND_PRIORITY = {"main": 2, "supplementary": 1, "benchmark": 0}
VIEWS = ("all",) + ORIGINS
LEVELS = ("papers", "sources", "records")

UNRESOLVED = "Unresolved"
UNSPECIFIED = "unspecified"

# Each histogram: (key, title, what one record is).
HISTOGRAMS = (
    ("battery_chemistry", "Battery chemistry", "records"),
    ("cell_format", "Cell format", "records"),
    ("cathode", "Cathode", "records"),
    ("anode", "Anode", "records"),
    ("separator", "Separator", "records"),
    ("binder", "Binder", "records"),
    ("conductive_additive", "Conductive additive", "records"),
    ("current_collector", "Current collector", "records"),
    ("electrolyte_class", "Electrolyte class (per formulation)", "records"),
    ("solvent_class", "Solvent class (per solvent mention)", "records"),
    ("solvent", "Solvent", "records"),
    ("salt", "Salt", "records"),
    ("salt_class", "Salt anion family", "records"),
    ("salt_cation", "Salt cation", "records"),
    ("additive", "Additive", "records"),
    ("property_fom", "Figure of merit", "records"),
    ("x_quantity", "Plotted against (x-axis)", "records"),
)
# Histograms that only make sense for some origins; the rest use all of them.
HISTOGRAM_ORIGINS = {"x_quantity": ("figure",)}


# --------------------------------------------------------------------------
# Shared name handling
# --------------------------------------------------------------------------

# Values the extractor emits when a paper gave nothing.
_PLACEHOLDERS = {"", "<not specified>", "not specified", "n/a", "na", "none", "null",
                 "unknown", "unspecified", "solvent", "salt", "additive", "-"}

_CONC_PREFIX = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:m|mol/l|mol kg-1|wt%|vol%|v/v|%)\s+", re.IGNORECASE)

_IONIC_LIQUID_RE = re.compile(
    r"emim|bmim|pmim|hmim|omim|pyr1\d|pip1\d|pyrr?\d|pip\d|n\d{4}|p\d{4}|"
    r"imidazolium|pyrrolidinium|piperidinium|ammonium|phosphonium|sulfonium|"
    r"\[[^\]]+\]\s*\[[^\]]+\]|ionic liquid|\bil\b",
    re.IGNORECASE,
)


def _is_placeholder(name) -> bool:
    return not isinstance(name, str) or name.strip().lower() in _PLACEHOLDERS


def _strip_conc(name: str) -> str:
    return _CONC_PREFIX.sub("", name.strip()).strip()


def _names(items) -> list[str]:
    """Names of the listed chemicals, minus placeholders."""
    return [i["name"].strip() for i in items or []
            if isinstance(i, dict) and isinstance(i.get("name"), str)
            and i["name"].strip().lower() not in _PLACEHOLDERS]


def _component_name(value) -> str | None:
    if isinstance(value, dict):
        value = value.get("name")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


# --------------------------------------------------------------------------
# SMILES: registry first, then what the extraction stored
# --------------------------------------------------------------------------

def _chem():
    """RDKit's ``Chem`` with logging off, or ``None`` when RDKit is missing."""
    try:
        from rdkit import Chem, RDLogger
    except ImportError:
        return None
    RDLogger.DisableLog("rdApp.*")
    return Chem


@functools.lru_cache(maxsize=4096)
def _mol(smiles):
    Chem = _chem()
    if Chem is None or not isinstance(smiles, str) or not smiles.strip():
        return None
    return Chem.MolFromSmiles(smiles.strip())


def _fragment_charges(smiles) -> list[int] | None:
    """Net formal charge of each fragment, or ``None`` if unparseable."""
    mol = _mol(smiles)
    if mol is None:
        return None
    Chem = _chem()
    return [sum(a.GetFormalCharge() for a in frag.GetAtoms())
            for frag in Chem.GetMolFrags(mol, asMols=True)]


def _is_ionic_pair(smiles) -> bool:
    charges = _fragment_charges(smiles) or []
    return any(c > 0 for c in charges) and any(c < 0 for c in charges)


def _is_lone_ion(smiles) -> bool:
    """Charged, but not a cation + anion pair ("carbonate" resolved to CO3 2-)."""
    charges = _fragment_charges(smiles) or []
    return any(charges) and not _is_ionic_pair(smiles)


def _registry_smiles(name, doi=None):
    try:
        from libs.SMILES.local_lookup import lookup_local_smiles
    except ImportError:
        return None
    try:
        return lookup_local_smiles(name, doi)
    except Exception:   # a broken registry file must not stop the counting
        return None


@functools.lru_cache(maxsize=8192)
def resolve_smiles(name, smiles=None, doi=None, solvent=True) -> str | None:
    """The SMILES to trust for one chemical mention.

    The curated registry (``data/solvent_salt_list.csv`` and its per-paper
    identities) beats the SMILES stored on disk, which come from a lookup
    that is occasionally wrong (TEP stored as a peroxide). For a solvent a
    lone ion is rejected, so a name like "carbonate" falls back to its name.
    """
    candidates = []
    if isinstance(name, str) and name.strip():
        candidates.append(_registry_smiles(name, doi))
        key = _solvent_key(name) if solvent else _strip_conc(name)
        if key and key != name.strip().lower():
            candidates.append(_registry_smiles(key, doi))
    candidates.append(smiles if isinstance(smiles, str) and smiles.strip() else None)
    rdkit = _chem() is not None
    for candidate in candidates:
        if not candidate:
            continue
        if rdkit and _mol(candidate) is None:
            continue
        if solvent and rdkit and _is_lone_ion(candidate):
            continue
        return candidate.strip()
    return None


# --------------------------------------------------------------------------
# Solvents: functional groups
# --------------------------------------------------------------------------

_GROUP_ORDER = ("Carbonate", "Sulfonyl fluoride", "Ester", "Ether", "Silyl ether", "Sulfone",
                "Sulfoxide", "Phosphate", "Amide", "Nitrile", "Amine")
# Element numbers rather than C / O: RDKit perceives some rings as aromatic
# (vinylene carbonate is ``O=c1occo1``) and ``C`` only matches aliphatic atoms.
_GROUP_SMARTS = {
    "Carbonate": "[#8X2][#6X3](=[#8X1])[#8X2]",
    "Sulfonyl fluoride": "[#16X4](=[#8X1])(=[#8X1])F",
    "Ester": "[#6][#6X3](=[#8X1])[#8X2][#6]",
    "Ether": "[#8X2]([#6;!$([#6]=[#8X1])])[#6;!$([#6]=[#8X1])]",
    "Silyl ether": "[Si][#8X2]",
    "Sulfone": "[#6][#16X4](=[#8X1])(=[#8X1])[#6]",
    "Sulfoxide": "[#6][#16X3](=[#8X1])[#6]",
    "Phosphate": "[#15X4](=[#8X1])([#8X2])([#8X2])[#8X2]",
    "Amide": "[#7X3][#6X3]=[#8X1]",
    "Nitrile": "[#6X2]#[#7X1]",
    "Amine": "[NX3;H0,H1,H2;!$(N[#6X3]=[#8X1,#16X1,#7X2]);!$(N=*);!$(N#*);!$(N-a)]",
}
_ESTER_O = "[#6][#6X3](=[#8X1])[#8X2;$([#8][#6])]"
_ANY_ETHER_O = "[#8D2]([#6])[#6]"      # RDKit's fr_ether: carbonate and ester oxygens too
_C_O = "[#6X3]=[#8X1]"                 # RDKit's fr_C_O


@functools.lru_cache(maxsize=1)
def _compiled_groups():
    Chem = _chem()
    if Chem is None:
        return None
    return ({g: Chem.MolFromSmarts(s) for g, s in _GROUP_SMARTS.items()},
            Chem.MolFromSmarts(_ESTER_O), Chem.MolFromSmarts(_ANY_ETHER_O), Chem.MolFromSmarts(_C_O))


@functools.lru_cache(maxsize=4096)
def solvent_functional_groups(smiles) -> tuple[str, ...]:
    """Functional-group classes of one molecule, in a fixed order.

    The notebook's ``calc_func_grp_frac`` rules: a molecule with no listed
    group is ``("Others",)``; an unparseable SMILES gives ``()``. Ether
    oxygens inside carbonates and esters do not make an Ether: a carbonate
    is also an Ether only if ``fr_ether < fr_C_O`` (``fr_ether`` counting
    the carbonate oxygens), an ester only if it has ether oxygens beyond
    its ester ones.
    """
    compiled = _compiled_groups()
    mol = _mol(smiles)
    if compiled is None or mol is None:
        return ()
    patterns, ester_o, any_ether, c_o = compiled
    found = {g for g, patt in patterns.items() if mol.HasSubstructMatch(patt)}
    if "Ether" in found or mol.HasSubstructMatch(any_ether):
        fr_ether = len(mol.GetSubstructMatches(any_ether))
        if "Carbonate" in found:
            keep = fr_ether < len(mol.GetSubstructMatches(c_o))
        elif "Ester" in found:
            keep = fr_ether > len(mol.GetSubstructMatches(ester_o))
        else:
            keep = "Ether" in found
        found.discard("Ether")
        if keep:
            found.add("Ether")
    groups = tuple(g for g in _GROUP_ORDER if g in found)
    return groups or ("Others",)


# --------------------------------------------------------------------------
# Solvents: classification
# --------------------------------------------------------------------------

# Names the registry may not know, mapped onto the functional-group classes.
_SOLVENT_CLASSES = {
    "Water": ["h2o", "water", "d2o", "seawater", "sw", "di water", "deionized water",
              "deionised water", "aqueous"],
    "Carbonate": ["ec", "pc", "dmc", "emc", "dec", "fec", "vc", "dfec", "tfpc", "fpc",
                  "ethylene carbonate", "propylene carbonate", "dimethyl carbonate",
                  "diethyl carbonate", "ethyl methyl carbonate", "fluoroethylene carbonate",
                  "vinylene carbonate"],
    "Ether": ["dme", "dee", "dol", "dox", "thf", "2-methf", "methf", "dipe", "dbe", "dpe", "mtbe",
              "cpme", "thp", "g1", "g2", "g3", "g4", "monoglyme", "diglyme", "triglyme",
              "tetraglyme", "tegdme", "degdme", "dimethoxyethane", "1,2-dimethoxyethane",
              "diethoxyethane", "1,2-diethoxyethane", "dioxolane", "1,3-dioxolane", "1,4-dioxane",
              "dioxane", "tetrahydrofuran", "ethylene glycol dimethyl ether", "diethyl ether",
              "dimethyl ether",
              # fluorinated ethers (diluents)
              "ttee", "btfe", "tte", "hfe", "f2eme", "f4mep", "f5mep", "fdmb", "fdmh", "tfee",
              "dfeme", "ote", "fem", "fdee", "tfe", "hfpm", "tfetfe"],
    "Sulfoxide": ["dmso", "dimethyl sulfoxide"],
    "Sulfone": ["sulfolane", "tms", "sl", "ems", "dms", "tetramethylene sulfone", "ethyl methyl sulfone"],
    "Nitrile": ["an", "acn", "mecn", "acetonitrile", "adn", "adiponitrile", "sn", "succinonitrile",
                "pn", "propionitrile", "gln", "glutaronitrile"],
    "Ester": ["ma", "ea", "mp", "ep", "mb", "eb", "methyl acetate", "ethyl acetate",
              "methyl propionate", "ethyl propionate", "methyl butyrate", "gbl", "γ-butyrolactone",
              "gamma-butyrolactone", "gvl", "mtfp", "fea"],
    "Phosphate": ["tep", "tmp", "tfp", "tftp", "tpp", "triethyl phosphate", "trimethyl phosphate",
                  "tris(2,2,2-trifluoroethyl) phosphate"],
    "Amide": ["dmf", "dmac", "dma", "nmp", "dmi", "formamide", "dimethylformamide",
              "n,n-dimethylformamide", "dimethylacetamide"],
    "Polymer": ["peo", "pvdf-hfp", "pvdf", "pan", "pmma", "pegda", "pva", "peg", "spe", "ppz", "pdol",
                "puda", "pvac", "ppc", "pvc", "pil", "poly(ethylene oxide)", "polyacrylonitrile",
                "polyethylene glycol"],
}
_SOLVENT_LOOKUP = {name: cls for cls, names in _SOLVENT_CLASSES.items() for name in names}
_WATER = set(_SOLVENT_CLASSES["Water"])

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

_POLYMER_RE = re.compile(r"\bspe\b|\bgpe\b|\bpil\b|solid polymer|gel polymer|poly\(", re.IGNORECASE)
# "PDOL", "PPZ-8", "PEO-PI-DBDP": an upper-case acronym starting with P is
# poly-something in electrolyte papers (PC / PN / PG resolve before this).
_POLYMER_ACRONYM_RE = re.compile(r"^P[A-Z]{2,}")

_NAME_KEYWORDS = (("carbonate", "Carbonate"), ("glyme", "Ether"), ("ether", "Ether"),
                  ("sulfoxide", "Sulfoxide"), ("sulfone", "Sulfone"), ("nitrile", "Nitrile"),
                  ("phosphate", "Phosphate"), ("amide", "Amide"), ("acetate", "Ester"),
                  ("propionate", "Ester"), ("poly", "Polymer"))


def _solvent_key(name: str) -> str:
    key = name.strip().lower()
    key = re.sub(r"\s*\(.*?\)\s*", " ", key)          # "DME (dimethoxyethane)" -> "dme"
    key = re.sub(r"^\d+(\.\d+)?\s*(m|wt%|vol%|v/v|%)\s+", "", key)  # leading concentrations
    key = re.sub(r"\s+\d+$", "", key)                  # "PEG 200" -> "peg" (but "G2" stays)
    return key.strip(" -–—/,;:")


def _solvent_label(name: str) -> str:
    return _SOLVENT_ALIASES.get(_solvent_key(name), name)


def _classes_from_smiles(smiles) -> list[str] | None:
    if not smiles:
        return None
    if smiles.strip() in ("O", "[OH2]"):
        return ["Water"]
    if _is_ionic_pair(smiles):
        return ["Ionic liquid"]
    groups = solvent_functional_groups(smiles)
    return list(groups) if groups else None


@functools.lru_cache(maxsize=8192)
def _classify_solvent(name, smiles, doi) -> tuple[str, ...]:
    if _is_placeholder(name):
        return (UNSPECIFIED,)
    key = _solvent_key(name)
    if key in _WATER:
        return ("Water",)
    # "EC/DMC", "EC:DEC", "DME+FEC": a mixture written as one solvent.
    parts = [p.strip() for p in re.split(r"[/:+]", key) if p.strip()]
    if len(parts) > 1:
        classes = {c for p in parts for c in _classify_solvent(p, None, doi)} - {UNSPECIFIED}
        return tuple(sorted(classes)) or (UNRESOLVED,)
    # 1. The curated registry, by name.
    registry = resolve_smiles(name, None, doi, solvent=True)
    if registry:
        classes = _classes_from_smiles(registry)
        if classes:
            return tuple(classes)
    # 2. What the name says.
    if _POLYMER_RE.search(name) or _POLYMER_ACRONYM_RE.match(name.strip()):
        return ("Polymer",)
    if _IONIC_LIQUID_RE.search(name):
        return ("Ionic liquid",)
    if key in _SOLVENT_LOOKUP:
        return (_SOLVENT_LOOKUP[key],)
    # 3. The SMILES stored with the extraction.
    stored = resolve_smiles(None, smiles, doi, solvent=True) if smiles else None
    classes = _classes_from_smiles(stored)
    if classes:
        return tuple(classes)
    for word, cls in _NAME_KEYWORDS:
        if word in key:
            return (cls,)
    return (UNRESOLVED,)


def classify_solvent(name, smiles=None, doi=None) -> list[str]:
    """Functional-group classes of one solvent mention (``["Ether"]``, ``["Carbonate", "Ether"]`` …).

    Order of evidence: the registry by name, then name rules (polymers,
    ionic liquids, the curated table), then the SMILES on disk, then
    keywords in the name. ``[UNRESOLVED]`` when nothing applies,
    ``["unspecified"]`` for a placeholder.
    """
    return list(_classify_solvent(name, smiles if isinstance(smiles, str) else None,
                                  doi if isinstance(doi, str) else None))


def classify_electrolyte(electrolyte: dict, doi=None) -> str:
    """One label for a formulation from the classes of its solvents."""
    solvents = [s for s in electrolyte.get("solvents") or [] if _names([s])]
    classes = sorted({c for s in solvents for c in classify_solvent(s["name"], s.get("SMILES"), doi)}
                     - {UNSPECIFIED})
    if classes:
        return " + ".join(classes)
    salts = _names(electrolyte.get("salts"))
    if salts and all(_IONIC_LIQUID_RE.search(s) for s in salts):
        return "Ionic liquid (neat)"
    return UNSPECIFIED


# --------------------------------------------------------------------------
# Salts: anion family and cation
# --------------------------------------------------------------------------

_METALS = ("Li", "Na", "K", "Mg", "Ca", "Zn", "Al", "Cs", "Rb", "Ag", "Cu", "Fe", "Mn", "Co", "Ni",
           "Sn", "Ba", "Sr")
_NAME_CATION_RE = re.compile(r"^(%s)(?![a-z])" % "|".join(_METALS))
_HALIDE_RE = re.compile(r"(Cl|Br|I|F)(?![a-z])")
_HALIDE_WORD_RE = re.compile(r"chloride|bromide|iodide|fluoride|halide", re.IGNORECASE)

# Checked in order on the lower-cased name: TFSI before FSI, solid
# electrolytes before halides (argyrodites contain Cl).
_NAME_ANIONS = (
    ("Solid electrolyte (sulfide)", re.compile(r"^lpsc|^lps\b|argyrodite|lgps|li[\d.]*(?:ge[\d.]*)?p[\d.]*s")),
    ("Solid electrolyte (oxide)", re.compile(r"llzt?o|latp|lagp|llto|garnet|li7la3zr2o12")),
    ("TFSI", re.compile(r"tfsi|tfsa|ntf2|tf2n|bis\(trifluoromethane?sulfonyl\)")),
    ("FSI", re.compile(r"fsi|fsa(?![a-z])|bis\(fluorosulfonyl\)")),
    ("Oxalatoborate (BOB/DFOB)", re.compile(r"dfob|odfb|bob|oxalatoborate|oxalato\)borate")),
    ("Difluorophosphate (PO2F2)", re.compile(r"po2f2|dfp(?![a-z])|difluorophosphate")),
    ("PF6", re.compile(r"pf6|hexafluorophosphate")),
    ("BF4", re.compile(r"bf4|tetrafluoroborate")),
    ("AsF6", re.compile(r"asf6|hexafluoroarsenate")),
    ("Perchlorate", re.compile(r"clo4|perchlorate")),
    ("Triflate (OTf)", re.compile(r"otf|cf3so3|triflate|trifluoromethanesulfonate")),
    ("Sulfate", re.compile(r"so4|sulfate|sulphate")),
    ("Nitrate", re.compile(r"no3|nitrate")),
    ("Borohydride", re.compile(r"bh4|borohydride")),
)
_HYDROXIDE_RE = re.compile(r"OH\)?\d*(·.*)?$|hydroxide", re.IGNORECASE)

# Anion fragments by molecular formula (RDKit ``CalcMolFormula``).
_ANION_FORMULAS = {
    "F2NO4S2-": "FSI", "C2F6NO4S2-": "TFSI", "F6P-": "PF6", "BF4-": "BF4", "AsF6-": "AsF6",
    "C4BO8-": "Oxalatoborate (BOB/DFOB)", "C2BF2O4-": "Oxalatoborate (BOB/DFOB)",
    "F2O2P-": "Difluorophosphate (PO2F2)", "ClO4-": "Perchlorate", "CF3O3S-": "Triflate (OTf)",
    "O4S-2": "Sulfate", "NO3-": "Nitrate", "H4B-": "Borohydride", "HO-": "Hydroxide",
    "F-": "Halide", "Cl-": "Halide", "Br-": "Halide", "I-": "Halide",
}
_HALOGENS = {"F", "Cl", "Br", "I"}


def _salt_label(name: str) -> str:
    """Fold spellings of one salt: ``LiFSA`` -> ``LiFSI``, ``LiTFSA`` -> ``LiTFSI``."""
    label = _strip_conc(name)
    return re.sub(r"(T?FS)A(?=\)|\b|$)", r"\1I", label)


def _name_cation(name: str) -> str | None:
    m = _NAME_CATION_RE.match(name)
    return m.group(1) if m else None


def _name_anion(name: str) -> str | None:
    low = name.lower()
    for family, pattern in _NAME_ANIONS:
        if pattern.search(low):
            return family
    if _name_cation(name) and _HYDROXIDE_RE.search(name):
        return "Hydroxide"
    if _HALIDE_WORD_RE.search(name) or (_name_cation(name) and _HALIDE_RE.search(name)):
        return "Halide"
    return None


def _smiles_parts(smiles):
    """``(anion fragments, cation fragments, all fragments)`` as RDKit mols."""
    mol = _mol(smiles)
    if mol is None:
        return None
    Chem = _chem()
    frags = list(Chem.GetMolFrags(mol, asMols=True))
    charge = lambda f: sum(a.GetFormalCharge() for a in f.GetAtoms())  # noqa: E731
    return [f for f in frags if charge(f) < 0], [f for f in frags if charge(f) > 0], frags


def _smiles_anion(smiles) -> str | None:
    parts = _smiles_parts(smiles)
    if parts is None:
        return None
    from rdkit.Chem import rdMolDescriptors
    anions, cations, frags = parts
    if anions:
        for frag in anions:
            family = _ANION_FORMULAS.get(rdMolDescriptors.CalcMolFormula(frag))
            if family:
                return family
        return "Other"
    symbols = {a.GetSymbol() for f in frags for a in f.GetAtoms()}
    if symbols & set(_METALS):
        return "Halide" if symbols & _HALOGENS else None
    return "Neutral (not a salt)"


def _smiles_cation(smiles) -> str | None:
    parts = _smiles_parts(smiles)
    if parts is None:
        return None
    anions, cations, frags = parts
    for frag in cations:
        atoms = [a.GetSymbol() for a in frag.GetAtoms()]
        if len(atoms) == 1 and atoms[0] in _METALS:
            return atoms[0]
        if atoms == ["N"]:
            return "NH4"
        return "Organic cation"
    metals = [a.GetSymbol() for f in frags for a in f.GetAtoms() if a.GetSymbol() in _METALS]
    return metals[0] if metals else None


@functools.lru_cache(maxsize=8192)
def _classify_salt(name, smiles, doi) -> str:
    if _is_placeholder(name):
        return UNSPECIFIED
    clean = _strip_conc(name)
    family = _name_anion(clean)
    if family:
        return family
    resolved = resolve_smiles(clean, smiles, doi, solvent=False)
    return (_smiles_anion(resolved) if resolved else None) or UNRESOLVED


def classify_salt(name, smiles=None, doi=None) -> str:
    """Anion family of one salt (``FSI``, ``PF6``, ``Halide``, ``Solid electrolyte (oxide)`` …).

    The name decides first; otherwise the registry SMILES, then the one on
    disk. A neutral molecule listed as a salt gives ``Neutral (not a salt)``.
    """
    return _classify_salt(name, smiles if isinstance(smiles, str) else None,
                          doi if isinstance(doi, str) else None)


@functools.lru_cache(maxsize=8192)
def _salt_cation(name, smiles, doi) -> str:
    if _is_placeholder(name):
        return UNSPECIFIED
    clean = _strip_conc(name)
    family = _classify_salt(name, smiles, doi)
    if family == "Neutral (not a salt)":
        return "None (neutral)"
    cation = _name_cation(clean)
    if cation:
        return cation
    if family.startswith("Solid electrolyte"):
        return "Na" if clean.lower().startswith("na") else "Li"
    if _IONIC_LIQUID_RE.search(clean):
        return "Organic cation"
    resolved = resolve_smiles(clean, smiles, doi, solvent=False)
    return (_smiles_cation(resolved) if resolved else None) or UNRESOLVED


def salt_cation(name, smiles=None, doi=None) -> str:
    """Cation of one salt: an element symbol, ``Organic cation`` or ``None (neutral)``."""
    return _salt_cation(name, smiles if isinstance(smiles, str) else None,
                        doi if isinstance(doi, str) else None)


# --------------------------------------------------------------------------
# Unit keys: one name per figure / table across copies
# --------------------------------------------------------------------------

_FIG_NAME_RE = re.compile(r"^fig(?:ure)?\.?\s*(S?)\s*(\d+)(.*)$", re.IGNORECASE)
_SI_FIG_LABEL_RE = re.compile(
    r"(?:supplementary|supp\.?|extended data)\s*fig(?:ure)?\.?\s*S?\s*(\d+)|fig(?:ure)?\.?\s*S\s*(\d+)",
    re.IGNORECASE)
_TABLE_RE = re.compile(r"^(supplementary\s+|supp\.?\s+)?table\.?\s*(S?)\s*(\d+)(.*)$", re.IGNORECASE)


def figure_key(name, figure: dict, kind: str, tag: str) -> str:
    """``Figure5`` / ``FigureS3`` for one figure, comparable across copies.

    A supplementary copy takes its number from ``original_label``
    ("Supplementary Fig. 24" -> ``FigureS24``); with no number anywhere the
    key is made unique to its file (``Figure2@<tag>``).
    """
    name = str(name).strip()
    m = _FIG_NAME_RE.match(name)
    if kind == "supplementary":
        if m and m.group(1):
            return f"FigureS{m.group(2)}{m.group(3).strip()}"
        label = (figure or {}).get("original_label") if isinstance(figure, dict) else None
        lm = _SI_FIG_LABEL_RE.search(label) if isinstance(label, str) else None
        if lm:
            return f"FigureS{lm.group(1) or lm.group(2)}"
        return f"{name}@{tag}"
    if m:
        return f"Figure{m.group(1).upper()}{m.group(2)}{m.group(3).strip()}"
    return re.sub(r"\s+", "", name)


def table_key(label, kind: str, tag: str) -> str:
    """``Table1`` / ``TableS3`` for one table; an SI table is always ``TableS<n>``."""
    label = str(label or "").strip()
    m = _TABLE_RE.match(label)
    if not m:
        return f"{label}@{tag}"
    supplementary = bool(m.group(1) or m.group(2)) or kind == "supplementary"
    suffix = re.sub(r"\s+", "", m.group(4))
    return f"Table{'S' if supplementary else ''}{m.group(3)}{suffix}"


# --------------------------------------------------------------------------
# Finding and loading the files
# --------------------------------------------------------------------------

def discover_paths(supplementary: bool = True, benchmark_run: str | None = BENCHMARK_RUN) -> list[str]:
    """Every extraction file on disk, as absolute paths.

    Main articles always; SI runs unless ``supplementary=False``; benchmark
    predictions of ``benchmark_run`` (``None`` for none).
    """
    root = Path(PROJECT_ROOT)
    paths = set(root.glob(IMAGE_DIR_GLOB))
    if supplementary:
        paths |= set(root.glob(SUPPLEMENTARY_GLOB))
    if benchmark_run:
        paths |= set((root / BENCHMARK_DATA).glob(f"*/pred/{benchmark_run}/Fig*_vlm.json"))
    return sorted(str(p) for p in paths if p.is_file())


def normalize_doi(doi) -> str:
    """``10.1002-bte2.x`` / ``10.1002_bte2.x`` / ``10.1002/bte2.x`` -> one key."""
    doi = (doi or "").strip().lower()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi)
    return re.sub(r"^(10\.\d+)[_/-]", r"\1/", doi, count=1)


def db_status() -> tuple[dict[str, int], set[str]]:
    """Pipeline status counts and the output paths the DB points at."""
    if not Path(DB_PATH).exists():
        return {}, set()
    conn = sqlite3.connect(DB_PATH)
    try:
        counts = dict(conn.execute("SELECT status, COUNT(*) FROM papers GROUP BY status"))
        tracked = {row[0] for row in conn.execute(
            "SELECT output_path FROM papers WHERE output_path IS NOT NULL")}
    except sqlite3.Error:
        return {}, set()
    finally:
        conn.close()
    return counts, tracked


def _real_title(title):
    return title.strip() if isinstance(title, str) and title.strip() and title.strip().upper() != "N/A" else None


def _documents(path: str, tracked: set[str]) -> list[dict]:
    """The extraction documents in one file: itself, or a wrapped benchmark
    prediction, plus the SI copies embedded in a main article."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"skip {path}: {exc}", file=sys.stderr)
        return []
    if not isinstance(data, dict):
        print(f"skip {path}: not an extraction document", file=sys.stderr)
        return []
    p = Path(path)
    rel = os.path.relpath(path)
    try:
        rel_root = os.path.relpath(p.resolve(), Path(PROJECT_ROOT).resolve())
    except ValueError:
        rel_root = rel
    is_tracked = rel in tracked or rel_root in tracked or str(p) in tracked
    mtime = os.path.getmtime(path)
    tag = p.parent.name

    if p.parent.parent.name == "pred":
        # A raw Source Data benchmark prediction: one figure per file.
        paper_dir = p.parents[2]
        article = {}
        try:
            article = json.loads((paper_dir / "article.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
        doi = normalize_doi((article or {}).get("doi") or paper_dir.name)
        name = p.stem.split("_")[0]
        doc = {"doi": doi, "title": (article or {}).get("title"), "provider": "benchmark",
               "graph_digitization": {name: data}}
        return [{"path": rel, "kind": "benchmark", "data": doc, "doi": doi, "mtime": mtime,
                 "tracked": is_tracked, "tag": tag}]

    parts = [part.lower() for part in p.parts]
    provider = str(data.get("provider") or "").lower()
    in_si_dir = any(a == "data" and b == "supplementary" for a, b in zip(parts, parts[1:]))
    if in_si_dir or provider == "supplementary":
        kind = "supplementary"
    elif "benchmark_lmb_image" in parts or provider == "benchmark":
        kind = "benchmark"
    else:
        kind = "main"
    doi = normalize_doi(data.get("doi")) or rel
    docs = [{"path": rel, "kind": kind, "data": data, "doi": doi, "mtime": mtime,
             "tracked": is_tracked, "tag": tag}]
    for i, embedded in enumerate(data.get("supplementary_extraction") or []):
        if isinstance(embedded, dict):
            docs.append({"path": f"{rel}#supplementary_extraction[{i}]", "kind": "supplementary",
                         "data": embedded, "doi": normalize_doi(embedded.get("doi")) or doi,
                         "mtime": mtime, "tracked": False, "tag": f"{tag}-si{i}"})
    return docs


def _schema(unit) -> int:
    version = unit.get("schema_version") if isinstance(unit, dict) else None
    return version if isinstance(version, int) else 0


def _doc_units(doc: dict):
    """Yield ``(origin, key, unit)`` for every figure, table and text block of one document."""
    data, kind, tag = doc["data"], doc["kind"], doc["tag"]
    for name, figure in (data.get("graph_digitization") or {}).items():
        if isinstance(figure, dict):
            yield "figure", figure_key(name, figure, kind, tag), figure
    tables = data.get("table_extraction")
    for i, table in enumerate(tables if isinstance(tables, list) else []):
        if isinstance(table, dict):
            source = table.get("source") if isinstance(table.get("source"), dict) else {}
            yield "table", table_key(source.get("label") or f"Table {i + 1}", kind, tag), table
    text = data.get("text_measurements")
    if isinstance(text, dict):
        yield "text", "TextS" if kind == "supplementary" else "Text", text


def load_papers(paths: list[str], tracked: set[str], *, include_benchmarks: bool = True,
                strict: bool = False) -> list[dict]:
    """Read every file and merge the copies of each paper, one unit per figure / table / text block.

    Growth snapshots use strict loading to avoid recording spurious removals
    and exclude benchmark documents before ranking the remaining copies.

    Each paper: ``doi``, ``title``, ``provider``, ``path`` (its main file),
    ``data`` (that file's document), ``units`` / ``unit_kinds`` /
    ``unit_paths`` (per origin, keyed by unit), ``files`` (every copy read,
    and whether it supplied a unit), ``sources`` (main / supplementary /
    benchmark, in that order) and ``duplicates`` (files that supplied nothing).
    """
    by_doi: dict[str, list[dict]] = collections.defaultdict(list)
    for path in paths:
        documents = _documents(path, tracked)
        if strict and not documents:
            raise ValueError(f"Missing or unreadable extraction document: {path}")
        for doc in documents:
            if not include_benchmarks and doc["kind"] == "benchmark":
                continue
            by_doi[doc["doi"]].append(doc)

    papers = []
    for doi, docs in by_doi.items():
        best: dict[tuple[str, str], tuple] = {}
        for index, doc in enumerate(docs):
            for origin, key, unit in _doc_units(doc):
                items = [i for i in _unit_items(origin, unit) if isinstance(i, dict)]
                rank = (_schema(unit), len(items), doc["tracked"], _KIND_PRIORITY[doc["kind"]],
                        doc["mtime"], doc["path"])
                if (origin, key) not in best or rank > best[(origin, key)][0]:
                    best[(origin, key)] = (rank, index, unit)
        units = {o: {} for o in ORIGINS}
        unit_kinds = {o: {} for o in ORIGINS}
        unit_paths = {o: {} for o in ORIGINS}
        won = collections.Counter()
        for (origin, key), (_, index, unit) in sorted(best.items(), key=lambda kv: (ORIGINS.index(kv[0][0]), kv[0][1])):
            units[origin][key] = unit
            unit_kinds[origin][key] = docs[index]["kind"]
            unit_paths[origin][key] = docs[index]["path"]
            won[index] += 1

        def primary_rank(i):
            d = docs[i]
            return (d["kind"] == "main", "#" not in d["path"], d["tracked"], won[i] > 0, won[i], d["mtime"], d["path"])
        primary = max(range(len(docs)), key=primary_rank)
        main_docs = [d for d in docs if d["kind"] == "main"]
        title = next((t for t in (_real_title(d["data"].get("title")) for d in
                                  sorted(docs, key=lambda d: -_KIND_PRIORITY[d["kind"]])) if t), None)
        provider = (docs[primary]["data"].get("provider") if main_docs else None) or docs[primary]["kind"]
        kinds_used = {docs[i]["kind"] for i in won}
        files = []
        for i, d in enumerate(docs):
            context = d["data"].get("supplementary_context")
            source = d["data"].get("source_document") or {}
            files.append({"path": d["path"], "kind": d["kind"], "provider": d["data"].get("provider"),
                          "publisher": d["data"].get("publisher"), "extracted_at": d["data"].get("extracted_at"),
                          "asset_id": source.get("asset_id") if isinstance(source, dict) else None,
                          "title": _real_title(d["data"].get("title")), "mtime": d["mtime"],
                          "used": won[i] > 0,
                          "context_fingerprint": context.get("fingerprint") if isinstance(context, dict) else None})
        papers.append({
            "doi": doi, "title": title, "provider": provider,
            "path": docs[primary]["path"], "data": docs[primary]["data"],
            "units": units, "unit_kinds": unit_kinds, "unit_paths": unit_paths, "files": files,
            "sources": [k for k in SOURCE_KINDS if k in kinds_used],
            "duplicates": [d["path"] for i, d in enumerate(docs)
                           if i != primary and won[i] == 0 and "#" not in d["path"]],
        })
    return sorted(papers, key=lambda p: p["doi"])


# --------------------------------------------------------------------------
# Records: one per figure series, table row or in-text statement
# --------------------------------------------------------------------------

def _unit_items(origin: str, unit: dict) -> list:
    """The raw series (figure) or rows (table, text) of one unit."""
    if not isinstance(unit, dict):
        return []
    items = unit.get("series") if origin == "figure" else unit.get("rows")
    return items if isinstance(items, list) else []


def _panel_fom(panel: dict) -> tuple[list[str], str | None]:
    """Canonical FoMs and x-quantity for a panel, inferring from axes if needed."""
    fom, _ = normalize_property_fom(panel.get("property_fom"), panel.get("y_label"), panel.get("y_unit"))
    xq = normalize_x_quantity(panel.get("x_quantity"), panel.get("x_label"), panel.get("x_unit"))
    return fom, xq


def _empty_record(version) -> dict:
    record = {key: [] for key, _, _ in HISTOGRAMS}
    record.update(schema_version=version, measurements=0, cited=False)
    return record


def _fill_chemistry(record: dict, electrolyte: dict, doi) -> None:
    electrolyte = electrolyte if isinstance(electrolyte, dict) else {}
    solvents = [s for s in electrolyte.get("solvents") or [] if _names([s])]
    salts = [s for s in electrolyte.get("salts") or [] if _names([s])]
    record["solvent"] = [_solvent_label(s["name"].strip()) for s in solvents]
    record["solvent_class"] = [c for s in solvents for c in classify_solvent(s["name"], s.get("SMILES"), doi)]
    record["electrolyte_class"] = [classify_electrolyte(electrolyte, doi)]
    record["salt"] = [_salt_label(s["name"]) for s in salts]
    record["salt_class"] = [classify_salt(s["name"], s.get("SMILES"), doi) for s in salts]
    record["salt_cation"] = [salt_cation(s["name"], s.get("SMILES"), doi) for s in salts]
    record["additive"] = _names(electrolyte.get("additives"))


def _material_labels(role: str, value) -> list[str]:
    """Families of a separator, binder, current collector or conductive additive.

    Read from the reported wording with the tables of ``libs.components``, so a
    chart never waits for a backfill. A blend counts once under each material;
    "polymer binder" and the like count under none; a name the tables do not
    know keeps its own bar.
    """
    name = _component_name(value)
    if not name or _is_placeholder(name):
        return []
    match = resolve_component(role, value)
    if match.resolved:
        return ["solid electrolyte" if category == SOLID_ELECTROLYTE else family
                for family, _, category in match.parts]
    if match.status == UNNAMED_MATERIAL:
        return []
    if match.base_category == SOLID_ELECTROLYTE:        # "PNT-SPE"
        return ["solid electrolyte"]
    normalized = normalize_component(name)
    return [normalized["name"]] if normalized else []


def _fill_cell(record: dict, chemistry, components) -> None:
    record["battery_chemistry"] = [c for c in chemistry or [] if isinstance(c, str) and c.strip()]
    components = components if isinstance(components, dict) else {}
    for key in ("cathode", "anode"):
        name = _component_name(components.get(key))
        if name:
            record[key] = [name]


def _fill_materials(record: dict, item: dict, shared: dict) -> None:
    """Read cell format and components, including both electrodes' binders and carbons."""
    if isinstance(item.get("subject"), dict) and is_standalone(item):
        return
    # A row can override just one design field and inherit the rest.
    for source in (item, shared):
        design = source.get("cell_design")
        if not isinstance(design, dict):
            continue
        raw = design.get("cell_format")
        if _is_placeholder(raw.get("value") if isinstance(raw, dict) else raw):
            continue
        record["cell_format"] = [parse_cell_format(raw)["value"]]
        break
    components = item.get("cell_components")
    components = components if isinstance(components, dict) else {}
    shared = shared.get("cell_components")
    shared = shared if isinstance(shared, dict) else {}
    for key in ("separator", "current_collector"):
        record[key] = _material_labels(key, components.get(key) or shared.get(key))
    binders = _material_labels("binder", components.get("binder") or shared.get("binder"))
    carbons = []
    for key in ("cathode", "anode"):
        electrode = components.get(key) or shared.get(key)
        if isinstance(electrode, dict):
            binders.extend(_material_labels("binder", electrode.get("binder")))
            carbons.extend(_material_labels("conductive_additive", electrode.get("conductive_additive")))
    record["binder"] = list(dict.fromkeys(binders))
    record["conductive_additive"] = list(dict.fromkeys(carbons))


def _figure_records(unit: dict, doi=None) -> list[dict]:
    """One flat record per series (dict) of a figure, in order."""
    version = unit.get("schema_version")
    shared = unit.get("shared") if isinstance(unit.get("shared"), dict) else {}
    panels = unit.get("panels") if isinstance(unit.get("panels"), dict) else {}
    panel_fom = {p: _panel_fom(pd) for p, pd in panels.items() if isinstance(pd, dict)}
    legacy_fom = legacy_electrolyte = None
    if not version:
        axes = unit.get("axes") or {}
        legacy_fom = _panel_fom({"y_label": axes.get("y_label"), "y_unit": axes.get("y_unit"),
                                 "x_label": axes.get("x_label"), "x_unit": axes.get("x_unit")})
        legacy_electrolyte = (unit.get("metadata") or {}).get("electrolyte_details") or {}
    records = []
    for series in _unit_items("figure", unit):
        if not isinstance(series, dict):
            continue
        record = _empty_record(version)
        _fill_materials(record, series, shared)
        if version:
            _fill_cell(record, series.get("battery_chemistry"), series.get("cell_components"))
            fom, xq = panel_fom.get(series.get("panel"), ([], None))
            if series.get("property_fom"):
                fom, _ = normalize_property_fom(series["property_fom"])
            if series.get("x_quantity"):
                xq = normalize_x_quantity(series["x_quantity"]) or xq
            electrolyte = series.get("electrolyte") or {}
        else:
            fom, xq = legacy_fom
            electrolyte = legacy_electrolyte
        _fill_chemistry(record, electrolyte, doi)
        record["property_fom"] = list(dict.fromkeys(fom))
        record["x_quantity"] = [xq] if xq else []
        records.append(record)
    return records


def _merged(row: dict, shared: dict, key: str):
    value = row.get(key)
    return value if value else shared.get(key)


def _row_records(unit: dict, doi=None) -> list[dict]:
    """One flat record per row (dict) of a table or text block; ``shared`` fills what a row leaves empty."""
    version = unit.get("schema_version")
    shared = unit.get("shared") if isinstance(unit.get("shared"), dict) else {}
    records = []
    for row in _unit_items("table", unit):
        if not isinstance(row, dict):
            continue
        record = _empty_record(version)
        _fill_cell(record, _merged(row, shared, "battery_chemistry"), _merged(row, shared, "cell_components"))
        _fill_materials(record, row, shared)
        _fill_chemistry(record, _merged(row, shared, "electrolyte") or {}, doi)
        measurements = [m for m in row.get("measurements") or [] if isinstance(m, dict)]
        foms = []
        for m in measurements:
            fom, _ = normalize_property_fom(m.get("property_fom"), m.get("property_as_stated"), m.get("unit"))
            foms.extend(fom)
        record["property_fom"] = list(dict.fromkeys(foms))
        record["measurements"] = len(measurements)
        record["cited"] = row.get("is_this_work") is False
        records.append(record)
    return records


def _units_from_data(data: dict) -> dict:
    """Units of a lone document, keyed by their names on disk (no merging)."""
    units = {o: {} for o in ORIGINS}
    for name, figure in (data.get("graph_digitization") or {}).items():
        if isinstance(figure, dict):
            units["figure"][name] = figure
    tables = data.get("table_extraction")
    for i, table in enumerate(tables if isinstance(tables, list) else []):
        if isinstance(table, dict):
            source = table.get("source") if isinstance(table.get("source"), dict) else {}
            units["table"].setdefault(source.get("label") or f"Table {i + 1}", table)
    text = data.get("text_measurements")
    if isinstance(text, dict):
        source = text.get("source") if isinstance(text.get("source"), dict) else {}
        units["text"][source.get("label") or "Text"] = text
    return units


def iter_records(paper: dict):
    """Yield ``(origin, unit_key, record)`` for every series, table row and text statement.

    A record is a flat dict with one list per histogram key, plus
    ``schema_version``, ``measurements`` (count) and ``cited`` (a row the
    paper reports from other work), whatever schema it came from.
    """
    units = paper.get("units") or _units_from_data(paper.get("data") or {})
    doi = paper.get("doi")
    for origin in ORIGINS:
        for key, unit in (units.get(origin) or {}).items():
            if not isinstance(unit, dict):
                continue
            records = _figure_records(unit, doi) if origin == "figure" else _row_records(unit, doi)
            for record in records:
                yield origin, key, record


# --------------------------------------------------------------------------
# Counting
# --------------------------------------------------------------------------

def compute_stats(papers: list[dict], status_counts: dict[str, int], include_cited: bool = True) -> dict:
    """Corpus totals and, per histogram, counts per view (all / figure / table / text) and level.

    Levels: ``papers`` (distinct papers), ``sources`` (distinct figures,
    tables or text blocks) and ``records``. ``include_cited=False`` leaves
    out the rows a paper cites from other work (``is_this_work`` false).
    """
    counts = {key: {view: {level: collections.Counter() for level in LEVELS} for view in VIEWS}
              for key, _, _ in HISTOGRAMS}
    seen = {key: {view: {"papers": set(), "sources": set()} for view in VIEWS} for key, _, _ in HISTOGRAMS}
    totals = collections.Counter()
    schema_papers, source_papers, origin_papers = collections.Counter(), collections.Counter(), collections.Counter()
    units_by_source = {o: collections.Counter() for o in ORIGINS}
    per_paper = []

    for paper in papers:
        doi = paper["doi"]
        units_seen = {o: set() for o in ORIGINS}
        here = collections.Counter()
        versions = set()
        for origin, key, record in iter_records(paper):
            if record["cited"]:
                totals["cited_rows"] += 1
                if not include_cited:
                    continue
            units_seen[origin].add(key)
            here[origin] += 1
            here["measurements"] += record["measurements"]
            if origin == "figure":
                versions.add(record["schema_version"] or "legacy")
            unit_id = (doi, origin, key)
            for hkey, _, _ in HISTOGRAMS:
                if origin not in HISTOGRAM_ORIGINS.get(hkey, ORIGINS):
                    continue
                for value in dict.fromkeys(record[hkey]):   # unique within the record
                    for view in ("all", origin):
                        c, s = counts[hkey][view], seen[hkey][view]
                        c["records"][value] += 1
                        if (unit_id, value) not in s["sources"]:
                            s["sources"].add((unit_id, value))
                            c["sources"][value] += 1
                        if (doi, value) not in s["papers"]:
                            s["papers"].add((doi, value))
                            c["papers"][value] += 1
        kinds = paper.get("unit_kinds") or {}
        for origin in ORIGINS:
            for key in units_seen[origin]:
                units_by_source[origin][(kinds.get(origin) or {}).get(key, "main")] += 1
            if units_seen[origin]:
                origin_papers[origin] += 1
        for v in versions or {"no figures"}:
            schema_papers[str(v)] += 1
        for kind in paper.get("sources") or ["main"]:
            source_papers[kind] += 1
        n = {"figures": len(units_seen["figure"]), "series": here["figure"],
             "tables": len(units_seen["table"]), "table_rows": here["table"],
             "text_blocks": len(units_seen["text"]), "text_rows": here["text"],
             "measurements": here["measurements"]}
        totals.update(n)
        data = paper.get("data") or {}
        per_paper.append({"doi": doi, "path": paper.get("path"),
                          "title": paper.get("title") or data.get("title"),
                          "provider": paper.get("provider") or data.get("provider"),
                          "sources": paper.get("sources") or ["main"], **n,
                          "schema": sorted(str(v) for v in versions),
                          "duplicates": paper.get("duplicates") or []})

    def ordered(key):
        a = counts[key]["all"]
        values = sorted(a["records"], key=lambda v: (-a["papers"][v], -a["records"][v], str(v)))
        return {view: {level: {v: counts[key][view][level][v] for v in values if counts[key][view][level][v]}
                       for level in LEVELS} for view in VIEWS}

    return {
        "corpus": {
            "papers": len(papers),
            **{k: totals[k] for k in ("figures", "series", "tables", "table_rows", "text_blocks",
                                      "text_rows", "measurements", "cited_rows")},
            "include_cited": include_cited,
            "papers_by_schema": dict(schema_papers),
            "papers_by_source": dict(source_papers),
            "papers_by_origin": dict(origin_papers),
            "units_by_source": {o: dict(c) for o, c in units_by_source.items()},
            "db_status": status_counts,
        },
        "histograms": {
            key: {"title": title, "unit": unit, "origins": list(HISTOGRAM_ORIGINS.get(key, ORIGINS)),
                  "views": ordered(key)}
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
             f"**{c['papers']} papers**: {c['figures']} figures ({c['series']} digitized series), "
             f"{c['tables']} tables ({c['table_rows']} rows), {c['text_blocks']} text blocks "
             f"({c['text_rows']} statements), {c['measurements']} measurements; counted from the "
             f"extractions on disk.", ""]
    if c["cited_rows"]:
        lines.append(f"Rows citing other work: {c['cited_rows']} "
                     f"({'included' if c['include_cited'] else 'left out'}).")
    if c["db_status"]:
        lines.append("Pipeline status in `data/alime.db`: " + ", ".join(
            f"{k} {v}" for k, v in sorted(c["db_status"].items(), key=lambda kv: -kv[1])))
    lines.append("Papers by source: " + ", ".join(f"{k} {v}" for k, v in c["papers_by_source"].items()))
    lines.append("Papers by figure schema: " + ", ".join(
        f"{k} {v}" for k, v in sorted(c["papers_by_schema"].items())))
    lines.append("")
    for key, h in stats["histograms"].items():
        views = h["views"]
        lines += [f"## {h['title']}", "",
                  "| value | papers | figure series | table rows | text statements |",
                  "|---|---:|---:|---:|---:|"]
        values = list(views["all"]["papers"])
        for value in values[:top]:
            lines.append(f"| {value} | {views['all']['papers'][value]} | "
                         f"{views['figure']['records'].get(value, 0)} | "
                         f"{views['table']['records'].get(value, 0)} | "
                         f"{views['text']['records'].get(value, 0)} |")
        extra = len(values) - top
        if extra > 0:
            lines.append(f"| … {extra} more | | | | |")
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
  .card-title, .formats { display: flex; align-items: center; gap: 6px; }
  .card-title { justify-content: space-between; flex-wrap: wrap; }
  .formats button { border: 1px solid var(--rule); background: var(--card); color: var(--accent-ink); border-radius: 5px; padding: 5px 9px; font: 500 13px var(--sans); cursor: pointer; }
  .formats button:hover { background: var(--bar-track); }
  .formats button:disabled { opacity: .45; cursor: default; }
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
    <p class="sub">What the extracted papers contain, counted from every extraction on disk: main articles, Supplementary Information and benchmark predictions, one copy per figure, table or text block. Pick where records come from and what each count means below.</p>
  </header>
  <section class="totals" id="totals"></section>
  <div class="funnel" id="funnel"></div>
  <div class="controls">
    <span class="hint">Records from</span>
    <div class="seg" role="radiogroup" aria-label="Record origin">
      <label><input type="radio" name="view" value="all" checked><span>All</span></label>
      <label><input type="radio" name="view" value="figure"><span>Figures</span></label>
      <label><input type="radio" name="view" value="table"><span>Tables</span></label>
      <label><input type="radio" name="view" value="text"><span>Text</span></label>
    </div>
    <span class="hint">Count by</span>
    <div class="seg" role="radiogroup" aria-label="Counting unit">
      <label><input type="radio" name="level" value="papers" checked><span>Papers</span></label>
      <label><input type="radio" name="level" value="sources"><span>Figures / tables</span></label>
      <label><input type="radio" name="level" value="records"><span>Records</span></label>
    </div>
  </div>
  <section class="grid" id="grid"></section>
  <footer id="foot"></footer>
</main>
<script>__EXPORT_SCRIPT__</script>
<script id="stats" type="application/json">__STATS__</script>
<script>
(function () {
  var stats = JSON.parse(document.getElementById("stats").textContent);
  var TOP = __TOP__;
  var corpus = stats.corpus;
  var esc = function (s) { return String(s).replace(/[&<>"]/g, function (c) { return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]; }); };
  var fmt = function (n) { return Number(n || 0).toLocaleString(); };

  var sources = Object.keys(corpus.papers_by_source || {}).map(function (k) { return k + " " + corpus.papers_by_source[k]; }).join(" · ");
  document.getElementById("totals").innerHTML = [
    ["Papers", corpus.papers, sources],
    ["Figures", corpus.figures, fmt(corpus.series) + " digitized series"],
    ["Tables", corpus.tables, fmt(corpus.table_rows) + " rows"],
    ["Text", corpus.text_blocks, fmt(corpus.text_rows) + " statements"],
    ["Measurements", corpus.measurements, "in table and text rows"]
  ].map(function (t) {
    return '<div class="tile"><div class="label">' + t[0] + '</div><div class="value">' + fmt(t[1]) + '</div><div class="note">' + esc(t[2]) + '</div></div>';
  }).join("");

  var st = corpus.db_status || {};
  var order = Object.keys(st).sort(function (a, b) { return st[b] - st[a]; });
  document.getElementById("funnel").innerHTML = order.length
    ? '<span>alime.db</span>' + order.map(function (k) { return "<span><b>" + st[k] + "</b> " + esc(k) + "</span>"; }).join("")
    : "";

  var grid = document.getElementById("grid");
  var cards = Object.keys(stats.histograms).map(function (key) {
    var card = document.createElement("article");
    card.className = "card";
    card.innerHTML = '<div class="card-title"><h2>' + esc(stats.histograms[key].title) + '</h2><span class="formats"></span></div><div class="meta"></div><div class="rows"></div><div class="more"></div>';
    grid.appendChild(card);
    return { card: card, h: stats.histograms[key], key: key };
  });

  var state = { view: "all", level: "papers" };
  var LEVEL_NAME = { papers: "paper", sources: "figure / table / text block", records: "record" };
  function render() {
    cards.forEach(function (c) {
      var v = c.h.views[state.view];
      var applies = state.view === "all" || c.h.origins.indexOf(state.view) >= 0;
      var all = Object.keys(c.h.views.all.papers);
      var values = all.filter(function (x) { return v.papers[x]; }).slice(0, TOP);
      var counts = values.map(function (x) { return v[state.level][x] || 0; });
      ChartExport.bind(c.card.querySelector(".formats"), {
        kind: "histogram", title: c.h.title,
        file: [c.key, state.view, state.level, __GENERATED__].join("_"),
        subtitle: [{all:"All types",figure:"Figures",table:"Tables",text:"Text"}[state.view],
                   {papers:"Papers",sources:"Source units",records:"Records"}[state.level],
                   corpus.include_cited ? "Cited rows included" : "Cited rows excluded",
                   corpus.papers_by_source.benchmark ? "Includes benchmarks" : "No benchmarks",
                   __GENERATED__].join("  ·  "),
        rows: values.map(function (name,i) { return {name:name,total:counts[i]}; })
      });
      var max = Math.max.apply(null, counts.concat([1]));
      var total = all.filter(function (x) { return v.papers[x]; }).length;
      c.card.querySelector(".meta").textContent = applies
        ? total + " distinct values · counted per " + LEVEL_NAME[state.level]
        : "not recorded for " + state.view + " records";
      c.card.querySelector(".more").textContent = total > values.length ? "+ " + (total - values.length) + " more, see stats.md" : "";
      c.card.querySelector(".rows").innerHTML = values.map(function (x, i) {
        var n = counts[i];
        var tip = x + " — " + fmt(v.papers[x]) + " papers, " + fmt(v.sources[x]) + " figures / tables / text blocks, " + fmt(v.records[x]) + " records";
        return '<div class="row' + (n ? "" : " zero") + '" title="' + esc(tip) + '"><div class="name">' + esc(x) + '</div>' +
               '<div class="track"><div class="bar" style="width:' + (100 * n / max).toFixed(1) + '%"></div><span class="n">' + fmt(n) + '</span></div></div>';
      }).join("");
    });
  }
  ["view", "level"].forEach(function (name) {
    document.querySelectorAll('input[name="' + name + '"]').forEach(function (r) {
      r.addEventListener("change", function () { state[name] = r.value; render(); });
    });
  });
  render();
  document.getElementById("foot").textContent = "generated " + __GENERATED__ + " · " + corpus.papers + " papers · python corpus_stats.py --out <dir>";
})();
</script>
"""


def render_html(stats: dict, top: int) -> str:
    """Self-contained report page: totals, pipeline funnel, one card per histogram, switchable views."""
    import datetime as dt
    payload = json.dumps(stats, ensure_ascii=False).replace("</", "<\\/")
    labels = (label for h in stats["histograms"].values() for label in h["views"]["all"]["papers"])
    return (_HTML.replace("__TOP__", str(top)).replace("__GENERATED__", json.dumps(dt.date.today().isoformat()))
            .replace("__EXPORT_SCRIPT__", export_script(labels)).replace("__STATS__", payload))


def plot_histograms(stats: dict, out_dir: Path, top: int, formats=("png",), dpi=600) -> list[Path]:
    """Export the paper and record panels together for each histogram."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    surface, ink, ink_2, grid, bar = "#fcfcfb", "#0b0b0b", "#52514e", "#e5e4e0", "#2a78d6"
    plt.rcParams.update({"font.family": "sans-serif", "font.size": 10, "pdf.fonttype": 42,
                         "axes.edgecolor": grid, "axes.labelcolor": ink_2,
                         "xtick.color": ink_2, "ytick.color": ink,
                         "figure.facecolor": surface, "axes.facecolor": surface})
    written = []
    for key, h in stats["histograms"].items():
        view = h["views"]["all"]
        values = list(view["papers"].keys())[:top]
        if not values:
            continue
        levels = [("papers", "Papers"), ("records", "Records")]
        height = max(2.4, 0.34 * len(values) + 1.2)
        fig, axes = plt.subplots(1, len(levels), figsize=(11, height), sharey=True)
        for ax, (level, label) in zip(axes, levels):
            ys = range(len(values))[::-1]
            xs = [view[level].get(v, 0) for v in values]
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
        for fmt in dict.fromkeys(formats):
            path = out_dir / f"{key}.{fmt}"
            fig.savefig(path, dpi=dpi)
            written.append(path)
        plt.close(fig)
    return written


def _write_reports(stats: dict, markdown: str, top: int, out: Path | None, formats, dpi: int) -> int:
    """Stage exports before replacing the local report and documentation snapshot."""
    html = render_html(stats, top)
    written = []
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=out) as staging:
            stage = Path(staging)
            (stage / "stats.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
            (stage / "stats.md").write_text(markdown, encoding="utf-8")
            (stage / "index.html").write_text(html, encoding="utf-8")
            if formats:
                written = plot_histograms(stats, stage, top, formats, dpi)
            for path in [*written, stage / "stats.json", stage / "stats.md", stage / "index.html"]:
                path.replace(out / path.name)

    docs_report = Path(PROJECT_ROOT) / "docs" / "_static" / "corpus-stats" / "index.html"
    docs_report.parent.mkdir(parents=True, exist_ok=True)
    # A documentation build can read the last complete snapshot during a refresh.
    with TemporaryDirectory(dir=docs_report.parent, prefix=".") as staging:
        snapshot = Path(staging) / "index.html"
        snapshot.write_text(html, encoding="utf-8")
        snapshot.replace(docs_report)
    print(f"Updated {docs_report}", file=sys.stderr)
    return len(written)


def refresh() -> Path:
    """Refresh the full corpus for Prefect, keeping the previous report on bad input."""
    import fcntl

    out = Path(PROJECT_ROOT) / "reports" / "corpus_stats"
    out.mkdir(parents=True, exist_ok=True)
    with (out / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        status_counts, tracked = db_status()
        papers = load_papers(discover_paths(), tracked, strict=True)
        if not papers:
            raise ValueError("No extraction documents. Keeping the previous report.")
        stats = compute_stats(papers, status_counts)
        top = 20
        _write_reports(stats, render_markdown(stats, top), top, out, ("pdf", "png"), 600)
    return out / "index.html"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", help="extraction files (default: everything discover_paths finds)")
    parser.add_argument("--out", type=Path, help="directory for stats.json, stats.md, index.html and figures")
    parser.add_argument("--top", type=int, default=20, help="bars per histogram (default 20)")
    parser.add_argument("--no-plots", action="store_true", help="skip batch figure export")
    parser.add_argument("--format", nargs="+", choices=("pdf", "png"), default=["png"],
                        help="figure formats for --out (default png)")
    parser.add_argument("--dpi", type=int, default=600, help="PNG resolution for --out (default 600)")
    parser.add_argument("--exclude-cited", action="store_true",
                        help="leave out table/text rows the paper cites from other work")
    parser.add_argument("--no-supplementary", action="store_true", help="skip the SI runs under data/supplementary/")
    parser.add_argument("--benchmark-run", default=BENCHMARK_RUN,
                        help=f"benchmark prediction run to include (default {BENCHMARK_RUN}; 'none' to skip)")
    args = parser.parse_args(argv)
    if args.dpi < 1:
        parser.error("--dpi must be positive")

    benchmark_run = None if str(args.benchmark_run).lower() in ("", "none", "off") else args.benchmark_run
    paths = args.files or discover_paths(supplementary=not args.no_supplementary, benchmark_run=benchmark_run)
    if not paths:
        print("no extraction files found", file=sys.stderr)
        return 1
    status_counts, tracked = db_status()
    papers = load_papers(paths, tracked)
    if not papers:
        print("no readable extraction files found", file=sys.stderr)
        return 1
    stats = compute_stats(papers, status_counts, include_cited=not args.exclude_cited)
    markdown = render_markdown(stats, args.top)
    print(markdown)
    formats = () if args.no_plots else args.format
    count = _write_reports(stats, markdown, args.top, args.out, formats, args.dpi)
    if args.out:
        print(f"\nwrote {args.out / 'stats.json'}, {args.out / 'stats.md'}, {args.out / 'index.html'}"
              + (f" and {count} figures" if count else ""), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
