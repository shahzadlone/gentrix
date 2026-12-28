"""Check the intervention separately from the read-only warnings."""

import json
from pathlib import Path
import sys


def collect(work):
    arms = {name: json.loads((work / (name + '.json')).read_text())
            for name in ('published', 'cursor', 'candidate')}
    candidate = arms['candidate']
    for key, row in candidate['matrix'].items():
        assert not row['failed_widths'], (key, row.get('failure'))
        # Formatter must not achieve its gains by moving the insertion point.
        assert row['target'] == arms['cursor']['matrix'][key]['target']
    for key, result in candidate['edges'].items():
        assert result == arms['cursor']['edges'][key], key
        control = arms['published']['edges'][key]
        assert result['events'] == control['events'], key
        assert result['hashes']['back'] == control['hashes']['back'], key
        if result['oldest_lost']:
            assert result['suffix'] and not result['restored'] and result['widened_append']
        elif result['anchor_left']:
            assert result['restored'] and not result['full']
        elif not result['clip_risk']:
            assert result['full'] and result['widened']
    # Save the repeated event stream once. Keep the hashes for long inputs.
    edges = candidate['edges']
    for key, row in edges.items():
        published = arms['published']['edges'][key]
        for field in ('full', 'appended', 'touched'):
            row['published_' + field] = published[field]
        if row['before_bytes'] < 1024:
            del row['hashes']
    matrices = {}
    for name, result in arms.items():
        matrix = result['matrix']
        for key, row in matrix.items():
            if key not in ('primary', 'saved', 'padding', 'split'):
                del row['example']
            if len(row['failed_widths']) == row['cases']:
                del row['failed_widths']
            if 'example' in row:
                row.pop('failure', None)
        matrices[name] = matrix
    return dict(matrix=matrices, edges=edges)


if __name__ == '__main__':
    print(json.dumps(collect(Path(sys.argv[1])), ensure_ascii=False, indent=2))
