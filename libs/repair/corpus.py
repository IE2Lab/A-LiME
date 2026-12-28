"""Everything a paper says, as searchable passages: main text, captions and SI.

The repair agent may only accept a name resolution that the paper itself
supports, so every piece of text it can quote is loaded here once and every
quote it proposes is checked against this same text (``contains``).
Text is normalised (NFKC, subscripts to digits, one kind of dash and quote,
collapsed whitespace) so a quote copied from a search snippet matches.
"""

from __future__ import annotations

import html
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTES = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"'}
# Hydrate and adduct dots: papers write "Li2ZnCl4⋅9H2O" (dot operator) where
# the extracted name has "Li2ZnCl4·9H2O" (middle dot).
_DOTS = dict.fromkeys(map(ord, "⋅•∙"), "·")
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹", "01234567890123456789")


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.translate(_DASHES).translate(_QUOTES).translate(_DOTS).translate(_SUBSCRIPTS)
    # Soft hyphens and zero-width characters are invisible in the PDF but
    # split words in its text ("diphosphate \u00ad(Na4P2O7").
    text = re.sub(r"[\u00ad\u200b\u200c\u200d\ufeff]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _squash(text: str) -> str:
    """Whitespace- and hyphen-free, case-folded form for lenient quote matching.

    Hyphens go too because PDF text keeps line-break hyphens ("tetra- phenyl").
    """
    return re.sub(r"[\s\-\u00ad]+", "", normalize_text(text)).casefold()


def evidence_quotes(fact: dict) -> list[str]:
    """The quotes of a fact's ``evidence``, which is one record or a list of them."""
    evidence = fact.get("evidence") or []
    if isinstance(evidence, dict):
        evidence = [evidence]
    return [e["quote"] for e in evidence if isinstance(e, dict) and e.get("quote")]


def name_pattern(name: str) -> re.Pattern:
    """``name`` as a whole token: not glued to other letters or digits.

    A hyphen may be followed by a space, because PDF text keeps a line-break
    hyphen apart from the rest of the name ("1,3-dichloropropane (C3- 2Cl)").
    """
    body = re.escape(normalize_text(name)).replace(r"\ ", r"\s*").replace(r"\-", r"-\s?")
    return re.compile(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])")


@dataclass
class Passage:
    source: str   # "main", "captions", "si:<asset id>", "si_alias"
    text: str
    location: str | None = None
    sha256: str | None = None
    path: str | None = None


