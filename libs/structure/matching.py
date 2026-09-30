"""Match recognized structure drawings to the chemical names they depict.

DECIMER turns a drawing into SMILES but says nothing about which compound it
is. In papers the drawing is identified by a label printed next to it (an
acronym such as "FDMB", a compound number) or only by a panel letter that the
caption resolves ("Chemical structure of (a) P4444IM14, (b) LiTFSI"). Reading
that needs the figure *and* the caption, so a vision model is shown the
figure with every usable detection boxed and numbered, plus the caption and
the names still lacking SMILES, and asked which name each box depicts.

The matching is closed-vocabulary: an answer only counts when it is one of
the names we are looking for. Each proposed pair then has to survive
deterministic checks, because a valid SMILES is not evidence that the
drawing was read correctly:

- recognition confidence (DECIMER's minimum token score) >= 0.5;
- no wildcard atoms (R-group/Markush or polymer repeat units) or radicals;
- no neutral fragment alongside another fragment (numbers and axis labels
  read as atoms; a genuine ion pair has every fragment charged);
- a net charge only when the name itself denotes an ion (a drawing of just
  the cation of an ionic liquid is not the ionic liquid);
- metals in the structure must be named (catches "0.999" read as Sb/O);
- a name written as a formula ("LiNO3") must have the structure's elements.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

MIN_RECOGNITION_CONFIDENCE = 0.5
MAX_NAMES_IN_PROMPT = 60

# Elements that routinely appear in drawn organic/electrolyte molecules without
# the name spelling them out. Anything else (a metal) must be named.
_UNNAMED_OK = {"C", "H", "N", "O", "F", "S", "P", "Cl", "Br", "I", "B", "Si", "Se"}
_ELEMENT_WORDS = {
    "Li": ("lithium",), "Na": ("sodium",), "K": ("potassium",), "Mg": ("magnesium",),
    "Ca": ("calcium",), "Zn": ("zinc",), "Al": ("aluminium", "aluminum"),
    "Cs": ("cesium", "caesium"), "Rb": ("rubidium",), "Ag": ("silver",), "Cu": ("copper",),
    "Fe": ("iron", "ferro", "ferri"), "Co": ("cobalt",), "Ni": ("nickel",),
    "Mn": ("manganese",), "Sn": ("tin", "stannous", "stannic"), "Ti": ("titanium",),
    "Ge": ("germanium",), "Sb": ("antimony",), "Bi": ("bismuth",), "Ba": ("barium",),
    "Sr": ("strontium",), "Be": ("beryllium",),
}
_ION_NAME_RE = re.compile(r"(\bcation\b|\banion\b|\bion\b|[+\-−–]\s*$|\^\s*[+\-−])", re.I)
_FORMULA_ELEMENT_RE = re.compile(r"[A-Z][a-z]?")


# ── Normalization ─────────────────────────────────────────────────────────

def normalize_name(name) -> str:
    """Compare-key for names: case, spacing, subscripts and brackets ignored."""
    if not isinstance(name, str):
        return ""
    text = unicodedata.normalize("NFKC", name).casefold()
    text = text.replace("−", "-").replace("–", "-")
    return re.sub(r"[\s\-_·•.,'’\"()\[\]{}]", "", text)


def _elements(formula: str | None) -> set[str]:
    return set(_FORMULA_ELEMENT_RE.findall(formula or ""))


# ── Recognition-side filters ──────────────────────────────────────────────

def usable_structures(report: dict, min_confidence: float = MIN_RECOGNITION_CONFIDENCE):
    """Split a mol2sm report into ``(usable, rejected)`` structure records."""
    usable, rejected = [], []
    for number, result in enumerate(report.get("results") or [], 1):
        record = {
            "number": number,
            "id": result.get("id"),
            "box": result.get("box_pixels"),
            "smiles": result.get("canonical_smiles"),
            "formula": result.get("formula"),
            "formal_charge": result.get("formal_charge"),
            "fragment_charges": result.get("fragment_charges") or [],
            "recognition_confidence": result.get("confidence"),
            "detector_confidence": result.get("detector_confidence"),
            "crop": result.get("crop"),
        }
        reason = _recognition_problem(result, min_confidence)
        if reason:
            rejected.append({**record, "reason": reason})
        else:
            usable.append(record)
    return usable, rejected


def _recognition_problem(result: dict, min_confidence: float) -> str | None:
    if not result.get("valid") or not result.get("canonical_smiles"):
        return f"no valid SMILES ({result.get('status')})"
    confidence = result.get("confidence")
    if confidence is None or confidence < min_confidence:
        return f"recognition confidence {confidence} < {min_confidence}"
    warnings = result.get("warnings") or []
    if "wildcard_or_unresolved_group" in warnings:
        return "wildcard atoms (R group, polymer repeat unit or unreadable group)"
    if "radical_atoms" in warnings:
        return "radical atoms (usually a misread bond or implicit hydrogen)"
    charges = result.get("fragment_charges") or []
    if len(charges) > 1 and any(c == 0 for c in charges):
        return "extra neutral fragment (annotation text read as atoms)"
    return None


# ── Name-side checks ──────────────────────────────────────────────────────

def _names_element(name: str, element: str) -> bool:
    if element in _FORMULA_ELEMENT_RE.findall(name):
        return True
    lowered = name.lower()
    return any(word in lowered for word in _ELEMENT_WORDS.get(element, ()))


def check_pair(name: str, structure: dict) -> str | None:
    """Why ``structure`` cannot be ``name``, or ``None`` when it is plausible."""
    charge = structure.get("formal_charge")
    if charge and not _ION_NAME_RE.search(name):
        return (f"structure has net charge {charge:+d}; the drawing is a single ion, "
                f"not the whole compound '{name}'")
    elements = _elements(structure.get("formula"))
    unnamed = sorted(e for e in elements - _UNNAMED_OK if not _names_element(name, e))
    if unnamed:
        return f"structure contains {', '.join(unnamed)}, which '{name}' does not name"
    wanted = explicit_formula_elements(name)
    if wanted and (wanted - {"H"}) != (elements - {"H"}):
        return (f"'{name}' reads as a formula with elements {sorted(wanted)}, "
                f"the structure has {sorted(elements)}")
    return None


_ALL_ELEMENTS = {
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne", "Na", "Mg", "Al", "Si", "P", "S", "Cl",
    "Ar", "K", "Ca", "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "Ga", "Ge", "As",
    "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr", "Nb", "Mo", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn",
    "Sb", "Te", "I", "Xe", "Cs", "Ba", "La", "Ce", "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au",
    "Hg", "Tl", "Pb", "Bi",
}


def explicit_formula_elements(name: str) -> set[str] | None:
    """Elements of a name written as an explicit formula ("LiNO3", "Zn(ClO4)2"), else None.

    Stricter than ``SMILES.get_smiles._formula_elements``: every letter run must
    be a real element symbol and the name must contain a digit. Acronyms parse
    as formulas by accident ("PC" = P + C, "HFE" = H + Fe, "LiFSI" = Li + F +
    S + I) and would veto correct matches; the metal check still covers them.
    """
    compact = re.sub(r"\s+", "", name or "")
    if not compact or not re.fullmatch(r"(?:[A-Z][a-z]?|\d+|[()])+", compact):
        return None
    symbols = _FORMULA_ELEMENT_RE.findall(compact)
    if not all(s in _ALL_ELEMENTS for s in symbols):
        return None
    if not re.search(r"\d", compact):
        return None
    return set(symbols)


# ── Vision-model labelling ────────────────────────────────────────────────

def draw_numbered_boxes(image_path, structures: list[dict], out_path) -> Path:
    """Copy of the figure with each structure boxed and numbered in red."""
    image = Image.open(image_path).convert("RGB")
    pen = ImageDraw.Draw(image)
    width = max(3, round(max(image.size) / 400))
    size = max(18, round(max(image.size) / 45))
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1 has no sized default font
        font = ImageFont.load_default()
    for s in structures:
        x0, y0, x1, y1 = s["box"]
        pen.rectangle((x0, y0, x1, y1), outline="#e00000", width=width)
        tag = str(s["number"])
        tx, ty = x0, max(0, y0 - size - 2 * width)
        bbox = pen.textbbox((tx, ty), tag, font=font)
        pen.rectangle((bbox[0] - 3, bbox[1] - 3, bbox[2] + 3, bbox[3] + 3), fill="#e00000")
        pen.text((tx, ty), tag, fill="white", font=font)
    out_path = Path(out_path)
    image.save(out_path)
    return out_path


LABEL_PROMPT = """\
This is a figure from a scientific paper about battery electrolytes. A \
detector found chemical structure drawings in it; each one is marked by a \
red box with a white number on a red tag.

