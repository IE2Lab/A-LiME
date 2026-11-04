"""Independent verification of source units. No plausibility-based guessing."""
from __future__ import annotations

import math
import re

from libs.figure.component_names import parse_quantity
from libs.figure.property_units import canonical_measurement, normalize_property_unit
from libs.repair.corpus import name_pattern, normalize_text
from libs.unit.units import classify_unit, RATIO_KINDS

NUMBER = r'(?<![\w.])[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?(?![\w.])'
_TOKEN = re.compile(r'[A-Za-zµμ%°][A-Za-z0-9µμ%°./:^+\-]*')
_SCALE = re.compile(r'[×x]\s*10|10\s*\^?\s*[-+]\s*\d')
_WRONG_BASIS = re.compile(r'(?:relative to|based on|of (?:the )?|per )(?:solvent|polymer|salt|active material|electrode)', re.I)


def equivalent(a, b, candidate):
    if candidate.category:
        return classify_unit(a) is not None and classify_unit(a) == classify_unit(b)
    return normalize_property_unit(a) == normalize_property_unit(b)


def supported(unit, candidate):
    if candidate.category:
        spec = classify_unit(unit)
        return spec is not None and spec.kind not in {'percent', 'eo_ratio'}
    return canonical_measurement(candidate.item.get('property_fom'), 1, unit)[0] is not None


def unit_spans(text, candidate):
    tokens = list(_TOKEN.finditer(text))
    found = []
    for i, token in enumerate(tokens):
        options = []
        for end in tokens[i:i + 4]:
            part = text[token.start():end.end()].rstrip('.')
            if any(ch in part for ch in ',;()='):
                break
            if supported(part, candidate):
                options.append((token.start(), end.end(), part))
        if options:
            found.append(max(options, key=lambda p: p[1]))
    # Do not accept a prefix such as mol when the source says mol/kg.
    return [p for p in found if not any(q[0] <= p[0] and q[1] >= p[1] and q != p for q in found)]


def _number(value):
    parsed, _ = parse_quantity(value)
    return parsed if isinstance(parsed, (int, float)) and not isinstance(parsed, bool) and math.isfinite(parsed) else None


def _amount(candidate):
    if not candidate.category:
        return _number(candidate.item.get('value'))
    primary = 'concentration' if candidate.category == 'salts' else 'amount'
    return _number(candidate.item.get(primary, candidate.item.get('amount' if primary == 'concentration' else 'concentration')))


def _scoped(text, candidate):
    label = candidate.scope.get('label')
    if not label or not str(label).strip():
        return False
    if candidate.scope.get('is_this_work') is False or candidate.scope.get('cited_reference'):
        return False  # citation-linked table cells have their own exact adapter
    if not name_pattern(str(label)).search(text):
        return False
    if any(other != label and name_pattern(other).search(text) for other in candidate.scope.get('other_labels', [])):
        return False
    temperature = (candidate.item.get('conditions') or candidate.holder.get('conditions') or {}).get('temperature')
    if isinstance(temperature, dict) and temperature.get('source') not in {'default', 'inferred'} and temperature.get('value') is not None:
        from libs.figure.component_names import parse_temperature
        temperatures = re.findall(r'[-+]?\d+(?:\.\d+)?\s*(?:°\s*C|K)\b', text)
        if not temperatures or any(parse_temperature(t) != parse_temperature(temperature) for t in temperatures):
            return False
    if re.search(r'\b(?:respectively|whereas|compared|differs|unlike|instead|while|except|not)\b', text, re.I):
        return False
    return True


