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
from itertools import permutations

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
# "v/v", "v:v" and "vol:vol", also right after the ratio ("3:7v/v").
_V_V = r'(?<![A-Za-z])v(?:ol)?\s*[:/]\s*v(?:ol)?(?![A-Za-z])'
_DEFINITION = re.compile(
    rf'(?P<value>\d+(?:\.\d+)?)\s*M\s+(?P<salt>{_NAME})\s+in\s+'
    rf'(?:(?-i:an?|the)\s+)?(?:(?:pure|neat)\s+)?(?P<solvents>{_NAME}(?:\s*/\s*{_NAME})*)'
    r'(?:\s*\(\s*(?P<ratio>\d+(?:\.\d+)?(?:\s*:\s*\d+(?:\.\d+)?)+)'
    rf'\s*(?:by\s+volume|{_V_V}|vol(?:ume)?\s+ratio)[^)]*\))?'
    r'(?P<gap>[^.;]{0,140}?)\b(?:denoted|designated|labelled|labeled|referred\s+to)\s+as\s+'
    rf'(?P<label>(?:\d+(?:\.\d+)?\s*M\s+)?{_NAME})', re.I)
_MARKER = re.compile(r'denot|designat|label(?:led|ed)|refer(?:red)?\s+to|named|called', re.I)
# Words of the sentence, never a solvent: "in an EC-DMC mixture", "in a mixture of".
_NOT_SOLVENT = {'a', 'an', 'the', 'mixture', 'mixed', 'blend', 'binary', 'ternary', 'solvent', 'solvents'}
_BY_VOLUME = rf'by\s+volume|{_V_V}|vol(?:ume)?\.?\s+ratio|(?<=\d),?\s*vol(?:ume)?\.?\s*(?=\))'
_RATIO = r'\(\s*(?P<ratio>\d+(?:\.\d+)?(?:\s*:\s*\d+(?:\.\d+)?)+)\s*(?P<basis>[^()]*)\)'
# "1.5 M lithium bis(fluorosulfonyl)imide (LiFSI) in an acetonitrile (AN)-DCM
# mixture (1:4, vol) (denoted as FA-DCM electrolyte)"
_MIXTURE = re.compile(
    rf'(?P<value>\d+(?:\.\d+)?)\s*M\s+(?:(?P<salt>{_NAME})|[a-z][^.;:]{{3,80}}?\((?P<short>{_NAME})\))\s+in\s+'
    rf'(?:(?:an?|the)\s+)?(?P<blend>[^.;:]{{3,160}}?)\s+mixture\s*{_RATIO}\s*\(?\s*'
    rf'(?:denoted|designated|labelled|labeled|referred\s+to)\s+as\s+(?P<label>{_NAME})')
# One recipe of a list: "1.0 M LiPF6/EC-DMC (1:1, vol)", "1 M LiFSI in DME".
_LISTED = re.compile(rf'(?P<value>\d+(?:\.\d+)?)\s*M\s+(?P<salt>[A-Z][A-Za-z0-9()]*)(?:\s*/\s*|\s+in\s+)'
                     rf'(?P<blend>{_NAME}(?:\s*/\s*{_NAME})*)(?:\s*{_RATIO})?')
_LIST_VERB = re.compile(r'\s(?:were|are|refers?\s+to|represents?|denotes?|corresponds?\s+to)\s')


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
                    if not re.search(ratio, quote) or not re.search(_BY_VOLUME, quote, re.I):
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
        # Whole names: "AN" is not the "an" inside another word.
        positions = [re.search(r'(?<![A-Za-z0-9])' + r'\s*'.join(map(re.escape, i['name'].split())) + r'(?![A-Za-z0-9])',
                               quote, re.I).start() for i in recipe['solvents']]
        if positions != sorted(set(positions)):
            return None
    return {'label': label.strip().rstrip('.,;'), 'electrolyte': recipe,
            'evidence': {k: passage.get(k) for k in ('asset_id', 'sha256', 'location')} |
                        {'passage_id': passage['id'], 'quote': quote}}


