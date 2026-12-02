"""Common opt-in hook for original extraction and offline reprocessing."""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
import os
from pathlib import Path

from libs.unit.repair_state import fingerprint, effective_unit
from libs.unit.units import classify_unit, RATIO_KINDS
from . import VERSION
from .agent import Budget, run_agent
from .apply import DensitySnapshot, apply_group
from .collect import collect
from .diagnostics import REPAIRABLE
from .evidence import EvidenceCorpus
from .verify import equivalent, proposals, sentence_units, table_units

MODES = ('off', 'rules', 'llm')

# ``verify_answer`` accepts a model answer only when ``sentence_units`` binds
# the unit in the one passage the model points to, and ``proposals`` runs
# ``sentence_units`` over every passage. So when that full scan finds nothing,
# no model answer can be verified, and the call is skipped. Set this to True
# only if ``verify_answer`` starts accepting evidence the scan cannot see.
MODEL_CAN_EXCEED_SCAN = False


def mode():
    value = os.getenv('A_LIME_UNIT_REPAIR', 'off').lower().strip()
    return value if value in MODES else 'off'


def add_arguments(parser):
    group = parser.add_argument_group('Evidence-grounded unit repair')
    group.add_argument('--repair-units', choices=MODES, default=None,
                       help='Recover source units before saving; default A_LIME_UNIT_REPAIR or off.')
    group.add_argument('--repair-units-model', default=None, help='Optional text-model override for unit repair.')
    group.add_argument('--repair-units-max-calls', type=int, default=None, help='Maximum model calls per document (default 12).')


def apply_options(repair_units=None, model=None, max_calls=None):
    if repair_units is not None:
        if repair_units not in MODES:
            raise ValueError('invalid unit repair mode')
        os.environ['A_LIME_UNIT_REPAIR'] = repair_units
    if model:
        os.environ['A_LIME_UNIT_REPAIR_MODEL'] = model
    if max_calls is not None:
        if max_calls < 0:
            raise ValueError('unit repair max calls must be nonnegative')
        os.environ['A_LIME_UNIT_REPAIR_MAX_CALLS'] = str(max_calls)
    return mode()


def cache_config():
    """Safe settings and code/dependency hashes for extraction cache keys."""
    root = Path(__file__).resolve().parents[2]
    files = [*Path(__file__).parent.glob('*.py'), *root.joinpath('unit').glob('*.py'),
             root / 'figure/property_units.py', root / 'figure/component_names.py',
             root / 'figure/vlm_digitizer.py', root / 'llm/client.py', root / 'records/schema.py',
             root / 'records/validate.py', root / 'repair/corpus.py', root / 'table/extract.py']
    from libs.SMILES.registry import DEFAULT_TABLE
    table = Path(os.getenv('A_LIME_CHEMICAL_TABLE') or DEFAULT_TABLE)
    files.extend([table, table.with_suffix('.identities.json'), root.parent / 'data/density_cache.json'])
    return {'version': VERSION, 'mode': mode(), 'model': os.getenv('A_LIME_UNIT_REPAIR_MODEL') or os.getenv('A_LIME_LLM_MODEL'),
            'backend': os.getenv('A_LIME_LLM_BACKEND'),
            'backend_hash': fingerprint([os.getenv('A_LIME_LLM_BASE_URL'), os.getenv('A_LIME_LLM_COMMAND')]
                                        + _openrouter_settings()),
            'max_calls': os.getenv('A_LIME_UNIT_REPAIR_MAX_CALLS', '12'),
            'dependencies': fingerprint([(str(p), fingerprint(p.read_bytes().hex())) for p in sorted(files) if p.is_file()])}


def _openrouter_settings():
    """OpenRouter reasoning effort, when that backend is in use (others keep their old keys)."""
    if (os.getenv('A_LIME_LLM_BACKEND') or '').lower() != 'openrouter':
        return []
    return [os.getenv('A_LIME_OPENROUTER_REASONING', '')]


def _model():
    from libs.llm import build_text_llm
    llm = build_text_llm()
    override = os.getenv('A_LIME_UNIT_REPAIR_MODEL')
    for attr, value in [('max_tokens', 2048), ('timeout', 60), ('request_timeout', 60)]:
        if hasattr(llm, attr):
            try:
                setattr(llm, attr, value)
            except (ValueError, TypeError):
                pass
    if override:
        for attr in ('model', 'model_name'):
            if hasattr(llm, attr):
                setattr(llm, attr, override)
                break
    return llm


def _lookup_fingerprint(lookup):
    """Include injected overrides and policy, not only the default CSV path."""
    return fingerprint({k: getattr(lookup, k, None) for k in (
        'online', 'empirical', 'target_c', 'table_path', 'cache_path',
        '_overrides_by_name', '_overrides_by_key', '_cache')})


