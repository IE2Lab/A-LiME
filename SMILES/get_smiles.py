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
    from SMILES.local_lookup import lookup_local_smiles
except Exception:  # local table is optional — fall through to PubChem
    def lookup_local_smiles(name):
        return None

# PubChem deprecated CanonicalSMILES/IsomericSMILES in favour of
# ConnectivitySMILES/SMILES. Try the current names first and fall back so this
# works across pubchempy versions.
_SMILES_ATTRS = ("connectivity_smiles", "smiles", "canonical_smiles", "isomeric_smiles")


class Get_smiles:
    """Resolve chemical names to SMILES via PubChem.

    Besides the original ``smiles_list`` / ``smiles_dict`` / ``none_smiles_list``
    outputs, this records a ``failures`` list of ``{"name", "reason"}`` dicts so
    a caller can report *why* a name did not resolve rather than silently
    storing ``None``.
    """

    def __init__(self, name_list, report=True):
        self.name_list = name_list
        self.failures = []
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

    def _record_failure(self, name, reason):
        self.failures.append({"name": name, "reason": reason})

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
                continue

            # Local solvent/salt table first: legend acronyms (PC, DMC,
            # LiPF6, ...) rarely resolve through PubChem's name search.
            local_smile = lookup_local_smiles(name)
            if local_smile:
                smiles_list.append(local_smile)
                smiles_dict[name] = local_smile
                continue

            try:
                mol = pcp.get_compounds(name, namespace='name')
                if not mol:
                    raise LookupError("no PubChem match for this name")

                cid = mol[0].cid
                cid_list.append(cid)
                self.cid_dict[name] = cid

                cmpnd = pcp.Compound.from_cid(cid)
                if not formula_consistent(name, getattr(cmpnd, "molecular_formula", None)):
                    raise LookupError(
                        f"PubChem matched '{name}' to CID {cid} "
                        f"({getattr(cmpnd, 'iupac_name', None) or cmpnd.molecular_formula}), "
                        "whose elements do not contain the ones in the name; "
                        "treating as a false name match"
                    )
                smile = _first_smiles(cmpnd)
                if not smile:
                    raise LookupError(f"PubChem CID {cid} carries no SMILES field")

                smiles_list.append(smile)
                smiles_dict[name] = smile

            except Exception as e:
                reason = str(e) or type(e).__name__
                print(f"SMILES lookup failed for '{name}': {reason}")
                smiles_list.append(None)
                smiles_dict[name] = None
                none_smiles_name_list.append(name)
                self._record_failure(name, reason)

        self.cid_list = cid_list
        return smiles_list, smiles_dict, none_smiles_name_list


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
