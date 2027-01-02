"""Register resolved solvent/salt identities after a paper has been extracted.

The CSV preserves existing rows, including aliases sharing a structure. Only
structures not already present are appended. The adjacent identities JSON
retains additional names, paper-scoped aliases and evidence, including rows
archived by older versions. No model or network is called. Run ``python -m SMILES.registry --help``
for offline registration of existing extracted_data.json files.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import csv
import fcntl
import json
import os
import re
from pathlib import Path
import shutil
import tempfile

from libs.SMILES.name_class import (ABBREVIATION, ELEMENTS, FORMULA, classify_name,
                                    composition_matches, normalize)
from libs.SMILES.paper_resolutions import normalize_doi, lookup as paper_lookup
from libs.SMILES.salt_check import not_a_salt
from libs.SMILES.salt_ions import salt_ions
from libs.SMILES.standardize import STANDARDIZATION, standardized_smiles

DEFAULT_TABLE = Path(__file__).resolve().parents[2] / 'data/solvent_salt_list.csv'
HEADERS = ['abbr', 'name', 'category', 'smiles', 'density_g_mL', 'temperature_C', 'ref_density']
# 'supplementary_name' and 'main_text_name': the full name the paper gives for a label, looked up.
TRUSTED_SOURCES = {'pubchem', 'local', 'exception', 'paper_resolution', 'repair', 'figure_structure',
                   'supplementary_name', 'main_text_name'}


def table_path():
    return Path(os.getenv('A_LIME_CHEMICAL_TABLE') or DEFAULT_TABLE)


def identities_path(table):
    return Path(table).with_suffix('.identities.json')


def name_key(name):
    return ''.join(str(name or '').lower().split())


def read_identities(table):
    path = identities_path(table)
    if not path.exists():
        return {'schema_version': 1, 'standardization': STANDARDIZATION, 'identities': {}}
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema_version') != 1 or data.get('standardization') != STANDARDIZATION:
        raise ValueError('Unsupported chemical registry schema/standardization')
    if not isinstance(data.get('identities'), dict):
        raise ValueError('Invalid chemical identity registry')
    return data


def density_alias_rows(table, rows):
    """Global aliases with their curated density fields for the density reader."""
    if not identities_path(table).exists():
        return
    structures = {standardized_smiles(r.get('smiles')): r for r in rows}
    for key, entry in read_identities(table)['identities'].items():
        if key not in structures:
            continue
        for observation in entry['observations']:
            if observation.get('global_name', True):
                if observation.get('original_row'):
                    yield observation['original_row']
                else:
                    yield {**structures[key], 'name': observation.get('name', ''),
                           'abbr': observation.get('abbr', '')}


def _blocks(output):
    """Only normalized extraction blocks; never archived raw/model metadata."""
    def walk(block, path):
        if not isinstance(block, dict):
            return
        yield block, path
        for key in ('shared', 'series', 'rows'):
            value = block.get(key)
            if isinstance(value, dict):
                yield from walk(value, f'{path}.{key}')
            elif isinstance(value, list):
                for i, item in enumerate(value):
                    yield from walk(item, f'{path}.{key}[{i}]')
    for name, figure in (output.get('graph_digitization') or {}).items():
        yield from walk(figure, f'graph_digitization.{name}')
    for i, table in enumerate(output.get('table_extraction') or []):
        yield from walk(table, f'table_extraction[{i}]')
    yield from walk(output.get('text_measurements'), 'text_measurements')


def collect_candidates(output):
    doi = normalize_doi(output.get('doi'))
    for block, path in _blocks(output):
        items = []
        for plural, category in (('solvents', 'solvent'), ('salts', 'salt')):
            for i, item in enumerate((block.get('electrolyte') or {}).get(plural) or []):
                items.append((item, category, f'{path}.electrolyte.{plural}[{i}]'))
        subject = block.get('subject') or {}
        if subject.get('type') == 'chemical_substance':
            role = str(subject.get('role') or '').strip().lower()
            category = {'solvent': 'solvent', 'diluent': 'solvent', 'salt': 'salt'}.get(role)
            if category:
                items.append((subject, category, f'{path}.subject'))
        for item, category, location in items:
            if not isinstance(item, dict) or not item.get('name'):
                continue
            candidate = deepcopy(item)
            candidate.update(category=category, doi=doi, location=location)
            # Older figure output recorded the CID but omitted smiles_source.
            if not candidate.get('smiles_source') and candidate.get('pubchem_cid'):
                candidate['smiles_source'] = 'pubchem'
            if candidate.get('smiles_source') in ('paper_resolution', 'repair'):
                stored = paper_lookup(doi, item['name']) or {}
                if stored.get('status') == 'resolved':
                    candidate.setdefault('full_name', stored.get('full_name'))
                    candidate.setdefault('smiles_evidence', stored.get('evidence'))
            yield candidate


def _formula_label(label, key):
    """True when ``label`` is a formula with exactly the composition of the structure."""
    if classify_name(label) != FORMULA:
        return False
    from rdkit import Chem
    from rdkit.Chem.rdMolDescriptors import CalcMolFormula
    # Drop the net charge RDKit appends; composition is all that is compared.
    formula = re.sub(r'[+-]\d*$', '', CalcMolFormula(Chem.MolFromSmiles(key)))
    return composition_matches(label, formula)


def _abbreviates(label, full_name):
    """True when ``label`` is an acronym of ``full_name`` (NMF, N-methyl formamide).

    Its characters must occur in order in the name, the first one starting a
    word. A sample code ("S1", "C1-2Cl"), a single letter ("U" for urea) and an
    element symbol are the paper's own shorthand and stay scoped to its DOI.
    """
    if label in ELEMENTS or re.search(r'\s', label):
        return False
    wanted = re.sub(r'[^a-z0-9]', '', label.lower())
    if len(wanted) < 2:
        return False
    name = str(full_name or '').lower()
    for start in re.finditer(r'(?<![a-z0-9])[a-z0-9]', name):
        rest = iter(name[start.start():])
        if all(char in rest for char in wanted):
            return True
    return False


def _observation(candidate, key):
    name = str(candidate.get('full_name') or candidate['name']).strip()
    global_name = classify_name(name) != ABBREVIATION
    doi = normalize_doi(candidate.get('doi'))
    if not global_name and not doi:
        raise ValueError('A paper-local name needs a DOI')
    aliases = candidate.get('aliases') or []
    aliases = [aliases] if isinstance(aliases, str) else aliases
    paper_names = list(dict.fromkeys([candidate['name']] + [a for a in aliases if isinstance(a, str)]))
    observation = {'name': name, 'abbr': '', 'category': candidate['category'],
                   'global_name': global_name, 'paper_names': paper_names, 'doi': doi,
                   'source': candidate['smiles_source'], 'original_smiles': candidate['SMILES']}
    for field in ('cas', 'pubchem_cid', 'smiles_evidence', 'structure_evidence', 'location'):
        if candidate.get(field) is not None:
            observation[field] = candidate[field]
    # Abbreviations go in the abbr column (no DOI); name holds a full name when known.
    label = str(candidate['name']).strip()
    abbr = label if classify_name(label) == ABBREVIATION else ''
    csv_name = name if global_name else ''
    # A formula beside its full name is the abbr too: Mg(CF3SO3)2.
    if not abbr and normalize(label) != normalize(name) and _formula_label(label, key):
        abbr = normalize(label)
    if abbr == csv_name:
        abbr = ''
    return observation, {'abbr': abbr, 'name': csv_name, 'category': candidate['category'], 'smiles': key}


_LEGACY_SCOPED = re.compile(r'^(?P<abbr>.+?) \[10\.[^\]\s]+\]$')


def _fix_legacy_scoped_name(row):
    """Older versions wrote a paper-local label as name="ABBR [doi]"; move it to abbr."""
    match = _LEGACY_SCOPED.match(row.get('name') or '')
    if match and not row.get('abbr'):
        row['abbr'], row['name'] = match['abbr'], ''


def _names(observation):
    if observation.get('global_name', True):
        for field in ('name', 'abbr'):
            if observation.get(field):
                yield ('', name_key(observation[field]))
    doi = normalize_doi(observation.get('doi'))
    if doi:
        for name in observation.get('paper_names') or []:
            yield (doi, name_key(name))


def _add_observation(state, key, observation):
    entry = state['identities'].setdefault(key, {'observations': []})
    if observation not in entry['observations']:
        entry['observations'].append(observation)


def _append_salt_ions(smiles, rows, known, labels):
    """Append missing ions under the parent's lock, preserving claimed labels."""
    added = []
    for key, ion in salt_ions(smiles):
        if key in known:
            continue
        for field in ('abbr', 'name'):
            if name_key(ion[field]) in labels:
                ion[field] = ''
        if not (ion['abbr'] or ion['name']) and name_key(ion['smiles']) not in labels:
            ion['name'] = ion['smiles']
        labels.update(name_key(ion[f]) for f in ('abbr', 'name') if ion[f])
        known.add(key)
        rows.append(ion)
        added.append((key, ion))
    return added


