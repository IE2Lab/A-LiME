"""Paper-scoped electrolyte shorthand with grounded recipes and role validation.

A formulation label is not a chemical identity. Only definitions supported by
source passages can replace a recipe; conflicts are quarantined for review.
"""
from collections import defaultdict
from copy import deepcopy
import csv
import hashlib
import json
import math
import re

import unicodedata


def normalize_text(text):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', str(text or ''))
                  .translate(str.maketrans({'−':'-', '–':'-', '⁻':'-'}))).strip()

VERSION = 1
CATEGORIES = ('solvents', 'salts', 'additives', 'fillers')
FORMULATION_RULES = '''
Electrolyte shorthand such as "1 M E1" may name a complete formulation, not a
salt named E1. Resolve it only from the paper's explicit definition. Concentration
belongs to the named dissolved salt; solvent ratios belong to the solvent blend.
Do not put a sample/formulation label in salts or solvents, invent a salt from a
molarity prefix, or convert that molarity into a solvent amount. Keep undefined
recipes incomplete. Chemical identity/SMILES alone does not establish its role.
'''
# High-confidence conventional definitions; other explicit conventions use the
# grounded model scan below. No names or recipes are hardcoded to any paper.
_NAME = r'[A-Za-z][A-Za-z0-9+_.()\[\]-]*'
_DEFINITION = re.compile(
    rf'(?P<value>\d+(?:\.\d+)?)\s*M\s+(?P<salt>{_NAME})\s+in\s+'
    rf'(?:(?:pure|neat)\s+)?(?P<solvents>{_NAME}(?:\s*/\s*{_NAME})*)'
    r'(?:\s*\(\s*(?P<ratio>\d+(?:\.\d+)?(?:\s*:\s*\d+(?:\.\d+)?)+)'
    r'\s*(?:by\s+volume|v\s*/\s*v|vol(?:ume)?\s+ratio)[^)]*\))?'
    r'[^.;]{0,140}?\b(?:denoted|designated|labelled|labeled|referred\s+to)\s+as\s+'
    rf'(?P<label>(?:\d+(?:\.\d+)?\s*M\s+)?{_NAME})', re.I)
_MARKER = re.compile(r'denot|designat|label(?:led|ed)|refer(?:red)?\s+to|named|called', re.I)


def _key(text):
    return re.sub(r'\s+', '', normalize_text(str(text or ''))).casefold()


def _contains(text, term):
    # Avoid TMP matching ATMP, while accepting PDF whitespace within symbols.
    body = r'\s*'.join(re.escape(part) for part in normalize_text(term).split())
    return bool(body) and re.search(r'(?<![A-Za-z0-9])' + body + r'(?![A-Za-z0-9])', text, re.I) is not None


def _finish(context):
    # Templates join the fingerprint only when present, so contexts without
    # them keep their cached fingerprints.
    state = [VERSION, context['doi'], context['definitions']] + (
        [context['templates']] if context.get('templates') else [])
    context['fingerprint'] = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    return context


def _number_pattern(value):
    text = f'{value:g}'
    return re.escape(text) + (r'(?:\.0+)?' if '.' not in text else '0*')