def _state(candidates):
    return fingerprint([[c.path, c.item.get('unit_repair'), c.item.get('unit_inspection'), c.item.get('mol_fraction'),
                         c.item.get('canonical_value'), c.item.get('canonical_unit'),
                         c.holder.get('molar_composition')] for c in candidates])


def rollback(output, *, densities=None):
    """Remove effective interpretations and deterministically rebuild originals."""
    from libs.figure.property_units import canonical_measurement
    from libs.records.validate import validate_measurement
    from libs.unit.annotate import annotate_molar_composition
    changed = False
    recipes = {}
    for candidate in collect(output):
        if candidate.legacy:
            block, idx = candidate.legacy
            (block.get('unit_inspections') or {}).pop(str(idx), None)
        else:
            candidate.item.pop('unit_inspection', None)
        audit = candidate.item.get('unit_repair')
        if not audit:
            continue
        changed = True
        if candidate.category:
            recipes[id(candidate.holder)] = (candidate.holder, audit.get('conversion_options') or {})
        if candidate.legacy:
            block, idx = candidate.legacy
            (block.get('unit_repairs') or {}).pop(str(idx), None)
        else:
            candidate.item.pop('unit_repair', None)
        if not candidate.category:
            item = candidate.item
            item['canonical_value'], item['canonical_unit'] = canonical_measurement(
                item.get('property_fom'), item.get('value'), item.get('unit'))
            previous = audit.get('previous_derived') or {}
            item['warnings'] = list(previous.get('warnings') or [])
            for warning in validate_measurement(item):
                if warning not in item['warnings']:
                    item['warnings'].append(warning)
    for holder, options in recipes.values():
        annotate_molar_composition({'text_extraction': [holder]}, densities=densities, **options)
    if output.get('unit_repair'):
        output.setdefault('unit_repair_history', []).append(output.pop('unit_repair'))
    return changed


