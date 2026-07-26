# Convert to SMILES (PubChem base)
import json
import os

import pubchempy as pcp

try:
    from libs.monitor import report_issue
except Exception:  # monitoring is optional — never block a SMILES lookup
    def report_issue(*args, **kwargs):
        pass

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

            try:
                mol = pcp.get_compounds(name, namespace='name')
                if not mol:
                    raise LookupError("no PubChem match for this name")

                cid = mol[0].cid
                cid_list.append(cid)

                cmpnd = pcp.Compound.from_cid(cid)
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


def _first_smiles(compound):
    """Return the first populated SMILES field on a pubchempy Compound."""
    for attr in _SMILES_ATTRS:
        try:
            value = getattr(compound, attr, None)
        except Exception:
            continue
        if value:
            return value
    return None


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