def _blend(text, count):
    """The ``count`` solvents of "EC-dimethyl carbonate (DMC)", or ``None``.

    The number of ratio parts decides how a hyphenated blend splits, so
    "1,3-dioxolane (DOL)-DME" at 1:1 is two solvents, not three.
    """
    part = r'\s*(?:([A-Z][A-Za-z0-9]*)|[A-Za-z0-9][^()]*?\(([A-Za-z][A-Za-z0-9-]*)\))\s*'
    match = re.fullmatch('[-/]'.join([part] * count), text)
    return [name for name in match.groups() if name] if match else None


def _recipe(match, solvents, parts):
    return {'salts': [{'name': match['salt'] or match.groupdict().get('short'),
                       'concentration': float(match['value']), 'unit': 'M'}],
            'solvents': [{'name': n, 'amount': v, 'unit': 'v:v'} for n, v in zip(solvents, parts)]}


def _mixture_definitions(text, passage):
    """"1.5 M LiFSI in an AN-TTE mixture (1:4, vol) (denoted as FA-TTE)"."""
    found = []
    for match in _MIXTURE.finditer(text):
        parts = [float(n) for n in re.split(r'\s*:\s*', match['ratio'])]
        solvents = _blend(match['blend'], len(parts))
        if solvents:
            found.append(_ground({'label': match['label'], 'quote': match[0], **_recipe(match, solvents, parts)},
                                 {**passage, 'text': text}))
    return [d for d in found if d]


def _listed_definitions(text, passage):
    """"The BE, FA-TTE and TA-DCM electrolytes were R1, R2 and R3, respectively".

    Labels and recipes pair by position, so both lists must be read whole and
    be equally long; anything left over between them defines nothing.
    """
    found = []
    for end in re.finditer(r',?\s*respectively\b', text):
        start = max((m.end() for m in re.finditer(r'(?<=[a-z)\]])[.;]\s+(?=[A-Z])', text[:end.start()])), default=0)
        sentence = text[start:end.end()]
        # A line break inside a name: "TA- DCM", "EC- EMC-MP".
        body = re.sub(r'(?<=[A-Za-z0-9])-\s+(?=[A-Z])', '-', text[start:end.start()])
        verb = _LIST_VERB.search(body)
        if not verb:
            continue
        recipes = list(_LISTED.finditer(body, verb.end()))
        rest = _LISTED.sub(' ', body[verb.end():])
        if len(recipes) < 2 or re.sub(r'\band\b|[\s,;]', '', rest):
            continue
        head = re.sub(r'^\s*[A-Za-z]+ly,\s*', '', body[:verb.start()])
        head = re.sub(r'^\s*[Tt]he\s+|\belectrolytes?\b', ' ', head)
        labels = [label.strip() for label in re.split(r',|\band\b', head) if label.strip()]
        if (len(labels) != len(recipes) or len(set(map(_key, labels))) != len(labels)
                or not all(re.fullmatch(_NAME, label) and re.search(r'[A-Z0-9]', label) for label in labels)):
            continue
        group = []
        for label, match in zip(labels, recipes):
            if match['ratio']:
                parts = [float(n) for n in re.split(r'\s*:\s*', match['ratio'])]
                solvents = _blend(match['blend'], len(parts))
            else:
                solvents, parts = [match['blend']], [1.0]
                if re.search(r'[-/]', match['blend']):
                    solvents = None  # several solvents, no amounts
            # The pair as one phrase; the label comes last because it may repeat
            # an ingredient ("FA-TTE") and ingredients are read in order.
            pair = f'{match[0]} ({label})'
            definition = solvents and _ground({'label': label, 'quote': pair, **_recipe(match, solvents, parts)},
                                              {**passage, 'text': pair})
            if definition:
                definition['evidence']['quote'] = sentence
                group.append(definition)
        found.extend(group)
    return found


# "Preparation of 1.5 M LiFSI in DME/TTE:" as a paragraph of its own.
_RECIPE_HEADING = re.compile(
    rf'^(?:Preparation|Synthesis)\s+of\s+(?:the\s+)?(?P<text>(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>M|m)\s+'
    rf'(?P<salt>{_NAME})\s+in\s+(?P<solvents>{_NAME}(?:\s*/\s*{_NAME})+))(?:\s+electrolytes?)?\s*:?$')
WEIGHED = 'weighed_masses'


