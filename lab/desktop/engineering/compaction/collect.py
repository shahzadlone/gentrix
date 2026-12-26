"""Collect reproducible, sanitized observations only. Nothing here opens a desktop display."""

import hashlib
import json
import platform
import socket
import sqlite3
import sys
from collections import Counter
from pathlib import Path

from journal import binding, digest
from journey import ENGINEERING, NAMES, capture
from handoff import exercise
from replication import exchange
from restore import MODES, archives, interrupt, trial

ENGINES = ('sqlite', 'defra')
SYNC = (('sqlite', 'full'), ('defra', 'full'), ('sqlite', 'delta'), ('defra', 'delta'),
        ('defra', 'single'), ('defra', 'bundle'))
TURNS = 4


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def manifest(kit, keeper, filesystem):
    assert __debug__ and [name for _, name in socket.if_nameindex()] == ['lo']
    binding(kit, False)  # hash check and binding initialization outside timed restore
    return {'filesystem': filesystem, 'kernel': platform.release(), 'arch': platform.machine(),
            'python': platform.python_version(), 'sqlite': sqlite3.sqlite_version, 'defra': '0.20.0 lean',
            'hashes': {path.name: sha(path) for path in (kit / 'defra.h', kit / 'libdefra_ffi.so', keeper,
                                                        ENGINEERING / 'workspace/session.py',
                                                        ENGINEERING / 'workspace/relay.json')}}


def summarize(data, relay, final):
    clients = {}
    for space, name in enumerate(NAMES):
        history = [row for row in data['base'] if row[1] == space]
        variants = [data[key][space] for key in ('left', 'right', 'decision')]
        clients[name] = {'saves': len(history), 'sha256': digest(history + variants),
                         'predecessors': [row[4] for row in history if row[5] == 'theme'],
                         'splits': [row[6]['width'] for row in variants], 'decision': variants[-1][0],
                         'view': variants[-1][6]}
    return {'clients': clients, 'base': len(data['base']), 'base_actions': Counter(row[5] for row in data['base']),
            'relay_transitions': len(relay) - 1, 'relay_sha256': digest(relay),
            'pending_sha256': digest(data['base'] + data['left'] + data['right']),
            'rows': len(final), 'sha256': digest(final)}


def schedule(cases, turn):
    # Reverse adjacent pairs; rotate the starting case halfway through.
    offset = (turn // 2) * (len(cases) // 2)
    order = cases[offset:] + cases[:offset]
    return reversed(order) if turn % 2 else order


def measure(root, kit, keeper, fs):
    result = {'manifest': manifest(kit, keeper, fs), 'rounds': TURNS, 'failures': []}
    data, relay = capture(root, keeper)
    final = data['base'] + data['left'] + data['right'] + data['decision']
    result['trace'] = summarize(data, relay, final)
    for engine in ENGINES:
        result[engine] = {'export': archives(engine, kit, root / engine, final), 'restore': [], 'sync': []}
        result[engine]['cuts'] = interrupt(engine, kit, root / engine, data)
    assert result['sqlite']['export']['portable_bytes'] == result['defra']['export']['portable_bytes']
    cases = tuple((engine, mode) for mode in MODES for engine in ENGINES)
    for turn in range(TURNS):
        for study, sequence in (('restore', cases), ('sync', SYNC)):
            for engine, mode in schedule(sequence, turn):
                label = f'{turn} {study} {engine} {mode}'
                print(label, file=sys.stderr, flush=True)
                try:
                    if study == 'restore':
                        row = trial(engine, kit, root / engine, final, mode, turn)
                    else:
                        row = exchange(engine, kit, root / label, data, mode, turn)
                        assert row['pending_sha256'] == result['trace']['pending_sha256']
                    assert row['sha256'] == result['trace']['sha256']
                except (AssertionError, TimeoutError, EOFError, RuntimeError, OSError, ValueError) as exc:
                    # Never turn a failed run into a slow success, or publish a local path.
                    result['failures'].append({'engine': engine, 'mode': mode, 'turn': turn,
                                               'study': study, 'error': type(exc).__name__})
                    print('Failed:', label, type(exc).__name__, file=sys.stderr)
                else:
                    result[engine][study].append(row)
    for engine in ENGINES:
        if not any(f['study'] == 'restore' and f['turn'] == 0 and f['engine'] == engine for f in result['failures']):
            print('Live projection', engine, file=sys.stderr, flush=True)
            result[engine]['handoff'] = exercise(engine, kit, keeper, root / engine, data)
    return result


if __name__ == '__main__':
    root, kit, keeper, fs = sys.argv[1:]
    if not __debug__:
        raise SystemExit('Assertions must be enabled')
    observed = measure(Path(root), Path(kit), Path(keeper), fs)
    print(json.dumps(observed, separators=(',', ':')))
    if observed['failures']:
        raise SystemExit('Failed trials retained separately')
