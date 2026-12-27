"""Check looked-up abbreviations against the names the article defines.

The local table gives one structure per abbreviation, but abbreviations are
paper-specific: "DEE" is diethyl ether in one paper and 1,2-diethoxyethane in
the next. ``libs.repair.agent`` only looks at names *without* a structure, so a
wrong table hit stayed. Here the article's own definition ("1,2-diethoxyethane
(DEE)") decides, using ``find_definitions``; no model is involved.

Definitions come from running text and are sometimes fragments or loose
wording, so a structure is only replaced when the definitions agree on one
structure and ``replacement_problem`` has no objection. Anything else leaves
the looked-up structure as it was.
"""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from .corpus import PaperCorpus
from .definitions import find_definitions, is_chemical_name

# Lookups by the printed label alone; a structure drawn, repaired or resolved
# for this paper does not give way to a definition.
LABEL_LOOKUPS = (None, "local", "exception", "pubchem")
SOURCE = "main_text_name"

# The tail of a name whose start was lost to a line or column break.
_GENERIC = re.compile(r"(?:carbonate|ether|ester|acid|amide|imide|phosphate|phosphite|borate|sulfone|sulfate|"
                      r"sulfonate|acetate|nitrile|glyme|solvent|salt)s?", re.IGNORECASE)
# Widespread slips: the solvent is 1,2-dimethoxyethane, not the gas.
_MISNOMERS = {("dme", "dimethylether")}


def _key(text: str) -> str:
    return re.sub(r"[\s\-]+", "", text).lower()


def _charges(mol) -> tuple[bool, bool]:
    from rdkit import Chem
    net = [Chem.GetFormalCharge(f) for f in Chem.GetMolFrags(mol, asMols=True)]
    return any(c > 0 for c in net), any(c < 0 for c in net)


def replacement_problem(label: str, full_name: str, old: str, new: str) -> str | None:
    """Why ``full_name``'s structure must not replace the one looked up for ``label``."""
    from rdkit import Chem
    from rdkit.Chem.rdMolDescriptors import CalcMolFormula
    if _GENERIC.fullmatch(full_name.strip()):
        return "the definition is only part of a name"
    if (_key(label), _key(full_name)) in _MISNOMERS:
        return "a common misnomer"
    a, b = Chem.MolFromSmiles(old), Chem.MolFromSmiles(new)
    if b is None:
        return "the defined name has no valid structure"
    if a is None:
        return None
    if _charges(a) != _charges(b):
        return "one structure is a neutral molecule or a complete salt, the other an ion"
    if CalcMolFormula(a) == CalcMolFormula(b) and not re.search(r"\d", full_name):
        return "the defined name does not say which isomer is meant"
    return None


def article_corpus(doi: str, content_path=None, paper_dir=None, article_path=None) -> PaperCorpus:
    """The text to search: the article, and for an SI document also that document."""
    corpus = PaperCorpus(doi=doi, paper_dir=Path(paper_dir) if paper_dir else None)
    if article_path and Path(article_path) != Path(content_path or ""):
        corpus._read_content(Path(article_path))
        count = len(corpus.passages)
        if content_path:
            corpus._read_content(Path(content_path))
        for passage in corpus.passages[count:]:
            passage.source = "supplementary"
    elif content_path:
        corpus._read_content(Path(content_path))
    if corpus.paper_dir:
        corpus._load_captions()
    return corpus


def _reads_as_name(definition) -> bool:
    """A chemical name; when it spells the abbreviation, its last word is enough ("malic acid (MA)")."""
    return is_chemical_name(definition.full_name) or (
        definition.shape == "long_paren" and is_chemical_name(definition.full_name.split()[-1]))


def _resolve(name: str) -> str | None:
    from .resolve import resolve_name
    found = resolve_name(name)
    return found.smiles if found and not found.conflict else None


def _local(name: str) -> str | None:
    from libs.SMILES.local_lookup import lookup_local_smiles

    from .resolve import spelling_variants
    return next((s for v in (name, *spelling_variants(name)) if (s := lookup_local_smiles(v))), None)


def defined_structure(label: str, old: str, corpus: PaperCorpus, resolve=_resolve) -> dict | None:
    """The structure the article defines for ``label`` when it is not ``old``, else ``None``."""
    from .resolve import _same_structure
    definitions = [d for d in find_definitions(label, corpus)
                   if _reads_as_name(d) and not re.search(r"[/:;]|,\s", d.full_name)]
    # A line break after a locant ("1,2- diethoxyethane") is not part of the name.
    definitions = [replace(d, full_name=re.sub(r"(?<=\d)-\s+(?=\w)", "-", d.full_name)) for d in definitions]
    # "diethoxyethane" beside "1,2-diethoxyethane": the fuller name says more.
    definitions = [d for d in definitions
                   if not any(_key(o.full_name).endswith(_key(d.full_name)) and _key(o.full_name) != _key(d.full_name)
                              for o in definitions)]
    found, unknown = [], []
    for definition in definitions:
        smiles = _local(definition.full_name)
        (found if smiles else unknown).append((definition, smiles))
    # The table settles most names; only then is anything looked up elsewhere.
    if any(_same_structure(s, old) for _, s in found):
        return None
    for definition, _ in unknown:
        smiles = None if _GENERIC.fullmatch(definition.full_name) else resolve(definition.full_name)
        if smiles and _same_structure(smiles, old):
            return None
        if smiles:
            found.append((definition, smiles))
    found = [(d, s) for d, s in found if not replacement_problem(label, d.full_name, old, s)]
    if not found or any(not _same_structure(found[0][1], s) for _, s in found[1:]):
        return None
    definition, smiles = found[0]
    return {"SMILES": smiles, "full_name": definition.full_name,
            "evidence": {"source": definition.source, "quote": definition.quote}}


