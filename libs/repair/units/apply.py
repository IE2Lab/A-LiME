"""Transactional derived-value updates using the existing converters."""
from __future__ import annotations

from copy import deepcopy

from libs.unit.repair_state import fingerprint, original_input


class DensitySnapshot:
    """Resolve inputs once outside trials; trial lookups are read-only/offline."""
    def __init__(self):
        self.values = {}

    @staticmethod
    def key(name, smiles, category):
        category = {'solvents': 'solvent', 'salts': 'salt'}.get(category, category)
        return name, smiles, category

    def prepare(self, candidates, lookup):
        from libs.unit.density import parse_reported_density
        for candidate in candidates:
            if candidate.category:
                item = candidate.item
                if parse_reported_density(item.get('density')) is not None:
                    continue
                key = self.key(item.get('name'), item.get('SMILES') or item.get('smiles'), candidate.category)
                if key not in self.values:
                    self.values[key] = lookup.lookup(key[0], key[1], category=key[2])

    def lookup(self, name, smiles=None, *, category=None):
        return self.values.get(self.key(name, smiles, category), (None, None))

    @property
    def fingerprint(self):
        return fingerprint(sorted((str(k), v) for k, v in self.values.items()))


def stamp(candidate, proposal, source_fingerprint):
    return {'status': 'repaired', 'input_hash': fingerprint(original_input(candidate.item)),
            'original': deepcopy(original_input(candidate.item)), 'effective_unit': proposal['unit'],
            'evidence': deepcopy(proposal['evidence']), 'source_fingerprint': source_fingerprint}


def apply_group(candidates, proposed, densities, source_fingerprint, options=None):
    """All patches for one recipe/measurement succeed or none take effect."""
    from libs.unit.annotate import annotate_molar_composition
    from libs.figure.property_units import canonical_measurement
    from libs.records.validate import validate_measurement
    options = dict(options or {})
    if not proposed:
        return False, 'no_proposal'
    if any(original_input(c.item) != c.input_snapshot for c in candidates):
        return False, 'original_input_changed'
    first = candidates[0]
    if first.category is None:
        proposal = proposed[first.key]
        trial = deepcopy(first.item)
        trial['unit'] = proposal['unit']
        value, unit = canonical_measurement(trial.get('property_fom'), trial.get('value'), trial['unit'])
        if value is None:
            return False, 'unsupported_conversion'
        trial.update(canonical_value=value, canonical_unit=unit)
        new_warnings = validate_measurement(trial)
        old_warnings = validate_measurement(first.item)
        # Do not commit derived outputs which introduce a new plausibility
        # failure. Evidence is retained in the proposal for review.
        if any(w not in old_warnings for w in new_warnings):
            return False, 'new_validation_warning'
        previous = {k: deepcopy(first.item.get(k)) for k in ('canonical_value', 'canonical_unit', 'warnings')}
        audit = stamp(first, proposal, source_fingerprint)
        audit['previous_derived'] = previous
        audit['superseded_warnings'] = [w for w in old_warnings if w not in new_warnings]
        first.item.update(unit_repair=audit, canonical_value=value, canonical_unit=unit)
        first.item['warnings'] = [w for w in first.item.get('warnings', []) if w not in old_warnings] + new_warnings
        return True, 'converted' if not new_warnings else 'converted_with_warnings'

    original_holder = first.holder
    from libs.unit.molar import DENSITY_MODELS
    previous_source = (original_holder.get('molar_composition') or {}).get('electrolyte_density_source')
    if isinstance(previous_source, str) and previous_source.split(':')[0] in DENSITY_MODELS:
        options.setdefault('density_model', previous_source.split(':')[0])
    baseline, trial = deepcopy(original_holder), deepcopy(original_holder)
    from .collect import collect
    # Use the same adapter for legacy and category-list holders.
    trial_candidates = collect({'text_extraction': [trial]})
    mapping = {(c.category, c.legacy[1] if c.legacy else int(c.path.rsplit('/', 1)[-1])): c for c in trial_candidates if c.category}
    for candidate in candidates:
        if candidate.key not in proposed:
            continue
        index = candidate.legacy[1] if candidate.legacy else int(candidate.path.rsplit('/', 1)[-1])
        copy_candidate = mapping[(candidate.category, index)]
        audit = stamp(candidate, proposed[candidate.key], source_fingerprint)
        audit['conversion_options'] = deepcopy(options)
        if copy_candidate.legacy:
            block, idx = copy_candidate.legacy
            block.setdefault('unit_repairs', {})[str(idx)] = audit
        else:
            copy_candidate.item['unit_repair'] = audit
    annotate_molar_composition({'text_extraction': [baseline]}, densities=densities, **options)
    annotate_molar_composition({'text_extraction': [trial]}, densities=densities, **options)
    status = (trial.get('molar_composition') or {}).get('status', 'unresolved')
    before = (baseline.get('molar_composition') or {}).get('status')
    if status == 'inconsistent' and before != 'inconsistent':
        return False, 'new_inconsistency'
    if before == 'ok' and status in {'partial', 'unresolved'}:
        # Source metadata is still valid, but derived completeness regressed.
        # Leave a reviewable proposal instead of replacing a complete result.
        return False, 'conversion_regressed'
    # Replace only quantity blocks and their derived summary, preserving the
    # holder's other metadata and references.
    for key in ('electrolyte', 'Li_salt', 'solvent', 'molar_composition'):
        if key in trial:
            original_holder[key] = trial[key]
    return True, status