@dataclass
class PaperCorpus:
    doi: str
    paper_dir: Path | None = None
    title: str | None = None
    passages: list[Passage] = field(default_factory=list)
    alias_facts: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    # Loading ------------------------------------------------------------

    @classmethod
    def load(cls, doi: str, output_path: str | None = None, root: Path = PROJECT_ROOT) -> "PaperCorpus":
        corpus = cls(doi=doi)
        corpus.paper_dir = _paper_dir(doi, output_path, root)
        if corpus.paper_dir is None:
            corpus.notes.append("paper output directory not found")
        else:
            corpus._load_outputs()
            corpus._load_main_text(root)
            corpus._load_captions()
        corpus._load_supplementary(root)
        return corpus

    @classmethod
    def from_pipeline(cls, doi: str, output: dict, content_path=None, paper_dir=None,
                      root: Path = PROJECT_ROOT) -> "PaperCorpus":
        """The corpus of a paper being extracted right now (output not yet saved)."""
        corpus = cls(doi=doi, paper_dir=Path(paper_dir) if paper_dir else None)
        corpus._load_output_dict(output or {})
        if content_path:
            corpus._read_content(Path(content_path))
        elif corpus.paper_dir:
            corpus._load_main_text(root)
        if corpus.paper_dir:
            corpus._load_captions()
        corpus._load_supplementary(root)
        return corpus

    def _add(self, source: str, text: str, location=None, sha256=None, path=None) -> None:
        text = normalize_text(text)
        if text:
            self.passages.append(Passage(source, text, location, sha256, str(path) if path else None))

    def _load_outputs(self) -> None:
        path = self.paper_dir / "extracted_data.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self._load_output_dict(data)

    def _load_output_dict(self, data: dict) -> None:
        """Title and the SI's grounded acronym definitions from an extraction output."""
        self.title = data.get("title") or (data.get("metadata") or {}).get("title")
        context = data.get("supplementary_context") or {}
        for fact in context.get("facts") or []:
            if fact.get("kind") != "alias":
                continue
            self.alias_facts.append(fact)
            for quote in evidence_quotes(fact):
                self._add("si_alias", quote)

    def _load_main_text(self, root: Path) -> None:
        provider = self.paper_dir.parent.name.split("_LMB_")[0] or None
        try:
            from backfill_extracted_data import find_content_file
            content = find_content_file(self.paper_dir, provider, root=root)
        except Exception:
            content = None
        if content is None:
            self.notes.append("main text (XML/PDF) not on disk")
            return
        self._read_content(content)

    def _read_content(self, content: Path) -> None:
        if content.is_dir():  # Wiley/OA downloads keep the PDF in a folder
            found = sorted(content.glob("*.xml")) or sorted(content.glob("*.pdf"))
            content = found[0] if found else content
        if not content.is_file():
            self.notes.append(f"main text not found at {content}")
            return
        try:
            digest = hashlib.sha256(content.read_bytes()).hexdigest()
            if content.suffix.lower() == ".xml":
                self._add("main", _xml_text(content), 'xml', digest, content)
            elif content.suffix.lower() == '.docx':
                from libs.supplementary.documents import read_docx
                for i, block in enumerate(read_docx(content), 1):
                    self._add('main', block.get('text') or '', f'block:{i}', digest, content)
            else:
                for i, page in enumerate(_pdf_pages(content), 1):
                    self._add("main", page, f'page:{i}', digest, content)
        except Exception as exc:
            self.notes.append(f"could not read {content.name}: {exc}")

    def _load_captions(self) -> None:
        path = self.paper_dir / "captions.json"
        try:
            raw = path.read_bytes()
            captions = json.loads(raw)
        except (OSError, json.JSONDecodeError):
            return
        digest = hashlib.sha256(raw).hexdigest()
        values = captions.values() if isinstance(captions, dict) else captions
        for index, caption in enumerate(values):
            if isinstance(caption, str):
                self._add("captions", caption, f'caption:{index}', digest, path)
            elif isinstance(caption, dict):
                self._add("captions", str(caption.get("caption") or caption.get("text") or ""),
                          f'caption:{index}', digest, path)

    def _load_supplementary(self, root: Path) -> None:
        try:
            from libs.supplementary.manifest import paper_directory
        except Exception:
            return
        manifest_path = paper_directory(root / "data" / "supplementary", self.doi) / "manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for asset in manifest.get("assets") or []:
            if not asset.get("path") or asset.get("validation") not in (None, "passed"):
                continue
            path = manifest_path.parent / asset["path"]
            source = f"si:{asset.get('id')}"
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                if asset.get('sha256') and digest != asset['sha256']:
                    self.notes.append(f"SI asset {asset.get('id')} checksum changed")
                    continue
                if asset.get("format") == "docx":
                    from libs.supplementary.documents import read_docx
                    for i, block in enumerate(read_docx(path), 1):
                        self._add(source, block.get("text") or "", f'block:{i}', digest, path)
                elif asset.get("format") == "pdf":
                    for i, page in enumerate(_pdf_pages(path, limit=200), 1):
                        self._add(source, page, f'page:{i}', digest, path)
            except Exception as exc:
                self.notes.append(f"could not read SI asset {asset.get('id')}: {exc}")

    # Queries ------------------------------------------------------------

    @property
    def has_text(self) -> bool:
        return any(p.source in ("main",) or p.source.startswith("si:") for p in self.passages)

    def search(self, term: str, window: int = 260, limit: int = 8) -> list[dict]:
        """Snippets around each mention of ``term`` (whole-token match).

        Falls back to a case-insensitive substring search for multi-word
        terms, which the model uses to look for a full name.
        """
        if not term or not term.strip():
            return []
        pattern = name_pattern(term)
        if " " in term.strip() or len(term) > 12:
            pattern = re.compile(re.escape(normalize_text(term)), re.IGNORECASE)
        hits, seen = [], set()
        for passage in self.passages:
            for m in pattern.finditer(passage.text):
                start, end = max(0, m.start() - window), min(len(passage.text), m.end() + window)
                snippet = passage.text[start:end]
                key = (passage.source, start // window)
                if key in seen:
                    continue
                seen.add(key)
                hits.append({"source": passage.source, "text": snippet})
                if len(hits) >= limit:
                    return hits
        return hits

    def mentions(self, term: str) -> list[tuple[Passage, re.Match]]:
        pattern = name_pattern(term)
        return [(p, m) for p in self.passages for m in pattern.finditer(p.text)]

    def find_quote(self, quote: str) -> str | None:
        """The source of the passage containing ``quote``, or ``None``.

        Whitespace and case are ignored, so line breaks in the PDF text do not
        matter; any other difference (an invented word) does.
        """
        needle = _squash(quote)
        if len(needle) < 8:
            return None
        for passage in self.passages:
            if needle in _squash(passage.text):
                return passage.source
        return None


# ── File helpers ─────────────────────────────────────────────────────────

def doi_slug(doi: str) -> str:
    return doi.replace("/", "_")


def _paper_dir(doi: str, output_path: str | None, root: Path) -> Path | None:
    if output_path:
        path = Path(output_path)
        path = path if path.is_absolute() else root / path
        if path.parent.is_dir():
            return path.parent
    for base in sorted(root.glob("*_LMB_image")):
        candidate = base / doi_slug(doi)
        if candidate.is_dir():
            return candidate
    return None


def _xml_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    # Drop the bibliography and markup; keep body, abstract and tables.
    raw = re.sub(r"<(ce:bibliography|ref-list|back)\b.*?</\1>", " ", raw, flags=re.S)
    raw = re.sub(r"<(sub|sup|inf|ce:inf|ce:sup)\b[^>]*>(.*?)</\1>", r"\2", raw, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", raw)
    return html.unescape(text)


def _pdf_pages(path: Path, limit: int = 60) -> list[str]:
    import pymupdf
    from libs.reader.pdf_glyphs import clean_pdf_text, repair_molar_glyphs
    # The content-stream order, not ``sort=True``: sorting by position
    # interleaves the two columns of a journal page, which glues a name in
    # one column to an abbreviation in the other.
    with pymupdf.open(path) as doc:
        repair_molar_glyphs(doc)
        return [clean_pdf_text(page.get_text()) for i, page in enumerate(doc) if i < limit]


__all__ = ["Passage", "PaperCorpus", "evidence_quotes", "name_pattern", "normalize_text"]