def _ground(raw, passage):
    """Validate labels, ingredient identities, amounts and ratios against a quote."""
    label, quote = raw.get('label'), raw.get('quote')
    text = normalize_text(passage['text'])
    if not isinstance(label, str) or not isinstance(quote, str):
        return None
    quote = normalize_text(quote)
    if len(quote) < 20 or quote not in text or not _contains(quote, label):
        return None
    if raw.get('fillers') or (re.search(r'\b(?:wt|vol)\s*%', quote, re.I) and not raw.get('additives')):
        return None
    recipe = {cat: [] for cat in CATEGORIES}
    for cat in ('salts', 'solvents', 'additives'):
        items = raw.get(cat) or []
        if not isinstance(items, list):
            return None
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get('name'), str):
                return None
            name = item['name'].strip()
            field = 'concentration' if cat == 'salts' else 'amount'
            value, unit = item.get(field), item.get('unit')
            if (not _contains(quote, name) or isinstance(value, bool)
                    or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0):
                return None
            if cat == 'salts':
                # Bounded grammar: other reported concentration units remain
                # unresolved rather than being silently interpreted as molarity.
                if unit != 'M' or not re.search(rf'(?<![\d.]){_number_pattern(value)}\s*M\b', quote):
                    return None
            elif cat == 'solvents':
                if unit != 'v:v':
                    return None
                if len(items) == 1:
                    if value != 1:
                        return None
                else:
                    ratio = r'\s*:\s*'.join(_number_pattern(i.get('amount')) if isinstance(i.get('amount'), (int,float)) else 'INVALID' for i in items)
                    if not re.search(ratio, quote) or not re.search(r'by\s+volume|v\s*/\s*v|volume\s+ratio', quote, re.I):
                        return None
            else:
                # Do not silently drop additives; only explicit mass/volume %.
                if unit not in ('wt%', 'vol%') or not re.search(rf'{value:g}\s*{re.escape(unit)}', quote):
                    return None
            recipe[cat].append({'name': name, field: float(value), 'unit': unit})
    if not recipe['salts'] or not recipe['solvents']:
        return None
    # For mixtures the quoted ingredient order must agree with the ratio order.
    if len(recipe['solvents']) > 1:
        positions = [quote.casefold().find(i['name'].casefold()) for i in recipe['solvents']]
        if positions != sorted(set(positions)):
            return None
    return {'label': label.strip().rstrip('.,;'), 'electrolyte': recipe,
            'evidence': {k: passage.get(k) for k in ('asset_id', 'sha256', 'location')} |
                        {'passage_id': passage['id'], 'quote': quote}}


def _add_template(templates, template):
    """Add a series rule once; the same rule quoted differently is one rule."""
    rule = lambda t: (t.get('pattern'), t.get('slot_order'), t.get('components'))
    if not any(rule(t) == rule(template) for t in templates):
        templates.append(deepcopy(template))


def scan_formulations(texts, *, doi, llm=None, asset_id='main', inherited=None, supplementary=None):
    """Scan manuscript/SI passages; inherited definitions must belong to this DOI.

    Conventional "X in Y (a:b by volume), denoted as L" sentences are read
    without a model. With ``llm``, everything else goes to the recipe
    registry (``libs.recipes``) in one batched call together with the
    already gated SI excerpts in ``supplementary``, so a label in the main
    text can be composed with its recipe in an SI table.
    """
    from libs import recipes
    context = {'version': VERSION, 'doi': doi, 'definitions': [], 'diagnostics': []}
    templates = []
    for prior in inherited or []:
        if prior and _key(prior.get('doi')) == _key(doi):
            context['definitions'].extend(deepcopy(prior.get('definitions') or []))
            for template in prior.get('templates') or []:
                _add_template(templates, template)
    pending = []
    for index, value in enumerate(texts or []):
        if isinstance(value, dict):
            passage = value
        elif isinstance(value, str):
            passage = {'id': f'{asset_id}:{index}', 'asset_id': asset_id,
                       'sha256': hashlib.sha256(value.encode()).hexdigest(),
                       'location': f'paragraph{index+1}', 'text': value}
        else:
            continue
        text = normalize_text(passage.get('text', ''))
        markers = len(_MARKER.findall(text))
        found = []
        if markers and re.search(r'\b(?:electrolyte|solvent|salt|\d\s*M)\b', text, re.I):
            for match in _DEFINITION.finditer(text):
                names = re.split(r'\s*/\s*', match['solvents'])
                parts = [float(n) for n in re.split(r'\s*:\s*', match['ratio'])] if match['ratio'] else [1.0]
                if len(parts) != len(names):
                    continue
                raw = {'label': match['label'], 'quote': match[0],
                       'salts': [{'name': match['salt'], 'concentration': float(match['value']), 'unit': 'M'}],
                       'solvents': [{'name': n, 'amount': v, 'unit': 'v:v'} for n,v in zip(names,parts)]}
                grounded = _ground(raw, {**passage, 'text': text})
                if grounded:
                    found.append(grounded)
        # A passage whose every definition marker was read here needs no model.
        if not found or markers > len(found):
            pending.append(passage)
        for definition in found:
            if definition not in context['definitions']:
                context['definitions'].append(definition)
    if llm is not None:
        known = recipes.known_signals(inherited, doi)
        selected = [*recipes.excerpts(pending, asset_id=asset_id), *(supplementary or [])]
        try:
            proposed, found_templates, record = recipes.scan(selected, llm=llm, known_signals=known)
        except Exception as exc:  # never fatal: conventional definitions remain
            proposed, found_templates = [], []
            record = {'version': recipes.VERSION, 'signals': sorted(known),
                                    'status': 'failed', 'diagnostics': [{'stage': 'recipes', 'error': type(exc).__name__}]}
        context['registry'] = record
        context['diagnostics'].extend(record.get('diagnostics') or [])
        existing = {(_key(d.get('label')), recipes.canonical(d['electrolyte'])) for d in context['definitions']}
        for definition in proposed:
            names = [definition.get('label'), *(definition.get('aliases') or [])]
            if any((_key(n), recipes.canonical(definition['electrolyte'])) in existing for n in names if n):
                continue
            context['definitions'].append(definition)
        for template in found_templates:
            _add_template(templates, template)
    if templates:
        context['templates'] = templates
    return _finish(context)