def _weighed_definitions(passages):
    """Solvent ratios from the masses weighed out under a recipe's own heading.

    "Preparation of 1.5 M LiFSI in DME/TTE:" followed by "LiFSI (187.0 mg) was
    dissolved in DME (108.1 mg, 124 μL), then TTE (696.2 mg, ...) was added"
    gives DME:TTE = 108.1:696.2 by mass. Every ingredient of the heading must
    be weighed exactly once in the paragraph directly below it.
    """
    found = []
    for heading, passage in zip(passages, passages[1:]):
        match = _RECIPE_HEADING.match(normalize_text(heading.get('text')))
        if not match or heading.get('asset_id') != passage.get('asset_id'):
            continue
        text = normalize_text(passage.get('text'))
        solvents = re.split(r'\s*/\s*', match['solvents'])
        masses = {}
        for name in [match['salt'], *solvents]:
            weighed = re.findall(rf'(?<![A-Za-z0-9]){re.escape(name)}\s*\(\s*(\d+(?:\.\d+)?)\s*(mg|g)\b', text)
            if len(weighed) == 1:
                masses[name] = float(weighed[0][0]) * (1000 if weighed[0][1] == 'g' else 1)
        if len(masses) != len(solvents) + 1 or not all(masses.values()):
            continue
        source = {k: passage.get(k) for k in ('asset_id', 'sha256', 'location')} | {'passage_id': passage.get('id')}
        found.append({
            'label': match['text'], 'aliases': [],
            'electrolyte': {'salts': [{'name': match['salt'], 'concentration': float(match['value']), 'unit': match['unit']}],
                            'solvents': [{'name': n, 'amount': masses[n], 'unit': 'w:w', 'unit_origin': WEIGHED}
                                         for n in solvents],
                            'additives': [], 'fillers': []},
            'basis': 'mass', 'salt_reading': 'stated', 'source': WEIGHED,
            'evidence': {**source, 'quote': text, 'role': 'recipe'},
            'evidence_pieces': [{**source, 'location': heading.get('location'), 'passage_id': heading.get('id'),
                                 'quote': normalize_text(heading.get('text')), 'role': 'label'}]})
    return found


def _most_complete(candidates):
    """``candidates`` without those another one repeats and completes.

    "1.5 M LiFSI in DME/TTE" with no ratio is the same recipe as one that also
    gives the ratio; two different ratios stay a conflict.
    """
    def stated(definition):
        return {(cat, _key(i.get('name'))): (_amount_of(i, 'concentration' if cat == 'salts' else 'amount'), i.get('unit'))
                for cat in CATEGORIES for i in definition['electrolyte'].get(cat) or [] if isinstance(i, dict)}

    recipes = [stated(d) for d in candidates]
    def completed_by(a, b):
        return a.keys() == b.keys() and a != b and all(a[k][0] is None or a[k] == b[k] for k in a)
    return [d for d, mine in zip(candidates, recipes) if not any(completed_by(mine, other) for other in recipes)]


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
    pending, read = [], []
    for index, value in enumerate(texts or []):
        if isinstance(value, dict):
            passage = value
        elif isinstance(value, str):
            passage = {'id': f'{asset_id}:{index}', 'asset_id': asset_id,
                       'sha256': hashlib.sha256(value.encode()).hexdigest(),
                       'location': f'paragraph{index+1}', 'text': value}
        else:
            continue
        read.append(passage)
        text = normalize_text(passage.get('text', ''))
        markers = len(_MARKER.findall(text))
        found = []
        if markers and re.search(r'\b(?:electrolyte|solvent|salt|\d\s*M)\b', text, re.I):
            for match in _DEFINITION.finditer(text):
                names = re.split(r'\s*/\s*', match['solvents'])
                # A ratio left in the gap belongs to a blend this pattern did not
                # read ("in an EC-dimethyl carbonate (DMC) mixture (1:1, vol)").
                if (_NOT_SOLVENT & {n.casefold() for n in names if n != n.upper()}
                        or re.search(r'\d\s*:\s*\d', match['gap'])):
                    continue
                parts = [float(n) for n in re.split(r'\s*:\s*', match['ratio'])] if match['ratio'] else [1.0]
                if len(parts) != len(names):
                    continue
                raw = {'label': match['label'], 'quote': match[0],
                       'salts': [{'name': match['salt'], 'concentration': float(match['value']), 'unit': 'M'}],
                       'solvents': [{'name': n, 'amount': v, 'unit': 'v:v'} for n,v in zip(names,parts)]}
                grounded = _ground(raw, {**passage, 'text': text})
                if grounded:
                    found.append(grounded)
        if markers:
            found.extend(d for d in _mixture_definitions(text, passage) if d not in found)
        # A passage whose every definition marker was read here needs no model.
        if not found or markers > len(found):
            pending.append(passage)
        if 'respectively' in text:
            found.extend(_listed_definitions(text, passage))
        for definition in found:
            if definition not in context['definitions']:
                context['definitions'].append(definition)
    # The same recipe can come in twice: from the SI context and from the SI's own text.
    present = {(_key(d.get('label')), recipes.canonical(d['electrolyte'])) for d in context['definitions']}
    context['definitions'].extend(d for d in _weighed_definitions(read)
                                  if (_key(d['label']), recipes.canonical(d['electrolyte'])) not in present)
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
    default = _default_concentration(t.get('text') if isinstance(t, dict) else t for t in texts or [])
    default = default or next((prior['default_concentration'] for prior in inherited or [] if prior
                               and prior.get('default_concentration') and _key(prior.get('doi')) == _key(doi)), None)
    if default:
        context['default_concentration'] = default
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
            text = text.strip()
            # The bracket that closes the name: "LiFSI (lithium bis(fluorosulfonyl)imide)".
            depth = 0
            for at in range(len(text) - 1, -1, -1) if text.endswith(')') else ():
                depth += {')': 1, '(': -1}.get(text[at], 0)
                if depth == 0:
                    if at:
                        keys |= {_key(text[:at]), _key(text[at + 1:-1])}
                    break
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


