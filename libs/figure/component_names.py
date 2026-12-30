"""Controlled vocabularies and name normalisation for digitized-figure metadata.

Free text from legends and captions names the same thing many ways ("Ni foam",
"nickel foam", "Ni-foam"; "Li-S", "lithium–sulfur", "Li/S"). Downstream
analysis needs one spelling per thing, so:

* ``BATTERY_CHEMISTRIES`` is the closed list a figure's chemistry must come
  from; anything else is kept verbatim in ``*_as_stated`` and mapped to
  ``"other"``.
* ``normalize_component`` turns an electrode/binder/separator mention into
  ``{"name": <canonical>, "form": <foam|foil|...>, "as_stated": <raw>}`` so
  the morphology is not lost when the name is canonicalised.
* ``parse_quantity`` splits "1 M", "1:1 v/v", "2 wt%" into a value and a
  normalised unit.
"""

from __future__ import annotations

import re

# ── Battery chemistry ──────────────────────────────────────────────────────

BATTERY_CHEMISTRIES = (
    "lithium-ion", "lithium-metal", "lithium-sulfur", "lithium-air",
    "lithium-ion-capacitor",
    "sodium-ion", "sodium-metal", "sodium-sulfur", "sodium-air",
    "potassium-ion", "potassium-metal",
    "magnesium-ion", "magnesium-metal",
    "calcium-ion", "aluminium-ion", "dual-ion",
    "zinc-ion", "zinc-metal", "zinc-air",
    "lead-acid", "nickel-metal-hydride", "nickel-cadmium", "redox-flow",
    "supercapacitor", "pseudocapacitor", "hybrid-supercapacitor",
    "other",
)

_CHEMISTRY_SYNONYMS = {
    "lithium-ion": ["liion", "lib", "libs", "lithiumionbattery", "lithiumionbatteries", "liionbattery"],
    "lithium-metal": ["limetal", "lmb", "lmbs", "lithiummetalbattery", "lithiummetalbatteries", "anodefree", "anodefreelithium"],
    "lithium-sulfur": ["lis", "lisulfur", "lisulphur", "lithiumsulphur", "lisb", "lisbs", "lithiumsulfurbattery"],
    "lithium-air": ["liair", "lio2", "lithiumoxygen", "lithiumo2", "lio2battery", "liairbattery"],
    "lithium-ion-capacitor": ["lic", "lics", "liioncapacitor", "hybridioncapacitor", "lithiumioncapacitor"],
    "sodium-ion": ["naion", "sib", "sibs", "sodiumionbattery", "naionbattery"],
    "sodium-metal": ["nametal", "smb", "sodiummetalbattery"],
    "sodium-sulfur": ["nas", "nasulfur", "sodiumsulphur", "rtnas"],
    "sodium-air": ["naair", "nao2", "sodiumoxygen"],
    "potassium-ion": ["kion", "pib", "pibs", "potassiumionbattery"],
    "potassium-metal": ["kmetal", "potassiummetalbattery"],
    "magnesium-ion": ["mgion", "mib", "magnesiumionbattery"],
    "magnesium-metal": ["mgmetal", "magnesiumbattery", "mgbattery", "magnesium", "rmb"],
    "calcium-ion": ["caion", "calciumbattery", "cabattery"],
    "aluminium-ion": ["alion", "aluminumion", "aluminiumionbattery", "aluminumionbattery", "aib"],
    "dual-ion": ["dib", "dualionbattery"],
    "zinc-ion": ["znion", "zib", "zibs", "aqueouszinc", "aqueouszincion", "zincionbattery", "azib"],
    "zinc-metal": ["znmetal", "zincmetalbattery"],
    "zinc-air": ["znair", "zincairbattery", "zab"],
    "lead-acid": ["leadacid", "pbacid"],
    "nickel-metal-hydride": ["nimh", "nickelmetalhydride"],
    "nickel-cadmium": ["nicd", "nickelcadmium"],
    "redox-flow": ["flowbattery", "redoxflowbattery", "vrfb", "vanadiumredoxflow"],
    "supercapacitor": ["sc", "scs", "supercapacitors", "edlc", "edlcs", "electricdoublelayercapacitor",
                       "electricaldoublelayercapacitor", "ultracapacitor", "doublelayercapacitor"],
    "pseudocapacitor": ["pseudocapacitors", "pseudocapacitive"],
    "hybrid-supercapacitor": ["hsc", "hscs", "hybridsupercapacitors", "asymmetricsupercapacitor", "asc"],
}


