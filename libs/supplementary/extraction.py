"""Mine verified SI PDFs/DOCX as separate documents belonging to the parent DOI.

Callbacks keep acquisition-only imports independent of extraction models. Cached
results are keyed by input bytes and extraction settings; secrets are not saved.
"""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import zipfile

from libs.structures import FORMATS as STRUCTURES

from .manifest import checksum, combined_article_copies, locked, reusable, save
from .models import normalize_doi, now

VERSION = 5


def _index_structures(directory, manifest, asset, options):
    """Expose model IDs in the SI summary without creating measurement rows."""
    fmt = asset['format']
    from libs.structures.registry import Registry
    root = options.get('structures_root') or directory.parent.parent / 'structures'
    formats = manifest.get('policy', {}).get('formats', STRUCTURES)
    try:
        items = Registry(root).asset(directory, manifest['doi'], asset, formats=formats)
    except zipfile.BadZipFile:
        return {'status': 'unsupported_format', 'format': fmt}
    if not items:
        return {'status': 'unsupported_format', 'format': fmt}
    ids = [r['structure_id'] for r in items if 'structure_id' in r]
    errors = [r for r in items if 'error' in r]
    return {'status': 'structures_indexed' if ids else 'failed', 'format': fmt,
            'structure_ids': ids, 'diagnostics': errors}