def _is_unquantified_solute(holder, electrolyte):
    """The record reports how much of one of its own ingredients dissolves.

    "LiHDI could be prepared at 3.0 M" lists LiHDI without an amount because
    the solubility is the amount; the 2.0 M of the paper's LiHDI electrolyte
    is another solution.
    """
    solutes = {_key(m['solute']) for m in holder.get('measurements') or []
               if isinstance(m, dict) and m.get('property_fom') == 'solubility' and m.get('solute')}
    return any(_name_keys(item) & solutes
               and _amount_of(item, 'concentration') is None and _amount_of(item, 'amount') is None
               for cat in ('salts', 'additives') for item in electrolyte.get(cat) or []
               if isinstance(item, dict) and item.get('name'))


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


def _leave_swept(holder, electrolyte, definition):
    """``(definition, names)`` without the amounts a figure series varies.

    Along a concentration axis the solutes have no fixed concentration, along a
    composition axis the solvents have no fixed ratio either. A recipe still
    gives the ingredients and whatever is not varied, but it may not fill an
    amount the record left empty. An amount the record states itself, in its
    ingredients or its label, is one it holds constant.
    """
    axis = holder.get('x_quantity')
    if axis not in ('concentration', 'composition'):
        return definition, []
    groups = [('salts', 'additives', 'fillers')] + ([('solvents',)] if axis == 'composition' else [])
    labels = [normalize_text(holder[k]) for k in _LABEL_KEYS if isinstance(holder.get(k), str)]
    definition, swept = deepcopy(definition), []
    for group in groups:
        mine = [(i, {_amount_of(i, 'concentration'), _amount_of(i, 'amount')} - {None})
                for c in group for i in electrolyte.get(c) or [] if isinstance(i, dict)]
        entries = [(i, 'concentration' if c == 'salts' else 'amount')
                   for c in group for i in definition['electrolyte'].get(c) or [] if isinstance(i, dict)]
        if group == ('solvents',):
            ratio = r'\s*:\s*'.join(_number_pattern(v) if (v := _amount_of(i, f)) is not None else '(?!)' for i, f in entries)
            if len(entries) < 2 or any(re.search(rf'(?<![\d.:]){ratio}(?![\d.:])', label) for label in labels):
                continue  # one solvent has no ratio to vary
        for item, field in entries:
            value = _amount_of(item, field)
            if value is None:
                continue
            same = [a for i, a in mine if _name_keys(i) & _name_keys(item)]
            # "1 M MFS" states the molarity of the KFSI its recipe names.
            stated = any(same) if same else any(value in a for _, a in mine)
            if stated or (item.get('unit') and re.search(
                    rf'(?<![\d.]){_number_pattern(value)}\s*{re.escape(item["unit"])}(?![A-Za-z])',
                    ' | '.join(labels))):
                continue
            item.update({field: None, 'unit': None})
            swept.append(item.get('name'))
    return definition, swept


