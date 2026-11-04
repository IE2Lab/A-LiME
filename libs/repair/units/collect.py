"""Enumerate authoritative records once, excluding copied views and audits."""
from __future__ import annotations

from dataclasses import dataclass, field
from copy import deepcopy

from libs.unit.molar import CATEGORIES, from_experimental
from libs.unit.repair_state import AUDIT_KEYS, fingerprint, original_input
from .diagnostics import inspect_quantity


@dataclass
class Candidate:
    path: str
    item: dict
    holder: dict
    category: str | None
    scope: dict
    codes: list[str]
    group: str
    legacy: tuple | None = None
    deferred: bool = False
    input_snapshot: dict = field(init=False)

    def __post_init__(self):
        self.input_snapshot = deepcopy(original_input(self.item))
        self.scope = deepcopy(self.scope)

    @property
    def key(self):
        return fingerprint([self.path, self.scope, self.input_snapshot])

    def public(self):
        return dict(id=self.key, path=self.path, scope=self.scope, category=self.category,
                    original=self.input_snapshot, diagnostics=self.codes,
                    dependencies={'smiles': self.item.get('SMILES') or self.item.get('smiles'),
                                  'density': self.item.get('density'),
                                  'electrolyte_density': self.holder.get('electrolyte_density') or self.holder.get('density'),
                                  'conditions': self.item.get('conditions') or self.holder.get('conditions'),
                                  'quarantined': self.deferred})


def collect(output):
    candidates, seen = [], set()

    def holder(block, path, source=None):
        if not isinstance(block, dict) or id(block) in seen:
            return
        seen.add(id(block))
        scope = {'label': next((block[k] for k in ('sample_label', 'label', 'name_electrolyte', 'name_cell', 'sample', 'name')
                                if isinstance(block.get(k), str) and block[k].strip()), None),
                 'source': source or block.get('source') or {},
                 'cited_reference': block.get('cited_reference'),
                 'is_this_work': block.get('is_this_work'),
                 'document': output.get('source_document') or {'kind': output.get('provider', 'main')}}
        quarantined = (block.get('electrolyte_validation') or {}).get('status') == 'needs_review'
        if isinstance(block.get('electrolyte'), dict):
            for category in CATEGORIES:
                for i, item in enumerate(block['electrolyte'].get(category) or []):
                    if isinstance(item, dict):
                        codes = ['invalid_recipe_role'] if quarantined else inspect_quantity(item, category)
                        raw = item.get('quantity_as_extracted')
                        if (not quarantined and category == 'solvents' and len(block['electrolyte'].get(category) or []) == 1
                                and isinstance(raw, dict) and raw.get('value') is None and item.get('unit') == 'v:v'):
                            codes = []  # the existing single-solvent rule needs no ratio basis
                        candidates.append(Candidate(f'{path}/electrolyte/{category}/{i}', item, block,
                                                    category, scope, codes, path, deferred=quarantined))
        if 'Li_salt' in block:
            electrolyte, _ = from_experimental(block)
            for category, key in (('salts', 'Li_salt'), ('solvents', 'solvent')):
                for i, item in enumerate(electrolyte[category]):
                    codes = ['invalid_recipe_role'] if quarantined else inspect_quantity(item, category)
                    candidates.append(Candidate(f'{path}/{key}/{i}', item, block, category, scope,
                                                codes, path, (block[key], i), quarantined))
        for i, item in enumerate(block.get('measurements') or []):
            if isinstance(item, dict):
                measurement_scope = {**scope, 'cited_reference': item.get('cited_reference') or scope['cited_reference'],
                                     'is_this_work': item.get('is_this_work', scope['is_this_work'])}
                candidates.append(Candidate(f'{path}/measurements/{i}', item, block, None,
                                            measurement_scope, inspect_quantity(item), f'{path}/measurements/{i}'))
        # Conditions are inspected but changes to their parsed values are a
        # separate adapter: temperature/voltage parsers can already rescale.
        for key, condition in (block.get('conditions') or {}).items():
            if isinstance(condition, dict) and condition.get('value') is not None and not condition.get('unit') and key != 'C_rate':
                candidates.append(Candidate(f'{path}/conditions/{key}', condition, block, None,
                                            scope, ['condition_unit_requires_review'], path, deferred=True))

    for name, figure in (output.get('graph_digitization') or {}).items():
        if not isinstance(figure, dict):
            continue
        source = {'kind': 'figure', 'label': name}
        holder(figure, f'/graph_digitization/{name}', source)
        holder(figure.get('shared'), f'/graph_digitization/{name}/shared', source)
        for i, series in enumerate(figure.get('series') or []):
            holder(series, f'/graph_digitization/{name}/series/{i}',
                   {**source, 'panel': series.get('panel'), 'axis': series.get('y_axis', 'left')})
        for name_panel, panel in (figure.get('panels') or {}).items():
            if isinstance(panel, dict) and panel.get('y_label') and not panel.get('y_unit'):
                candidates.append(Candidate(f'/graph_digitization/{name}/panels/{name_panel}', panel,
                    figure, None, {'source': source}, ['axis_unit_requires_review'], name, deferred=True))
    sets = [(f'/table_extraction/{i}', rs) for i, rs in enumerate(output.get('table_extraction') or [])]
    sets.append(('/text_measurements', output.get('text_measurements')))
    for path, record_set in sets:
        if isinstance(record_set, dict):
            for i, row in enumerate(record_set.get('rows') or []):
                holder(row, f'{path}/rows/{i}', record_set.get('source'))

    def legacy(node, path):
        if isinstance(node, dict):
            if 'Li_salt' in node or 'electrolyte' in node:
                holder(node, path)
            for key, value in node.items():
                if key not in AUDIT_KEYS and key not in {'electrolyte', 'measurements'}:
                    legacy(value, f'{path}/{key}')
        elif isinstance(node, list):
            for i, value in enumerate(node):
                legacy(value, f'{path}/{i}')
    legacy(output.get('text_extraction'), '/text_extraction')
    labels = sorted({c.scope['label'] for c in candidates if c.scope.get('label')})
    for candidate in candidates:
        candidate.scope['other_labels'] = labels
    return candidates
