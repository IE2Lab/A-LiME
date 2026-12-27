"""Local SMILES lookup backed by ``data/solvent_salt_list.csv``.

The CSV maps common electrolyte abbreviations (PC, DMC, EC, TFSI, ...) to
SMILES, with ``solvent``, ``salt``, ``cation``, and ``anion`` categories. Names coming
out of figure legends and captions are usually acronyms that PubChem cannot
resolve, so this local table is consulted *before* any PubChem call.

Complete salts can be stored directly. Cation and anion entries also resolve
salt names like ``LiPF6``, ``NaTFSI`` or ``Zn(TFSI)2`` by
splitting them into a cation and an anion and joining the two SMILES with a
``.`` (count inferred from the cation charge when not written explicitly).
"""

from __future__ import annotations

import csv
import math
import re
from pathlib import Path

from libs.SMILES.name_class import ELEMENTS

_CSV_PATH = Path(__file__).resolve().parents[2] / "data" / "solvent_salt_list.csv"

# Strip leading concentration qualifiers, e.g. "1 M LiPF6", "1.5m LiFSI".
_CONC_PREFIX = re.compile(r"^\s*\d+(?:\.\d+)?\s*[mM]\s+")

_cache: dict | None = None
_cache_stamp = None


def _norm_name(name: str) -> str:
    """Normalise a full chemical name for matching (case/space-insensitive)."""
    return re.sub(r"\s+", "", name).lower()


def _index_row(table, row):
    abbr = (row.get("abbr") or "").strip()
    name = (row.get("name") or "").strip()
    category = (row.get("category") or "").strip().lower()
    smiles = (row.get("smiles") or "").strip()
    if not smiles or not (abbr or name):
        return
    if abbr:
        table["abbr_exact"].setdefault(abbr, (smiles, category))
        table["abbr_roles"].setdefault(abbr, {}).setdefault(category, smiles)
        table["abbr"].setdefault(abbr.lower(), (smiles, category))
        if abbr in ELEMENTS:
            table["abbr"].setdefault(abbr, (smiles, category))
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


def _file_stamp(path):
    try:
        stat = path.stat()
        return str(path), stat.st_ino, stat.st_mtime_ns, stat.st_size
    except FileNotFoundError:
        return str(path), None


