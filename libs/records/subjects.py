"""The entity a measured property belongs to, independently of its source."""

from copy import deepcopy
import re

SUBJECT_TYPES = ("chemical_substance", "electrolyte_formulation", "cell", "material", "unknown")
SUBJECT_RULES = """
**Measurement subject**
Every row has a "subject" with "type": "chemical_substance",
"electrolyte_formulation", "cell", "material", or "unknown".
- Pure compounds (solvents, diluents, salts) use chemical_substance. Record
  their full printed name in subject.name, abbreviations in subject.aliases,
  CAS registry number in subject.cas, and role (solvent/salt/etc.) when stated.
  CAS numbers are identifiers, never measured values. Do not invent SMILES.
  Leave battery_chemistry, cell_components, electrolyte and cell_design empty
  for pure substances; do not represent them as an electrolyte mixture.
- Mixtures use electrolyte_formulation and the usual electrolyte composition.
- Assembled electrochemical cells use cell and the usual electrodes/design.
- Other individual materials use material with their printed name.
- Keep the same measurements structure for every subject type. Unstated
  temperature, pressure, measurement method and purity are unknown, not 25 C
  or atmospheric pressure. A melting/boiling/flash point is the property
  value, not the temperature condition of the measurement.
- Units must be printed in the source. When a heading such as "M. Wt" has
  no unit, keep unit null; do not present an inferred unit as reported.
- is_this_work is true only when the source explicitly identifies an original
  result; false when credited elsewhere; otherwise null. Absence of a citation
  does not prove the authors measured a tabulated physical property.
- Preserve nonphysical numeric properties (e.g. market price) as property_fom
  "other" with the exact header and unit, unless the vocabulary names them.
"""


def valid_cas(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{2,7}-\d{2}-\d", value):
        return False
    digits = value.replace("-", "")
    return sum(i * int(d) for i, d in enumerate(reversed(digits[:-1]), 1)) % 10 == int(digits[-1])


def normalize_subject(raw, label=""):
    """Legacy rows keep their cell interpretation; new rows state their type."""
    raw = raw if isinstance(raw, dict) else {}
    kind = raw.get("type", "cell")
    kind = kind if kind in SUBJECT_TYPES else "unknown"
    name = raw.get("name")
    name = name.strip() if isinstance(name, str) and name.strip() else label
    if kind == "chemical_substance" and not name:
        kind = "unknown"  # do not merge unrelated unnamed substances globally
    subject = {"type": kind, "name": name}
    if kind in ("chemical_substance", "material", "unknown"):
        aliases = raw.get("aliases") or []
        if isinstance(aliases, str):
            aliases = [aliases]
        if not isinstance(aliases, (list, tuple)):
            aliases = []
        subject["aliases"] = list(dict.fromkeys(a.strip() for a in aliases if isinstance(a, str) and a.strip()))
        cas = raw.get("cas") or raw.get("cas_as_stated")
        cas = cas.strip() if isinstance(cas, str) else None
        subject["cas"] = cas if valid_cas(cas) else None
        if cas and subject["cas"] is None:
            subject["cas_as_stated"] = cas
            subject["warnings"] = ["CAS number failed format/checksum validation; retained as stated."]
        for key in ("role", "purity", "SMILES", "pubchem_cid", "smiles_source", "identity_evidence"):
            if raw.get(key) is not None:
                subject[key] = deepcopy(raw[key])
    return subject


def is_standalone(row):
    return (row.get("subject") or {}).get("type") in ("chemical_substance", "material", "unknown")