def _claimed_labels(rows, state, known):
    labels = {name_key(r[field]) for r in rows for field in ('name', 'abbr') if r.get(field)}
    for key, entry in state['identities'].items():
        if key in known:
            for observation in entry['observations']:
                labels.update(label for doi, label in _names(observation) if not doi)
    return labels


def _atomic_write(path, content):
    path = Path(path)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='',
                                         dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if path.exists():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()


def update_registry(candidates, *, table=None, write=False):
    """Compare all structures under one process lock; append only new identities.

    Existing rows and their order are preserved, even when structures repeat.
    Structure matching prevents duplicate additions, including within a batch.
    Curated physical properties are never replaced by values extracted from a
    paper. A byte-for-byte CSV backup precedes changes.
    """
    from rdkit import rdBase
    table = Path(table) if table is not None else table_path()
    # Dry runs do not create directories, lock files, backups or sidecars.
    if write:
        table.parent.mkdir(parents=True, exist_ok=True)
    from contextlib import nullcontext
    lock_context = table.with_suffix('.lock').open('a') if write else nullcontext(None)
    with lock_context as lock:
        if lock is not None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        original_bytes = table.read_bytes() if table.exists() else b''
        if table.exists():
            with table.open(newline='', encoding='utf-8-sig') as stream:
                reader = csv.DictReader(stream)
                headers, original_rows = reader.fieldnames, list(reader)
            if not headers or not set(HEADERS[:4]).issubset(headers):
                raise ValueError('Chemical CSV is missing identity columns')
        else:
            headers, original_rows = HEADERS, []
        state = read_identities(table)
        before_state = deepcopy(state)
        rows, identities, names = [], {}, defaultdict(set)
        roles = defaultdict(set)
        abbreviated = set()   # structures with an abbreviation on any of their rows
        report = {'table': str(table), 'write': write, 'standardization': STANDARDIZATION,
                  'rdkit_version': rdBase.rdkitVersion, 'decisions': [], 'duplicates_removed': 0}
        for row in original_rows:
            key = standardized_smiles(row.get('smiles'))
            if not key:
                raise ValueError(f"Existing CSV has invalid SMILES for {row.get('name') or row.get('abbr')}; fix it before automatic registration")
            # Index the first row for incoming identity checks, without merging
            # or removing curated alias rows such as LiFSI and LiFSA.
            existing = deepcopy(row)
            _fix_legacy_scoped_name(existing)
            for token in (existing.get('name'), existing.get('abbr')):
                if token:
                    names[('', name_key(token))].add(key)
            if row.get('category') in ('solvent','salt'):
                roles[key].add(row['category'])
            if existing.get('abbr'):
                abbreviated.add(key)
            rows.append(existing)
            identities.setdefault(key, existing)
        for key, entry in state['identities'].items():
            if key in identities:
                for observation in entry['observations']:
                    for token in _names(observation):
                        names[token].add(key)

        prepared = []
        for candidate in candidates:
            decision = {'name': candidate.get('name'), 'doi': candidate.get('doi'),
                        'location': candidate.get('location')}
            report['decisions'].append(decision)
            if candidate.get('non_molecular') or candidate.get('category') not in ('solvent', 'salt'):
                decision.update(status='skipped', reason='Not a molecular solvent or salt')
                continue
            if candidate.get('smiles_unconfirmed'):
                decision.update(status='skipped', reason="Structure looked up by abbreviation; the paper's own name for it did not resolve")
                continue
            if candidate.get('smiles_source') not in TRUSTED_SOURCES:
                decision.update(status='skipped', reason='No supported structure-resolution provenance')
                continue
            key = standardized_smiles(candidate.get('SMILES'))
            if not key:
                decision.update(status='skipped', reason='Invalid or unsupported molecular structure')
                continue
            try:
                observation, row = _observation(candidate, key)
            except ValueError as exc:
                decision.update(status='skipped', reason=str(exc))
                continue
            prepared.append((key, observation, row, decision))
        # Detect conflicts across the whole batch before accepting either version.
        claims = deepcopy(names)
        role_claims = deepcopy(roles)
        for key, observation, row, decision in prepared:
            role_claims[key].add(observation['category'])
            for token in _names(observation):
                claims[token].add(key)
        abbr_claims = deepcopy(names)
        for key, _, row, _ in prepared:
            if row['abbr']:
                abbr_claims[('', name_key(row['abbr']))].add(key)
        # Prefer a full name when a batch also contains a paper-local alias for
        # the same new structure (e.g. a figure label and a substance table).
        prepared.sort(key=lambda item: not item[1]['global_name'])
        new_salts = []
        for key, observation, row, decision in prepared:
            if len(role_claims[key]) > 1:
                decision.update(status='conflict', reason='Solvent/salt category conflicts with lookup or batch roles')
                continue
            # Only new structures: one already in the CSV keeps its curated role.
            if observation['category'] == 'salt' and key not in identities:
                blocked = not_a_salt(key)
                if blocked:
                    decision.update(status='blocked', reason=blocked, standardized_smiles=key)
                    continue
            if any(len(claims[token]) > 1 for token in _names(observation)):
                decision.update(status='conflict', reason='Name/alias refers to different standardized structures')
                continue
            decision['standardized_smiles'] = key
            decision['status'] = 'existing' if key in identities else 'added'
            if key not in identities:
                identities[key] = {h: row.get(h, '') for h in headers}
                rows.append(identities[key])
                if observation['category'] == 'salt':
                    new_salts.append((key, observation, decision))
                if row['abbr']:
                    abbreviated.add(key)
            elif observation['global_name']:
                scoped_names = {f"{o['name']} [{o['doi']}]"
                                for o in state['identities'].get(key, {}).get('observations', [])
                                if o.get('global_name') is False}
                current = identities[key].get('name') or ''
                if not current or current in scoped_names:
                    identities[key]['name'] = observation['name']
                    # Legacy "ABBR [doi]" names: keep the abbreviation in its own column.
                    if current and not identities[key].get('abbr'):
                        identities[key]['abbr'] = current.rsplit(' [', 1)[0]
                        abbreviated.add(key)
                # A known structure still lacking an abbreviation takes the paper's,
                # unless the label is only a local code or means something else too.
                abbr = row['abbr']
                if (abbr and key not in abbreviated
                        and identities[key].get('category') == observation['category']
                        and abbr_claims[('', name_key(abbr))] == {key}
                        and (_formula_label(abbr, key) or _abbreviates(abbr, observation['name']))):
                    identities[key]['abbr'] = decision['abbr_added'] = abbr
                    abbreviated.add(key)
            _add_observation(state, key, observation)
        # Give all directly observed identities and names priority over derived
        # ones. Keep the report's candidate counts independent of ion counts.
        if new_salts:
            known = set(identities)
            labels = _claimed_labels(rows, state, known)
            for parent, observation, decision in new_salts:
                for key, ion in _append_salt_ions(observation['original_smiles'], rows, known, labels):
                    decision.setdefault('ions_added', []).append(ion)
                    _add_observation(state, key, {
                        'source': 'salt_fragment', 'parent_smiles': parent,
                        'doi': observation['doi'], 'location': observation.get('location'),
                        'category': ion['category'], 'name': ion['name'], 'abbr': ion['abbr'],
                        'original_smiles': ion['smiles'], 'global_name': True,
                    })
        state['rdkit_version'] = rdBase.rdkitVersion
        if write:
            import io
            stream = io.StringIO(newline='')
            writer = csv.DictWriter(stream, fieldnames=headers)
            writer.writeheader()
            writer.writerows(rows)
            csv_content = stream.getvalue()
            csv_changed = rows != original_rows
            if csv_changed and original_bytes:
                backup = table.with_suffix(table.suffix + '.pre-registry.bak')
                if not backup.exists():
                    backup.write_bytes(original_bytes)
            # Metadata first: readers use aliases only for identities present in
            # the CSV. An interruption cannot make an unregistered alias live.
            if state != before_state:
                _atomic_write(identities_path(table), json.dumps(state, indent=2, ensure_ascii=False) + '\n')
            if csv_changed:
                _atomic_write(table, csv_content)
        report['counts'] = dict(Counter(d['status'] for d in report['decisions']))
        return report


