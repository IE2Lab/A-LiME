# Convert to SMILES (PubChem base)
import json
import os
import re

import pubchempy as pcp

try:
    from libs.monitor import report_issue
except Exception:  # monitoring is optional — never block a SMILES lookup
    def report_issue(*args, **kwargs):
        pass

try:
    from libs.SMILES.local_lookup import lookup_local_smiles
except Exception:  # local table is optional — fall through to PubChem
    def lookup_local_smiles(name, doi=None, role=None):
        return None

try:
    from libs.monitor import current_doi
except Exception:
    def current_doi():
        return None

from libs.SMILES import paper_resolutions
from libs.SMILES.name_class import (ABBREVIATION, FORMULA, classify_name, composition_matches,
                               pubchem_query)

# PubChem deprecated CanonicalSMILES/IsomericSMILES in favour of
# ConnectivitySMILES/SMILES. Try the current names first and fall back so this
# works across pubchempy versions.
_SMILES_ATTRS = ("smiles", "isomeric_smiles", "connectivity_smiles", "canonical_smiles")


def component_roles(electrolytes):
    """``{name: "solvent" | "salt"}`` for names every electrolyte lists in that one role."""
    seen = {}
    for electrolyte in electrolytes:
        for category in ("solvents", "salts", "additives", "fillers"):
            for item in (electrolyte or {}).get(category) or []:
                if isinstance(item, dict) and item.get("name"):
                    seen.setdefault(item["name"], set()).add(category)
    return {name: {"solvents": "solvent", "salts": "salt"}[next(iter(found))]
            for name, found in seen.items() if found in ({"solvents"}, {"salts"})}