def _fraction_basis(unit, text, candidate):
    if not candidate.category:
        return True
    spec = classify_unit(unit)
    if spec.kind == 'molality' and re.search(
            r'(?:total|whole) (?:solution|electrolyte) mass|(?:relative to|based on) (?:the )?(?:solution|electrolyte)|'
            r'per (?:kg|kilogram) (?:of )?(?:the )?(?:solution|electrolyte)', text, re.I):
        return False
    if spec.kind in {'molarity', 'mass_concentration'} and re.search(
            r'(?:per|of|based on|relative to) (?:the )?solvent volume|per (?:litre|liter|L) (?:of )?solvent', text, re.I):
        return False
    if spec.kind.endswith('_fraction'):
        basis_text = text
        if candidate.category == 'solvents':
            basis_text = re.sub(r'(?:of|in) (?:the )?solvent (?:blend|mixture)', '', text, flags=re.I)
        if _WRONG_BASIS.search(basis_text):
            return False
        if candidate.category == 'solvents':
            return bool(re.search(r'(?:of|in) (?:the )?solvent (?:blend|mixture)', text, re.I))
        return bool(re.search(r'(?:total|whole) (?:electrolyte|solution)|(?:of|in) the electrolyte', text, re.I))
    return True


def sentence_units(candidate, passage):
    """A quantity, its subject, and its unit must be bound in one clause."""
    text = passage['text']
    if not _scoped(text, candidate) or _SCALE.search(text):
        return []
    value = _amount(candidate)
    if value is None:
        return []
    name = candidate.item.get('name') if candidate.category else (
        candidate.item.get('property_as_stated') or str(candidate.item.get('property_fom', '')).replace('_', ' '))
    if not name or not name_pattern(str(name)).search(text):
        return []
    found = []
    for number in re.finditer(NUMBER, text):
        if not math.isclose(float(number.group()), value, rel_tol=1e-10, abs_tol=1e-12):
            continue
        for start, end, unit in unit_spans(text[number.end():], candidate):
            before = text[number.end():number.end() + start]
            if before.strip():
                continue  # unit immediately follows the numeric amount
            end += number.end()
            prefix, suffix = text[:number.start()], text[end:]
            if candidate.category:
                # "1 M LiFSI" or "LiFSI at 1 M"; no other compound/quantity
                # can intervene between the matched name and amount.
                after = re.match(r'^\s*' + name_pattern(str(name)).pattern, suffix)
                before_name = re.search(name_pattern(str(name)).pattern + r'\s*(?:(?:at|was|is|of|concentration|amount|content|=|:)\s*)*$', prefix)
                bound = bool(after or before_name)
            else:
                matches = list(name_pattern(str(name)).finditer(prefix))
                tail = prefix[matches[-1].end():] if matches else ''
                tail = name_pattern(str(candidate.scope.get('label') or '')).sub('', tail)
                # Grammar linking the property to its numeric value. Other
                # sample names and properties cannot be hidden in this gap.
                bound = bool(matches and re.fullmatch(
                    r'[\s:=(]*(?:(?:of|was|is|a|value|about|approximately|measured|reported|as|at|equal|to)\b[\s:=(]*)*',
                    tail, re.I))
            if bound and _fraction_basis(unit, text, candidate):
                found.append(_evidence(unit, passage, text))
    if candidate.category == 'solvents':
        found.extend(_ratio_units(candidate, passage))
    return found


def _ratio_units(candidate, passage):
    text = passage['text']
    solvents = candidate.holder.get('electrolyte', {}).get('solvents')
    if solvents is None and candidate.legacy:
        from libs.unit.molar import from_experimental
        solvents = from_experimental(candidate.holder)[0]['solvents']
    if not solvents or len(solvents) < 2 or any(not s.get('name') or _number(s.get('amount')) is None for s in solvents):
        return []
    names = r'\s*[:/]\s*'.join(re.escape(s['name']) for s in solvents)
    match = re.search(r'(?<!\w)' + names + r'(?!\w)', text)
    if not match:
        return []
    tail = text[match.end():]
    ratio = re.search(r'(?<![\w.])(\d+(?:\.\d+)?(?:\s*:\s*\d+(?:\.\d+)?)+)', tail)
    if not ratio or ratio.start() > 60:
        return []
    parts = [float(v.strip()) for v in ratio.group().split(':')]
    if parts != [_number(s['amount']) for s in solvents]:
        return []
    result = []
    for _, _, unit in unit_spans(tail[ratio.end():ratio.end() + 35], candidate):
        if classify_unit(unit).kind in RATIO_KINDS:
            result.append(_evidence(unit, passage, text))
    return result