# Properties a neat solvent does not have, so a record giving one is about an
# electrolyte even when it names only the solvent. Viscosity, density or a
# computed oxidation potential may well be the solvent's own.
_ELECTROLYTE_ONLY = frozenset({'activation_energy', 'ionic_conductivity', 'overpotential', 'warburg_coefficient'})


def _solvent_match(holder, electrolyte, definitions, default=None):
    """The recipe of a record that names only the solvent: "≈4 mV for DME".

    Only when nothing is left to choose: one recipe has this solvent, and every
    electrolyte the paper defines has the same salts at the same concentrations.
    A paper with several concentrations must state its ``default`` ("1.0 M
    unless otherwise stated"), and only the recipes at that one count.
    """
    if not any(isinstance(m, dict) and m.get('property_fom') in _ELECTROLYTE_ONLY
               for m in holder.get('measurements') or []):
        return []
    items = [i for i in electrolyte.get('solvents') or [] if isinstance(i, dict) and i.get('name')]
    named = [i for i in electrolyte.get('salts') or [] if isinstance(i, dict)]
    if not items or any(electrolyte.get(c) for c in CATEGORIES if c not in ('solvents', 'salts')):
        return []
    # An amount in the record is _signature_match's to compare. One solvent's says nothing.
    if (len(items) > 1 and any(_amount_of(i, 'amount') is not None for i in items)
            or any(_amount_of(i, f) is not None for i in named for f in ('concentration', 'amount'))):
        return []

    def salts(definition):
        return tuple(sorted((_key(i.get('name')), _amount_of(i, 'concentration') or 0, _key(i.get('unit')))
                            for i in definition['electrolyte'].get('salts') or []))

    recipes = {salts(d) for d in definitions}
    if len(recipes) > 1 and default:
        recipes = {r for r in recipes if len(r) == 1 and r[0][1:] == (default['value'], _key(default['unit']))}
    if len(recipes) != 1:
        return []
    (usual,) = recipes
    if not usual or not all(name and value for name, value, _ in usual):
        return []
    found = []
    for definition in definitions:
        recipe = definition['electrolyte']
        solvents = recipe.get('solvents') or []
        if (salts(definition) == usual and len(solvents) == len(items)
                and not any(recipe.get(c) for c in CATEGORIES if c not in ('salts', 'solvents'))
                and all(sum(bool(_name_keys(i) & _name_keys(o)) for o in solvents) == 1 for i in items)
                and all(any(_name_keys(i) & _name_keys(o) for o in recipe['salts']) for i in named)):
            found.append(definition)
    return found


_DEFAULT_CONCENTRATION = re.compile(
    r'(?<![\w.])(?P<value>\d+(?:\.\d+)?)\s*M\b[^.;()]{0,40}?\bunless\s+(?:otherwise\s+)?'
    r'(?:stated|noted|specified|indicated|mentioned)(?:\s+otherwise)?', re.I)


def _default_concentration(texts):
    """The concentration a paper uses "unless otherwise stated", if it states just one."""
    found = [m for text in texts if isinstance(text, str) for m in _DEFAULT_CONCENTRATION.finditer(normalize_text(text))]
    if len({float(m['value']) for m in found}) != 1:
        return None
    return {'value': float(found[0]['value']), 'unit': 'M', 'quote': found[0][0]}


# What may follow a table's sample code when a record names it in passing.
_CODE_TAIL = re.compile(r'^\s*(?:based\s+)?(?:electrolytes?|solutions?|cells?)?\s*'
                        r'(?:at\s+(?:\d+(?:\.\d+)?\s*(?:C|°C|K)|C/\d+)\s*)?$', re.I)


