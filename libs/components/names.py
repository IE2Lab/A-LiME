"""One name per separator, binder, current collector and conductive additive.

Papers write the same material many ways ("Whatman GF/A", "glass microfiber
filter", "glassy filter"). The curated tables in ``data/`` (``TABLE_FILES``)
list the families and commercial grades with their spellings; ``resolve`` looks
a mention up.

A name matches only when every word of it is accounted for: a table alias, a
role or form word ("separator", "foil"), a supplier or a dimension. Anything
left over ("Al2O3-coated PP", "m-Cu") may be a different material, so it stays
as reported and goes to the review list (``libs.components.review``). Nothing
here edits the tables.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

TABLES = Path(__file__).resolve().parents[2] / "data"
TABLE_FILES = {
    "separator": "separator_list.csv",
    "binder": "binder_list.csv",
    "current_collector": "current_collector_list.csv",
    "conductive_additive": "conductive_additive_list.csv",
}
ROLES = tuple(TABLE_FILES)
# The roles that are cell components with their own name/form/as_stated. The
# binder and conductive additive of an electrode recipe are plain text there.
COMPONENT_ROLES = ("separator", "binder", "current_collector")
COLUMNS = ("name", "product", "category", "manufacturer", "full_name", "aliases", "notes")
# Reference properties, blank where the row does not fix them (a bare "Celgard")
# or no source was found. A number is "25" or a range, "1.76 to 1.78";
# ``references`` says where each came from: "field, field: URL | field: URL".
PROPERTIES = {
    "separator": ("material", "structure", "coating", "thickness_um", "porosity_pct", "pore_size_um",
                  "particle_retention_um", "gurley_s_100mL", "basis_weight_g_m2", "melting_point_C"),
    "binder": ("cas", "repeat_unit_smiles", "polymer_class", "fluorinated", "density_g_cm3",
               "glass_transition_C", "melting_point_C", "molecular_weight_g_mol", "solvent"),
    "current_collector": ("cas", "density_g_cm3", "electrical_conductivity_S_m", "melting_point_C",
                          "crystal_structure"),
    "conductive_additive": ("bet_surface_area_m2_g", "oil_absorption_mL_100g", "primary_particle_nm",
                            "d50_um"),
}
# These follow from what the material is and need no reference.
UNREFERENCED = {"repeat_unit_smiles", "polymer_class", "fluorinated"}
SOLID_ELECTROLYTE, UNSPECIFIED = "solid-electrolyte", "unspecified"

# Families that only describe what a more specific one beside them is made of:
# "Super P conductive carbon black". The polyolefins do so for Celgard only
# ("polypropylene membrane (Celgard 2400)"): PE/LATP is a composite.
_POLYOLEFINS = {"PP", "PE", "PP/PE/PP"}
_DESCRIPTIVE = {
    "separator": {UNSPECIFIED},
    "conductive_additive": {"carbon-black", UNSPECIFIED},
    "binder": {UNSPECIFIED},
    "current_collector": {UNSPECIFIED},
}
_FILLER = set("""
    a an the as of and or with from in by for used using type based commercial commercially available
    separator separators membrane membranes film films filter filters paper sheet sheets disk disc disks discs
    binder binders solution dissolved nmp water aqueous powder powders suspension emulsion
    current collector collectors foil foils foam mesh substrate plate fiber fibers fibre fibres
    conductive conducting additive additives agent battery grade porous microporous
    monolayer trilayer single layer polymer polymeric
    supplied purchased co ltd inc corp corporation company usa japan china germany
    solvay sigma aldrich sigmaaldrich merck mti timcal imerys arkema kureha zeon adamas canrd alfa aesar
    aladdin macklin cabot ge healthcare cytiva akzonobel lion
