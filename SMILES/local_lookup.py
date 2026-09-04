"""Local SMILES lookup backed by ``data/solvent_salt_list.csv``.

The CSV maps common electrolyte abbreviations (PC, DMC, EC, TFSI, ...) to
SMILES, with ``solvent``, ``cation``, and ``anion`` categories.  Names coming
out of figure legends and captions are usually acronyms that PubChem cannot
resolve, so this local table is consulted *before* any PubChem call.

Salts are not stored as single rows: cations and anions are separate entries,
so salt names like ``LiPF6``, ``NaTFSI`` or ``Zn(TFSI)2`` are resolved by
splitting them into a cation and an anion and joining the two SMILES with a
``.`` (count inferred from the cation charge when not written explicitly).
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

_CSV_PATH = Path(__file__).resolve().parent.parent / "data" / "solvent_salt_list.csv"

# Strip leading concentration qualifiers, e.g. "1 M LiPF6", "1.5m LiFSI".
_CONC_PREFIX = re.compile(r"^\s*\d+(?:\.\d+)?\s*[mM]\s+")

_cache: dict | None = None


def _norm_name(name: str) -> str:
    """Normalise a full chemical name for matching (case/space-insensitive)."""
    return re.sub(r"\s+", "", name).lower()


def _load_table() -> dict:
    """Load and index the CSV once; returns lookup dicts keyed by category."""
    global _cache
    if _cache is not None:
        return _cache

    table = {
        "abbr": {},        # lowercased abbr -> (smiles, category)
        "name": {},        # normalised full name -> (smiles, category)
        "cations": {},     # lowercased abbr -> smiles  (e.g. "li" -> "[Li+]")
        "cation_names": {},  # "lithium" -> smiles (CSV names minus "ion")
        "anions": {},      # lowercased abbr -> smiles
        "anion_names": {},
    }
    try:
        with open(_CSV_PATH, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                abbr = (row.get("abbr") or "").strip()
                name = (row.get("name") or "").strip()
                category = (row.get("category") or "").strip().lower()
                smiles = (row.get("smiles") or "").strip()
                if not smiles or not (abbr or name):
                    continue
                if abbr:
                    table["abbr"].setdefault(abbr.lower(), (smiles, category))
                if name:
                    table["name"].setdefault(_norm_name(name), (smiles, category))
                if category == "cation":
                    if abbr:
                        table["cations"].setdefault(abbr.lower(), smiles)
                    base = _norm_name(name)
                    if base.endswith("ion"):
                        base = base[:-3]
                    if base:
                        table["cation_names"].setdefault(base, smiles)
                elif category == "anion":
                    if abbr:
                        table["anions"].setdefault(abbr.lower(), smiles)
                    if name:
                        table["anion_names"].setdefault(_norm_name(name), smiles)
    except FileNotFoundError:
        pass

    _cache = table
    return table


def _cation_charge(cation_smiles: str) -> int:
    """Read the positive charge off a cation SMILES like ``[Zn+2]``."""
    m = re.search(r"\+(\d*)", cation_smiles)
    if not m:
        return 1
    return int(m.group(1)) if m.group(1) else 1


def _resolve_salt(name: str, table: dict) -> str | None:
    """Resolve concatenated salt names (LiPF6, NaTFSI, Zn(TFSI)2, ...)."""
    compact = name.replace(" ", "")
    # Longest cation abbreviation first so e.g. "Cs..." is not read as "C...".
    for cat_abbr in sorted(table["cations"], key=len, reverse=True):
        if not compact.lower().startswith(cat_abbr):
            continue
        rest = compact[len(cat_abbr):]
        if not rest:
            continue
        cat_smiles = table["cations"][cat_abbr]

        m = re.match(r"^\((.+)\)(\d+)$", rest)
        if m:
            anion_part, count = m.group(1), int(m.group(2))
        else:
            anion_part, count = rest, None

        anion_smiles = table["anions"].get(anion_part.lower())
        if anion_smiles is None:
            anion_smiles = table["anion_names"].get(_norm_name(anion_part))
        if anion_smiles is None:
            continue

        n = count if count is not None else _cation_charge(cat_smiles)
        return ".".join([cat_smiles] + [anion_smiles] * n)

    # Spelled-out salts: "lithium hexafluorophosphate" etc.
    lowered = _norm_name(name)
    for cat_name in sorted(table["cation_names"], key=len, reverse=True):
        if not lowered.startswith(cat_name):
            continue
        anion_smiles = table["anion_names"].get(lowered[len(cat_name):])
        if anion_smiles is not None:
            cat_smiles = table["cation_names"][cat_name]
            return ".".join([cat_smiles] + [anion_smiles] * _cation_charge(cat_smiles))
    return None


def lookup_local_smiles(name: str) -> str | None:
    """Resolve a chemical name/acronym to SMILES using the local CSV.

    Tries, in order: abbreviation match, full-name match, and salt
    (cation + anion) combination. Returns ``None`` when nothing matches.
    """
    if not isinstance(name, str) or not name.strip():
        return None
    table = _load_table()
    if not table["abbr"] and not table["name"]:
        return None

    cleaned = _CONC_PREFIX.sub("", name).strip()

    hit = table["abbr"].get(cleaned.lower())
    if hit:
        return hit[0]

    hit = table["name"].get(_norm_name(cleaned))
    if hit:
        return hit[0]

    return _resolve_salt(cleaned, table)
