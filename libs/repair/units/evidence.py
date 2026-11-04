"""Source passages with stable locators. Extracted model claims are not sources."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import hashlib

from libs.repair.corpus import PaperCorpus, normalize_text, name_pattern
from libs.unit.repair_state import fingerprint


@dataclass
class EvidenceCorpus:
    passages: list[dict] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)

    @property
    def fingerprint(self):
        return fingerprint([self.passages, self.tables, self.files])

    def unchanged(self):
        try:
            return all(hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest
                       for path, digest in self.files.items())
        except OSError:
            return False

    @classmethod
    def from_paper(cls, corpus):
        result = cls(notes=list(corpus.notes))
        for i, passage in enumerate(corpus.passages):
            # si_alias contains a previous model's evidence; primary source
            # passages must independently establish the claim.
            if passage.source == 'si_alias':
                continue
            if passage.path and passage.sha256:
                result.files[passage.path] = passage.sha256
            text = normalize_text(passage.text)
            for j, sentence in enumerate(re.split(r'(?<=[.;])\s+(?=[A-Z])', text)):
                if not sentence or len(sentence) > 4000:
                    continue
                locator = getattr(passage, 'location', None) or f'passage:{i}'
                result.passages.append({'id': f'{passage.source}:{locator}:{j}', 'source': passage.source,
                    'location': locator, 'sha256': getattr(passage, 'sha256', None) or fingerprint(text),
                    'text': sentence})
        return result

    @classmethod
    def load(cls, doi, output, content_path=None, paper_dir=None):
        document = output.get('source_document') or {}
        if content_path and document.get('sha256') and Path(content_path).is_file():
            if hashlib.sha256(Path(content_path).read_bytes()).hexdigest() != document['sha256']:
                return cls(notes=['source_document checksum mismatch; re-extract the changed document'])
        corpus = PaperCorpus.from_pipeline(doi, output, content_path=content_path, paper_dir=paper_dir)
        result = cls.from_paper(corpus)
        # Structured tables are read from their original markup, never from
        # model-supplied header text. PDF image headers stay review-only.
        table_paths = [Path(content_path)] if content_path else []
        if not table_paths and paper_dir:
            from backfill_extracted_data import find_content_file
            source = find_content_file(Path(paper_dir), output.get('provider'))
            if source:
                table_paths.append(source)
        for path in table_paths:
            if path.is_dir():
                matches = sorted(path.glob('*.xml'))
                if not matches:
                    continue
                path = matches[0]
            if path.suffix.lower() in {'.xml', '.docx'} and path.is_file():
                try:
                    from libs.table.extract import extract_tables
                    tables = extract_tables(path, output.get('provider') or 'local', Path(paper_dir or path.parent))
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    result.files[str(path)] = digest
                    for table in tables:
                        if table.rows:
                            result.tables.append({'source': 'document', 'label': table.label,
                                'number': table.number, 'rows': table.rows, 'footnotes': table.footnotes,
                                'sha256': digest, 'location': f'table:{table.number}'})
                except Exception as exc:
                    result.notes.append(f'table source unavailable: {type(exc).__name__}')
        return result

    def search(self, query, limit=12):
        if not isinstance(query, str) or not query.strip():
            return []
        pattern = name_pattern(query.strip())
        return [p for p in self.passages if pattern.search(p['text'])][:limit]

    def initial(self, candidate):
        label = candidate.scope.get('label')
        return self.search(label or candidate.item.get('name') or candidate.item.get('property_as_stated') or
                           str(candidate.item.get('property_fom', '')).replace('_', ' '))
