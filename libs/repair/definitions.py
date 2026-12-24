"""Find where a paper defines an abbreviation, without a model.

Papers define abbreviations in a few fixed shapes:

* ``long form (ABBR)``: "fluoroethylene carbonate (FEC)"
* ``ABBR (long form)``: "TTE (1,1,2,2-tetrafluoroethyl 2,2,3,3-tetrafluoropropyl ether)"
* ``long form, denoted/abbreviated as/termed ABBR``

Two looser shapes count only when none of these is found:

* an entry of an abbreviation list: "PES, prop-1-ene-1,3-sulfone; DEE, 1,2-diethoxyethane;"
* a name directly followed by its abbreviation: "1,2-diethoxyethane DEE, 1,2-diethoxypropane DEP"

For the first and third shape the long form's extent is chosen with the
Schwartz–Hearst rule: the shortest run of preceding words whose characters
contain the abbreviation's letters in order, the first one starting a word.
Chemistry acronyms that do not spell out their name ("G2" for diglyme) are
not found here; the model handles those.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .corpus import PaperCorpus, evidence_quotes, name_pattern

_LEAD_WORDS = {"the", "a", "an", "of", "and", "with", "in", "using", "containing", "named", "called",
               "as", "or", "by", "from", "to", "for", "on", "is", "was", "were", "pure", "neat",
               "solvent", "salt", "additive", "diluent", "co-solvent", "cosolvent", "i.e.", "e.g."}
_ALIAS_CUE = re.compile(r"(?:(?:hereafter|hereinafter)\s+)?(?:denoted|abbreviated|referred to|termed|"
                        r"labeled|labelled|named|designated|hereafter|hereinafter)\s+(?:as\s+)?(?:the\s+)?"
                        r"(?P<conc>\d+(?:\.\d+)?\s*(?:M|mM|m|mol\s*(?:L-1|kg-1)?)\s+)?$",
                        re.IGNORECASE)
# The concentration that opens a formulation ("1 M KFSI in TMP/TFTS (3:7 by volume)").
_CONCENTRATION = re.compile(r"(?<![\w.])\d+(?:\.\d+)?\s*(?:M|mM|m|mol\s*(?:L-1|kg-1)?)(?=\s)")


_CHEMICAL = re.compile(r"(?:ate|ide|ite|ene|ane|yne|ol|one|al|ether|acid|ium|ine|yl|amide|imide|"
                       r"glyme|sulfone|nitrile|carbonate|phosphate|borate)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Definition:
    full_name: str
    quote: str
    source: str
    shape: str  # "long_paren", "name_phrase", "abbr_paren", "alias_cue", "si_alias", "abbr_list", "juxtaposed"
    # The Schwartz-Hearst minimum when ``full_name`` was extended over
    # preceding name parts ("2,2,2-trifluoroethyl ether" inside
    # "hexafluoroisopropyl 2,2,2-trifluoroethyl ether").
    shorter: str | None = None


# A word that continues a chemical name to the left: substituent prefixes,
# locants, multipliers, counter-ions.
_NAME_PART = re.compile(
    r"^(?:\d+(?:,\d+)*-|[NO],|\(|\[)|(?:fluoro|chloro|bromo|iodo|methyl|ethyl|propyl|butyl|pentyl|"
    r"hexyl|octyl|phenyl|vinyl|allyl|benzyl|iso|tert|sec-|neo|cyclo|hexa|penta|tetra|tri|bis|tris|"
    r"oxy|thio|sulfonyl|carbonyl|amino|nitro|cyano|hydro|perfluoro|lithium|sodium|potassium|zinc|"
    r"magnesium|calcium|alumin|ammonium|phosphonium|imidazolium|pyrrolidinium|piperidinium|"
    r"pyridinium|glycol|ethylene|propylene|carbonate|ether|acid|amide|imide|glyme|sulfone|sulfolane|"
    r"nitrile|lactone|furan|dioxolane|phosphate|borate|acetate)", re.IGNORECASE)


def extend_long_form(words: list[str], long_form: str) -> str:
    """Grow ``long_form`` leftwards over words that are part of the same name.

    Schwartz-Hearst picks the *shortest* span spelling the abbreviation; a
    chemical name often starts earlier, and the shorter span can be another
    valid compound. Extension stops at punctuation or a non-chemical word.
    """
    n = len(long_form.split())
    head = words[:len(words) - n] if n <= len(words) else []
    extended = long_form
    for word in reversed(head):
        # Stop at punctuation, a non-chemical word, or another parenthesised
        # abbreviation ("sodium tetraphenylborate (NaBPh4) diglyme (G2)").
        if (word.endswith((",", ";", ":", ".")) or not _NAME_PART.search(word)
                or re.fullmatch(r"[(\[].*[)\]]", word)):
            break
        extended = f"{word} {extended}".strip()
    return extended


def best_long_form(short: str, long: str) -> str | None:
    """Schwartz & Hearst (2003): the shortest suffix of ``long`` matching ``short``."""
    s, l = len(short) - 1, len(long) - 1
    while s >= 0:
        c = short[s].lower()
        if not c.isalnum():
            s -= 1
            continue
        while l >= 0 and (long[l].lower() != c or (s == 0 and l > 0 and long[l - 1].isalnum())):
            l -= 1
        if l < 0:
            return None
        l -= 1
        s -= 1
    start = long.rfind(" ", 0, l + 1) + 1
    return long[start:].strip()


def _clean(long_form: str) -> str | None:
    words = long_form.strip(" ,;:").split()
    while words and words[0].lower().strip(",;:") in _LEAD_WORDS:
        words.pop(0)
    text = " ".join(words).strip(" ,;:")
    # A long form is a name: it has a real word and is not a sentence.
    # A mixture ("LiPF6 in EC/DEC") is allowed too; resolving it decides.
    mixture = bool(re.search(r"/|:|\bin\b", text))
    if not (re.search(r"[a-z]{3,}", text) or mixture) or len(text) > 120 or text.count(" ") > 10:
        return None
    return text


def _quote(text: str, start: int, end: int) -> str:
    """The sentence-ish span around [start, end) used as evidence."""
    sentence = text.rfind(". ", 0, start)
    left = max(sentence + 2 if sentence >= 0 else 0, start - 220, 0)
    if left > 0 and text[left - 1] != " ":
        space = text.find(" ", left, start)
        left = space + 1 if space != -1 else left
    right_stop = text.find(". ", end)
    right = min(right_stop + 1 if right_stop != -1 else len(text), end + 160)
    return text[left:right].strip()


def is_chemical_name(text: str) -> bool:
    """Every word reads as part of one chemical name."""
    words = text.split()
    return bool(words) and all(_NAME_PART.search(w) or _CHEMICAL.search(w) for w in words)


# One "ABBR, long form" entry; a comma inside a name has no space after it.
_LIST_ENTRY = r"[^\s;,:]{1,20}\s*[,:=]\s+(?:[^;,]|,(?=\S)){3,120}"


def _loose_definitions(short: str, token: str, passage) -> list[Definition]:
    """Definitions in abbreviation lists, and names directly followed by their abbreviation."""
    text, found = passage.text, []
    entry = re.compile(rf"(?:^|[;:.]\s*){token}\s*[,:=]\s+(?P<long>(?:[^;,]|,(?=\S)){{3,120}}?)\s*(?=;|\.(?:\s|$)|$)")
    for m in entry.finditer(text):
        # "in FEC, dimethyl carbonate; ..." is no list: a neighbour must have the same shape.
        if not (re.match(rf";\s*{_LIST_ENTRY}\s*(?:;|\.|$)", text[m.end():m.end() + 160])
                or re.search(rf"(?:^|[;:.])\s*{_LIST_ENTRY}$", text[max(0, m.start() - 160):m.start()])):
            continue
        long = _clean(m.group("long"))
        if long and is_chemical_name(long):
            found.append(Definition(long, _quote(text, m.start("long"), m.end()), passage.source, "abbr_list"))
    for m in re.finditer(rf"\s{token}(?=\s*[,;)])", text):
        words = text[max(0, m.start() - 200):m.start()].split()[-12:]
        long = best_long_form(short, " ".join(words[-(len(short) + 2):]))
        long = _clean(long) if long else None
        if long and not re.search(r",\s|[;/]", long) and is_chemical_name(long):
            long = extend_long_form(words, long)
            pos = text.rfind(long, 0, m.start())
            found.append(Definition(long, _quote(text, pos if pos >= 0 else m.start(), m.end()),
                                    passage.source, "juxtaposed"))
    return found


def find_definitions(name: str, corpus: PaperCorpus) -> list[Definition]:
    """Every definition of ``name`` the paper states, most explicit first."""
    found: list[Definition] = []
    short = name.strip()
    if not short:
        return found
    max_words = min(len(re.sub(r"[^A-Za-z0-9]", "", short)) + 5, 2 * len(short))
    token = name_pattern(short).pattern

    paren_after = re.compile(rf"\(\s*{token}\s*[,;)]")
    paren_before = re.compile(rf"{token}\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)")
    for passage in corpus.passages:
        text = passage.text
        # long form (ABBR)
        for m in paren_after.finditer(text):
            before = text[max(0, m.start() - 400):m.start()].rstrip()
            words = before.split()[-max_words:]
            long = best_long_form(short, " ".join(words))
            long = _clean(long) if long else None
            if not long:
                # Chemistry acronyms often do not spell their name ("diethylene
                # glycol dimethyl ether (G2)"); a run of name parts directly
                # before the parenthesis is still a definition.
                phrase = _clean(extend_long_form(before.split()[-12:], ""))
                if phrase and phrase.count(" ") >= 1 or phrase and _CHEMICAL.search(phrase):
                    pos = text.rfind(phrase, 0, m.start())
                    found.append(Definition(phrase, _quote(text, pos if pos >= 0 else m.start(), m.end()),
                                            passage.source, "name_phrase"))
            if long:
                full = extend_long_form(before.split()[-12:], long)
                pos = text.rfind(full, 0, m.start())
                found.append(Definition(full, _quote(text, pos if pos >= 0 else m.start(), m.end()),
                                        passage.source, "long_paren", long if full != long else None))
        # ABBR (long form)
        for m in paren_before.finditer(text):
            inner = m.group(1).strip()
            # Cut purity/supplier notes ("..., 99%, TCI"); locant commas
            # ("1,1,2,2-") have no space after them and are kept.
            inner = re.split(r"\s*[,;]\s+(?:\d|purchased|Sigma|Aldrich|TCI|Alfa|>|≥)", inner)[0]
            long = _clean(inner)
            # "(right)", "(99.8%, battery grade)": a long form must spell the
            # abbreviation or at least read as a chemical name.
            if long and re.search(r"[a-z]{4,}", long) and (best_long_form(short, long) or _CHEMICAL.search(long)):
                found.append(Definition(long, _quote(text, m.start(), m.end()), passage.source, "abbr_paren"))
        # long form, denoted as ABBR
        for m in re.finditer(token, text):
            before = text[max(0, m.start() - 400):m.start()]
            cue = _ALIAS_CUE.search(before)
            if not cue:
                continue
            head = before[:cue.start()].rstrip(" ,(")
            if cue.group("conc"):
                # "1 M KFSI in TMP/TFTS (3:7 by volume), hereafter denoted as
                # 1 M MFS": the name is a formulation; its long form runs from
                # the formulation's own concentration, in the same sentence.
                sentence = head[head.rfind(". ") + 2:] if ". " in head else head
                starts = [c.start() for c in _CONCENTRATION.finditer(sentence)]
                long = _clean(sentence[starts[-1]:]) if starts else None
                if long:
                    pos = text.rfind(long, 0, m.start())
                    found.append(Definition(long, _quote(text, pos if pos >= 0 else m.start(), m.end()),
                                            passage.source, "alias_cue"))
                continue
            long = best_long_form(short, " ".join(head.split()[-max_words:]))
            long = _clean(long) if long else None
            if long:
                full = extend_long_form(head.split()[-12:], long)
                pos = text.rfind(full, 0, m.start())
                found.append(Definition(full, _quote(text, pos if pos >= 0 else m.start(), m.end()),
                                        passage.source, "alias_cue", long if full != long else None))

    # Aliases the SI fact scan already grounded.
    for fact in corpus.alias_facts:
        if str(fact.get("target", "")).strip().lower() != short.lower() or not fact.get("value"):
            continue
        quote = next(iter(evidence_quotes(fact)), "")
        found.append(Definition(str(fact["value"]).strip(), quote, "si_alias", "si_alias"))

    if not found:
        for passage in corpus.passages:
            found += _loose_definitions(short, token, passage)

    unique, seen = [], set()
    for d in found:
        key = d.full_name.lower()
        if key not in seen:
            seen.add(key)
            unique.append(d)
    return unique


__all__ = ["Definition", "best_long_form", "find_definitions", "is_chemical_name"]