def prompt_context(context):
    definitions = (context or {}).get('definitions') or []
    templates = (context or {}).get('templates') or []
    if not definitions and not templates:
        return ''
    # Labels, recipes and the primary quote only; the audit stays in the output.
    keys = ('label', 'aliases', 'electrolyte', 'basis', 'evidence')
    compact = [{k: d[k] for k in keys if d.get(k) not in (None, [])} for d in definitions]
    text = FORMULATION_RULES
    if compact:
        text += '\nGrounded paper-local formulation definitions:\n' + json.dumps(compact, ensure_ascii=False)
    if templates:
        rules = [{'pattern': t['pattern'], 'example': t.get('example'), 'components': t['components'],
                  'basis': t['basis'], 'quote': t['evidence']['quote']} for t in templates]
        text += ('\nSeries rules (a label following the pattern names its placeholders in order; '
                 'list those chemicals as the components):\n' + json.dumps(rules, ensure_ascii=False))
    return text


def _role_index(table=None):
    from libs.SMILES.registry import table_path
    from libs.SMILES.standardize import standardized_smiles
    names, structures = defaultdict(set), defaultdict(set)
    path = table if table is not None else table_path()
    try:
        with open(path, newline='', encoding='utf-8-sig') as stream:
            for row in csv.DictReader(stream):
                role = row.get('category')
                if role not in ('solvent','salt'):
                    continue
                for name in (row.get('abbr'),row.get('name')):
                    if name:
                        names[_key(name)].add(role)
                key = standardized_smiles(row.get('smiles'))
                if key:
                    structures[key].add(role)
    except FileNotFoundError:
        pass
    return names, structures


# A record label may add a qualifier to a defined label, or the definition may
# carry one the record omits: "1 M X(V/V)" and "1 M X"; "TP — Five-coordination"
# and "TP". A hyphen is not a qualifier: "TP" never matches "TPP" or "TP-2".
_QUALIFIERS = set('(—:,;[')


def _label_match(label, key):
    have = _key(label)
    if not have or not key:
        return False
    if have == key:
        return True
    short, long_ = sorted((have, key), key=len)
    return long_.startswith(short) and long_[len(short)] in _QUALIFIERS


def _name_keys(item):
    """Spellings of one ingredient: "ethylene carbonate (EC)" is also "EC"."""
    keys = set()
    for text in (item.get('name'), item.get('full_name')) if isinstance(item, dict) else ():
        if isinstance(text, str) and text.strip():
            keys.add(_key(text))
            match = re.match(r'^(.*?)\s*\(([^()]+)\)\s*$', text.strip())
            if match:
                keys |= {_key(match[1]), _key(match[2])}
    return keys - {''}


