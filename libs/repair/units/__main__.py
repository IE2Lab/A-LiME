"""Reinspect existing extraction files; dry run unless --write is supplied.

python -m libs.repair.units path/extracted_data.json --repair-units rules
python -m libs.repair.units --doi 10.1002/example --repair-units llm --write
python -m libs.repair.units path/extracted_data.json --rollback --write
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile

from libs.unit.density import DensityLookup
from libs.supplementary.manifest import locked
from .pipeline import add_arguments, apply_options, repair_extracted_units, rollback


def _atomic(path, data):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix='.unit-repair-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _bytes(value):
    return json.dumps(value, indent=2, ensure_ascii=False).encode() + b'\n'


def _source(data, output_path):
    doc = data.get('source_document') or {}
    if doc.get('path'):
        return Path(doc['path'])
    from backfill_extracted_data import find_content_file
    return find_content_file(output_path.parent, data.get('provider'))


def reprocess(paths, *, repair_mode='rules', write=False, undo=False, llm=None):
    """Stage all selected JSON/KG/observation changes before replacing files.

    Embedded SI results and their authoritative child files are processed once.
    A selected SI file with an existing parent requires selecting that parent
    instead, preventing a silently stale embedded copy.
    """
    paths = sorted({Path(p).resolve() for p in paths})
    originals, documents, parents, manifest_paths = {}, {}, {}, set()

    def load(path, embedded=None):
        if path in documents:
            return documents[path]
        if not path.is_file():
            raise ValueError(f'Extraction file missing: {path}')
        originals[path] = path.read_bytes()
        data = json.loads(originals[path])
        documents[path] = data
        for i, child in enumerate(data.get('supplementary_extraction') or []):
            if not isinstance(child, dict):
                continue
            child_dir = (child.get('source_document') or {}).get('extraction_directory')
            if not child_dir:
                raise ValueError('Embedded SI has no authoritative extraction_directory; re-extract before writing repairs')
            child_path = Path(child_dir).resolve() / 'extracted_data.json'
            if child_path == path:
                raise ValueError('Cyclic SI extraction reference')
            if child.get('doi') != data.get('doi'):
                raise ValueError('Embedded SI has a different parent DOI')
            parents[child_path] = path
            loaded = load(child_path, child)
            if loaded.get('doi') != data.get('doi'):
                raise ValueError('Authoritative SI file has a different parent DOI')
            data['supplementary_extraction'][i] = loaded
        if data.get('source_document', {}).get('kind') == 'supplementary':
            for directory in path.parents:
                manifest = directory / 'manifest.json'
                if manifest.is_file() and directory.name != 'data':
                    manifest_paths.add(manifest)
                    break
        return data

    for path in paths:
        load(path)
    # Refuse a standalone SI write if a main output embeds it. Read-only
    # reports may still inspect the selected SI by itself.
    if write:
        root = Path(__file__).resolve().parents[3]
        for path in paths:
            data = documents[path]
            if data.get('source_document', {}).get('kind') == 'supplementary' and path not in parents:
                slug = str(data.get('doi', '')).replace('/', '_')
                for parent in root.glob(f'*_LMB_image/{slug}/extracted_data.json'):
                    parent_data = json.loads(parent.read_text())
                    if any((d.get('source_document') or {}).get('extraction_directory') == str(path.parent)
                           for d in parent_data.get('supplementary_extraction') or []):
                        raise ValueError(f'Select the parent to keep embedded SI synchronized: {parent}')
    lookup = DensityLookup(online=False, write_back=False)
    reports = []
    # Children first; parent containers reference the very same dicts.
    for path in sorted(documents, key=lambda p: (p not in parents, str(p))):
        data = documents[path]
        if undo:
            changed = rollback(data, densities=lookup)
            report = {'status': 'rolled_back' if changed else 'not_needed'}
        else:
            report = repair_extracted_units(data, content_path=_source(data, path), paper_dir=path.parent,
                         repair_mode=repair_mode, llm=llm, densities=lookup, report_issues=False)
        reports.append({'path': str(path), 'unit_repair': report})
    if not write:
        return reports

    staged = {path: _bytes(data) for path, data in documents.items()}
    # Manifest output checksums must follow repaired SI JSON, while keeping
    # acquisition identity and original extraction cache configuration intact.
    import hashlib
    for path in manifest_paths:
        originals[path] = path.read_bytes()
        manifest = json.loads(originals[path])
        for asset in manifest.get('assets') or []:
            extraction = asset.get('extraction') or {}
            target = (path.parent / extraction.get('output_path', '')).resolve()
            if target in staged:
                extraction['output_sha256'] = hashlib.sha256(staged[target]).hexdigest()
        staged[path] = _bytes(manifest)
    with tempfile.TemporaryDirectory(prefix='alime-unit-repair-') as tmp:
        from libs.kg.builder import build_paper_graph
        from libs.kg.observations import write_observations
        from libs.kg.ontology import ALIME
        from rdflib import Graph, RDF
        for i, (path, data) in enumerate(documents.items()):
            directory = Path(tmp) / str(i)
            directory.mkdir()
            existing_graph = path.parent / 'knowledge_graph.ttl'
            originals[existing_graph] = existing_graph.read_bytes() if existing_graph.exists() else None
            include_points = False
            if originals[existing_graph] is not None:
                previous_graph = Graph().parse(data=originals[existing_graph], format='turtle')
                include_points = any(previous_graph.subjects(RDF.type, ALIME.DataPoint))
            graph = build_paper_graph(deepcopy(data), path.parent, include_points=include_points)
            graph.serialize(destination=str(directory / 'knowledge_graph.ttl'), format='turtle')
            write_observations(graph, directory / 'observations.jsonl')
            names = ['knowledge_graph.ttl', 'observations.jsonl']
            if (path.parent / 'knowledge_graph.jsonld').exists():
                names.append('knowledge_graph.jsonld')
                graph.serialize(destination=str(directory / names[-1]), format='json-ld', indent=2)
            for name in names:
                target = path.parent / name
                if target not in originals:
                    originals[target] = target.read_bytes() if target.exists() else None
                staged[target] = (directory / name).read_bytes()
        with ExitStack() as stack:
            for directory in sorted({p.parent for p in staged}):
                # Match the acquisition manifest lock where present.
                stack.enter_context(locked(directory / '.lock'))
            for path, before in originals.items():
                now = path.read_bytes() if path.exists() else None
                if now != before:
                    raise ValueError(f'File changed during repair; rerun: {path}')
            for path, before in originals.items():
                if before is not None:
                    backup = path.with_name(path.name + '.before-unit-repair')
                    if not backup.exists():
                        _atomic(backup, before)
            committed = []
            try:
                for path, data in staged.items():
                    _atomic(path, data)
                    committed.append(path)
            except Exception:
                for path in reversed(committed):
                    if originals[path] is None:
                        path.unlink(missing_ok=True)
                    else:
                        _atomic(path, originals[path])
                raise
    return reports


def main(argv=None):
    from dotenv import load_dotenv
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='*')
    parser.add_argument('--doi')
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--rollback', action='store_true')
    parser.add_argument('--report', type=Path)
    add_arguments(parser)
    parser.set_defaults(repair_units='rules')
    args = parser.parse_args(argv)
    apply_options(args.repair_units, args.repair_units_model, args.repair_units_max_calls)
    paths = [Path(p) for p in args.files]
    if args.doi:
        root = Path(__file__).resolve().parents[3]
        paths.extend(root.glob(f"*_LMB_image/{args.doi.replace('/', '_')}/extracted_data.json"))
    if not paths:
        parser.error('Select an existing extraction JSON file or a downloaded DOI.')
    reports = reprocess(paths, repair_mode=args.repair_units, write=args.write, undo=args.rollback)
    destination = args.report or paths[0].with_name('unit_repair_report.json')
    _atomic(destination, _bytes(reports))
    print(f"{'Updated JSON/KG with backups' if args.write else 'Dry run; extraction files unchanged'}. Report: {destination}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