Figure caption:
\"\"\"{caption}\"\"\"

Chemical names used in the paper that still need a structure:
{names}

For every numbered box, work out which compound the drawing depicts. Use the \
text printed at the drawing (a name, an acronym, a compound number) and the \
caption: panel letters such as "(a) LiTFSI, (b) PAN" tell you which drawing \
is which. Then, if that compound is one of the names in the list above, copy \
that name EXACTLY as written in the list.

Answer with JSON only:
{{"boxes": [{{"box": 1, "label": "text printed at the drawing, or the panel \
letter, or null", "compound": "the compound as the figure/caption names it, \
or null", "name": "one entry copied from the list, or null"}}]}}

Rules:
- "name" must be null unless the figure or caption itself identifies the \
drawing as that compound. Do not identify a structure from chemistry \
knowledge alone.
- "name" must be null when the box holds only part of the compound (only the \
cation or only the anion of a salt or ionic liquid), a polymer repeat unit, \
a generic structure with R groups, or more than one compound.
- Give one entry per numbered box.
"""


def label_structures(annotated_path, caption: str, names: list[str], vlm_model: str,
                     label: str = "") -> dict[int, dict]:
    """Ask the VLM what each numbered box depicts; ``{box number: answer}``."""
    from libs.figure.vlm_digitizer import call_vlm, encode_image_b64, normalize_vlm_model
    from libs.llm import parse_llm_json

    encoded = encode_image_b64(annotated_path, max_image_side=2000)
    if encoded is None:
        return {}
    b64, mime = encoded
    prompt = LABEL_PROMPT.format(
        caption=(caption or "(no caption available)").strip()[:3000],
        names="\n".join(f"- {n}" for n in names[:MAX_NAMES_IN_PROMPT]),
    )
    raw = call_vlm(normalize_vlm_model(vlm_model), prompt, b64, mime_type=mime,
                   label=f"{label} (structure labels)")
    parsed = parse_llm_json(raw) if raw else None
    boxes = parsed.get("boxes") if isinstance(parsed, dict) else parsed
    answers = {}
    for entry in boxes if isinstance(boxes, list) else []:
        if not isinstance(entry, dict):
            continue
        try:
            number = int(entry.get("box"))
        except (TypeError, ValueError):
            continue
        answers[number] = {k: entry.get(k) for k in ("label", "compound", "name")}
    return answers


def match_answer(answer: dict, names: list[str]) -> str | None:
    """The target name an answer refers to, trying ``name``, then ``compound``, then ``label``."""
    by_key = {}
    for name in names:
        by_key.setdefault(normalize_name(name), name)
    for field in ("name", "compound", "label"):
        key = normalize_name(answer.get(field))
        if key and key in by_key:
            return by_key[key]
    return None


def evidence_rank(answer: dict, structure: dict, name: str, caption: str = "") -> int:
    """How firmly the figure ties a drawing to ``name``.

    2 -- the text printed at the drawing is the name ("TFETHF" under it);
    1 -- the drawing carries a panel letter or compound number and the
         caption names the compound;
    0 -- nothing does: the label is empty or is only the red box tag we drew,
         so the vision model named the drawing from chemistry knowledge,
         which the prompt forbids and which is often wrong (four unlabelled
         fluoroethers are easy to shuffle).
    """
    label = answer.get("label")
    label_key = normalize_name(label) if isinstance(label, str) else ""
    if label_key in ("null", "none", str(structure.get("number"))):
        label_key = ""
    name_key = normalize_name(name)
    if not label_key or not name_key:
        return 0
    if label_key == name_key:
        return 2
    return 1 if name_key in normalize_name(caption) else 0


def assign(structures: list[dict], answers: dict[int, dict], names: list[str],
           caption: str = ""):
    """Pair structures with names. Returns ``(assignments, rejections)``.

    ``assignments`` is a list of ``{"name", **structure, "label", "compound",
    "evidence_rank"}``; ``rejections`` explains every labelled structure that
    was not used, including pairs nothing in the figure or caption supports.
    """
    assignments, rejections = [], []
    for structure in structures:
        answer = answers.get(structure["number"])
        if not answer:
            rejections.append({"number": structure["number"],
                               "reason": "vision model gave no answer for this box"})
            continue
        name = match_answer(answer, names)
        if name is None:
            rejections.append({"number": structure["number"], **answer,
                               "reason": "not identified as any unresolved name"})
            continue
        rank = evidence_rank(answer, structure, name, caption)
        if rank == 0:
            rejections.append({"number": structure["number"], "name": name, **answer,
                               "reason": "no label at the drawing or caption identifies it; "
                                         "the name was a guess"})
            continue
        problem = check_pair(name, structure)
        if problem:
            rejections.append({"number": structure["number"], "name": name, **answer,
                               "reason": problem})
            continue
        assignments.append({"name": name, **structure, "label": answer.get("label"),
                            "compound": answer.get("compound"), "evidence_rank": rank})
    return assignments, rejections


def canonical_smiles(smiles: str | None) -> str | None:
    """RDKit canonical form, so two spellings of one molecule compare equal."""
    if not smiles:
        return None
    try:
        from rdkit import Chem, RDLogger

        RDLogger.DisableLog("rdApp.*")
        mol = Chem.MolFromSmiles(smiles)
        return Chem.MolToSmiles(mol) if mol is not None else smiles
    except ImportError:
        return smiles


def resolve(candidates: dict[str, list[dict]]):
    """One structure per name, and no molecule claimed by two names.

    Each name's candidates are ranked by evidence, then recognition
    confidence. Names are settled strongest claim first; a candidate whose
    molecule another name already holds is skipped for the name's next one.
    Returns ``(chosen, conflicts)``: ``{name: candidate}`` and
    ``{name: reason}`` for names left without a structure.
    """
    def strength(a):
        return (a.get("evidence_rank", 0), a.get("recognition_confidence") or 0)

    ranked = {name: sorted(found, key=strength, reverse=True)
              for name, found in candidates.items()}
    order = sorted(ranked, key=lambda n: strength(ranked[n][0]), reverse=True)
    chosen, conflicts, owner = {}, {}, {}
    for name in order:
        for candidate in ranked[name]:
            key = canonical_smiles(candidate["smiles"])
            if key in owner:
                continue
            chosen[name] = candidate
            owner[key] = name
            break
        else:
            holders = sorted({owner[canonical_smiles(c["smiles"])] for c in ranked[name]})
            conflicts[name] = ("every structure read for it is already assigned to "
                               + ", ".join(holders))
    return chosen, conflicts