def repair_extracted_units(output, *, doi=None, content_path=None, paper_dir=None,
                           repair_mode=None, corpus=None, llm=None, densities=None,
                           max_calls=None, conversion_options=None, report_issues=True):
    chosen = repair_mode or mode()
    if chosen == 'off':
        return None
    if chosen not in MODES:
        raise ValueError('invalid unit repair mode')
    doi = doi or output.get('doi')
    candidates = collect(output)
    if not candidates:
        return None
    corpus = corpus if corpus is not None else EvidenceCorpus.load(doi, output, content_path, paper_dir)
    settings = {**cache_config(), 'mode': chosen, 'options': conversion_options or {}}
    from libs.unit.annotate import default_densities
    lookup = densities if densities is not None else default_densities()
    settings['lookup_fingerprint'] = _lookup_fingerprint(lookup)
    if llm is not None:
        settings['injected_model'] = str(getattr(llm, 'model', type(llm).__name__))
    if max_calls is not None:
        settings['max_calls'] = max_calls
    run_key = fingerprint([doi, settings, corpus.fingerprint, [c.public() | {'diagnostics': []} for c in candidates]])
    previous = output.get('unit_repair') or {}
    # Do not trust cached output solely by input hash: effective patches and
    # derived summaries are covered too, catching edits to an accepted patch.
    state = _state(candidates)
    if previous.get('key') == run_key and previous.get('state_hash') == state:
        return previous
    # Historical/changed-source interpretations must be reverified, never
    # silently retained after their source or original fields change.
    if previous or any(c.item.get('unit_repair') for c in candidates):
        rollback(output, densities=lookup)
        candidates = collect(output)
    budget = Budget(max_calls if max_calls is not None else max(0, int(settings['max_calls'])))
    report = {'version': VERSION, 'mode': chosen, 'key': run_key, 'source_fingerprint': corpus.fingerprint,
              'settings': settings, 'results': [], 'source_diagnostics': corpus.notes}
    grouped, selected, records, attempts = defaultdict(list), {}, {}, {}
    for candidate in candidates:
        grouped[candidate.group].append(candidate)
        if candidate.deferred:
            report['results'].append({**candidate.public(), 'status': 'needs_review', 'reason': candidate.codes[0]})
            continue
        if candidate.codes and not REPAIRABLE.intersection(candidate.codes):
            report['results'].append({**candidate.public(), 'status': 'unsupported'})
            continue
        initial = table_units(candidate, corpus.tables)
        for passage in corpus.initial(candidate)[:8]:
            initial.extend(sentence_units(candidate, passage))
        # An explicit source disagreement is actionable even if conversion
        # previously succeeded, without sending every valid unit to a model.
        if not candidate.codes:
            initial = [p for p in initial if not equivalent(p['unit'], effective_unit(candidate.item), candidate)]
            if not initial:
                continue
            candidate.codes.append('source_unit_conflict')
        record = {**candidate.public(), 'status': 'unresolved'}
        report['results'].append(record)
        records[candidate.key] = record
        if not initial:
            # Beyond the label-matched excerpts: every passage, deterministically.
            initial = proposals(candidate, corpus)
        proposal = initial[0] if initial else None
        job_key = fingerprint([candidate.category, candidate.scope, candidate.input_snapshot])
        if proposal is None and job_key in attempts:
            proposal, steps, error = deepcopy(attempts[job_key])
            record.update(steps=steps, reason=error, reused_attempt=True)
        elif proposal is None and chosen == 'llm' and not MODEL_CAN_EXCEED_SCAN:
            record['reason'] = 'no_verifiable_source_sentence'
        elif proposal is None and chosen == 'llm' and corpus.passages and budget.remaining and candidate.scope.get('label'):
            try:
                llm = llm if llm is not None else _model()
                proposal, steps, error = run_agent(candidate, corpus, llm, budget)
                attempts[job_key] = (proposal, steps, error)
                record.update(steps=steps, reason=error)
            except Exception as exc:
                record.update(status='failed', reason=f'model_unavailable:{type(exc).__name__}')
        if proposal:
            # Inspect every scoped source match for contradictions, including
            # ones outside the bounded initial/model excerpts.
            all_proposals = proposals(candidate, corpus)
            if any(not equivalent(proposal['unit'], p['unit'], candidate) for p in all_proposals):
                record.update(status='needs_review', reason='conflicting_source_units', proposals=all_proposals)
                continue
            record['proposal'] = proposal
            selected[candidate.key] = proposal
        elif record['status'] != 'failed':
            record['reason'] = record.get('reason') or (
                'missing_sample_scope' if not candidate.scope.get('label') else
                'source_unavailable' if not corpus.passages and not corpus.tables else
                'budget_exhausted' if chosen == 'llm' and not budget.remaining else 'no_verified_unit')
    snapshot = DensitySnapshot()
    for group in grouped.values():
        chosen_patches = {c.key: selected[c.key] for c in group if c.key in selected}
        if not chosen_patches:
            continue
        # A solvent ratio is a single constraint. Never apply only part of a
        # newly recovered ratio basis when a sibling remains ambiguous.
        ratio_change = any(c.category == 'solvents' and c.key in chosen_patches and
                           classify_unit(chosen_patches[c.key]['unit']).kind in RATIO_KINDS for c in group)
        if ratio_change and any(c.category == 'solvents' and c.codes and c.key not in chosen_patches for c in group):
            accepted, outcome = False, 'incomplete_ratio_repair'
        elif not corpus.unchanged():
            accepted, outcome = False, 'source_changed_during_repair'
        else:
            try:
                if group[0].category:
                    snapshot.prepare(group, lookup)
                if corpus.unchanged():
                    accepted, outcome = apply_group(group, chosen_patches, snapshot, corpus.fingerprint, conversion_options)
                else:
                    accepted, outcome = False, 'source_changed_during_repair'
            except Exception as exc:
                accepted, outcome = False, f'verification_failed:{type(exc).__name__}'
        for key in chosen_patches:
            records[key].update(status='repaired' if accepted else 'needs_review', conversion_status=outcome)
    report['counts'] = dict(Counter(r['status'] for r in report['results']))
    by_path = {r['path']: r for r in report['results']}
    for candidate in collect(output):
        result = by_path.get(candidate.path)
        if result and not candidate.deferred:
            inspection = {k: deepcopy(result[k]) for k in ('status', 'diagnostics', 'reason', 'conversion_status') if k in result}
            inspection['candidate_id'] = result['id']
            if candidate.legacy:
                block, idx = candidate.legacy
                block.setdefault('unit_inspections', {})[str(idx)] = inspection
            else:
                candidate.item['unit_inspection'] = inspection
    report['status'] = 'not_needed' if not report['results'] else 'complete'
    report['model_calls'] = budget.calls
    report['density_snapshot'] = snapshot.fingerprint
    # Lookup persistence can change dependency files during preparation.
    report['settings'] = {**report['settings'], 'dependencies': cache_config()['dependencies']}
    report['settings']['lookup_fingerprint'] = _lookup_fingerprint(lookup)
    report['key'] = fingerprint([doi, report['settings'], corpus.fingerprint,
                                [c.public() | {'diagnostics': []} for c in collect(output)]])
    report['state_hash'] = _state(collect(output))
    output['unit_repair'] = report
    from libs.monitor import report_issue
    for result in report['results'] if report_issues else []:
        kind = 'unit_repaired' if result['status'] == 'repaired' else 'unit_repair_needs_review'
        report_issue(kind, f"Unit inspection: {result['status']} at {result['path']}", doi=doi,
                     details={'candidate_id': result['id'], 'status': result['status'],
                              'diagnostics': result['diagnostics'], 'reason': result.get('reason')})
    return report