class Get_smiles:
    """Resolve chemical names to SMILES via PubChem.

    Besides the original ``smiles_list`` / ``smiles_dict`` / ``none_smiles_list``
    outputs, this records a ``failures`` list of ``{"name", "reason"}`` dicts so
    a caller can report *why* a name did not resolve rather than silently
    storing ``None``.

    Order of sources: the curated exception file, then resolutions the repair
    agent verified for *this* paper (``doi``, defaulting to the monitor's
    current DOI), then the local solvent/salt table, then PubChem. PubChem's
    name search is only used for full names and formulas; abbreviations are
    paper-specific and ambiguous, so they are never searched there (see
    ``SMILES.name_class``). ``source_dict`` records where each SMILES came from.
    """

    def __init__(self, name_list, report=True, doi=None, roles=None):
        """``roles`` maps a name to "solvent" or "salt" where every use of it agrees."""
        self.name_list = name_list
        self.roles = roles or {}
        # doi="" means "no paper": skip paper-scoped resolutions.
        self.doi = current_doi() if doi is None else doi
        self.failures = []
        self.source_dict = {}
        # name -> PubChem CID for names resolved through PubChem (the local
        # table and the exception file carry no CID). Lets a consumer link the
        # chemical to its PubChem record, e.g. as skos:exactMatch in the
        # knowledge graph.
        self.cid_dict = {}
        self.smiles_list, self.smiles_dict, self.none_smiles_list = self.get_smiles_dict()
        if report and self.failures:
            self._report_failures()

    def _report_failures(self):
        for failure in self.failures:
            report_issue(
                "smiles_lookup_failed",
                f"Could not resolve '{failure['name']}' to SMILES: {failure['reason']}",
                details=failure,
            )

    def _record_failure(self, name, reason, **extra):
        self.failures.append({"name": name, "reason": reason, **extra})

    def get_smiles_dict(self):
        cid_list = []
        smiles_list = []
        smiles_dict = {}
        none_smiles_name_list = []
        exception_smiles_dict = get_exception_smiles_dict()
        exception_names = exception_smiles_dict.keys()

        for name in self.name_list:
            if not isinstance(name, str) or not name.strip():
                smiles_list.append(None)
                smiles_dict[name] = None
                if name is not None:
                    none_smiles_name_list.append(name)
                    self._record_failure(name, "name is empty or not a string")
                continue

            name_lower = name.lower()

            if name_lower in exception_names:
                smile = exception_smiles_dict[name_lower]
                smiles_list.append(smile)
                smiles_dict[name] = smile
                self.source_dict[name] = "exception"
                continue

            # A name this paper defines, verified by the repair agent.
            stored = paper_resolutions.lookup(self.doi, name)
            if stored and stored.get("status") in ("resolved", "non_molecular"):
                smile = stored.get("smiles") if stored.get("status") == "resolved" else None
                smiles_list.append(smile)
                smiles_dict[name] = smile
                self.source_dict[name] = "paper_resolution"
                if smile is None:
                    none_smiles_name_list.append(name)
                elif stored.get("pubchem_cid"):
                    self.cid_dict[name] = stored["pubchem_cid"]
                continue

            # Local solvent/salt table first: legend acronyms (PC, DMC,
            # LiPF6, ...) rarely resolve through PubChem's name search.
            role = self.roles.get(name)
            local_smile = lookup_local_smiles(name, doi=self.doi, **({'role': role} if role else {}))
            if local_smile:
                smiles_list.append(local_smile)
                smiles_dict[name] = local_smile
                self.source_dict[name] = "local"
                continue

            name_class = classify_name(name)
            if name_class == ABBREVIATION:
                # Acronyms are chosen per paper ("PS" is propane sultone in
                # one, polystyrene in another); PubChem's best guess for one
                # is not evidence of what this paper meant.
                smiles_list.append(None)
                smiles_dict[name] = None
                none_smiles_name_list.append(name)
                self._record_failure(
                    name, "abbreviation not in the local table; PubChem is not searched "
                          "for abbreviations because they are ambiguous",
                    name_class=name_class)
                continue

            try:
                query = pubchem_query(name)
                if name_class == FORMULA:
                    cid, cmpnd = _pubchem_formula_match(query)
                else:
                    mol = pcp.get_compounds(query, namespace='name')
                    if not mol:
                        raise LookupError("no PubChem match for this name")
                    cid = mol[0].cid
                    cmpnd = pcp.Compound.from_cid(cid)
                smile = _first_smiles(cmpnd)
                if not smile:
                    raise LookupError(f"PubChem CID {cid} carries no SMILES field")

                cid_list.append(cid)
                self.cid_dict[name] = cid
                smiles_list.append(smile)
                smiles_dict[name] = smile
                self.source_dict[name] = "pubchem"

            except Exception as e:
                reason = str(e) or type(e).__name__
                print(f"SMILES lookup failed for '{name}': {reason}")
                smiles_list.append(None)
                smiles_dict[name] = None
                none_smiles_name_list.append(name)
                self._record_failure(name, reason, name_class=name_class)

        self.cid_list = cid_list
        return smiles_list, smiles_dict, none_smiles_name_list


def _pubchem_formula_match(query, max_candidates=5):
    """``(cid, compound)`` for the first PubChem name hit with ``query``'s exact composition.

    PubChem's top hit for a formula is often a hydrate or a related salt
    ("Fe2(SO4)3" returns the hydrate first), so a few candidates are checked
    and none is kept unless its molecular formula matches element for element.
    PubChem writes hydrates with "." rather than "·", so both are tried.
    """
    queries = [query] + ([query.replace("·", ".")] if "·" in query else [])
    seen = []
    for q in queries:
        for compound in (pcp.get_compounds(q, namespace='name') or [])[:max_candidates]:
            formula = getattr(compound, "molecular_formula", None)
            if composition_matches(query, formula):
                return compound.cid, pcp.Compound.from_cid(compound.cid)
            seen.append(f"CID {compound.cid} ({formula})")
    if not seen:
        raise LookupError("no PubChem match for this name")
    raise LookupError(
        f"PubChem matched '{query}' only to {', '.join(seen)}, whose composition "
        "differs from the formula written; treating as a false name match")