# Descriptors that do not change the chemistry class: "aqueous Zn-ion",
# "all-solid-state lithium-metal batteries", "rechargeable Li-S cells".
_CHEMISTRY_QUALIFIERS = re.compile(
    r"\b(aqueous|non-?aqueous|all-?solid-?state|solid-?state|quasi-?solid|"
    r"rechargeable|secondary|primary|flexible|high-?voltage|high-?energy|"
    r"room-?temperature|battery|batteries|cell|cells|system|systems)\b",
    re.IGNORECASE)


def _key(text: str) -> str:
    """Lower-case alphanumerics only, so 'Li-S', 'Li/S', 'Li–S' agree."""
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


_CHEMISTRY_LOOKUP = {}
for canonical in BATTERY_CHEMISTRIES:
    _CHEMISTRY_LOOKUP[_key(canonical)] = canonical
    _CHEMISTRY_LOOKUP[_key(canonical.replace("-", " ") + " battery")] = canonical
    _CHEMISTRY_LOOKUP[_key(canonical.replace("-", " ") + " batteries")] = canonical
for canonical, synonyms in _CHEMISTRY_SYNONYMS.items():
    for synonym in synonyms:
        _CHEMISTRY_LOOKUP.setdefault(_key(synonym), canonical)


def normalize_chemistry(values) -> tuple[list[str], list[str]]:
    """Map free-text chemistry names onto ``BATTERY_CHEMISTRIES``.

    Returns ``(canonical, as_stated)``: the de-duplicated canonical list (an
    unrecognised entry becomes ``"other"``) and every input string verbatim.
    """
    if values is None:
        return [], []
    if isinstance(values, str):
        values = [values]
    canonical: list[str] = []
    as_stated: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            continue
        raw = value.strip()
        as_stated.append(raw)
        mapped = "other"
        for candidate in (raw, _CHEMISTRY_QUALIFIERS.sub(" ", raw)):
            mapped = _CHEMISTRY_LOOKUP.get(_key(candidate), "other")
            if mapped != "other":
                break
        if mapped not in canonical:
            canonical.append(mapped)
    return canonical, as_stated


# The anode decides between an "-ion" and a "-metal" cell, whatever a model
# calls it: NMC811 against lithium foil is a lithium-metal cell, lithium
# metal against graphite is not.
_METAL_ANODE_ELEMENT = {"Li": "lithium", "Na": "sodium", "K": "potassium",
                        "Mg": "magnesium", "Zn": "zinc"}
_HOST_ANODES = {"graphite", "hard-carbon", "Si", "Si/C", "LTO"}


def reconcile_chemistry_with_anode(block: dict) -> list[str]:
    """Correct ``block["battery_chemistry"]`` in place against its anode.

    A metal anode turns ``<element>-ion`` into ``<element>-metal``; an
    intercalation host (graphite, hard carbon, Si, LTO) turns ``*-metal``
    into ``*-ion``. Other chemistries (``lithium-sulfur``, capacitors, ...)
    are left alone, as is a block without an anode. ``battery_chemistry_as_stated``
    keeps the model's wording. Returns a note per correction made.
    """
    chemistry = block.get("battery_chemistry") or []
    anode = (block.get("cell_components") or {}).get("anode")
    name = anode.get("name") if isinstance(anode, dict) else None
    if not chemistry or not name:
        return []
    element = _METAL_ANODE_ELEMENT.get(name)
    if element:
        swap = {f"{element}-ion": f"{element}-metal"}
    elif name in _HOST_ANODES:
        swap = {c: c.replace("-metal", "-ion") for c in chemistry if c.endswith("-metal")}
    else:
        return []
    swap = {old: new for old, new in swap.items() if new in BATTERY_CHEMISTRIES}
    corrected, notes = [], []
    for c in chemistry:
        new = swap.get(c, c)
        if new != c:
            notes.append(f"battery_chemistry {c} -> {new} (anode is {name})")
        if new not in corrected:
            corrected.append(new)
    block["battery_chemistry"] = corrected
    return notes