def table_definitions(output, taken=()):
    """``(definitions, rows)`` from this paper's own composition tables.

    A table that lists salt, solvents and ratios beside a sample code ("1.5M
    HT12") defines that code for the whole paper, while figures and sentences
    print only the code. Codes the text already defines (``taken``), codes
    two rows give different recipes, and rows with an open ingredient amount
    define nothing.
    """
    from libs.recipes import canonical
    found, rows = {}, set()
    for table in output.get('table_extraction') or []:
        if not isinstance(table, dict):
            continue
        source = table.get('source') or {}
        for row in table.get('rows') or []:
            if not isinstance(row, dict) or (row.get('subject') or {}).get('type') != 'electrolyte_formulation':
                continue
            electrolyte, label = row.get('electrolyte') or {}, normalize_text(row.get('label'))
            rows.add(id(row))
            if (row.get('is_this_work') is False or row.get('cited_reference')
                    or row.get('electrolyte_validation') or _key(label) in taken
                    or len(label) < 3 or not re.search('[A-Za-z]', label)):
                continue
            salts, solvents = electrolyte.get('salts') or [], electrolyte.get('solvents') or []
            if (not salts or not solvents or any(_amount_of(i, 'concentration') is None for i in salts)
                    or (len(solvents) > 1 and any(_amount_of(i, 'amount') is None for i in solvents))
                    or any(_amount_of(i, 'amount') is None for i in electrolyte.get('additives') or [])):
                continue
            recipe = {c: deepcopy(electrolyte.get(c) or []) for c in CATEGORIES}
            for item in (i for c in CATEGORIES for i in recipe[c]):
                item.pop('mol_fraction', None)
            found.setdefault(_key(label), []).append({
                'label': label, 'aliases': [], 'electrolyte': recipe, 'from_table': True,
                'evidence': {'asset_id': 'main', 'location': source.get('label') or 'table',
                             'quote': label, 'row_index': row.get('row_index'), 'role': 'recipe'}})
    return [group[0] for group in found.values()
            if len({canonical(d['electrolyte']) for d in group}) == 1], rows


def _names_code(label, code):
    """"NFM half cell with 1M HT12 electrolyte" names 1M HT12, "1M HT12-F" does not."""
    text = normalize_text(label)
    match = re.search(rf'(?<![\w.-]){re.escape(normalize_text(code))}(?![\w-])', text, re.I)
    return bool(match and _CODE_TAIL.match(text[match.end():]))


def _named_definitions(labels, electrolyte, definitions, identities):
    """The one definition a longer label names: "cell with FA-DCM electrolyte".

    The record's ingredients must fit the recipe: the same name or structure, or
    a piece of the label mistaken for a chemical ("FA" of "FA-DCM"). Anything
    else leaves the record as it is.
    """
    from libs.SMILES.standardize import standardized_smiles
    named = []
    for definition in definitions:
        for name in [definition.get('label'), *(definition.get('aliases') or [])]:
            if name and definition not in named and any(
                    _names_code(label, name) and re.search(
                        rf'(?:^|\b(?:with|using|in|of|containing)\s+(?:the\s+)?){re.escape(normalize_text(name))}(?![\w-])',
                        normalize_text(label), re.I) for label in labels):
                named.append(definition)
    if len({_key(d.get('label')) for d in named}) != 1:
        return []
    names, structures = set(), set()
    for item in (i for d in named for c in CATEGORIES for i in d['electrolyte'].get(c) or []):
        names |= _name_keys(item)
        for name in _name_keys(item):
            known = identities.get(name) or {}
            if len(known) == 1:  # one structure in this paper: its other spellings count too
                (structure, donor), = known.items()
                structures.add(structure)
                names |= _name_keys(donor)
    pieces = {_key(p) for d in named for p in re.split(r'[-/]', d['label'])}
    for item in (i for c in CATEGORIES for i in electrolyte.get(c) or [] if isinstance(i, dict)):
        structure = standardized_smiles(item['SMILES']) if item.get('SMILES') else None
        fits = _name_keys(item) & names or (structure and structure in structures)
        if not fits and (structure or _key(item.get('name')) not in pieces):
            return []
    return named


_WORKING_IONS = ('Li', 'Na', 'K', 'Mg', 'Ca', 'Zn')
_NOT_BY_MOLE = re.compile(r'\b(?:w|wt|weight|mass|v|vol|volume)\b', re.I)