_ELEMENTS = {
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne", "Na", "Mg", "Al", "Si", "P", "S", "Cl",
    "Ar", "K", "Ca", "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "Ga", "Ge", "As",
    "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr", "Nb", "Mo", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn",
    "Sb", "Te", "I", "Xe", "Cs", "Ba", "La", "Ce", "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au",
    "Hg", "Tl", "Pb", "Bi",
}
_FORMULA_TOKEN = re.compile(r"[A-Z][a-z]?|\d+|[()·.]")


def _formula_elements(text):
    """Element symbols in ``text`` if it reads entirely as a chemical formula, else None."""
    if not isinstance(text, str) or not text or not text[0].isupper():
        return None
    pos, elements = 0, set()
    while pos < len(text):
        m = _FORMULA_TOKEN.match(text, pos)
        if not m:
            return None
        tok = m.group(0)
        if tok[0].isalpha():
            if tok not in _ELEMENTS:
                # Try a one-letter element followed by the next token, e.g. "HF" -> H, F.
                if len(tok) == 2 and tok[0] in _ELEMENTS and tok[1].upper() in _ELEMENTS:
                    elements.update({tok[0], tok[1].upper()})
                else:
                    return None
            else:
                elements.add(tok)
        pos = m.end()
    return elements or None


def formula_consistent(name, molecular_formula):
    """False when ``name`` is a formula whose elements PubChem's match lacks.

    PubChem's name search is fuzzy: "HF" returns hafnium, "PC" can return
    phosphatidylcholine. A query that parses as a formula must at least share
    its elements with the compound found, otherwise the hit is a false match.
    Names that are not formulas (acronyms such as "DMC", "FEC") are not
    checked.
    """
    wanted = _formula_elements(name)
    if not wanted:
        return True
    found = _formula_elements(str(molecular_formula or ""))
    if not found:
        return True
    return wanted <= found


def _first_smiles(compound):
    """Return the first populated SMILES field on a pubchempy Compound.

    PubChem renamed its SMILES properties (the record now carries
    ``SMILES/Absolute`` and ``SMILES/Connectivity``), and pubchempy 1.0.x still
    only exposes the old ``canonical_smiles`` / ``isomeric_smiles`` attributes,
    which therefore come back ``None`` for every compound. The attributes are
    tried first for newer pubchempy releases; otherwise the value is read
    straight out of the already-fetched record, so no extra request is made.
    """
    for attr in _SMILES_ATTRS:
        if attr == "connectivity_smiles":
            # Older clients expose no stereo-aware attribute, but their raw
            # PubChem record can still carry Absolute/Isomeric SMILES.
            recorded = _smiles_from_record(compound)
            if recorded:
                return recorded
        try:
            value = getattr(compound, attr, None)
        except Exception:
            continue
        if value:
            return value
    return _smiles_from_record(compound)


def _smiles_from_record(compound):
    """Pull a SMILES string out of the raw PubChem record props."""
    try:
        props = compound.record.get("props", [])
    except Exception:
        return None
    # Prefer the absolute (stereo-aware) form, then connectivity, then any.
    ranked = {"absolute": 0, "isomeric": 0, "connectivity": 1, "canonical": 1}
    found = []
    for prop in props:
        urn = prop.get("urn", {}) or {}
        if str(urn.get("label", "")).upper() != "SMILES":
            continue
        value = (prop.get("value", {}) or {}).get("sval")
        if value:
            found.append((ranked.get(str(urn.get("name", "")).lower(), 2), value))
    if not found:
        return None
    return min(found)[1]


def get_exception_smiles_dict():
    current_dir = os.path.dirname(os.path.abspath(__file__))
    json_path = os.path.join(current_dir, 'smiles_dict.json')
    try:
        with open(json_path, 'r') as file:
            exception_smiles_dict = json.load(file)
        exception_smiles_dict_lower = {key.lower(): value for key, value in exception_smiles_dict.items()}
        return exception_smiles_dict_lower
    except FileNotFoundError:
        return {}