def _chemistry_blocks(obj):
    """Every cell description (a dict with ``battery_chemistry``) inside ``obj``."""
    if isinstance(obj, dict):
        if isinstance(obj.get("battery_chemistry"), list):
            yield obj
        for value in obj.values():
            yield from _chemistry_blocks(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _chemistry_blocks(value)


def reconcile_paper_chemistry(records) -> list[str]:
    """Align cell-less blocks with the paper's cells, in place.

    A conductivity or viscosity measured on the bare electrolyte has no
    anode, so a model guesses its chemistry, usually ``lithium-ion``. When
    every block of the same paper that *does* name an anode agrees on
    ``<element>-metal`` (or on ``<element>-ion``), an anode-less block
    saying the opposite for that element is brought into line. Run after
    :func:`reconcile_chemistry_with_anode`. Returns a note per change.
    """
    blocks = list(_chemistry_blocks(records))

    def anode_of(block):
        anode = (block.get("cell_components") or {}).get("anode")
        return anode.get("name") if isinstance(anode, dict) else None

    seen: dict[str, set[str]] = {}
    for block in blocks:
        if anode_of(block):
            for c in block["battery_chemistry"]:
                element, _, kind = c.rpartition("-")
                if kind in ("ion", "metal"):
                    seen.setdefault(element, set()).add(kind)
    swap = {}
    for element, kinds in seen.items():
        if len(kinds) == 1:
            (kind,) = kinds
            other = "ion" if kind == "metal" else "metal"
            if f"{element}-{other}" in BATTERY_CHEMISTRIES:
                swap[f"{element}-{other}"] = f"{element}-{kind}"
    notes = []
    for block in blocks:
        if anode_of(block) or not swap:
            continue
        corrected = []
        for c in block["battery_chemistry"]:
            new = swap.get(c, c)
            if new != c:
                notes.append(f"battery_chemistry {c} -> {new} (no anode; the paper's cells are {new})")
            if new not in corrected:
                corrected.append(new)
        block["battery_chemistry"] = corrected
    return list(dict.fromkeys(notes))


# ── Cell components ────────────────────────────────────────────────────────

_FORMS = ("foam", "foil", "mesh", "powder", "film", "sheet", "disk", "disc",
          "chip", "plate", "rod", "wire", "membrane", "felt", "cloth", "paper",
          "fiber", "fibre", "coating", "pellet", "gauze")
_FORM_RE = re.compile(r"\b(" + "|".join(_FORMS) + r")s?\b", re.IGNORECASE)
_ROLE_WORDS = re.compile(
    r"\b(cathode|anode|electrode|electrodes|separator|membrane|binder|current\s+collector|"
    r"counter|reference|working|composite|composites|material|materials|based|"
    r"with|and|the|(?<![/\-])a|an|as|of)\b", re.IGNORECASE)     # the A of "GF/A" is a grade

# alphanumeric key -> canonical name. Keys are matched after stripping form
# and role words, so "Ni foam current collector" and "nickel" both hit "Ni".
_COMPONENT_SYNONYMS = {
    "Ni": ["ni", "nickel"],
    "Cu": ["cu", "copper"],
    "Al": ["al", "aluminium", "aluminum"],
    "Ti": ["ti", "titanium"],
    "Pt": ["pt", "platinum"],
    "Au": ["au", "gold"],
    "Ag": ["ag", "silver"],
    "stainless-steel": ["ss", "stainlesssteel", "ss316", "316ss", "ss304", "304ss", "steel"],
    "carbon-cloth": ["carboncloth", "cc"],
    "carbon-paper": ["carbonpaper", "cp"],
    "Li": ["li", "lithium", "limetal", "lithiummetal"],
    "Na": ["na", "sodium", "nametal", "sodiummetal"],
    "K": ["k", "potassium", "kmetal", "potassiummetal"],
    "Zn": ["zn", "zinc", "znmetal", "zincmetal"],
    "Mg": ["mg", "magnesium", "mgmetal"],
    "Li-In": ["liin", "liinalloy", "lithiumindium", "lithiumindiumalloy"],
    "graphite": ["graphite", "graphiteanode", "gr"],
    "hard-carbon": ["hardcarbon", "hc"],
    "Si": ["si", "silicon"],
    "LTO": ["lto", "li4ti5o12", "lithiumtitanate"],
    "sulfur": ["s", "sulfur", "sulphur", "s8"],
    "PVDF": ["pvdf", "pvdf", "polyvinylidenefluoride", "polyvinylidenedifluoride", "kynar"],
    "PTFE": ["ptfe", "polytetrafluoroethylene", "teflon"],
    "CMC": ["cmc", "carboxymethylcellulose", "nacmc", "sodiumcarboxymethylcellulose", "carboxymethylcellulosesodium"],
    "SBR": ["sbr", "styrenebutadienerubber"],
    "PAA": ["paa", "polyacrylicacid"],
    "PEO": ["peo", "polyethyleneoxide"],
    "Celgard": ["celgard", "celgard2400", "celgard2325", "celgard2500", "celgard2320", "celgard2340"],
    "glass-fiber": ["glassfiber", "glassfibre", "whatman", "whatmangfd", "gfd", "gfa", "gfb", "gfc", "glassmicrofiber", "glassmicrofibre"],
    "PP": ["pp", "polypropylene"],
    "PE": ["pe", "polyethylene"],
    "Super-P": ["superp", "superpcarbon"],
    "Ketjen-black": ["ketjenblack", "kb", "ketjen"],
    "acetylene-black": ["acetyleneblack", "ab"],
    "carbon-black": ["carbonblack", "cb"],
    "AC": ["ac", "activatedcarbon"],
    "CNT": ["cnt", "cnts", "carbonnanotube", "carbonnanotubes", "mwcnt", "swcnt"],
    "graphene": ["graphene", "rgo", "reducedgrapheneoxide", "go", "grapheneoxide"],
    "NCM811": ["ncm811", "nmc811", "lini08co01mn01o2", "lini08mn01co01o2"],
    "NCM622": ["ncm622", "nmc622", "lini06co02mn02o2"],
    "NCM532": ["ncm532", "nmc523", "lini05co03mn02o2", "lini05mn02co03o2"],
    "NCM523": ["ncm523", "nmc532", "lini05co02mn03o2", "lini05mn03co02o2"],
    "NCM111": ["ncm111", "nmc111", "ncm333", "nmc333", "lini13co13mn13o2"],
    "NCA": ["nca", "lini08co015al005o2"],
    "LFP": ["lfp", "lifepo4", "lithiumironphosphate"],
    "LCO": ["lco", "licoo2", "lithiumcobaltoxide"],
    "LMO": ["lmo", "limn2o4", "lithiummanganeseoxide"],
    "LNMO": ["lnmo", "lini05mn15o4"],
    "LMFP": ["lmfp", "limnfepo4"],
    "NVP": ["nvp", "na3v2po43"],
    "NFPP": ["nfpp", "na4fe3po42p2o7"],
    "Prussian-blue": ["prussianblue", "pb", "pba", "prussianblueanalogue", "prussianblueanalog"],
    "MnO2": ["mno2", "manganesedioxide"],
    "V2O5": ["v2o5", "vanadiumpentoxide"],
}
_COMPONENT_LOOKUP = {}
for canonical, synonyms in _COMPONENT_SYNONYMS.items():
    for synonym in synonyms:
        _COMPONENT_LOOKUP.setdefault(_key(synonym), canonical)
    _COMPONENT_LOOKUP.setdefault(_key(canonical), canonical)


# A parenthetical in a component mention is usually a comment ("Whatman GF/D",
# "80 wt%") and is dropped from the name. A group of a chemical formula is not:
# it is attached to the formula and followed by its multiplier or by more
# formula, as in "Na2Fe2(SO4)3", "Li(Ni0.8Co0.1Mn0.1)O2", "Na4Fe3(PO4)2(P2O7)".
_FORMULA_GROUP_RE = re.compile(
    r"(?<=[A-Za-z0-9₀-₉)])\(((?:[A-Z][a-z]?[\d.₀-₉xyzδ+\-−–]*)+)\)(?=[\d₀-₉A-Z(])")


def _closing_paren(text: str, start: int) -> int | None:
    """Index just past the parenthesis that closes the one at ``start``."""
    depth = 0
    for i in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return i + 1
    return None


def _drop_comments(text: str) -> str:
    """``text`` without its parentheticals, except the groups of a formula.

    A comment goes as a whole, including any formula inside it.
    """
    from libs.SMILES.name_class import ELEMENTS

    def elements_only(group):
        return all(e in ELEMENTS for e in re.findall(r"[A-Z][a-z]?", group))

    groups = {m.start() for m in _FORMULA_GROUP_RE.finditer(text) if elements_only(m.group(1))}
    out, i, group_end = [], 0, None
    while i < len(text):
        end = _closing_paren(text, i) if text[i] == "(" else None
        if end is None:
            out.append(text[i])
            i += 1
            continue
        group = text[i:end]
        # The last group of a formula has nothing after it: "...(PO4)2(P2O7)".
        # An acronym there ("...(SO4)3(NFS)") is a comment, as is a phase ("(P2)").
        last = (group_end is not None and re.fullmatch(r"[\d.₀-₉]*", text[group_end:i])
                and re.fullmatch(r"\((?:[A-Z][a-z]?[\d.₀-₉]*){2,}\)", group)
                and re.search(r"[\d₀-₉]", group) and elements_only(group))
        if i in groups or last:
            out.append(group)
            group_end = end
        else:
            out.append(" ")
        i = end
    return "".join(out)


def normalize_component(value, form=None, role=None) -> dict | None:
    """Canonicalise one component mention.

    Accepts a string ("Ni-foam current collector") or a dict with ``name``
    and optional ``form``. Preserves additional metadata and the original
    ``as_stated`` on re-normalization. Returns ``{"name", "form", "as_stated", ...}`` or
    ``None`` when there is no usable name. Unknown names are kept, minus
    form/role words, so "RGO-CMK-5 composite electrode" -> "RGO-CMK-5".

    With ``role`` "separator", "binder" or "current_collector" the curated
    tables of ``libs.components`` decide the name, and add ``product`` (the
    grade, "Whatman GF/A") and ``category`` where they apply.
    """
    metadata = {}
    if isinstance(value, dict):
        from copy import deepcopy
        metadata = deepcopy({k: v for k, v in value.items() if k not in {"name", "form", "as_stated"}})
        stated = value.get("as_stated")
        form = form or value.get("form")
        value = value.get("name")
    else:
        stated = None
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    # "Na" is sodium; only other spellings of "na" mean "not available".
    if raw != "Na" and raw.lower() in {"null", "none", "n/a", "na", "not specified", "unknown", "-"}:
        return None

    form_match = _FORM_RE.search(raw)
    if form is None and form_match:
        form = form_match.group(1).lower()
    if isinstance(form, str):
        form = form.strip().lower() or None
        if form == "disc":
            form = "disk"
        if form == "fibre":
            form = "fiber"

    qualified = bool(re.search(
        r"\([^)]*(?:dop|coat|modif|treat|pristine|[xyz]\s*=|\d\s*(?:wt|mol)\s*%)", raw, re.I))
    stripped = _FORM_RE.sub(" ", raw)
    stripped = _ROLE_WORDS.sub(" ", stripped)
    if not qualified:
        stripped = _drop_comments(stripped)
    stripped = re.sub(r"\s+", " ", stripped).strip(" -–—/,;:")

    # Try the full mention first (so "glass fiber" is not reduced to "glass"
    # by form stripping), then the mention minus form/role words.
    sans_parens = raw if qualified else _drop_comments(raw)
    canonical = None
    for candidate in (sans_parens, _ROLE_WORDS.sub(" ", sans_parens), stripped, raw):
        canonical = _COMPONENT_LOOKUP.get(_key(candidate))
        if canonical:
            break
    name = canonical or (stripped if stripped else raw)
    component = {**metadata, "name": name, "form": form,
                 "as_stated": stated if isinstance(stated, str) and stated.strip() else raw}
    from libs.components.names import COMPONENT_ROLES, apply
    return apply(role, component) if role in COMPONENT_ROLES else component


# ── Quantities: amounts, concentrations, solvent ratios ───────────────────

_UNIT_ALIASES = {
    "v:v": ["v/v", "v:v", "vol/vol", "vol:vol", "byvolume", "volumeratio", "vv", "vol"],
    "w:w": ["w/w", "w:w", "wt/wt", "wt:wt", "byweight", "weightratio", "ww", "wt", "massratio", "bymass"],
    "mol:mol": ["mol/mol", "mol:mol", "molarratio", "molratio"],
    "M": ["m", "moll1", "moll", "molarity", "molar", "moldm3", "moldm"],
    "m": ["molkg", "molkg1", "molal", "molality"],
    "wt%": ["wt%", "wt", "wt.%", "weight%", "wtpercent", "wtpct", "mass%"],
    "vol%": ["vol%", "vol.%", "volume%", "v%", "volpercent"],
    "mol%": ["mol%", "mole%", "molpercent"],
    # "mmol" alone is an amount of substance, not millimolar: it has its own
    # entry below, so "0.5 mmol LiNO3" is not read as a 0.5 mM solution.
    "mM": ["mm", "mmoll", "mmoll1", "mmoldm3", "millimolar"],
    "mol": ["mol", "mole", "moles"],
    "mmol": ["mmol", "mmole", "millimol", "millimole"],
    "µmol": ["umol", "µmol", "μmol", "micromole"],
    "g/L": ["gl", "gl1", "gperl"],
    "mg/mL": ["mgml", "mgml1"],
    "µL": ["ul", "µl", "μl", "microliter", "microlitre"],
    "mL": ["ml", "milliliter", "millilitre"],
    "L": ["l", "liter", "litre"],
    "g": ["g", "gram", "grams"],
    "mg": ["mg"],
    "µg": ["ug", "microgram"],
    "%": ["%", "percent"],
}
def _unit_key(unit: str) -> str:
    # The micro prefix is spelled out before punctuation is dropped: stripping
    # it would make "µL" collide with "L" and "µmol" with "mol".
    return re.sub(r"[^a-z0-9%]", "", unit.lower().replace("µ", "u").replace("μ", "u"))


_UNIT_LOOKUP = {}
for canonical, aliases in _UNIT_ALIASES.items():
    for alias in aliases:
        _UNIT_LOOKUP.setdefault(_unit_key(alias), canonical)
    _UNIT_LOOKUP.setdefault(_unit_key(canonical), canonical)
# "M" vs "m" is a real distinction (molar vs molal); keep case for a bare letter.
_UNIT_LOOKUP["M"] = "M"

_NUMBER = r"\d+(?:[.,]\d+)?"
_RATIO_RE = re.compile(rf"^\s*({_NUMBER}(?:\s*[:/]\s*{_NUMBER})+)\s*(.*)$")
_VALUE_RE = re.compile(rf"^\s*(~|≈|ca\.?|about)?\s*({_NUMBER})\s*(.*)$", re.IGNORECASE)

# Scientific notation, which is how every conductivity, diffusivity and
# leakage current in the literature is written. Without this, ``_VALUE_RE``
# reads "1.12 × 10−4" as the value 1.12 with "× 10−4" mistaken for a unit,
# putting the number four orders of magnitude out.
_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")
_APPROX = r"(?:[~≈∼≃]|ca\.?|about|approx\.?|[<>]|[≤≥⩽⩾])?"
_SCI_RE = re.compile(
    rf"^\s*{_APPROX}\s*"
    # "1.12 × 10-4", "1.12e-4", "3E-4" ... mantissa times a power of ten
    rf"(?:(?P<mant>{_NUMBER})\s*(?:[×x✕*·]\s*10|[eE])\s*(?:\^|\*\*)?\s*(?P<exp>[-+]?\d+)"
    # "10-6" on its own. The sign is required so "10 20" is not read as 1e20.
    r"|10\s*(?:\^|\*\*)?\s*(?P<bare_exp>[-+]\d+))"
    r"(?P<rest>.*)$",
    re.IGNORECASE,
)


def parse_scientific(text) -> tuple[float, str] | None:
    """``"1.12 × 10⁻⁴ S cm⁻¹"`` -> ``(0.000112, "S cm-1")``; ``None`` if not scientific.

    Returns the full value (mantissa applied to the exponent) and whatever
    followed it, so the caller can read a unit off the remainder. Superscript
    digits, unicode minus signs, ``e``/``E`` and ``× 10^`` spellings all work,
    as does a bare power of ten ("10−6").
    """
    if not isinstance(text, str):
        return None
    normalised = text.translate(_SUPERSCRIPTS).translate(_MINUS)
    match = _SCI_RE.match(normalised)
    if not match:
        return None
    exponent = match.group("exp") or match.group("bare_exp")
    mantissa = match.group("mant")
    try:
        # Composed as a literal rather than multiplied, so 1.12 and -4 give
        # exactly 0.000112 instead of 0.00011200000000000001.
        value = float(f"{(mantissa or '1').replace(',', '.')}e{int(exponent)}")
    except (ValueError, OverflowError):
        return None
    return value, (match.group("rest") or "").strip()


def _trailing_unit(rest: str, fallback):
    """Read a unit off the text following a number, else fall back.

    The remainder of a table cell is often "S cm-1 @30 °C (Initial: 10-6)":
    the unit is the leading token, the rest is commentary. Cutting at the
    first "@", "(" or "," keeps the unit that a length check alone would
    reject.
    """
    if not isinstance(rest, str):
        return fallback
    head = re.split(r"[@(,;]", rest, maxsplit=1)[0].strip(" \t·")
    if not head:
        return fallback
    unit = normalize_unit(head)
    return unit if unit and len(head) <= 12 else fallback
_LEADING_CONC_RE = re.compile(
    rf"^\s*({_NUMBER})\s*(M|m|mol\s*/?\s*L(?:-1)?|mol\s*/?\s*kg|wt\.?\s*%|vol\.?\s*%|mM)\s+(.+)$"
)


def normalize_unit(unit) -> str | None:
    if not isinstance(unit, str) or not unit.strip():
        return None
    unit = unit.strip()
    if unit == "M":
        return "M"
    if unit == "m":
        return "m"
    return _UNIT_LOOKUP.get(_unit_key(unit), unit)


def parse_quantity(value, unit=None) -> tuple[float | str | None, str | None]:
    """Split an amount into ``(value, unit)``.

    ``"1 M"`` -> ``(1.0, "M")``; ``"2 wt%"`` -> ``(2.0, "wt%")``;
    ``"1:1 v/v"`` -> ``("1:1", "v:v")``; ``0.5`` with ``unit="M"`` ->
    ``(0.5, "M")``. Anything unparseable is returned as-is with the unit
    normalised, so no information is dropped.
    """
    unit = normalize_unit(unit)
    if value is None:
        return None, unit
    if isinstance(value, bool):
        return None, unit
    if isinstance(value, (int, float)):
        return float(value), unit
    if not isinstance(value, str):
        return None, unit
    text = value.strip()
    if not text or text.lower() in {"null", "none", "n/a", "not specified", "unknown"}:
        return None, unit

    scientific = parse_scientific(text)
    if scientific is not None:
        number, rest = scientific
        return number, _trailing_unit(rest, unit)

    ratio = _RATIO_RE.match(text)
    if ratio:
        parts = re.split(r"\s*[:/]\s*", ratio.group(1))
        ratio_text = ":".join(p.replace(",", ".") for p in parts)
        trailing = normalize_unit(ratio.group(2)) if ratio.group(2) else None
        return ratio_text, trailing or unit or "v:v"

    match = _VALUE_RE.match(text)
    if match:
        number = float(match.group(2).replace(",", "."))
        trailing = match.group(3).strip()
        if trailing:
            trailing_unit = normalize_unit(trailing)
            # Only accept a trailing token that looks like a unit, not prose.
            if trailing_unit and len(trailing) <= 12:
                return number, trailing_unit
        return number, unit
    return text, unit


def split_leading_concentration(name):
    """``"1 M LiPF6"`` -> ``("LiPF6", 1.0, "M")``; otherwise ``(name, None, None)``."""
    if not isinstance(name, str):
        return name, None, None
    match = _LEADING_CONC_RE.match(name)
    if not match:
        return name.strip(), None, None
    number = float(match.group(1).replace(",", "."))
    return match.group(3).strip(), number, normalize_unit(match.group(2))


# ── Measurement conditions: {value, unit} for every field ─────────────────

_MINUS = str.maketrans({"−": "-", "–": "-", "—": "-", "‐": "-"})
# A dash straight after a number or its unit separates a range ("25-300 °C",
# "25 °C-300 °C", "2.0 V-4.5 V"); anywhere else it is a minus sign.
_SIGNED_NUMBER = re.compile(r"(?<![\d.])(?:(?<![CFKV℃])-)?\d+(?:[.,]\d+)?")
_TEMP_UNIT_RE = re.compile(r"(°\s*C|℃|\bdeg(?:rees?)?\s*C\b|\boC\b|\bC\b|°\s*F|\bK\b)", re.IGNORECASE)
_ROOM_TEMPERATURE_RE = re.compile(r"\b(room[\s-]*temperature|ambient(?:\s+temperature)?|RT)\b", re.IGNORECASE)
_C_RATE_RE = re.compile(r"(?:C\s*/\s*(\d+(?:\.\d+)?))|(?:(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*C)|(?:(\d+(?:\.\d+)?)\s*C\b)", re.IGNORECASE)
_CURRENT_UNIT_ALIASES = {
    "A/g": ["ag", "ag1", "ag-1", "agram", "apergram"],
    "mA/g": ["mag", "mag1", "mag-1", "mapergram"],
    "mA/cm2": ["macm2", "macm-2", "macm", "mapercm2", "macmsq", "macm−2"],
    "A/cm2": ["acm2", "acm-2", "acm"],
    "µA/cm2": ["uacm2", "uacm-2", "µacm2", "μacm2"],
    "mA": ["ma"], "A": ["a"],
}
_CURRENT_UNIT_LOOKUP = {}
for canonical, aliases in _CURRENT_UNIT_ALIASES.items():
    for alias in aliases:
        _CURRENT_UNIT_LOOKUP.setdefault(re.sub(r"[^a-z0-9µμ-]", "", alias.lower()), canonical)


def _numbers(text: str) -> list[float]:
    return [float(n.replace(",", ".")) for n in _SIGNED_NUMBER.findall(text.translate(_MINUS))]


def _as_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        nums = _numbers(value)
        return nums[0] if len(nums) == 1 else None
    return None


def _unwrap(raw):
    """Accept {value, unit}, a bare value, or a null-like string."""
    if isinstance(raw, dict):
        return raw.get("value"), raw.get("unit")
    if isinstance(raw, str) and raw.strip().lower() in {"", "null", "none", "n/a", "not specified", "unknown"}:
        return None, None
    return raw, None


def parse_voltage_range(raw) -> dict | None:
    """``"0.0-3.2 V"`` / ``[0, 3.2]`` / ``"3.0 V"`` -> ``{"value": [..], "unit": "V"}``.

    A range gives ``[low, high]``; a single cut-off gives a one-element list.
    """
    value, unit = _unwrap(raw)
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        nums = [n for n in (_as_number(v) for v in value) if n is not None]
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        nums = [float(value)]
    elif isinstance(value, str):
        nums = _numbers(value)
        if unit is None and re.search(r"\bmV\b", value):
            unit = "mV"
    else:
        return None
    if not nums:
        return None
    if len(nums) > 2:
        nums = [min(nums), max(nums)]
    unit = (unit or "V").strip()
    return {"value": nums, "unit": "mV" if unit.lower() == "mv" else "V"}


def parse_temperature(raw) -> dict | None:
    """``"70 °C"`` / ``"25 C"`` / ``"298 K"`` / ``"room temperature"`` -> ``{"value", "unit"}``."""
    value, unit = _unwrap(raw)
    if value is None:
        return None
    if isinstance(value, str):
        text = value.translate(_MINUS)
        if _ROOM_TEMPERATURE_RE.search(text) and not _numbers(text):
            return {"value": 25.0, "unit": "°C"}
        nums = _numbers(text)
        if not nums:
            return None
        if unit is None:
            m = _TEMP_UNIT_RE.search(text)
            unit = m.group(1) if m else None
        value = nums[0] if len(nums) == 1 else nums
    elif isinstance(value, (list, tuple)):
        nums = [n for n in (_as_number(v) for v in value) if n is not None]
        if not nums:
            return None
        value = nums[0] if len(nums) == 1 else nums
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        value = float(value)
    else:
        return None
    unit_key = re.sub(r"[\s°º]", "", str(unit or "")).lower()
    if unit_key in {"k", "kelvin"}:
        unit = "K"
    elif unit_key in {"f", "°f", "degf", "fahrenheit"}:
        unit = "°F"
    else:
        unit = "°C"
    return {"value": value, "unit": unit}


def parse_current_density(raw) -> dict | None:
    """``"1 A/g"`` / ``"0.5 mA cm-2"`` -> ``{"value": 1.0, "unit": "A/g"}``."""
    value, unit = _unwrap(raw)
    if value is None:
        return None
    if isinstance(value, str):
        text = value.translate(_MINUS)
        # Unit exponents ("cm-2", "g-1") are not values: drop them first.
        sans_exponents = re.sub(r"(?<=[A-Za-zµμ])\s*-?\d+", "", text)
        nums = _numbers(sans_exponents)
        if not nums:
            return None
        if unit is None:
            unit_text = _SIGNED_NUMBER.sub("", sans_exponents, count=len(nums)).strip(" ,;")
            unit = unit_text or None
        value = nums[0] if len(nums) == 1 else nums
    elif isinstance(value, (list, tuple)):
        nums = [n for n in (_as_number(v) for v in value) if n is not None]
        if not nums:
            return None
        value = nums[0] if len(nums) == 1 else nums
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        value = float(value)
    else:
        return None
    if isinstance(unit, str):
        key = re.sub(r"[^a-z0-9µμ-]", "", unit.replace("−", "-").lower())
        # "mA cm-2" -> "macm-2"; strip the sign so both spellings agree
        unit = _CURRENT_UNIT_LOOKUP.get(key) or _CURRENT_UNIT_LOOKUP.get(key.replace("-", "")) or unit.strip()
    return {"value": value, "unit": unit}


def parse_c_rate(raw) -> dict | None:
    """``0.5`` / ``[1, 2, 5]`` / ``"C/10"`` / ``"1/8C"`` -> ``{"value", "unit": "C"}``."""
    value, _unit = _unwrap(raw)
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return {"value": float(value), "unit": "C"}
    if isinstance(value, (list, tuple)):
        nums = []
        for v in value:
            parsed = parse_c_rate(v)
            if parsed:
                nums.extend(parsed["value"] if isinstance(parsed["value"], list) else [parsed["value"]])
        if not nums:
            return None
        return {"value": nums[0] if len(nums) == 1 else nums, "unit": "C"}
    if isinstance(value, str):
        nums = []
        for m in _C_RATE_RE.finditer(value):
            if m.group(1):                       # C/10
                nums.append(1.0 / float(m.group(1)))
            elif m.group(2) and m.group(3):      # 1/8C
                nums.append(float(m.group(2)) / float(m.group(3)))
            elif m.group(4):                     # 0.5C
                nums.append(float(m.group(4)))
        if not nums:
            nums = _numbers(value)
        if not nums:
            return None
        nums = [round(n, 6) for n in nums]
        return {"value": nums[0] if len(nums) == 1 else nums, "unit": "C"}
    return None


CONDITION_PARSERS = {
    "C_rate": parse_c_rate,
    "current_density": parse_current_density,
    "voltage_range": parse_voltage_range,
    "temperature": parse_temperature,
}
