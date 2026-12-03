"""How many extracted electrolytes resolved to mole fractions.

    python -m libs.unit.coverage                          # every <provider>_LMB_image paper
    python -m libs.unit.coverage path/to/extracted_data.json ...

Counts every electrolyte that the molar annotator walks (figure series and
their shared blocks, table and text rows, the experimental miner's entries)
by ``molar_composition.status``, over all papers and over the papers whose
output carries supporting-information documents. Offline: reads JSON only.
"""
from __future__ import annotations

from collections import Counter
import glob
import json
import sys

from libs.unit.annotate import iter_electrolytes

ROOTS = ('graph_digitization', 'table_extraction', 'text_measurements', 'text_extraction')


def paper_statuses(output: dict) -> Counter:
    """``molar_composition.status`` of each electrolyte; ``missing`` when absent."""
    counts = Counter()
    roots = {key: output.get(key) for key in ROOTS}
    for _, holder in iter_electrolytes(roots):
        status = (holder.get('molar_composition') or {}).get('status') or 'missing'
        counts[status] += 1
    return counts


def has_supplement(output: dict) -> bool:
    return bool((output.get('supplementary_context') or {}).get('documents'))


def composition_coverage(outputs) -> dict:
    """Status counts and the resolved share, for all papers and SI papers."""
    groups = {'all': Counter(), 'with_si': Counter()}
    papers = Counter()
    for output in outputs:
        statuses = paper_statuses(output)
        groups['all'].update(statuses)
        papers['all'] += 1
        if has_supplement(output):
            groups['with_si'].update(statuses)
            papers['with_si'] += 1
    report = {}
    for name, counts in groups.items():
        total = sum(counts.values())
        report[name] = {'papers': papers[name], 'electrolytes': total, 'by_status': dict(counts),
                        'resolved_share': round(counts['ok'] / total, 4) if total else None,
                        'resolved_or_partial_share': (round((counts['ok'] + counts['partial']) / total, 4)
                                                      if total else None)}
    return report


def main(argv=None) -> int:
    paths = list(argv if argv is not None else sys.argv[1:]) or sorted(glob.glob('*_LMB_image/*/extracted_data.json'))
    outputs = []
    for path in paths:
        try:
            with open(path, encoding='utf-8') as stream:
                outputs.append(json.load(stream))
        except (OSError, ValueError) as exc:
            print(f'skip {path}: {exc}', file=sys.stderr)
    print(json.dumps(composition_coverage(outputs), indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
