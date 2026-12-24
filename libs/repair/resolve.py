"""Deterministic name-to-structure resolution used by the repair agent.

The agent never writes a SMILES itself. It proposes a *full name* (with the
quote from the paper that gives it), and this module turns that name into a
structure using the same sources as the pipeline: the curated local table,
PubChem (full names and exact-composition formulas only, see
``SMILES.name_class``) and, for systematic names PubChem does not index,
OPSIN. Every structure must parse in RDKit.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from libs.SMILES.name_class import ABBREVIATION, FULL_NAME, classify_name, formula_counts

OPSIN_URL = "https://www.ebi.ac.uk/opsin/ws/{name}.smi"

# A name that is itself a material, not a molecule. Deterministic: no model
# decides these.
MATERIAL_WORDS = re.compile(
    r"doped|nanowire|nanosheet|nanoparticle|nanosized|nanofiber|modified|coated|coating|alloy|"
    r"composite|membrane|separator|\bfilm\b|\bfoam\b|\bfiber|zeolite|cellulose|seawater|"
    r"\bglass\b|ceramic|garnet|\bmof\b|framework|polymer|copolymer|\bgel\b|anodized|counter electrode",
    re.IGNORECASE)

# Commas split only before a space: locant commas ("2,2,2-") stay.
_SPLIT = re.compile(r"\s*(?:/|:|\+|\bin\b|\band\b|,(?=\s)|;|(?<=[A-Za-z0-9\]\)])-(?=[A-Z\[(]))\s*")
# A mixing ratio in brackets ("(3:7 by volume)", "(1:4, vol)", "(10 wt%)") is
# not a component.
_RATIO = re.compile(r"\s*\((?=[^()]*(?:\d\s*:\s*\d|\bby\s+(?:volume|weight|mass|mole?)\b|"
                    r"\b(?:vol|wt|v/v|w/w)\b))[^()]*\)")


@dataclass
class Resolution:
    smiles: str
    resolver: str              # "local", "pubchem:<cid>", "opsin"
    pubchem_cid: int | None = None
    conflict: str | None = None  # PubChem and OPSIN disagree

    def as_dict(self) -> dict:
        out = {"smiles": self.smiles, "resolver": self.resolver}
        if self.pubchem_cid:
            out["pubchem_cid"] = self.pubchem_cid
        if self.conflict:
            out["conflict"] = self.conflict
        return out


def canonical(smiles: str | None) -> str | None:
    if not smiles:
        return None
    try:
        from rdkit import Chem, RDLogger
        RDLogger.DisableLog("rdApp.*")
        mol = Chem.MolFromSmiles(smiles)
    except Exception:
        return None
    return Chem.MolToSmiles(mol) if mol is not None else None


def inchikey(smiles: str | None) -> str | None:
    try:
        from rdkit import Chem
        mol = Chem.MolFromSmiles(smiles or "")
        return Chem.MolToInchiKey(mol) if mol is not None else None
    except Exception:
        return None


def opsin(name: str, timeout: float = 20.0) -> str | None:
    """SMILES from OPSIN's systematic-name parser, or ``None`` (cached per name)."""
    key = name.strip()
    if key in _opsin_cache:
        return _opsin_cache[key]
    url = OPSIN_URL.format(name=urllib.parse.quote(key, safe=""))
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", "replace").strip()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # OPSIN cannot parse the name: a definite answer
            _opsin_cache[key] = None
        return None
    except (urllib.error.URLError, TimeoutError, OSError):
        return None
    _opsin_cache[key] = text if text and "<" not in text else None
    return _opsin_cache[key]


_NOT_FOUND = ("no PubChem match", "composition differs", "carries no SMILES")


_pubchem_cache: dict[str, tuple[str | None, int | None, str]] = {}
_opsin_cache: dict[str, str | None] = {}
_last_request = [0.0]


def _throttle(interval: float = 1.0) -> None:
    """PubChem allows about five requests a second; a lookup makes two."""
    import time
    wait = interval - (time.monotonic() - _last_request[0])
    if wait > 0:
        time.sleep(wait)
    _last_request[0] = time.monotonic()


def _pubchem(name: str, attempts: int = 3) -> tuple[str | None, int | None, str]:
    """``(smiles, cid, status)``; status is ``found``, ``not_found`` or ``error``.

    A network error ("Bad Gateway", "Too Many Requests") is retried with
    back-off, and never treated as "PubChem does not know this name", so an
    OPSIN reading is not accepted in its place. Definite answers are cached.
    """
    import time
    from libs.SMILES.get_smiles import Get_smiles
    if name in _pubchem_cache:
        return _pubchem_cache[name]
    for attempt in range(attempts):
        _throttle()
        helper = Get_smiles([name], report=False, doi="")
        smiles = canonical(helper.smiles_dict.get(name))
        if smiles:
            _pubchem_cache[name] = (smiles, helper.cid_dict.get(name), "found")
            return _pubchem_cache[name]
        reason = helper.failures[0]["reason"] if helper.failures else ""
        if any(marker in reason for marker in _NOT_FOUND):
            _pubchem_cache[name] = (None, None, "not_found")
            return _pubchem_cache[name]
        if attempt + 1 < attempts:
            time.sleep(20 * (attempt + 1))
    return None, None, "error"