def _precursor_ratio(text, names):
    """Parts and stated molarity of the solutes ``names`` in an electrolyte's own name.

    "0.25 M DCC (1:2 Bu2Mg/EtAlCl2 in THF)" gives ``([1, 2], 0.25)``, "Mg(TFSI)2/MgCl2
    (2:1) in DME" gives ``([2, 1], None)``: a molarity counts only when it belongs to a
    named complex that the parenthesis takes apart. ``None`` without such a ratio.
    """
    text, parts = normalize_text(text), r'(?P<ratio>\d+(?:\.\d+)?(?:\s*:\s*\d+(?:\.\d+)?)+)'
    for order in permutations(range(len(names))):
        listed = r'\s*[/:+-]\s*'.join(re.escape(normalize_text(names[i])) for i in order) + r'(?![\w(\[])'
        match = (re.search(rf'(?<![\w.:]){parts}(?P<basis>[^/]{{0,20}}?)\s+{listed}', text)
                 or re.search(rf'(?<![\w)\]]){listed}\s*\(\s*{parts}(?P<basis>[^()]*)\)', text))
        if not match:
            continue
        values = [float(v) for v in match['ratio'].split(':')]
        if len(values) != len(names) or min(values) <= 0 or _NOT_BY_MOLE.search(match['basis']):
            return None
        stated = re.match(rf'(\d+(?:\.\d+)?)\s*M\s+{_NAME}\s*\(\s*$', text[:match.start()])
        return [values[order.index(i)] for i in range(len(names))], float(stated[1]) if stated else None
    return None