""".split())
_MODIFIED = re.compile(r"coat|modif|\bdop(?:ed|ing)|graft|decorat|functionali[sz]|treat|impregnat|laminat|@", re.I)
_DIMENSION = re.compile(
    r"\bM\s?[wnv]\b\s*[=~≈:]?\s*[\d.,]+(?:\s*(?:k|kDa|g\s*/?\s*mol\S*))?"
    r"|\d[\d.,]*\s*(?:wt\.?\s*%|vol\.?\s*%|%|[µμu]m\b|nm\b|mm\b|cm\b|kDa\b|g\s*/\s*mol\b|g\s+mol\S*)"
    r"|\b\d+\.\d+\b", re.I)
_PARENTHESES = re.compile(r"(?<=\s)\(([^()]*(?:\([^()]*\)[^()]*)*)\)")
_GRADE = re.compile(r"[a-z]{0,3}\d{3,5}[a-z]{0,2}")
_GLUED_GRADE = re.compile(r"([a-z]+?)(\d{3,5}[a-z]{0,2})")


@dataclass(frozen=True)
class Match:
    """What a mention is.

    ``status``: ``known``; ``blend`` (several known materials); ``new_grade``
    (known family, grade not in the table); ``unspecified`` ("polymer
    binder"); ``unknown``. ``parts`` holds ``(name, product, category)`` of each
    material; ``new_grades`` the ``(name, product)`` pairs to review; ``base`` the
    known family an unknown name mentions, as a hint only, and ``base_category``
    that family's category.
    """
    status: str
    parts: tuple = ()
    new_grades: tuple = ()
    base: str | None = None
    base_category: str | None = None

    @property
    def resolved(self) -> bool:
        return self.status in ("known", "blend", "new_grade")

    @property
    def name(self) -> str | None:
        return "/".join(p[0] for p in self.parts) or None if self.resolved else None

    @property
    def product(self) -> str | None:
        """The grade(s) stated; a blend names every part so none is ambiguous."""
        if not self.resolved or not any(p[1] for p in self.parts):
            return None
        return " + ".join(p[1] or p[0] for p in self.parts)

    @property
    def category(self) -> str | None:
        return (self.parts[0][2] or None) if self.resolved and len(self.parts) == 1 else None


def key(text) -> str:
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", str(text or "")).lower())


def columns(role) -> tuple[str, ...]:
    return COLUMNS + PROPERTIES[role] + ("references",)


def read_table(role, directory=None) -> list[dict]:
    path = Path(directory or TABLES) / TABLE_FILES[role]
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return [{c: (row.get(c) or "").strip() for c in columns(role)} for row in csv.DictReader(stream)]


def spellings(row) -> list[str]:
    own = [row["product"]] if row["product"] else [row["name"], row["full_name"]]
    return [s for s in own + row["aliases"].split("|") if key(s)]


def build_index(rows) -> tuple[dict, list[str]]:
    """``{spelling key: (name, product, category)}`` and any contradictions."""
    index, problems = {}, []
    families = {r["name"] for r in rows if not r["product"]}
    for row in rows:
        entry = (row["name"], row["product"] or None, row["category"])
        if row["name"] not in families:
            problems.append(f"{row['product']}: no row for its family {row['name']}")
        for spelling in spellings(row):
            if index.setdefault(key(spelling), entry) != entry:
                problems.append(f"{spelling!r} is both {index[key(spelling)][:2]} and {entry[:2]}")
    return index, problems


@lru_cache(maxsize=None)
def _index(role) -> dict:
    # The first spelling wins; tests and --apply-review reject contradictions.
    return build_index(read_table(role))[0]


def clear_cache() -> None:
    _index.cache_clear()


def _read(text, index):
    """``(hits, grades, leftover)`` of one stretch of text, longest alias first."""
    tokens = re.findall(r"[a-z0-9]+", _DIMENSION.sub(" ", text).lower())
    hits, grades, leftover, i = [], [], [], 0
    while i < len(tokens):
        for j in range(min(len(tokens), i + 8), i, -1):
            entry = index.get("".join(tokens[i:j]))
            if entry:
                hits.append(entry)
                i = j
                break
        else:
            token = tokens[i]
            i += 1
            glued = _GLUED_GRADE.fullmatch(token)
            if token in _FILLER:
                continue
            if glued and glued[1] in index:
                hits.append(index[glued[1]])
                grades.append((hits[-1][0], glued[2].upper()))
            elif hits and _GRADE.fullmatch(token):
                grades.append((hits[-1][0], token.upper()))
            else:
                leftover.append(token)
    return hits, grades, leftover


def resolve(role, text, form=None) -> Match:
    """Look one mention up; ``form`` helps only where the pair is an alias ("carbon", "paper")."""
    index = _index(role)
    text = unicodedata.normalize("NFKC", str(text or "")).strip()
    if not key(text):
        return Match(UNSPECIFIED)
    outside = _PARENTHESES.sub(" ", " " + text).strip()
    inside = " , ".join(_PARENTHESES.findall(" " + text))

    entry = (index.get(key(f"{text} {form}")) if form else None) or index.get(key(text))
    if entry is None and not _MODIFIED.search(inside):
        entry = index.get(key(outside))
        if entry and not entry[1] and _read(inside, index)[0]:
            entry = None        # the parentheses may name the grade
    if entry:
        return Match(UNSPECIFIED) if entry[2] == UNSPECIFIED else Match("known", (entry,))

    hits, grades, leftover = _read(outside, index)
    if outside and inside:
        more, more_grades, _ = _read(inside, index)     # suppliers and remarks there are no evidence
        hits, grades = hits + more, grades + more_grades
    else:
        hits, grades, leftover = _read(text, index)

    products: dict[str, dict] = {}
    for name, product, category in hits:
        products.setdefault(name, {"products": [], "category": category})
        if product and product not in products[name]["products"]:
            products[name]["products"].append(product)
    descriptive = _DESCRIPTIVE[role] | (_POLYOLEFINS if role == "separator" and "Celgard" in products else set())
    specific = [n for n in products if n not in descriptive]
    names = specific or [n for n in products if n != UNSPECIFIED]
    base = next((n for n in names if products[n]["category"] != SOLID_ELECTROLYTE), names[0] if names else None)
    if leftover or _MODIFIED.search(text) or any(len(p["products"]) > 1 for p in products.values()):
        return Match("unknown", base=base, base_category=products[base]["category"] if base else None)
    if not names:
        return Match(UNSPECIFIED) if products else Match("unknown")
    if len(names) > 1 and role == "separator":
        return Match("unknown", base=base)      # a stack or composite, not a blend
    new = []
    for name, grade in grades:
        if name in names and not products[name]["products"]:
            products[name]["products"].append(f"{name} {grade}")
            new.append((name, f"{name} {grade}"))
    parts = tuple((n, next(iter(products[n]["products"]), None), products[n]["category"])
                  for n in sorted(names, key=str.lower))
    return Match("new_grade" if new else "blend" if len(parts) > 1 else "known", parts, tuple(new))


def stated(value) -> tuple[str | None, str | None]:
    """``(wording, form)`` of a stored component or a plain string."""
    if isinstance(value, dict):
        text, form = value.get("as_stated") or value.get("name"), value.get("form")
    else:
        text, form = value, None
    return (text.strip() if isinstance(text, str) and text.strip() else None,
            form if isinstance(form, str) else None)


def resolve_component(role, value) -> Match:
    text, form = stated(value)
    return resolve(role, text, form)


def apply(role, component: dict) -> dict:
    """Set the table's ``name``, ``product`` and ``category`` on a component, in place.

    ``as_stated`` is never touched, so this can be repeated after the tables
    change. An unresolved component keeps the name it has.
    """
    component.pop("product", None)
    component.pop("category", None)
    match = resolve_component(role, component)
    if match.resolved:
        component["name"] = match.name
        for field in ("product", "category"):
            if getattr(match, field):
                component[field] = getattr(match, field)
    return component