def _amount_of(item, field):
    value = item.get(field)
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _same_kind(a, b):
    from libs.unit.units import classify_unit
    left, right = classify_unit(a), classify_unit(b)
    return left is None or right is None or left.kind == right.kind


def _signature_match(electrolyte, definition):
    """The record lists exactly the defined ingredients, one amount agrees, none disagrees.

    Used when no label matches ("NaPF6-NaODFB-6TEP-3.5PhCF3" for a recipe
    defined as "NaPF6-NaODFB-TP"). Names alone never match: a paper often
    screens several ratios of the same ingredients.
    """
    mine = [(cat, i) for cat in CATEGORIES for i in electrolyte.get(cat) or [] if isinstance(i, dict) and i.get('name')]
    theirs = [(cat, i) for cat in CATEGORIES for i in definition['electrolyte'].get(cat) or [] if isinstance(i, dict)]
    if not mine or len(mine) != len(theirs):
        return False
    pairs, used = [], set()
    for cat, item in mine:
        hits = [j for j, (_, d) in enumerate(theirs) if j not in used and _name_keys(item) & _name_keys(d)]
        if len(hits) != 1 or theirs[hits[0]][0] != cat:
            return False
        used.add(hits[0])
        pairs.append((cat, item, theirs[hits[0]][1]))
    stated = {_key(x.get('name')): x.get('parts') for x in definition.get('unresolved') or []}
    close = lambda a, b: abs(a - b) <= 1e-6 * max(1.0, abs(a), abs(b))
    agreed = 0
    for cat, item, other in pairs:
        if cat == 'solvents':
            continue
        field = 'concentration' if cat == 'salts' else 'amount'
        value = _amount_of(item, field)
        if value is None:
            value = _amount_of(item, 'amount' if cat == 'salts' else 'concentration')
        if value is None:
            continue
        defined = _amount_of(other, field)
        defined = stated.get(_key(other.get('name'))) if defined is None else defined
        if defined is None or not close(value, defined) or not _same_kind(item.get('unit'), other.get('unit')):
            return False
        agreed += 1
    solvents = [(item, other) for cat, item, other in pairs if cat == 'solvents']
    numbers = [_amount_of(item, 'amount') for item, _ in solvents]
    if len(solvents) >= 2 and any(n is not None for n in numbers):
        defined = [_amount_of(other, 'amount') for _, other in solvents]
        defined = [stated.get(_key(o.get('name'))) if d is None else d for d, (_, o) in zip(defined, solvents)]
        # The paper may print one blend on two bases ("1.5:2 in mole or 1.6:8.4
        # in wt."); a record quoting either ratio is this recipe.
        ratios = [(defined, [other.get('unit') for _, other in solvents])]
        for equivalent in definition.get('equivalent_ratios') or []:
            parts = {_key(name): value for name, value in equivalent['parts'].items()}
            ratios.append(([parts.get(_key(o.get('name'))) for _, o in solvents],
                           [equivalent['unit']] * len(solvents)))
        if not any(all(n is not None for n in numbers + parts)
                   and all(close(n / sum(numbers), d / sum(parts)) for n, d in zip(numbers, parts))
                   and all(_same_kind(item.get('unit'), unit) for (item, _), unit in zip(solvents, units))
                   for parts, units in ratios):
            return False
        agreed += 1
    return agreed > 0


_LABEL_KEYS = ('label','name_cell','sample','sample_label','sample_ref','electrolyte_label','name_electrolyte')


# A numbered cell of one electrolyte: "DMEE-TME 01", "E1 #2", "E1 cell 3",
# optionally followed by what was measured ("DMEE-TME 01 (discharge capacity)",
# "DMEE-TME 01 discharge capacity"). A
# bare small number ("E1 2", "DME-TTE 50") may be a temperature, a rate or a
# concentration, so only a zero-padded number or a marked one is a replicate.
_REPLICATE = re.compile(
    r'^(?P<base>[^()\[\]]*?[A-Za-z][^()\[\]]*?)\s+'
    r'(?:#\s*(?P<hash>\d{1,3})|(?:cell|sample|battery|no\.?)\s*#?\s*(?P<word>\d{1,3})|(?P<pad>0\d{1,2}))'
    r'(?P<rest>\s*[(\[—,;].*|\s+[A-Za-z].*)?$', re.I)


