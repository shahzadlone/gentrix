"""Keep the numeric traces; never export terminal contents, process IDs, profiles or logs."""

from collections import Counter
import json
from pathlib import Path
import sys

CLIENTS = 'egui iced slint gpui dioxus freya floem vizia rune qt quick gtk swing tk imgui electron'.split()


def read(base, arm):
    return [json.loads(line) for line in (base / arm / 'samples.jsonl').read_text().splitlines()]


def problem(arm, row):
    if 'error' in row:
        if arm == 'fault' and row.get('renderers') == 0:
            return 'Injector found no renderer role; no renderer-only signal sent'
        if arm == 'normal' and row.get('unexpected'):
            return row['unexpected']
        return row.get('diagnostic') or row['error']
    if arm in ('handoff', 'boundary') and row['unexpected']:
        return 'Unexpected input across focus' if not row['expected'] else 'Wrong receipt count'
    if arm == 'idle':
        if row['changed'] or row['ready_changed'] or not row['only_prompt'] or not row['once']:
            return 'Terminal comparison differed'
    if arm == 'tk':
        if not row['same_pty']:
            return 'PTY changed'
        if not row['converged'] or not row['covered'] or row['steady']:
            return 'Image mismatch'


def collect(base):
    names = set(CLIENTS)
    assert __debug__
    results = dict(clients=CLIENTS, failures=[])
    rejected = base / 'boundary-invalid'
    if rejected.is_dir():
        # An early harness compared receipt bytes to a literal backslash-n.
        # Quarantine that whole pass, not just the records where it noticed.
        results['rejected'] = dict(
            reason='Invalid repeat delimiter in first harness; not a host measurement',
            samples=read(base, rejected.name))
    if (base / 'gate-pilot').is_dir():
        results['gate_pilot'] = dict(
            reason='Selecting XI2 events directly on toolkit focus windows interfered with adapter delivery',
            samples=read(base, 'gate-pilot'))
    if (base / 'gate-initial').is_dir():
        results['gate_initial'] = dict(
            reason='Initial strict source-boundary arm; delivery count or admission check failed before transfer',
            samples=read(base, 'gate-initial'))
    for arm in ('normal', 'idle', 'handoff', 'boundary', 'fault', 'renderer', 'tk', 'gate'):
        rows = results[arm] = read(base, arm)
        if arm == 'tk':
            # Disambiguate an input interlock from an actual pixel failure.
            errors = [r for r in rows if 'error' in r]
            log = (base / 'tk/private.log').read_text(errors='replace').splitlines()
            if len(errors) == log.count('AssertionError: wrong input recipient') == 1:
                errors[0]['diagnostic'] = 'Focus lost before injection'
            groups = Counter((r['host'], r['focus'], r['mode']) for r in rows)
            assert len(groups) == 8
            for key, count in groups.items():
                seq = [r for r in rows if (r['host'], r['focus'], r['mode']) == key]
                assert [r['cycle'] for r in seq] == list(range(1, count + 1))
                assert count == 16 or 'error' in seq[-1]
        elif arm == 'gate':
            assert Counter((r['host'], r['key']) for r in rows) == Counter(
                (n, key) for n in names for key in ('a', 'F8'))
            assert all(r['source'] in names and r['source'] != r['host'] for r in rows)
        elif arm == 'renderer':
            assert [(r['host'], r['fault']) for r in rows] == [('electron', 'crash')]
        elif arm == 'fault':
            assert Counter((r['host'], r['fault']) for r in rows) == Counter(
                [(n, f) for n in names for f in ('timeout', 'kill')] + [('electron', 'renderer')])
        elif arm in ('handoff', 'boundary'):
            modes = ('held', 'released', 'immediate', 'delay', 'frame') if arm == 'handoff' else ('cross', 'clean')
            assert Counter((r['host'], r['rep'], r['mode']) for r in rows) == Counter(
                (n, i, m) for n in names for i in range(4) for m in modes)
        else:
            count = 32 if arm == 'normal' else 64
            assert [(r['epoch'], r['slot']) for r in rows] == [
                (e, j) for e in range(count) for j in range(1, 17)]
            for e in range(count):
                assert {r['host'] for r in rows[16 * e:16 * (e + 1)]} == names
            for j in range(0, count * 16, 512):
                for left, right in zip(rows[j:j + 256], rows[j + 256:j + 512], strict=True):
                    assert left['host'] == right['host'] and left['slot'] == right['slot']
                    if arm == 'normal':
                        assert left['fenced'] != right['fenced']
                        assert all(left[k] == right[k] for k in ('first', 'hold_ms', 'late'))
                    else:
                        assert left['idle'] != right['idle']
            flag = 'fenced' if arm == 'normal' else 'idle'
            counts = Counter((r['host'], r['slot'], r[flag]) for r in rows)
            assert len(counts) == 512 and set(counts.values()) == {count // 32}
        for i, row in enumerate(rows):
            assert row['host'] in names
            reason = problem(arm, row)
            if reason:
                results['failures'].append(dict(study=arm, index=i, host=row['host'], reason=reason))
            if 'error' in row or arm == 'idle':
                continue
            assert row['step'] == 'finished'
            if arm in ('normal', 'fault', 'renderer'):
                assert row['draft'] and row['edit'] and row['max_mae'] <= 1.5
                if arm == 'normal':
                    assert row['changed'] == row['late'] and row['post'] == row['at_park'] + 1
                    assert row['first'] != 'F8' or row['blocked']
                else:
                    assert row['same_keeper'] and row['one_effect']
                    assert row['still_parked'] == (row['fault'] != 'kill')
                    assert row['detached'] == row['baseline'] + 1 == row['post'] - 1
            if arm == 'boundary':
                assert row['repeat'] and row['restored']
            if arm == 'gate':
                c = row['counts']
                assert c['deferred'] == c['released'] == c['lost focus'] == 1
                assert c['old window'] == c['old writer'] == 2
                assert c['accepted'] == 12 and c['replayed'] == 6
                assert row['edits'] == 3 and c['witnessed'] == 17
                assert c['pregrant'] >= 1
    return results


if __name__ == '__main__':
    source, target = map(Path, sys.argv[1:])
    data = collect(source)
    target.write_text(json.dumps(data, separators=(',', ':'), allow_nan=False) + '\n')
    print(Counter(r['study'] for r in data['failures']))