def register_extracted(output, *, table=None, write=None):
    if write is None:
        if os.getenv('A_LIME_UPDATE_CHEMICAL_REGISTRY', '1').lower() in ('0', 'false', 'off'):
            return {'status': 'disabled'}
        write = True
    return update_registry(collect_candidates(output), table=table, write=write)


EMPIRICAL_DENSITY_SOURCE = 'empirical:10.1021/acs.iecr.6b03809'
EMPIRICAL_DENSITY_REFERENCE = (EMPIRICAL_DENSITY_SOURCE +
    '; Mathieu-Bouteloup additive-volume increments; ie6b03809_si_002.py')


def remember_density(name, smiles, category, value, reference, *, temperature_c=None, table=None):
    """Append a missing identity or fill absent density fields under the registry lock.

    Preserve all alias rows and curated values. A PubChem result may replace an
    explicitly marked empirical estimate. No model/network calls happen here.
    """
    import io
    import math
    key = standardized_smiles(smiles)
    if not key or category not in ('solvent', 'salt') or not name or not math.isfinite(value) or value <= 0:
        return False
    if reference.startswith(EMPIRICAL_DENSITY_SOURCE) and category != 'solvent':
        return False
    table = Path(table) if table is not None else table_path()
    table.parent.mkdir(parents=True, exist_ok=True)
    with table.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        original = table.read_bytes() if table.exists() else b''
        if original:
            reader = csv.DictReader(io.StringIO(original.decode('utf-8-sig'), newline=''))
            headers, rows = reader.fieldnames, list(reader)
            if not headers or not set(HEADERS[:4]).issubset(headers):
                raise ValueError('Chemical CSV is missing identity columns')
        else:
            headers, rows = list(HEADERS), []
        matches = [row for row in rows if standardized_smiles(row.get('smiles')) == key]
        existing_roles = {r.get('category') for r in matches if r.get('category') in ('solvent','salt')}
        if existing_roles and existing_roles != {category}:
            return False
        # A matching name with a different structure must not become ambiguous.
        if any(name_key(name) in {name_key(r.get('name')), name_key(r.get('abbr'))}
               and standardized_smiles(r.get('smiles')) != key for r in rows):
            return False
        def has_density(row):
            try:
                return math.isfinite(float(row.get('density_g_mL'))) and float(row['density_g_mL']) > 0
            except (TypeError, ValueError):
                return False
        # An existing measured/curated value always wins, even on an alias row.
        if any(has_density(r) and not str(r.get('ref_density', '')).startswith(EMPIRICAL_DENSITY_SOURCE)
               for r in matches):
            return False
        measured = not reference.startswith(EMPIRICAL_DENSITY_SOURCE)
        eligible = [r for r in matches if not has_density(r) or
                    (measured and str(r.get('ref_density', '')).startswith(EMPIRICAL_DENSITY_SOURCE))]
        if matches and not eligible:
            return False
        if not matches:
            if category == 'salt' and not_a_salt(key):
                return False
            # The caller supplies a verified structure; retain its reported name.
            row = {h: '' for h in headers}
            is_abbr = classify_name(name) == ABBREVIATION
            row.update(name='' if is_abbr else name, abbr=name if is_abbr else '',
                       category=category, smiles=key)
            rows.append(row)
            eligible = [row]
            if category == 'salt':
                known = {standardized_smiles(r.get('smiles')) for r in rows}
                labels = _claimed_labels(rows, read_identities(table), known)
                _append_salt_ions(smiles, rows, known, labels)
        for field in HEADERS[4:]:
            if field not in headers:
                headers.append(field)
        # Fill the first blank row; upgrade every saved prediction when PubChem
        # supplies a measured value, without deleting or merging any aliases.
        targets = eligible if measured else eligible[:1]
        for row in targets:
            row.update(density_g_mL=format(value, '.8g'),
                       temperature_C='' if temperature_c is None else format(temperature_c, 'g'),
                       ref_density=reference)
        stream = io.StringIO(newline='')
        writer = csv.DictWriter(stream, fieldnames=headers,
                                lineterminator='\r\n' if b'\r\n' in original else '\n')
        writer.writeheader()
        writer.writerows(rows)
        if original:
            backup = table.with_suffix(table.suffix + '.pre-registry.bak')
            if not backup.exists():
                backup.write_bytes(original)
        _atomic_write(table, stream.getvalue())
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('extractions', nargs='*', type=Path, help='extracted_data.json files')
    parser.add_argument('--table', type=Path, default=None)
    parser.add_argument('--write', action='store_true', help='Apply changes (default: read-only preview)')
    args = parser.parse_args()
    candidates = []
    for path in args.extractions:
        data = json.loads(path.read_text())
        for candidate in collect_candidates(data):
            candidate['location'] = f'{path}:{candidate["location"]}'
            candidates.append(candidate)
    print(json.dumps(update_registry(candidates, table=args.table, write=args.write), indent=2))


if __name__ == '__main__':
    main()