def apply_text_definitions(output: dict, corpus: PaperCorpus | None = None, *, load=None, resolve=_resolve) -> dict:
    """Correct looked-up structures in place; return ``{label: correction}``.

    ``load`` builds the corpus only when there is a label to check.
    """
    from libs.SMILES.local_lookup import lookup_local_smiles
    from libs.SMILES.name_class import ABBREVIATION, classify_name
    from libs.structure.backfill import (LEGACY_RECORD_KEYS, legacy_components, legacy_smiles,
                                         set_legacy_field)
    from libs.supplementary.context import _named_items

    def is_label(name):
        return classify_name(name.strip()) == ABBREVIATION

    items = [i for i in _named_items(output)
             if (i.get("SMILES") or i.get("smiles")) and i.get("smiles_source") in LABEL_LOOKUPS and is_label(i["name"])]
    # The older layout has no source per entry, and often no structure either;
    # a blank would later be read as the table's structure.
    legacy = [(block, index, name, legacy_smiles(block, index) or lookup_local_smiles(name, output.get("doi")))
              for key in LEGACY_RECORD_KEYS for block, index, name in legacy_components(output.get(key))
              if is_label(name)
              and (block.get("smiles_source") or [None] * (index + 1))[index:index + 1] in ([s] for s in LABEL_LOOKUPS)]
    if not items and not any(old for *_, old in legacy):
        return {}
    corpus = corpus or load()
    decided, applied = {}, {}

    def decide(name, old, stored=True):
        key = (name.strip(), old)
        if key not in decided:
            decided[key] = defined_structure(*key, corpus, resolve)
        if decided[key]:
            entry = applied.setdefault(key[0], {**decided[key], "replaced_smiles": None})
            if stored:
                entry["replaced_smiles"] = old
        return decided[key]

    for item in items:
        old = item.get("SMILES") or item.get("smiles")
        new = decide(item["name"], old)
        if not new:
            continue
        item["replaced_smiles"] = {"SMILES": old, "smiles_source": item.get("smiles_source")}
        for field in ("smiles", "pubchem_cid", "smiles_unconfirmed"):   # they describe the old structure
            item.pop(field, None)
        item.update(SMILES=new["SMILES"], full_name=new["full_name"], smiles_source=SOURCE,
                    smiles_evidence=dict(new["evidence"]), name_evidence=dict(new["evidence"]))
    for block, index, name, old in legacy:
        new = decide(name, old, bool(legacy_smiles(block, index))) if old else None
        if new:
            set_legacy_field(block, "SMILES", index, new["SMILES"])
    return applied


__all__ = ["LABEL_LOOKUPS", "SOURCE", "apply_text_definitions", "article_corpus", "defined_structure",
           "replacement_problem"]


def align_definitions(output: dict, context: dict | None = None) -> list[dict]:
    """Give the paper's recipe definitions the structures its records settled on.

    A definition names its ingredients without structures, and the mole-fraction
    conversion then reads each name from the table: "HFC" as a decafluoropentane
    in a paper whose records say heptafluorocyclopentane. The structure is copied
    only when every record of the name agrees and the table reads it otherwise.
    ``context`` defaults to the paper's own; pass the one of its SI document to
    align that. Returns the definitions that changed; no model, no lookup online.
    """
    from libs.SMILES.local_lookup import lookup_local_smiles
    from libs.structure.backfill import LEGACY_RECORD_KEYS, legacy_components, legacy_smiles
    from libs.supplementary.context import _named_items
    from libs.unit.density import _compound

    own = output.get("formulation_context") or {}
    context = own if context is None else context
    categories = ("salts", "solvents", "additives", "fillers")

    def ingredients(definition):
        return [i for c in categories for i in (definition.get("electrolyte") or {}).get(c) or []
                if isinstance(i, dict) and isinstance(i.get("name"), str)]

    def stated(item):
        return bool(item.get("smiles_evidence")), bool(item.get("smiles_source"))

    # Definitions count too: an SI document without records inherits aligned ones.
    records = [*_named_items(output), *(i for d in own.get("definitions") or [] for i in ingredients(d))]
    for key in LEGACY_RECORD_KEYS:
        records += [{"name": name, "SMILES": legacy_smiles(block, index)}
                    for block, index, name in legacy_components(output.get(key))]
    known: dict[str, dict] = {}
    for item in records:
        compound = _compound(item.get("SMILES") or item.get("smiles") or "")
        if compound:
            donors = known.setdefault(item["name"].strip(), {})
            # Prefer the entry that says where its structure comes from.
            if compound not in donors or stated(item) > stated(donors[compound]):
                donors[compound] = item

    changed = []
    for definition in context.get("definitions") or []:
        touched = False
        for item in ingredients(definition):
            donors = known.get(item["name"].strip()) or {}
            if item.get("SMILES") or len(donors) != 1:
                continue
            compound, donor = next(iter(donors.items()))
            if _compound(lookup_local_smiles(item["name"]) or "") == compound:
                continue
            item["SMILES"] = donor.get("SMILES") or donor["smiles"]
            for field in ("smiles_source", "full_name", "smiles_evidence"):
                if donor.get(field):
                    item[field] = deepcopy(donor[field])
            touched = True
        if touched:
            changed.append(definition)
    return changed