def apply_precursor_ratio(holder):
    """Give solutes with no amount of their own the ratio the electrolyte's name states.

    A ratio of reagents counts moles. The molarity of the complex they form becomes
    molarities of the reagents only when its two usual readings, per complex and per
    working ion, agree (one Mg in Mg(AlCl2BuEt)2). "0.25 M" of a complex with two Mg
    (2:1 PhMgCl/AlCl3) is used for both, so there only the ratio is filled in and the
    readings are listed.
    """
    from libs.unit.molar import _atom_count
    electrolyte = holder.get('electrolyte')
    solutes = [i for c in ('salts', 'additives') for i in (electrolyte or {}).get(c) or []]
    if len(solutes) not in (2, 3) or not all(
            isinstance(i, dict) and i.get('name') and i.get('concentration') is None and i.get('amount') is None
            for i in solutes) or len(electrolyte.get('salts') or []) != len(solutes):
        return False
    subject = holder.get('subject') if isinstance(holder.get('subject'), dict) else {}
    texts = [t for t in (subject.get('name'), holder.get('label')) if isinstance(t, str)]
    text, found = next(((t, f) for t in texts if (f := _precursor_ratio(t, [i['name'] for i in solutes]))), (None, None))
    if not found:
        return False
    parts, molarity = found
    record = {'parts': {i['name']: p for i, p in zip(solutes, parts)}, 'basis': 'mole', 'source': text}
    amounts, unit = parts, 'mol:mol'
    if molarity is not None:
        smallest = min(parts)
        per_complex = [molarity * p / smallest for p in parts]
        ions = {ion: n for ion in _WORKING_IONS
                if (n := sum(p / smallest * _atom_count(i.get('SMILES') or '', ion) for i, p in zip(solutes, parts)))}
        (ion, count), = ions.items() if len(ions) == 1 else [(None, None)]
        if count == 1:
            amounts, unit = per_complex, 'M'
        record['molarity'] = {'value': molarity, 'unit': 'M', 'per': 'complex' if count == 1 else None}
        if count and count != 1:
            record['molarity']['readings'] = [
                {'per': name, 'concentrations': {i['name']: float(f'{c / n:.6g}') for i, c in zip(solutes, per_complex)}}
                for name, n in (('complex', 1), (ion, count))]
    for item, amount in zip(solutes, amounts):
        item.update(concentration=float(f'{amount:.6g}'), unit=unit)
    holder['precursor_ratio'] = record
    return True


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
        # A Li_salt/solvent block is a record of its own with more than a recipe
        # (E/A ratio, conductivity); it is resolved in place, never replaced.
        if (isinstance(electrolyte, dict) and 'Li_salt' not in electrolyte
                and not any(electrolyte.get(c) for c in CATEGORIES)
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
    from_table, table_rows = table_definitions(output, taken=set(by_label))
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
    if definitions or templates or from_table:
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
            # The label listed as the only ingredient: "FA-DCM (formulation shorthand)".
            listed = [i for c in CATEGORIES for i in electrolyte.get(c) or []]
            if len(listed) == 1 and isinstance(listed[0], dict) and not listed[0].get('SMILES'):
                match = 'solvent_label'
                candidates = [d for key, group in by_label.items() if key in _name_keys(listed[0]) for d in group]
        if not candidates:
            match = 'ingredients'
            candidates = [d for d in definitions if _signature_match(electrolyte, d)]
        if not candidates and holder.get('is_this_work') is not False and not holder.get('cited_reference'):
            match = 'named_label'
            candidates = _named_definitions(labels, electrolyte, definitions, identities)
        if (not candidates and from_table and id(holder) not in table_rows
                and holder.get('is_this_work') is not False and not holder.get('cited_reference')):
            match = 'table_label'
            candidates = [d for d in from_table if any(_key(l) == _key(d['label']) for l in labels)]
            candidates = candidates or [d for d in from_table if any(_names_code(l, d['label']) for l in labels)]
            defined = [set().union(*(_name_keys(i) for c in CATEGORIES for i in d['electrolyte'][c])) for d in candidates]
            # An ingredient the table row does not list means another recipe: leave the record as it is.
            if len(candidates) != 1 or any(not _name_keys(i) & defined[0] for c in CATEGORIES
                                           for i in electrolyte.get(c) or [] if isinstance(i, dict)):
                candidates = []
        if not candidates and holder.get('is_this_work') is not False and not holder.get('cited_reference'):
            match = 'solvents'
            candidates = _solvent_match(holder, electrolyte, definitions, context.get('default_concentration'))
        # These two match on the ingredients rather than on the electrolyte's own
        # label, so they would give a solute the amount it has in another solution.
        if match in ('salt_label', 'ingredients') and _is_unquantified_solute(holder, electrolyte):
            candidates = []
        if not resolve or already_resolved:
            candidates = []
        if holder.get('is_this_work') is False or holder.get('cited_reference'):
            # What this paper weighed out says nothing about a cited paper's
            # electrolyte, even one printed under the same label.
            candidates = [d for d in candidates if d.get('source') != WEIGHED]
        # Before the recipes are compared: those of a concentration series differ
        # only in the amount this record varies.
        varied = [_leave_swept(holder, original, d) for d in candidates]
        candidates = _most_complete([d for d, _ in varied])
        swept = sorted({name for _, names_ in varied for name in names_})
        recipes = {canonical(d['electrolyte']) for d in candidates}
        issues = []
        if len(recipes) == 1:
            chosen = candidates[0]
            allowed = set().union(*(_name_keys(i) for cat in CATEGORIES for i in chosen['electrolyte'].get(cat) or []))
            extras = [i.get('name') for cat in CATEGORIES for i in electrolyte.get(cat) or []
                      if isinstance(i,dict) and not _name_keys(i) & (allowed | formulation_names)
                      and match not in ('named_label', 'solvent_label')]  # checked already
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
                **({'swept':swept} if swept else {}),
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
                        local = lookup_local_smiles(item['name'], doi=output.get('doi'), role=expected)
                        if not local and item.get('full_name') and item.get('name_evidence'):
                            # The formula the paper gives for its own abbreviation.
                            local = lookup_local_smiles(item['full_name'], role=expected)
                        if local:
                            item.update(SMILES=local, smiles_source='local')
                    # A name the paper defines ("MMC", Mg(CB11H12)2) is known even
                    # when no structure is available for it.
                    unverified = (not item.get('SMILES')
                                  and not (item.get('full_name') and item.get('name_evidence'))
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
    if resolve and validate_roles:  # the last pass: the molarity needs the solutes' structures
        for schema, holder in iter_electrolytes(roots):
            if schema == 'categories' and not holder.get('electrolyte_validation') and apply_precursor_ratio(holder):
                counts['precursor_ratio'] += 1
    return dict(counts)