def _load_table() -> dict:
    """Read CSV and aliases again when either changes, including in other workers."""
    import os
    from libs.SMILES.registry import identities_path, read_identities
    from libs.SMILES.standardize import standardized_smiles
    global _cache, _cache_stamp
    path = Path(os.getenv("A_LIME_CHEMICAL_TABLE") or _CSV_PATH)
    sidecar = identities_path(path)
    stamp = (_file_stamp(path), _file_stamp(sidecar))
    if _cache is not None and stamp == _cache_stamp:
        return _cache
    table = {key: {} for key in ("abbr", "abbr_exact", "abbr_roles", "name", "cations", "cation_names", "anions", "anion_names", "paper_names",
                                 "paper_names_exact")}
    rows = []
    try:
        with path.open(newline="", encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        for row in rows:
            _index_row(table, row)
    except FileNotFoundError:
        pass
    if sidecar.exists():
        # A sidecar observation cannot resurrect an identity removed from CSV.
        structures = {standardized_smiles(r.get("smiles")): r.get("smiles") for r in rows}
        state = read_identities(path)
        for key, entry in state["identities"].items():
            smiles = structures.get(key)
            if not smiles:
                continue
            for observation in entry["observations"]:
                if observation.get("global_name", True):
                    _index_row(table, {**observation, "smiles": smiles})
                doi = observation.get("doi")
                if doi:
                    for name in observation.get("paper_names") or []:
                        table["paper_names_exact"].setdefault((doi, "".join(name.split())), smiles)
                        table["paper_names"].setdefault((doi, _norm_name(name)), smiles)
    _cache, _cache_stamp = table, stamp
    return table


def _cation_charge(cation_smiles: str) -> int:
    """Read the positive charge off a cation SMILES like ``[Zn+2]``."""
    m = re.search(r"\+(\d*)", cation_smiles)
    if not m:
        return 1
    return int(m.group(1)) if m.group(1) else 1


def _anion_charge(anion_smiles: str) -> int:
    """Net negative charge of an anion SMILES: oxalate is 2, nitrate (``[N+]``, two ``[O-]``) is 1."""
    net = 0
    for m in re.finditer(r"\[[^\]]*?([+-])(\d*)\]", anion_smiles):
        charge = int(m.group(2)) if m.group(2) else 1
        net += charge if m.group(1) == "-" else -charge
    return net if net > 0 else 1


def _join_salt(cat_smiles: str, anion_smiles: str, anion_count: int | None = None) -> str:
    """Cation(s) and anion(s) in charge-neutral proportion.

    An explicit count ("Zn(TFSI)2") is taken as written; otherwise the counts
    balance the charges, so lithium oxalate gets two Li+ and zinc sulfate one
    sulfate.
    """
    if anion_count is not None:
        return ".".join([cat_smiles] + [anion_smiles] * anion_count)
    q_cat, q_an = _cation_charge(cat_smiles), _anion_charge(anion_smiles)
    lcm = q_cat * q_an // math.gcd(q_cat, q_an)
    return ".".join([cat_smiles] * (lcm // q_cat) + [anion_smiles] * (lcm // q_an))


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

        return _join_salt(cat_smiles, anion_smiles, count)

    # Spelled-out salts: "lithium hexafluorophosphate" etc.
    lowered = _norm_name(name)
    for cat_name in sorted(table["cation_names"], key=len, reverse=True):
        if not lowered.startswith(cat_name):
            continue
        anion_smiles = table["anion_names"].get(lowered[len(cat_name):])
        if anion_smiles is not None:
            cat_smiles = table["cation_names"][cat_name]
            return _join_salt(cat_smiles, anion_smiles)
    return None


def lookup_local_smiles(name: str, doi: str | None = None, role: str | None = None) -> str | None:
    """Resolve a chemical name/acronym to SMILES using the local CSV.

    Tries, in order: the paper's own names (with ``doi``), abbreviation match,
    full-name match, and salt (cation + anion) combination. Case is ignored
    only when no entry is spelled exactly like ``name``: "tFEP" and "TFEP" are
    two compounds. Returns ``None`` when nothing matches.

    ``role`` ("solvent" or "salt") settles an abbreviation the table lists for
    several roles: "FSA" is the bis(fluorosulfonyl)amide anion, but as a
    solvent it is N,N-dimethylsulfamoyl fluoride.
    """
    if not isinstance(name, str) or not name.strip():
        return None
    table = _load_table()
    if not table["abbr"] and not table["name"]:
        return None

    cleaned = _CONC_PREFIX.sub("", name).strip()

    exact = table["abbr_exact"].get(cleaned)
    roles = table["abbr_roles"].get(cleaned) or {}
    if role in roles and len(set(roles.values())) > 1:
        # A paper's own structure still wins, unless it is another role's entry.
        others = {smiles for category, smiles in roles.items() if category != role}
        own = lookup_local_smiles(name, doi) if doi else None
        return own if own and own not in others else roles[role]
    if doi:
        from libs.SMILES.paper_resolutions import normalize_doi
        key = normalize_doi(doi)
        hit = table["paper_names_exact"].get((key, "".join(cleaned.split())))
        if hit:
            return hit
        # The paper's other-case spelling still wins over the global table, unless
        # the table itself tells the two spellings apart.
        distinct = exact and any(
            spelling.lower() == cleaned.lower() and entry[0] != exact[0]
            for spelling, entry in table["abbr_exact"].items())
        hit = None if distinct else table["paper_names"].get((key, _norm_name(cleaned)))
        if hit:
            return hit
    if exact:
        return exact[0]

    # An element symbol can differ from a compound abbreviation only by case (Hf/HF).
    hit = table["abbr"].get(cleaned if cleaned in ELEMENTS else cleaned.lower())
    if hit:
        return hit[0]

    hit = table["name"].get(_norm_name(cleaned))
    if hit:
        return hit[0]

    return _resolve_salt(cleaned, table)