def _same_structure(a: str, b: str) -> bool:
    """Same connectivity (first InChIKey block), so stereo detail does not count."""
    ka, kb = inchikey(a), inchikey(b)
    return bool(ka and kb and ka.split("-")[0] == kb.split("-")[0])


_GREEK = {"α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ω": "omega"}
# PDF text loses the "fl" ligature: "tetrafuoro" for "tetrafluoro".
_LOST_FL = re.compile(r"(?<![lL])([fF])(uor)")


def spelling_variants(name: str) -> list[str]:
    """Other spellings of ``name`` worth one more lookup, original excluded.

    Only fixes that cannot change which compound is meant: a ligature the
    PDF dropped ("fuoro" is not a word), Greek letters spelled out
    ("γ-valerolactone" as "gamma-valerolactone") and a hyphen left by a line
    break ("1,2- diethoxyethane", "di- methyl carbonate").
    """
    fixed = _LOST_FL.sub(r"\1l\2", name)
    spelled = re.sub("|".join(_GREEK), lambda m: _GREEK[m.group(0)], fixed)
    joined = [re.sub(r"(?<=\w)-\s+(?=\w)", hyphen, v) for v in (fixed, spelled) for hyphen in ("-", "")]
    return [v for v in dict.fromkeys((fixed, spelled, *joined)) if v != name]


def resolve_name(name: str, *, use_opsin: bool = True) -> Resolution | None:
    """A structure for ``name`` from deterministic sources, or ``None``.

    Abbreviations are only resolved through the curated local table; they are
    never sent to PubChem or OPSIN. For full names both PubChem and OPSIN are
    asked: OPSIN alone is used only when PubChem definitely has no match, and
    when both answer differently the result carries a ``conflict``. When the
    name as written finds nothing, its ``spelling_variants`` are tried.
    """
    if not isinstance(name, str) or not name.strip():
        return None
    for candidate in [name, *spelling_variants(name)]:
        res = _resolve_one(candidate, use_opsin)
        if res:
            return res
    return None


def _resolve_one(name: str, use_opsin: bool) -> Resolution | None:
    from libs.SMILES.local_lookup import lookup_local_smiles
    from libs.SMILES.name_class import pubchem_query

    local = canonical(lookup_local_smiles(name))
    if local:
        return Resolution(local, "local")
    name_class = classify_name(name)
    if name_class == ABBREVIATION:
        return None
    smiles, cid, status = _pubchem(name)
    parsed = canonical(opsin(pubchem_query(name))) if use_opsin and name_class == FULL_NAME else None
    if smiles:
        res = Resolution(smiles, f"pubchem:{cid}" if cid else "pubchem", cid)
        if parsed and not _same_structure(smiles, parsed):
            res.conflict = f"OPSIN reads the name as {parsed}, PubChem as {smiles}"
        return res
    if status == "not_found" and parsed:
        return Resolution(parsed, "opsin")
    return None


def non_integer_formula(name: str) -> bool:
    """True for "Li5.4PS4.4Cl1.6", "La0.8Ga0.8Mg0.2O2.55": a solid, not a molecule."""
    counts = formula_counts(name.replace(" ", ""))
    return bool(counts) and any(abs(c - round(c)) > 1e-6 for c in counts.values())


def split_components(name: str) -> list[str]:
    """Top-level parts of a mixture name ("LiCl-LiBr-KBr", "EC/DMC", "LiPF6 in EC").

    Hyphens split only between two chemical-looking parts (a capital or a
    bracket follows), so "1-propyl-3-methyl..." stays whole.
    """
    parts, depth, current = [], 0, ""
    text = re.sub(r"^\s*\d+(?:\.\d+)?\s*[mM]\s+", "", name.strip())
    text = _RATIO.sub("", text)
    for chunk in re.split(r"([()\[\]])", text):
        if chunk in ("(", "["):
            depth += 1
            current += chunk
        elif chunk in (")", "]"):
            depth -= 1
            current += chunk
        elif depth == 0:
            pieces = _SPLIT.split(chunk)
            current += pieces[0]
            for piece in pieces[1:]:
                parts.append(current)
                current = piece
        else:
            current += chunk
    parts.append(current)
    cleaned = [re.sub(r"^\s*\d+(?:\.\d+)?\s*[mM]\s+", "", p).strip() for p in parts]
    return [p for p in cleaned if p]


__all__ = ["MATERIAL_WORDS", "Resolution", "canonical", "inchikey", "non_integer_formula", "opsin", "spelling_variants",
           "resolve_name", "split_components"]