def extract_documents(doi, summary, *, prepare_pdf, extract_pdf, options):
    """Return (extraction summary, document results), isolating file failures."""
    reports, documents = [], []
    if not summary or not summary.get('manifest_path'):
        return {'status': 'unavailable', 'assets': []}, documents
    path = Path(summary['manifest_path']).resolve()
    directory = path.parent
    config = {k: options.get(k) for k in ('sources', 'table_method', 'digitization_method', 'vlm_model', 'use_vlm_filter')}
    config['formulation_context'] = (options.get('formulation_context') or {}).get('fingerprint')
    if options.get('parent_statements'):
        # The article's composition statements change what SI records resolve to.
        config['parent_statements'] = hashlib.sha256(json.dumps(options['parent_statements']).encode()).hexdigest()
    from libs.repair.units.pipeline import cache_config, mode as unit_repair_mode
    if unit_repair_mode() != 'off':
        config['unit_repair'] = cache_config()
    config['text_backend'] = os.getenv('A_LIME_LLM_BACKEND', 'openai-compatible')
    config['text_model'] = os.getenv('A_LIME_LLM_MODEL', '')
    # Endpoint/command changes invalidate reuse, without storing their contents.
    backend_settings = [os.getenv('A_LIME_LLM_BASE_URL', ''), os.getenv('A_LIME_LLM_COMMAND', '')]
    if config['text_backend'].lower() == 'openrouter':
        backend_settings.append(os.getenv('A_LIME_OPENROUTER_REASONING', ''))
    config['backend_fingerprint'] = hashlib.sha256(json.dumps(backend_settings).encode()).hexdigest()
    with locked(directory / '.lock'):
        manifest = json.loads(path.read_text())
        if normalize_doi(manifest['doi']) != normalize_doi(doi):
            raise ValueError('Supplementary manifest has a different parent DOI')
        mined = {}
        combined = combined_article_copies([a for a in manifest['assets']
                                            if a.get('eligible') and a.get('status') == 'downloaded'])
        for asset in manifest['assets']:
            # A bundle ZIP is mined through its unpacked member assets.
            if not asset.get('eligible') or asset.get('bundle'):
                continue
            report = {'asset_id': asset['id']}
            reports.append(report)
            if asset.get('status') != 'downloaded':
                report['status'] = 'not_downloaded'
                continue
            if asset['id'] in combined:
                report['status'] = 'combined_article_copy'
                continue
            if asset.get('format') in (*STRUCTURES, 'zip'):
                try:
                    report.update(_index_structures(directory, manifest, asset, options))
                except Exception as exc:
                    report.update(status='failed', error=type(exc).__name__)
                asset['extraction'] = {**report, 'at': now()}
                continue
            # The same bytes held twice (a hand-imported file later downloaded,
            # or a mirror copy) are mined once, or every record would double.
            if asset.get('sha256') in mined:
                report.update(status='duplicate', duplicate_of=mined[asset['sha256']])
                continue
            mined.setdefault(asset.get('sha256'), asset['id'])
            workbook = asset.get('format') == 'xlsx' and asset.get('role') == 'source_data'
            if workbook and not set(options.get('sources') or ()) & {'tables', 'figures'}:
                report['status'] = 'out_of_scope'
                continue
            if asset.get('format') not in {'pdf', 'docx'} and not workbook:
                report.update(status='unsupported_format', format=asset.get('format'))
                asset['extraction'] = {**report, 'at': now()}
                continue
            previous = deepcopy(asset.get('extraction') or {})
            try:
                if asset.get('parent_doi') != manifest['doi'] or not reusable(directory, asset):
                    raise ValueError('Supplementary input failed identity or checksum validation')
                key = hashlib.sha256(json.dumps({'version': VERSION, 'sha256': asset['sha256'],
                                                'config': config, 'context': (options.get('supplementary_context') or {}).get('fingerprint')}, sort_keys=True).encode()).hexdigest()
                slot = hashlib.sha256(asset['id'].encode()).hexdigest()[:16] + '--' + key[:16]
                work = directory / 'extraction' / slot
                output = work / 'extracted_data.json'
                cached = (previous.get('key') == key and previous.get('status') in {'extracted', 'no_data_extracted', 'no_target_figures'}
                          and output.is_file() and previous.get('output_sha256') == checksum(output))
                if cached:
                    data = json.loads(output.read_text())
                    status = previous['status']
                elif workbook:
                    from libs.figure.source_workbook import workbook_document
                    work.mkdir(parents=True, exist_ok=True)
                    data = workbook_document(directory / asset['path'], doi)
                    status = 'extracted' if data['graph_digitization'] else 'no_data_extracted'
                else:
                    work.mkdir(parents=True, exist_ok=True)
                    pdf = directory / asset['path']
                    if asset['format'] == 'docx':
                        from .documents import prepare_docx
                        prepare_docx(pdf, work)
                    else:
                        prepare_pdf(pdf, work)
                    result = extract_pdf(doi, 'supplementary', str(pdf), work, build_kg=False, **options)
                    status = result['status']
                    if status not in {'extracted', 'no_data_extracted', 'no_target_figures'}:
                        raise ValueError('Supplementary extractor did not complete')
                    data = json.loads(output.read_text()) if result.get('output_path') else {
                        'doi': doi, 'provider': 'supplementary', 'sources': list(options['sources']),
                        'graph_digitization': {}, 'text_extraction': []}
                if normalize_doi(data['doi']) != normalize_doi(doi):
                    raise ValueError('Supplementary output has a different parent DOI')
                context = {'kind': 'supplementary', 'parent_doi': doi, 'asset_id': asset['id'],
                           'sha256': asset['sha256'], 'role': asset['role'], 'format': asset['format'],
                           'filename': asset.get('original_filename') or Path(asset['path']).name,
                           'path': str((directory / asset['path']).resolve()),
                           'extraction_directory': str(work.resolve()),
                           'labels': asset.get('labels', []), 'version': asset.get('version')}
                data['doi'] = doi
                data['source_document'] = context
                metadata_path = work / 'metadata.json'
                if asset['format'] == 'docx' and metadata_path.exists():
                    report['diagnostics'] = json.loads(metadata_path.read_text()).get('diagnostics', [])
                captions_path = work / 'captions.json'
                captions = json.loads(captions_path.read_text()) if captions_path.exists() else []
                by_label = {c['label'].replace(' ', ''): c for c in captions}
                # Every record set/figure is traceable even when taken out of
                # the document container. Original labels and row IDs survive.
                for label, entry in (data.get('graph_digitization') or {}).items():
                    entry['source_document'] = deepcopy(context)
                    caption = by_label.get(label, {})
                    entry['original_label'] = caption.get('original_label') or label
                    entry['page'] = caption.get('page')
                for record in [*(data.get('table_extraction') or []), data.get('text_measurements')]:
                    if isinstance(record, dict):
                        record['source_document'] = deepcopy(context)
                save(output, data)
                asset['extraction'] = {'status': status, 'at': now(), 'key': key, 'config': config,
                                       'output_path': str(output.relative_to(directory)), 'output_sha256': checksum(output)}
                report.update(status=status, reused=cached, output_path=str(output))
                documents.append(data)
            except Exception as exc:
                report.update(status='failed', error=type(exc).__name__)
                asset['extraction'] = {**report, 'at': now()}
            if previous and previous.get('key') and (previous.get('key') != asset['extraction'].get('key') or report['status'] == 'failed'):
                asset.setdefault('extraction_history', []).append(previous)
            save(path, manifest)
        save(path, manifest)
    incomplete = any(r['status'] in {'failed', 'not_downloaded', 'unsupported_format'} or r.get('diagnostics') for r in reports)
    return {'status': 'partial' if incomplete else 'complete', 'assets': reports,
            'documents': len(documents)}, documents


def attach_documents(doi, outcome, summary, documents, *, write_kg, build_kg=True, kg_points=False):
    """Replace the SI section atomically, preserving all main-document records."""
    result = dict(outcome or {})
    output_path = result.get('output_path')
    if not output_path:
        # Without a main JSON, retain per-document results in the manifest.
        # Never replace a failed/skipped main-paper outcome with SI success.
        return result
    path = Path(output_path)
    data = json.loads(path.read_text())
    if normalize_doi(data['doi']) != normalize_doi(doi):
        raise ValueError('Main extraction has a different DOI')
    data['supplementary_extraction'] = documents
    data['supplementary_summary'] = summary
    save(path, data)
    if documents and result.get('status') in {'no_data_extracted', 'no_target_figures'}:
        if any(d.get('graph_digitization') or d.get('table_extraction') or
               (d.get('text_measurements') or {}).get('rows') for d in documents):
            result['status'] = 'extracted'
    if build_kg:
        result['kg_path'], result['kg_triples'] = write_kg(data, path.parent, kg_points)
    return result