def _replicate(label):
    """``(label without its cell number, number)``, or ``(None, None)``."""
    m = _REPLICATE.match(normalize_text(label))
    if not m:
        return None, None
    number = m['hash'] or m['word'] or m['pad']
    rest = (m['rest'] or '').strip()
    if rest[:1].isalpha():
        rest = f'({rest})'  # "01 discharge capacity" qualifies the cell like "01 (discharge capacity)"
    return f"{m['base'].strip()} {rest}".strip(), number


def _empty_labeled(node):
    """Records with a label and an electrolyte that lists nothing."""
    from libs.unit.annotate import AUDIT_KEYS
    if isinstance(node, dict):
        electrolyte = node.get('electrolyte')
        if (isinstance(electrolyte, dict) and not any(electrolyte.get(c) for c in CATEGORIES)
                and any(isinstance(node.get(k), str) and node[k].strip() for k in _LABEL_KEYS)):
            for category in CATEGORIES:
                electrolyte.setdefault(category, [])
            yield node
        for key, value in node.items():
            if key not in AUDIT_KEYS and key != 'electrolyte':
                yield from _empty_labeled(value)
    elif isinstance(node, list):
        for value in node:
            yield from _empty_labeled(value)


def apply_formulations(output, context=None, *, table=None, resolve=True, validate_roles=True):
    """Resolve exact labels, then quarantine category conflicts before conversion/KG.

    Original recipes and evidence are retained. Undefined labels are never given
    an invented conducting salt or a solvent quantity copied from their molarity.
    """
    from libs.unit.annotate import iter_electrolytes
    from libs.unit.molar import from_experimental
    from libs.SMILES.local_lookup import lookup_local_smiles
    from libs.SMILES.name_class import ABBREVIATION, classify_name
    from libs.SMILES.standardize import standardized_smiles
    context = context or output.get('formulation_context') or {}
    same_paper = _key(context.get('doi')) == _key(output.get('doi'))
    definitions = context.get('definitions', []) if same_paper else []
    templates = context.get('templates', []) if same_paper else []
    from libs.recipes import canonical, instantiate
    by_label = defaultdict(list)
    for definition in definitions:
        for label in [definition.get('label'), *(definition.get('aliases') or [])]:
            if label and definition not in by_label[_key(label)]:
                by_label[_key(label)].append(definition)
    names, structures = _role_index(table)
    formulation_names = {_key(re.sub(r'^\d+(?:\.\d+)?\s*M\s*', '', label)) for d in definitions
                         for label in [d.get('label'), *(d.get('aliases') or [])] if label}
    counts = defaultdict(int)
    # Walk only actual extracted records, not archived model metadata or context.
    roots = {k:output.get(k) for k in ('graph_digitization','table_extraction','text_measurements','text_extraction')}
    # A recipe can add an ingredient a record never listed (a legend naming
    # only the salts). Its identity may come from another record of this
    # paper, but only when every such record agrees on one structure.
    identities = defaultdict(dict)
    named = set()  # every ingredient name any record of this paper lists
    for schema, holder in iter_electrolytes(roots):
        if schema != 'categories':
            continue
        for item in (i for cat in CATEGORIES for i in holder['electrolyte'].get(cat) or [] if isinstance(i, dict)):
            named |= _name_keys(item)
            key = standardized_smiles(item['SMILES']) if item.get('SMILES') else None
            for name in _name_keys(item) if key else ():
                identities[name].setdefault(key, item)
    def known(name, role):
        key = _key(name)
        if key in formulation_names:
            return False
        return (key in named or role in names.get(key, ())
                or bool(lookup_local_smiles(name, doi=output.get('doi'))))

    holders = list(iter_electrolytes(roots))
    if definitions or templates:
        # A legend may print only the label ("DMEE-TME") and no ingredients;
        # its recipe can still come from the label.
        seen = {id(h) for _, h in holders}
        holders.extend(('categories', h) for h in _empty_labeled(roots) if id(h) not in seen)
    for schema, holder in holders:
        if holder.get('electrolyte_validation'):
            continue  # Retain the audit/quarantine on repeated calls.
        already_resolved = bool(holder.get('electrolyte_resolution'))
        electrolyte = holder['electrolyte'] if schema == 'categories' else from_experimental(holder)[0]
        original = deepcopy(electrolyte)
        labels = [holder.get(k) for k in _LABEL_KEYS]
        labels = [label for label in labels if isinstance(label, str) and label.strip()]
        # Exact labels first; a qualified spelling only when nothing is exact;
        # then a series rule. A numbered cell ("DMEE-TME 01") is tried as its
        # electrolyte only when its own label matches nothing.
        candidates, match, replicate = [], None, None
        stripped = [(base, number) for label in labels for base, number in [_replicate(label)] if base]
        for names_, suffix in ((labels, ''), ([b for b, _ in stripped], '_replicate')):
            if candidates or not names_:
                break
            candidates = [d for label in names_ for d in by_label.get(_key(label), [])]
            match = 'label' + suffix
            if not candidates:
                candidates = [d for label in names_ for key, group in by_label.items()
                              if _label_match(label, key) for d in group]
            if not candidates and templates:
                # A series rule fills a label's placeholders in order. An open
                # placeholder takes only a chemical this paper names: listed as an
                # ingredient by one of its records, or a known chemical of that role.
                match = 'template' + suffix
                candidates = [d for label in names_ for t in templates if (d := instantiate(t, label, known))]
            if candidates and suffix:
                replicate = sorted({n for _, n in stripped})
        if not candidates:
            match = 'salt_label'
            for item in electrolyte.get('salts') or []:
                if not isinstance(item,dict):
                    continue
                concentration = item.get('concentration')
                for label in [item.get('name'), f'{concentration:g} M {item.get("name")}' if isinstance(concentration,(int,float)) else None]:
                    if label:
                        candidates.extend(by_label.get(_key(label), []))
        if not candidates:
            match = 'ingredients'
            candidates = [d for d in definitions if _signature_match(electrolyte, d)]
        if not resolve or already_resolved:
            candidates = []
        recipes = {canonical(d['electrolyte']) for d in candidates}
        issues = []
        if len(recipes) == 1:
            chosen = candidates[0]
            allowed = set().union(*(_name_keys(i) for cat in CATEGORIES for i in chosen['electrolyte'].get(cat) or []))
            extras = [i.get('name') for cat in CATEGORIES for i in electrolyte.get(cat) or []
                      if isinstance(i,dict) and not _name_keys(i) & (allowed | formulation_names)]
            if extras:
                issues.append({'issue':'Existing ingredients conflict with the labeled recipe', 'names':extras})
                recipes = set()  # Retain/quarantine instead of dropping an explicit extra ingredient.
        if len(recipes) == 1:
            chosen = candidates[0]
            electrolyte = deepcopy(chosen['electrolyte'])
            # Retain compatible structure/density evidence already extracted for
            # the chemical, even if it previously sat in the wrong category.
            for cat in CATEGORIES:
                for item in electrolyte.get(cat) or []:
                    matches = [old for group in CATEGORIES for old in original.get(group) or []
                               if isinstance(old,dict) and _name_keys(old) & _name_keys(item)]
                    for field in ('SMILES','pubchem_cid','smiles_source','full_name','density',
                                  'smiles_evidence','name_evidence','structure_evidence'):
                        values = [old[field] for old in matches if old.get(field) is not None]
                        if values and len({json.dumps(v,sort_keys=True) for v in values}) == 1:
                            item[field] = deepcopy(values[0])
                    if not item.get('SMILES'):
                        donors = {}
                        for name in _name_keys(item):
                            donors.update(identities.get(name) or {})
                        if len(donors) == 1:
                            donor = next(iter(donors.values()))
                            for field in ('SMILES','pubchem_cid','smiles_source','full_name',
                                          'name_evidence','smiles_evidence','structure_evidence'):
                                if donor.get(field) is not None:
                                    item[field] = deepcopy(donor[field])
            holder['electrolyte_resolution'] = {'label':chosen['label'], 'source':'paper_formulation',
                'match':match, **({'replicate':replicate} if replicate else {}),
                'evidence':deepcopy(chosen['evidence']), 'original_electrolyte':original,
                **{k: deepcopy(chosen[k]) for k in ('basis','salt_reading','checks','unresolved','equivalent_ratios',
                                                     'alternative_readings','evidence_pieces','template')
                   if chosen.get(k)}}
            counts['resolved'] += 1
        elif len(recipes) > 1:
            issues.append({'issue':'Conflicting paper-local formulation definitions',
                           'definitions':deepcopy(candidates)})
        if validate_roles:
            for category, expected in (('salts','salt'),('solvents','solvent')):
                retained = []
                for item in electrolyte.get(category) or []:
                    if not isinstance(item,dict):
                        retained.append(item)
                        continue
                    if not item.get('SMILES'):
                        local = lookup_local_smiles(item['name'], doi=output.get('doi'))
                        if local:
                            item.update(SMILES=local, smiles_source='local')
                    unverified = (not item.get('SMILES')
                                  and not holder.get('electrolyte_resolution')
                                  and classify_name(item['name']) == ABBREVIATION)
                    if (_key(item['name']) in formulation_names and not names.get(_key(item['name']))) or unverified:
                        issues.append({'name':item['name'], 'category':category,
                            'issue':'Unresolved formulation label or unverified abbreviated chemical identity/role',
                            'original_component':deepcopy(item)})
                        counts['quarantined'] += 1
                        continue
                    key = standardized_smiles(item.get('SMILES')) if item.get('SMILES') else None
                    roles = structures.get(key) or names.get(_key(item.get('name'))) or set()
                    if roles and roles != {expected}:
                        issues.append({'name':item['name'], 'category':category,
                            'issue':f'Extracted {expected} role conflicts with lookup roles {sorted(roles)}',
                            'original_component':deepcopy(item)})
                        counts['quarantined'] += 1
                        continue
                    retained.append(item)
                electrolyte[category] = retained
        if issues and not validate_roles:
            continue
        if issues:
            holder['electrolyte_validation'] = {'status':'needs_review', 'issues':issues,
                                               'original_electrolyte':original}
            holder['molar_composition'] = {'status':'unresolved', 'electrolyte_density':None,
                'electrolyte_density_source':None, 'assumptions':[],
                'warnings':['Electrolyte composition needs review; mole fractions withheld.'],
                'unresolved':[{'name':i.get('name'), 'category':i.get('category'), 'issue':i['issue']} for i in issues]}
            for category in CATEGORIES:
                for item in electrolyte.get(category) or []:
                    if isinstance(item,dict):
                        item['mol_fraction'] = None
        if not issues and len(recipes) != 1:
            continue
        if schema == 'categories':
            holder['electrolyte'] = electrolyte
        else:
            for category, block_name, field in (('salts','Li_salt','concentration'),('solvents','solvent','amount')):
                items = list(electrolyte.get(category) or [])
                if category == 'salts':
                    items.extend({**i, 'concentration':i.get('amount')} for i in electrolyte.get('additives') or [])
                holder[block_name] = {**(holder.get(block_name) or {}), 'material':[i['name'] for i in items],
                    'concentration' if category == 'salts' else 'solvent_volume_ratio':[i.get(field) for i in items],
                    'unit':[i.get('unit') for i in items], 'SMILES':[i.get('SMILES') for i in items],
                    'density':[i.get('density') for i in items], 'mol_fraction':[None]*len(items)}
    return dict(counts)
