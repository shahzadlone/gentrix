"""Profile complete restore, including close, then prove every consumer and receipt survived."""

import json
import os
import signal
import subprocess
import sys
from contextlib import closing, contextmanager
from itertools import batched
from pathlib import Path
from time import perf_counter_ns, process_time_ns

from journal import Rejected, admit, digest, elapsed, encode, heads, open_store, pack, seed, snapshot, transaction
from journey import NAMES

MODES = ('native', 'single', 'serial', 'indexed', 'deferred', 'packed', 'deflate')


@contextmanager
def phase(result, key):
    start = perf_counter_ns()
    yield
    result[key] = elapsed(start)


def archives(engine, kit, root, expected):
    root.mkdir()
    saved = {}
    with closing(open_store(engine, kit, root / 'source', new=True)) as db:
        db.schema()
        db.index()
        for group in batched(pack(expected, 1), 64):
            with transaction(db):
                db.append(group)
        assert encode(snapshot(db)) == encode(expected)
        with phase(saved, 'native_ms'):
            db.backup(root / 'native')
        with phase(saved, 'portable_ms'):
            with (root / 'portable').open('xb') as f:
                f.write(encode(snapshot(db)).encode())
                f.flush()
                os.fsync(f.fileno())
    for key in ('native', 'portable'):
        saved[key + '_bytes'] = (root / key).stat().st_size
    return saved


def check_views(db, expected):
    with db.reading():
        plan = db.plan()
    assert 'by_space' in plan
    times = []
    for space in range(len(NAMES)):
        start = perf_counter_ns()
        with db.reading():
            rows = db.scan(space)
            visible = heads(rows)[space]
        times.append(elapsed(start))
        assert encode(rows) == encode([item for item in expected if item[1] == space])
        assert visible == [expected[-len(NAMES) + space][0]]
    return plan, times


def trial(engine, kit, root, expected, mode, turn):
    target = root / f'{turn}-{mode}'
    result = {'mode': mode, 'turn': turn}
    cpu, start = process_time_ns(), perf_counter_ns()
    with phase(result, 'open_ms'):
        db = open_store(engine, kit, target, new=True)
    with closing(db):
        if mode == 'native':
            with phase(result, 'load_ms'):
                db.restore(root / 'native')
        else:
            with phase(result, 'schema_ms'):
                db.schema()
            if mode == 'indexed':
                with phase(result, 'index_ms'):
                    db.index()
            width = 64 if mode in ('packed', 'deflate') else 1
            with phase(result, 'load_ms'):
                rows = json.loads((root / 'portable').read_bytes())
                commit_size = 1 if mode == 'single' else 64
                for group in batched(pack(rows, width, mode == 'deflate'), commit_size):
                    with transaction(db):
                        if mode == 'serial':
                            for item in group:
                                db.append((item,))
                        else:
                            db.append(group)
        if mode not in ('native', 'indexed') or mode == 'native' and engine == 'defra':
            with phase(result, 'index_ms'):
                db.index()
        closing_at = perf_counter_ns()
    result.update(close_ms=elapsed(closing_at), restore_ms=elapsed(start),
                  cpu_ms=round((process_time_ns() - cpu) / 1e6, 4))
    files = [item.stat() for item in target.rglob('*') if item.is_file()]
    result.update(logical_bytes=sum(s.st_size for s in files), blocks_bytes=sum(s.st_blocks * 512 for s in files))
    with phase(result, 'reopen_ms'):
        db = open_store(engine, kit, target)
    with closing(db):
        result['plan'], result['views_ms'] = check_views(db, expected)
        with phase(result, 'full_ms'):
            restored = snapshot(db)
        assert encode(restored) == encode(expected)
        result['sha256'] = digest(restored)
        # The physical block key isn't the receipt. Even a retry buried in the
        # middle of a compressed block must be recognized, not appended again.
        with phase(result, 'replay_ms'):
            assert admit(db, reversed(expected)) == 0
        assert encode(snapshot(db)) == encode(expected)
    return result


def rejection(db, edits, reason):
    try:
        admit(db, edits)
    except Rejected as exc:
        assert str(exc) == reason
        return reason
    raise AssertionError('invalid batch committed')


def interrupt(engine, kit, root, data):
    initial = data['base'] + data['left']
    pending = initial + data['right']
    final = pending + data['decision']
    incoming = root / 'incoming'
    incoming.write_text(encode(data['right']))
    cuts = []
    for point in ('half', 'staged', 'committed'):
        path = root / point
        with closing(open_store(engine, kit, path, new=True)) as db:
            seed(db, initial)
        cmd = [sys.executable, __file__, engine, kit, path, incoming, point]
        worker = subprocess.run(cmd, timeout=15, check=False)
        assert worker.returncode == -signal.SIGKILL
        start = perf_counter_ns()
        with closing(open_store(engine, kit, path)) as db:
            state = snapshot(db)
            ms = elapsed(start)
            saved = point == 'committed'
            assert encode(state) == encode(pending if saved else initial)
            retried = admit(db, data['right'])
            assert retried == (0 if saved else len(data['right']))
            assert encode(snapshot(db)) == encode(pending)
            assert all(len(v) == 2 for v in heads(pending).values())
            assert admit(db, data['right']) == 0
            # Fresh decisions followed by a reused ID with different contents,
            # a decision with an absent parent, then a cross-space parent.
            row = data['right'][-1]
            forged = [*row[:-1], {**row[-1], 'width': 500}]
            decisions = data['decision']
            first = decisions[0]
            invalid = [
                rejection(db, decisions + [forged], 'receipt collision'),
                rejection(db, [[*first[:2], 99999, *first[3:]]], 'missing or foreign parent'),
                rejection(db, [[*first[:3], decisions[1][3], *first[4:]]], 'wrong decision parents'),
            ]
            assert encode(snapshot(db)) == encode(pending)
            assert admit(db, decisions) == len(decisions)
        with closing(open_store(engine, kit, path)) as db:
            restored = snapshot(db)
            assert encode(restored) == encode(final)
            check_views(db, final)
        cuts.append({'cut': point, 'reopened': len(state), 'open_read_ms': ms, 'retry_added': retried,
                     'second_added': 0, 'refused': invalid, 'sha256': digest(restored)})
    return cuts


if __name__ == '__main__':
    engine, kit, path, incoming, point = sys.argv[1:]
    with closing(open_store(engine, Path(kit), Path(path))) as db:
        admit(db, json.loads(Path(incoming).read_bytes()), point)
    raise AssertionError('did not reach cut')