def _evidence(unit, passage, quote):
    unit = unit.rstrip('.')
    return {'unit': unit, 'evidence': {k: passage[k] for k in ('id', 'source', 'location', 'sha256') if k in passage}
            | {'quote': quote}}


def table_units(candidate, tables):
    if candidate.category:
        return []
    source = candidate.scope.get('source') or {}
    if source.get('kind') != 'table':
        return []
    result = []
    for table in tables:
        if str(table.get('number')) != str(source.get('number')):
            continue
        rows = table.get('rows') or []
        if len(rows) < 2:
            continue
        label = candidate.scope.get('label')
        if not label:
            continue
        matching = [(i, r) for i, r in enumerate(rows[1:], 1) if str(label) in [normalize_text(c) for c in r]]
        if len(matching) != 1:
            continue
        row_index, row = matching[0]
        ref = candidate.scope.get('cited_reference')
        if ref and not any(str(ref).strip('[]') == c.strip('[] ') for c in row):
            continue
        prop = candidate.item.get('property_as_stated') or str(candidate.item.get('property_fom', '')).replace('_', ' ')
        for col, header in enumerate(rows[0]):
            if col >= len(row) or not name_pattern(prop).search(normalize_text(header)) or _SCALE.search(normalize_text(header)):
                continue
            if _number(row[col]) != _amount(candidate):
                continue
            temperature = (candidate.item.get('conditions') or candidate.holder.get('conditions') or {}).get('temperature')
            if isinstance(temperature, dict) and temperature.get('source') not in {'default', 'inferred'} and temperature.get('value') is not None:
                from libs.figure.component_names import parse_temperature
                temperatures = re.findall(r'[-+]?\d+(?:\.\d+)?\s*(?:°\s*C|K)\b', str(header) + ' ' + str(label))
                if not temperatures or any(parse_temperature(t) != parse_temperature(temperature) for t in temperatures):
                    continue
            # A cell with a different embedded unit is a conflict, not a reason
            # to replace it with a shared header unit.
            cell_unit = parse_quantity(row[col])[1]
            for _, _, unit in unit_spans(normalize_text(header), candidate):
                if cell_unit and not equivalent(cell_unit, unit, candidate):
                    continue
                evidence = {'id': f"table:{table['number']}:{row_index}:{col}",
                    'source': table['source'], 'location': table['location'], 'sha256': table['sha256'],
                    'quote': header, 'row': row_index, 'column': col, 'cell': row[col], 'row_label': label}
                result.append({'unit': unit, 'evidence': evidence})
    return result


def proposals(candidate, corpus):
    found = table_units(candidate, corpus.tables)
    # Inspect all matching source sentences for conflicts, including beyond
    # the initial bounded excerpts shown to the model.
    for passage in corpus.passages:
        found.extend(sentence_units(candidate, passage))
    return found


def verify_answer(answer, candidate, corpus):
    if not isinstance(answer, dict) or set(answer) != {'action', 'unit', 'passage_id', 'quote'} or answer.get('action') != 'answer':
        return None, 'invalid_proposal_schema'
    if not all(isinstance(answer[k], str) for k in ('unit', 'passage_id', 'quote')):
        return None, 'invalid_proposal_types'
    passage = next((p for p in corpus.passages if p['id'] == answer['passage_id']), None)
    if passage is None or normalize_text(answer['quote']) not in passage['text']:
        return None, 'quote_not_in_source'
    # Verify the full sentence, so truncating away contradictory language or
    # an unsupported denominator cannot make an answer acceptable.
    for proposal in sentence_units(candidate, passage):
        if equivalent(answer['unit'], proposal['unit'], candidate):
            return proposal, None
    return None, 'quantity_or_scope_not_verified'
