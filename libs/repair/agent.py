"""Verifier-gated repair of chemical names that did not resolve to SMILES.

The extraction pipeline is deterministic and stays the source of truth. This
module only works on its leftovers (``smiles_lookup_failed`` issues), one
name in one paper at a time, and escalates through stages that are each
cheaper and more trustworthy than the next:

1. **Current lookup.** The name may resolve now (the local table grew, or a
   PubChem outage has passed).
2. **Material rules.** Non-integer formulas ("Li5.4PS4.4Cl1.6") and names
   with material words ("Ta-doped LLZO", "PVDF membrane") are not
   molecules, so no SMILES is expected.
3. **The name itself** when it is a full name (PubChem, then OPSIN).
4. **Definitions in the paper** found by pattern ("fluoroethylene carbonate
   (FEC)"), see ``definitions``.
5. **Recursive split** of mixture names ("LiCl-LiBr-KBr", "TFETHF/LiFSI"):
   every part must resolve by stages 1-4, at most two levels deep.
6. **A bounded model loop** (only for what is left). The model may search
   the paper, test a full name, and propose an answer, but an answer is
   accepted only when deterministic checks pass: the quote is verbatim in
   the paper or SI, it contains both the name and the full name, and the
   full name resolves to a structure through PubChem/OPSIN/the local table.
   A rejected answer is returned to the model as an observation, so it can
   try again within its step budget.

The model never writes a SMILES; it can only point at text the paper wrote.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from libs.SMILES.name_class import (ABBREVIATION, EMPTY, FORMULA, FULL_NAME, classify_name, formula_counts,
                               pubchem_query)

from .corpus import PaperCorpus, _squash, name_pattern, normalize_text
from .definitions import find_definitions
from .resolve import (MATERIAL_WORDS, canonical, inchikey, non_integer_formula, resolve_name,
                      split_components)

MAX_DEPTH = 2
NON_MOLECULAR_KINDS = ("polymer", "inorganic_solid", "mixture", "material", "generic")
# "non_stoichiometric" is set by rule only (fractional formulas such as
# "Na0.45K0.55FSI" or "Li5.4PS4.4Cl1.6").

# Words that make a model's "not a molecule" claim checkable against its quote.
_KIND_CUES = {
    "polymer": re.compile(r"\bpoly|polymer|binder|resin|\bPEO\b|\bPVDF\b", re.IGNORECASE),
    "inorganic_solid": re.compile(r"oxide|sulfide|phosphate|ceramic|garnet|perovskite|NASICON|"
                                  r"argyrodite|solid[- ]state electrolyte|solid electrolyte|crystal|"
                                  r"conductor|filler", re.IGNORECASE),
    "mixture": re.compile(r"mixture|mixed|eutectic|blend|solution|electrolyte|composite", re.IGNORECASE),
    "material": MATERIAL_WORDS,
    "generic": re.compile(r"\bsalts?\b|\bsolvents?\b|\badditives?\b|\bethers?\b|\bcompounds?\b|"
                          r"electrolytes?\b|\bliquids?\b|\bfamily\b|\bseries\b", re.IGNORECASE),
}

# OPSIN parses a name literally. Ionic-liquid cations are often misnamed
# ("1-propyl-3-methylpyrrolidinium" for the quaternary Pyr13), which OPSIN
# turns into a protonated ring; such results go to a person.
_PROTONATED_AMMONIUM = re.compile(r"\[NH\+\]|\[NH2\+\]|\[NH3\+\]|\[nH\+\]")

# What the extraction model writes when the paper names no chemical
# ("unspecified", "carbonate-based (unspecified)", "(components not
# explicitly defined in provided text)"). No paper text can resolve these,
# so no lookup or model call is spent on them.
_PLACEHOLDER = re.compile(
    r"\b(?:unspecified|unknown|shorthand|provided\s+text|not\s+(?:explicitly\s+)?"
    r"(?:defined|specified|stated|given|reported|provided|mentioned))\b"
    r"|^\s*(?:n/a|none|other|others|various|generic|unnamed)\s*$"
    r"|-based\s*$", re.IGNORECASE)


def is_placeholder(name: str) -> bool:
    return bool(_PLACEHOLDER.search(name or ""))


def split_annotation(name: str) -> tuple[str, str] | None:
    """``(head, inner)`` for "ABBR (full name)" or "full name (ABBR)", else ``None``.

    Only a bracket that closes the name and follows a space counts, so
    "poly(ethylene oxide)" and "Mg(I3)2" stay whole.
    """
    text = (name or "").strip()
    if not text.endswith(")"):
        return None
    depth = 0
    for i in range(len(text) - 1, -1, -1):
        depth += {")": 1, "(": -1}.get(text[i], 0)
        if depth == 0:
            break
    if depth != 0 or i == 0 or not text[i - 1].isspace():
        return None
    head, inner = text[:i].strip(), text[i + 1:-1].strip()
    return (head, inner) if head and inner else None


@dataclass
class RepairResult:
    doi: str
    name: str
    outcome: str = "unresolved"   # resolved | non_molecular | needs_review | unresolved | already_resolved
    method: str | None = None
    smiles: str | None = None
    full_name: str | None = None
    resolver: str | None = None
    pubchem_cid: int | None = None
    kind: str | None = None
    components: list[dict] = field(default_factory=list)
    evidence: dict | None = None
    candidates: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)

    @property
    def accepted(self) -> bool:
        return self.outcome in ("resolved", "non_molecular")

    def as_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, [], {})}

    def resolution_entry(self) -> dict:
        """What ``SMILES.paper_resolutions`` stores for an accepted result."""
        entry = {"status": self.outcome, "method": self.method}
        for key in ("smiles", "full_name", "resolver", "pubchem_cid", "kind", "components", "evidence"):
            value = getattr(self, key)
            if value not in (None, [], {}):
                entry[key] = value
        return entry


# ── Structure for a full name (molecule or mixture) ──────────────────────

def resolve_structure(text: str, corpus: PaperCorpus | None, depth: int) -> dict | None:
    """``{"smiles"...}`` for a molecule or ``{"components": [...]}`` for a mixture.

    A part of a mixture may be an abbreviation the paper defines, so parts
    are resolved recursively through the same stages (without the model).
    """
    res = resolve_name(text)
    if res:
        return {"type": "molecule", **res.as_dict()}
    if depth >= MAX_DEPTH:
        return None
    parts = split_components(text)
    if len(parts) < 2:
        return None
    components = []
    for part in parts:
        sub = resolve_name(part)
        if sub:
            components.append({"name": part, **sub.as_dict()})
            continue
        if corpus is None:
            return None
        inner = repair_name(part, corpus, llm=None, depth=depth + 1, doi=corpus.doi)
        if inner.outcome != "resolved":
            return None
        components.append({"name": part, "smiles": inner.smiles, "resolver": inner.resolver,
                           "full_name": inner.full_name})
    return {"type": "mixture", "components": components}


def _apply_structure(result: RepairResult, structure: dict, method: str, full_name=None, evidence=None):
    result.method = method
    result.full_name = full_name
    result.evidence = evidence
    if structure["type"] == "molecule":
        result.outcome = "resolved"
        result.smiles = structure["smiles"]
        result.resolver = structure.get("resolver")
        result.pubchem_cid = structure.get("pubchem_cid")
        if result.resolver == "opsin" and _PROTONATED_AMMONIUM.search(result.smiles or ""):
            result.outcome = "needs_review"
            result.notes.append("OPSIN read the name as a protonated amine; ionic-liquid cation "
                                "names are often incomplete, so a person should confirm the structure")
        problem = charge_problem(result.smiles, full_name or result.name)
        if problem:
            result.outcome = "needs_review"
            result.notes.append(problem)
        if structure.get("conflict"):
            result.outcome = "needs_review"
            result.notes.append(structure["conflict"])
        problem = composition_problem(result.name, result.smiles)
        if problem:
            result.outcome = "needs_review"
            result.notes.append(problem)
    else:
        result.outcome = "non_molecular"
        result.kind = "mixture"
        result.components = structure["components"]
    return result


_ION_NAME = re.compile(r"(?:ium|ion|ate|ide|ite|anion|cation)\b|[+-]$", re.IGNORECASE)


def charge_problem(smiles: str | None, name: str) -> str | None:
    """Why a structure's net charge is implausible for ``name``, or ``None``.

    A salt (several fragments) must be neutral; a single charged fragment is
    only plausible when the name reads as an ion ("cholinium", "oxalate").
    """
    try:
        from rdkit import Chem
        mol = Chem.MolFromSmiles(smiles or "")
    except Exception:
        return None
    if mol is None:
        return "the structure does not parse in RDKit"
    charge = sum(atom.GetFormalCharge() for atom in mol.GetAtoms())
    if charge == 0:
        return None
    if "." in (smiles or ""):
        return f"the salt structure is not charge-balanced (net charge {charge:+d})"
    if not _ION_NAME.search(name.strip()):
        return f"the structure carries a net charge ({charge:+d}) but the name is not an ion"
    return None


def composition_problem(name: str, smiles: str | None) -> str | None:
    """A formula name ("Na4P2O7·10H2O") must match its structure atom for atom.

    Catches an anhydrous structure for a hydrate, or a different salt.
    """
    if classify_name(name) != FORMULA:
        return None
    wanted = formula_counts(pubchem_query(name).replace(" ", ""))
    if not wanted or any(abs(c - round(c)) > 1e-6 for c in wanted.values()):
        return None
    try:
        from collections import Counter
        from rdkit import Chem
        mol = Chem.AddHs(Chem.MolFromSmiles(smiles or ""))
        found = Counter(atom.GetSymbol() for atom in mol.GetAtoms())
    except Exception:
        return None
    if {k: round(v) for k, v in wanted.items()} != dict(found):
        formula = "".join(f"{el}{n if n > 1 else ''}" for el, n in sorted(found.items()))
        return f"the structure ({formula}) does not have the composition of the formula written ({name})"
    return None


def _structure_key(structure: dict) -> str:
    if structure["type"] == "molecule":
        return inchikey(structure["smiles"]) or structure["smiles"]
    return "mixture:" + ".".join(sorted(inchikey(c["smiles"]) or c["smiles"] for c in structure["components"]))


# ── Deterministic stages ────────────────────────────────────────────────

def repair_name(name: str, corpus: PaperCorpus, llm=None, *, depth: int = 0, doi: str | None = None,
                max_steps: int = 6) -> RepairResult:
    result = RepairResult(doi=doi or corpus.doi, name=name)
    name_class = classify_name(name)
    if name_class == EMPTY:
        result.notes.append("empty name")
        return result
    annotated = split_annotation(name)
    if is_placeholder(name) and (annotated is None or is_placeholder(annotated[0])):
        result.method = "placeholder"
        result.notes.append("the extraction wrote a placeholder, not a chemical name; nothing to repair")
        return result

    # 1. Current lookup, without this paper's stored resolutions.
    from libs.SMILES.get_smiles import Get_smiles
    helper = Get_smiles([name], report=False, doi="")
    now = canonical(helper.smiles_dict.get(name))
    if now:
        result.outcome, result.method, result.smiles = "already_resolved", "current_lookup", now
        result.resolver = helper.source_dict.get(name)
        return result
    if helper.failures:
        result.notes.append(f"current lookup: {helper.failures[0]['reason']}")

    # 2. Not a molecule, by rule.
    if non_integer_formula(name):
        result.outcome, result.method, result.kind = "non_molecular", "non_integer_formula", "non_stoichiometric"
        return result
    if MATERIAL_WORDS.search(name):
        result.outcome, result.method, result.kind = "non_molecular", "material_name", "material"
        return result

    # 2b. "ABBR (full name)" as the extraction wrote it: repair the parts.
    if annotated:
        head, inner = annotated
        if is_placeholder(inner) or not re.search(r"[A-Za-z]{2}", inner):
            inner = None   # "(unspecified)", "(1 M)", "(1:1)"
        return _repair_annotated(result, head, inner, corpus, llm, depth=depth, max_steps=max_steps)

    # 3. A full name stands for itself (OPSIN covers what PubChem lacks).
    if name_class == FULL_NAME:
        res = resolve_name(name)
        if res:
            mention = corpus.search(name, window=120, limit=1)
            evidence = {"source": mention[0]["source"], "quote": mention[0]["text"]} if mention else None
            return _apply_structure(result, {"type": "molecule", **res.as_dict()}, "name_itself",
                                    full_name=name, evidence=evidence)

    # 4. Definitions the paper states.
    found, partial = [], []
    for definition in find_definitions(name, corpus):
        structure = resolve_structure(definition.full_name, corpus, depth + 1)
        candidate = {"full_name": definition.full_name, "shape": definition.shape,
                     "source": definition.source, "quote": definition.quote,
                     "resolved": structure is not None}
        result.candidates.append(candidate)
        if structure:
            found.append((definition, structure))
        elif definition.shorter:
            # Only the tail of the name resolves; it may be another compound.
            short_structure = resolve_structure(definition.shorter, corpus, depth + 1)
            if short_structure:
                partial.append((definition, short_structure))
    if not found and partial:
        definition, structure = partial[0]
        _apply_structure(result, structure, "definition", full_name=definition.shorter,
                         evidence={"source": definition.source, "quote": definition.quote})
        result.outcome = "needs_review"
        result.notes.append(f'only "{definition.shorter}" converts to a structure, but the paper\'s name '
                            f'is "{definition.full_name}"')
        return result
    if found:
        keys = {_structure_key(s) for _, s in found}
        definition, structure = found[0]
        _apply_structure(result, structure, "definition", full_name=definition.full_name,
                         evidence={"source": definition.source, "quote": definition.quote})
        if len(keys) > 1:
            result.outcome = "needs_review"
            result.notes.append("the paper defines this name more than one way and the definitions "
                                "resolve to different structures")
        return result

    # 5. Mixture of resolvable parts.
    if depth < MAX_DEPTH:
        structure = resolve_structure(name, corpus, depth)
        if structure and structure["type"] == "mixture":
            return _apply_structure(result, structure, "mixture_split")

    # 6. The model, for what is left.
    if llm is None or depth > 0:
        result.notes.append("no definition found in the paper" if corpus.has_text
                            else "paper text not available")
        return result
    if not corpus.has_text:
        result.notes.append("paper text not available; model not run")
        return result
    return run_agent(result, corpus, llm, max_steps=max_steps)


_TAKEN = ("outcome", "method", "smiles", "full_name", "resolver", "pubchem_cid", "kind", "components",
          "evidence", "candidates", "steps")


def _adopt(result: RepairResult, sub: RepairResult) -> RepairResult:
    """``result`` (which keeps its own name) with the outcome of ``sub``."""
    for key in _TAKEN:
        setattr(result, key, getattr(sub, key))
    result.notes.extend(sub.notes)
    return result


def _identity(sub: RepairResult) -> str:
    if sub.smiles:
        return (inchikey(sub.smiles) or sub.smiles).split("-")[0]
    return f"non_molecular:{sub.kind}"


def _repair_annotated(result: RepairResult, head: str, inner: str | None, corpus: PaperCorpus, llm,
                      *, depth: int, max_steps: int) -> RepairResult:
    """Repair "LiFSA (lithium bis(fluorosulfonyl) amide)" through its parts.

    The extraction model often writes the abbreviation with its own expansion
    in brackets. The paper still decides: each part goes through the rules
    stages, a full name the paper does not contain is not accepted on the
    extraction's word, and parts that resolve to different structures go to a
    person (the expansion may be the extraction's guess). The model runs only
    when no part resolves, once, on the part the paper mentions.
    """
    parts = [head] + ([inner] if inner else [])
    result.notes.append("repaired through its parts: " + " and ".join(f'"{p}"' for p in parts))
    found: list[tuple[str, RepairResult]] = []
    for part in parts:
        sub = repair_name(part, corpus, llm=None, depth=depth, doi=result.doi)
        if sub.outcome == "already_resolved":   # the lookup knows the bare part
            sub.outcome = "resolved"
        if (sub.outcome == "resolved" and sub.method in ("name_itself", "current_lookup")
                and classify_name(part) == FULL_NAME and not corpus.find_quote(part)):
            sub.outcome = "needs_review"
            sub.notes.append(f'"{part}" resolves, but the paper text does not contain it; '
                             "the extraction may have expanded the abbreviation itself")
        if sub.outcome in ("resolved", "non_molecular", "needs_review"):
            found.append((part, sub))

    if not found:
        if llm is None or depth > 0 or not corpus.has_text:
            result.notes.append("no part of the name resolves from the paper")
            return result
        part = next((p for p in parts if corpus.mentions(p)), head)
        sub = RepairResult(doi=result.doi, name=part)
        return _adopt(result, run_agent(sub, corpus, llm, max_steps=max_steps))

    accepted = [(p, s) for p, s in found if s.accepted]
    part, chosen = (accepted or found)[0]
    _adopt(result, chosen)
    identities = {_identity(s) for _, s in found if s.outcome != "needs_review" or s.smiles}
    if len(identities) > 1:
        result.outcome = "needs_review"
        result.notes.append("the parts of the name resolve to different structures: " + "; ".join(
            f'"{p}" -> {s.smiles or s.kind}' for p, s in found))
    return result


# ── Model loop ──────────────────────────────────────────────────────────

PROMPT = """You resolve a chemical name from a battery-electrolyte paper to the full chemical name \
the paper itself gives for it. You may only use text from the paper and its supplementary information.

Paper: {title}
DOI: {doi}
Name to resolve: "{name}"
Automatic checks already tried: {tried}

Mentions of "{name}" in the paper:
{snippets}

Reply with exactly ONE JSON object, choosing one action:
{{"action": "search", "query": "<word or phrase>"}}
    Show more passages of the paper and SI containing that text.
{{"action": "resolve", "full_name": "<full chemical name>"}}
    Test whether a full name converts to a structure (PubChem / OPSIN).
{{"action": "answer", "full_name": "<full name exactly as the paper writes it>", "quote": "<text copied verbatim from a passage above>"}}
    The quote must contain both "{name}" and the full name.
{{"action": "non_molecular", "kind": "polymer|inorganic_solid|mixture|material|generic", "quote": "<text copied verbatim>"}}
    Use when "{name}" is not one molecule: a polymer, a ceramic or other solid, a mixture or \
electrolyte formulation, a material, or a generic class ("Li salt"). The quote must contain "{name}".
{{"action": "give_up", "reason": "<why>"}}
    Use when the paper never states what "{name}" is.

Rules:
- Never supply a full name from your own knowledge. If the paper does not write it, give up.
- Copy quotes character for character from the passages shown; do not paraphrase or join passages.
- Every answer is checked automatically; a rejected answer comes back to you with the reason.
{history}
Your JSON reply:"""


def _format_snippets(hits: list[dict]) -> str:
    if not hits:
        return "(no mentions found)"
    return "\n".join(f"[{i + 1}] ({h['source']}) ...{h['text']}..." for i, h in enumerate(hits))


def _parse_action(raw: str) -> dict | None:
    from libs.llm.json_parse import parse_llm_json
    parsed = parse_llm_json(raw, default=None)
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
        parsed = parsed[0]
    return parsed if isinstance(parsed, dict) and parsed.get("action") else None


def _check_quote(quote: str, name: str, corpus: PaperCorpus) -> tuple[str | None, str | None]:
    """``(source, None)`` when the quote is genuine and names ``name``, else ``(None, reason)``."""
    if not isinstance(quote, str) or not quote.strip():
        return None, "the quote is empty"
    source = corpus.find_quote(quote)
    if source is None:
        return None, "the quote does not appear verbatim in the paper or SI"
    if not name_pattern(name).search(normalize_text(quote)):
        return None, f'the quote does not contain "{name}"'
    return source, None


def adjacent(name: str, full_name: str, quote: str, max_gap: int = 30) -> bool:
    """True when ``full_name`` and ``name`` stand within ``max_gap`` characters in ``quote``.

    A definition puts the two side by side ("diglyme (G2)", "LiFSA, hereafter
    lithium bis(fluorosulfonyl)amide"); a sentence that merely mentions both
    ("ethers based on 1-ethoxy-2-methoxyethane (EME) ... denoted as F2EME")
    does not define one by the other.
    """
    text, a, b = _squash(quote), _squash(name), _squash(full_name)
    starts_a = [m.start() for m in re.finditer(re.escape(a), text)]
    starts_b = [m.start() for m in re.finditer(re.escape(b), text)]
    for i in starts_a:
        for j in starts_b:
            gap = i - (j + len(b)) if j <= i else j - (i + len(a))
            if gap <= max_gap:
                return True
    return False


def verify_answer(action: dict, name: str, corpus: PaperCorpus) -> tuple[dict | None, str]:
    """``(structure, message)``; ``structure`` is ``None`` when rejected."""
    full_name = str(action.get("full_name") or "").strip()
    quote = str(action.get("quote") or "")
    if not full_name:
        return None, "rejected: full_name is empty"
    if full_name.lower() == name.lower() or classify_name(full_name) == ABBREVIATION and "/" not in full_name:
        return None, "rejected: the full name is itself an abbreviation; find where the paper spells it out"
    source, problem = _check_quote(quote, name, corpus)
    if problem:
        return None, f"rejected: {problem}"
    if _squash(full_name) not in _squash(quote):
        return None, "rejected: the quote does not contain the full name; the full name must come from the paper"
    if not adjacent(name, full_name, quote):
        return None, (f'rejected: in the quote, "{full_name}" is not stated as the meaning of "{name}"; '
                      'the two must stand together, as in "full name (ABBR)" or "ABBR (full name)"')
    structure = resolve_structure(full_name, corpus, 1)
    if structure is None:
        return None, (f'rejected: "{full_name}" does not convert to a structure via PubChem, OPSIN or '
                      "the local table; try the paper's exact wording or a more systematic form it uses")
    return {**structure, "source": source}, "accepted"


def verify_non_molecular(action: dict, name: str, corpus: PaperCorpus) -> tuple[dict | None, str]:
    kind = str(action.get("kind") or "").strip().lower()
    if kind not in NON_MOLECULAR_KINDS:
        return None, f"rejected: kind must be one of {', '.join(NON_MOLECULAR_KINDS)}"
    quote = str(action.get("quote") or "")
    source, problem = _check_quote(quote, name, corpus)
    if problem:
        return None, f"rejected: {problem}"
    fractional = kind == "inorganic_solid" and any(
        non_integer_formula(token) or re.search(r"[A-Z][a-z]?\d*/\d", token)
        for token in re.findall(r"[A-Z][A-Za-z0-9./()\-]+", normalize_text(quote)))
    if not (_KIND_CUES[kind].search(quote) or _KIND_CUES[kind].search(name) or fractional):
        return None, f"rejected: nothing in the quote shows that \"{name}\" is a {kind}"
    from .corpus import Passage
    for definition in find_definitions(name, PaperCorpus(doi=corpus.doi, passages=[Passage(source, quote)])):
        structure = resolve_structure(definition.full_name, None, MAX_DEPTH)
        if structure and structure["type"] == "molecule":
            return None, (f'rejected: the quote defines "{name}" as "{definition.full_name}", one molecule; '
                          "answer with that full name instead")
    return {"kind": kind, "source": source, "quote": quote}, "accepted"


def run_agent(result: RepairResult, corpus: PaperCorpus, llm, *, max_steps: int = 6) -> RepairResult:
    name = result.name
    shown = corpus.search(name, limit=8)
    tried = "; ".join(result.notes + [f"definition '{c['full_name']}' did not convert"
                                      for c in result.candidates]) or "none"
    history: list[str] = []
    for step in range(1, max_steps + 1):
        prompt = PROMPT.format(title=corpus.title or "unknown", doi=corpus.doi, name=name, tried=tried,
                               snippets=_format_snippets(shown),
                               history=("\nPrevious steps:\n" + "\n".join(history) + "\n") if history else "")
        try:
            raw = llm.predict(prompt)
        except Exception as exc:
            result.notes.append(f"model call failed: {exc}")
            break
        action = _parse_action(raw)
        record = {"step": step, "action": action or {"unparsed": str(raw)[:300]}}
        result.steps.append(record)
        if action is None:
            observation = "Your reply was not a JSON object with an \"action\" key."
        elif action["action"] == "search":
            hits = corpus.search(str(action.get("query") or ""), limit=6)
            new = [h for h in hits if h not in shown]
            shown.extend(new)
            observation = (f"{len(new)} new passage(s) added above." if new
                           else "No new passages found for that query.")
        elif action["action"] == "resolve":
            structure = resolve_structure(str(action.get("full_name") or ""), corpus, 1)
            observation = ("It converts to a structure." if structure
                           else "It does not convert to a structure.")
        elif action["action"] == "answer":
            structure, observation = verify_answer(action, name, corpus)
            if structure:
                record["verdict"] = "accepted"
                return _apply_structure(result, structure, "agent", full_name=str(action["full_name"]).strip(),
                                        evidence={"source": structure["source"], "quote": action["quote"]})
        elif action["action"] == "non_molecular":
            verdict, observation = verify_non_molecular(action, name, corpus)
            if verdict:
                record["verdict"] = "accepted"
                result.outcome, result.method, result.kind = "non_molecular", "agent", verdict["kind"]
                result.evidence = {"source": verdict["source"], "quote": verdict["quote"]}
                return result
        elif action["action"] == "give_up":
            result.notes.append(f"model gave up: {action.get('reason')}")
            record["verdict"] = "gave_up"
            return result
        else:
            observation = f"Unknown action {action['action']!r}."
        record["observation"] = observation
        history.append(f"Step {step}: {json.dumps(action, ensure_ascii=False) if action else raw[:200]}\n"
                       f"  -> {observation}")
    else:
        result.notes.append(f"model used all {max_steps} steps without a verified answer")
    return result


__all__ = ["RepairResult", "repair_name", "resolve_structure", "run_agent", "verify_answer",
           "verify_non_molecular"]
