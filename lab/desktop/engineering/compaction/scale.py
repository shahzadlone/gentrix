"""Replay each historical winner sequence on both engines. Never rerun native import."""

import json
import math
import os
import platform
import signal
import socket
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import batched
from pathlib import Path
from threading import Barrier
from time import perf_counter_ns, process_time_ns

from journal import binding, digest, elapsed, encode, transaction
from pages import BUCKETS, SELECT, open_pages, pack_catalog, reader_handle
from workspace import CATALOG, CLIENTS, COLUMNS, active, fixture, mutate, view
from load import private_action, projection
from native_restore import project, verify_links
from trial import admit, disk, selection

HERE = Path(__file__).resolve().parent
ENGINES = ('sqlite', 'defra')
WIDTHS = (1, 20)


def reconstruct(prior):
    state = {table: list(fixture(table)) for table in CATALOG}
    for rev, winner in enumerate(prior['contend']['common_revisions']):
        for action in [*(private_action(i, rev) for i in range(len(CLIENTS))), tuple(winner)]:
            _, tab, base, split = action
            row = state['Tab'][tab]
            assert row[-1] == base
            state['Tab'][tab] = (*row[:3], split, base + 1)
            state['Change'].append(action)
    state['Change'].sort()
    native = prior['restore']['native']
    assert {k: len(v) for k, v in state.items()} == native['counts']
    assert digest(state) == prior['contend']['state_sha256'] == native['sha256']
    assert verify_links(state) == native['verified_links']
    return state


def restore(engine, kit, target, archive, width, interrupt=False):
    start, cpu = perf_counter_ns(), process_time_ns()
    with closing(open_pages(engine, kit, target, new=True)) as db:
        db.schema()
        stats = {'open_schema_ms': elapsed(start)}
        tick = perf_counter_ns()
        data = json.loads(archive.read_bytes())
        data_pages = math.ceil(len(data['Space']) / width)
        stats['read_json_ms'] = elapsed(tick)
        tick = perf_counter_ns()
        committed, transactions = 0, 0
        for batch in batched(pack_catalog(data, width), 64):
            with transaction(db):
                db.put(batch)
            committed += len(batch)
            transactions += 1
            if interrupt and committed >= data_pages // 2:
                os.kill(os.getpid(), signal.SIGKILL)
        with transaction(db):
            db.insert('Change', data['Change'])
        stats.update(pack_load_ms=elapsed(tick), commits=transactions + 1, pages=data_pages,
                     buckets=committed - data_pages)
        tick = perf_counter_ns()
    stats.update(close_ms=elapsed(tick), restore_ms=elapsed(start), cpu_ms=round((process_time_ns() - cpu) / 1e6, 4),
                 retained=disk(target))
    return stats


def validate(db, expected, width, native):
    tick = perf_counter_ns()
    restored, directory = db.state()
    scanned = elapsed(tick)
    assert restored == expected and digest(restored) == native['sha256']
    assert verify_links(restored) == native['verified_links']
    assert directory == {index: body for index, body in pack_catalog(expected, width) if index < BUCKETS}
    with db.reading():
        plans = db.plans()
        assert len(plans) == 3 and all(plan and 'SCAN' not in plan for plan in plans)
    active_views = project(db)
    assert digest(active_views) == native['original_views_sha256']
    for client in CLIENTS:
        assert db.room(client) == view(db, client) == projection(expected, client)
    with transaction(db):
        assert all(mutate(db, change) == 'duplicate' for change in expected['Change'])
    # All eight old equality paths, including misses. The directory carries
    # application IDs and titles, never a guessed offset from a synthetic ID.
    selectors = {}
    with db.reading():
        for table, field in [*SELECT, ('Change', 'tab'), ('Change', 'operation')]:
            col = COLUMNS[table].split().index(field)
            source = expected[table]
            probes = [source[i][col] for i in (0, len(source) // 2, -1)] + ['missing' if field == 'title' else 999999]
            for key in probes:
                actual = sorted(db.rows(table, field, key))
                assert actual == [row for row in source if row[col] == key]
            selectors[f'{table}.{field}'] = len(probes)
    assert db.state() == (restored, directory)
    return {'sha256': digest(restored), 'views_sha256': digest(active_views), 'full_ms': scanned,
            'plans': plans, 'selectors': selectors, 'retries': len(expected['Change']),
            'directory_keys': sum(len(json.loads(body)) for body in directory.values())}


def lookup_profile(db, expected):
    wanted = [expected['Pane'][4 * active(name) + 1] for name in CLIENTS] + [None] * 3
    times = {'indexed_ms': [], 'scan_ms': []}
    for n, pane in enumerate(wanted):
        title = pane[2] if pane else f'Missing / {n}'
        for scan in ((False, True) if n in (0, len(CLIENTS) - 1, len(wanted) - 1) else (False,)):
            start = perf_counter_ns()
            with db.reading():
                rows = ([item for item in db.rows('Pane') if item[2] == title] if scan
                        else db.rows('Pane', 'title', title))
            times['scan_ms' if scan else 'indexed_ms'].append(elapsed(start))
            assert rows == ([pane] if pane else [])
    return times


def contend(db, baseline):
    # Three pinned read snapshots overlap each committed edit. The original
    # catalog has 15 partitions; Quick shares a tab, it doesn't add a 16th.
    clients = [*CLIENTS, 'quick']
    tasks = []
    for n, name in enumerate(clients):
        target = active(CLIENTS[n % len(CLIENTS)])
        tab = 2 * target
        tasks.append((20000 + n, tab, baseline['Tab'][tab][4] + int(name == 'quick'), 70 - n))
    barrier = Barrier(4, timeout=12)

    def read_worker(which):
        samples = []
        with reader_handle(db) as reader:
            for step, action in enumerate(tasks):
                op, tab, base, split = action
                pane = baseline['Pane'][2 * tab + which % 2]
                title = pane[2] if which != 2 else 'No such title'
                with reader.reading():
                    before = reader.rows('Tab', 'number', tab)
                    assert before[0][-1] == base and reader.rows('Change', 'operation', op) == []
                    barrier.wait()
                    start = perf_counter_ns()
                    hits = reader.rows('Pane', 'title', title)
                    samples.append(elapsed(start))
                    assert hits == ([pane] if which != 2 else [])
                    barrier.wait()
                    assert reader.rows('Tab', 'number', tab) == before
                    assert reader.rows('Change', 'operation', op) == []
                with reader.reading():
                    assert reader.rows('Tab', 'number', tab)[0][-2:] == (split, base + 1)
                    assert reader.rows('Change', 'operation', op) == [action]
                barrier.wait()
        return samples

    writes, payload = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        workers = [pool.submit(read_worker, i) for i in range(3)]
        for action in tasks:
            barrier.wait()
            tick = perf_counter_ns()
            with transaction(db):
                assert mutate(db, action) == 'applied'
            writes.append(elapsed(tick))
            payload.append(db.overwritten)
            barrier.wait()
            barrier.wait()
        searches = [value for worker in workers for value in worker.result()]
    after = {**baseline, 'Tab': baseline['Tab'].copy(), 'Change': baseline['Change'] + tasks}
    for _, tab, base, split in tasks:
        previous = after['Tab'][tab]
        assert previous[4] == base
        after['Tab'][tab] = (*previous[:3], split, base + 1)
    with transaction(db):
        for action in tasks:
            assert mutate(db, action) == 'duplicate'
            assert mutate(db, (*action[:3], action[3] + 1)) == 'conflict'
            assert mutate(db, (action[0] + 100, *action[1:])) == 'stale'
    assert db.state()[0] == after
    verify_links(after)
    return {'writers': clients, 'writes_ms': writes, 'body_bytes': payload, 'titles_ms': searches,
            'pinned_snapshots': len(searches), 'after_sha256': digest(after)}


def fresh(engine, kit, target, started):
    tick = perf_counter_ns()
    with closing(open_pages(engine, kit, target)) as db:
        opened = elapsed(tick)
        start = perf_counter_ns()
        first = db.room(CLIENTS[0])
        cold = elapsed(start)
        launched = elapsed(started)
        warm = []
        for _ in range(9):
            tick = perf_counter_ns()
            result = db.room(CLIENTS[0])
            warm.append(elapsed(tick))
            assert first == result
    return {'open_ms': opened, 'first_ms': cold, 'launch_ms': launched, 'warm_ms': warm, 'sha256': digest(first)}


def child(command, engine, kit, path, *args):
    return subprocess.run([sys.executable, __file__, command, engine, kit, path, *args], stdout=subprocess.PIPE,
                          timeout=30, check=False)


def crash(engine, kit, arena, archive, expected):
    selection(arena, 1)
    result = child('cut', engine, kit, arena / 'v2', archive)
    assert result.returncode == -signal.SIGKILL
    with closing(open_pages(engine, kit, arena / 'v2')) as partial:
        state, directory = partial.state()
        assert len(state['Space']) == 1088 and not directory and not state['Change']
        assert all(state[key] == expected[key][:len(state[key])] for key in CATALOG)
    selected = admit(arena, {1})
    with closing(open_pages(engine, kit, selected)) as db:
        before = db.state()[0]
        assert before == expected
    return {'partial': {key: len(rows) for key, rows in state.items()}, 'still_selected': 1,
            'original_sha256': digest(before)}


def collect(kit, root, fs):
    assert __debug__ and [name for _, name in socket.if_nameindex()] == ['lo']
    old = json.loads((HERE.parent / 'catalog' / 'results.json').read_bytes())
    binding(kit, False)
    manifest = {'kernel': platform.release(), 'arch': platform.machine(), 'filesystem': fs,
                'python': platform.python_version(), 'sqlite': sqlite3.sqlite_version, 'defra': '0.20.0 lean'}
    output = {'manifest': manifest, 'sources': {}, 'clients': list(CLIENTS), 'trials': [], 'cuts': {}, 'failures': []}
    for source in ENGINES:
        native = old[source]['restore']['native']
        expected = reconstruct(old[source])
        archive = root / source
        with archive.open('xb') as f:
            f.write(encode(expected).encode())
            f.flush()
            os.fsync(f.fileno())
        output['sources'][source] = {'native': native, 'portable_bytes': archive.stat().st_size,
                                     'winners': old[source]['contend']['common_revisions']}
        for engine in ENGINES if source == 'sqlite' else reversed(ENGINES):
            arena = root / (source + '-' + engine)
            arena.mkdir()
            for width in WIDTHS:
                generation = 1 if width == 1 else 3
                target = arena / f'v{generation}'
                print(source, engine, width, file=sys.stderr, flush=True)
                row = {'source': source, 'engine': engine, 'width': width}
                row.update(restore(engine, kit, target, archive, width))
                started = perf_counter_ns()
                probe = child('fresh', engine, kit, target, str(started))
                probe.check_returncode()
                row['fresh'] = json.loads(probe.stdout)
                assert row['fresh']['sha256'] == digest(projection(expected, CLIENTS[0]))
                with closing(open_pages(engine, kit, target)) as db:
                    row['proof'] = validate(db, expected, width, native)
                    row['lookup'] = lookup_profile(db, expected)
                if source == engine:
                    if width == 1:
                        output['cuts'][engine] = crash(engine, kit, arena, archive, expected)
                    else:
                        selection(arena, generation)
                        with closing(open_pages(engine, kit, admit(arena, {3}))) as db:
                            state = db.state()[0]
                            assert state == expected
                            output['cuts'][engine].update(selected=3, verified_sha256=digest(state))
                output['trials'].append(row)
            for row in output['trials'][-2:]:
                target = arena / ('v1' if row['width'] == 1 else 'v3')
                with closing(open_pages(engine, kit, target)) as db:
                    row['concurrent'] = contend(db, expected)
                with closing(open_pages(engine, kit, target)) as db:
                    assert digest(db.state()[0]) == row['concurrent']['after_sha256']
                row['after'] = disk(target)
        assert len({r['concurrent']['after_sha256'] for r in output['trials'] if r['source'] == source}) == 1
    return output


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    mode, *args = sys.argv[1:]
    if mode == 'cut':
        engine, kit, folder, archive = args
        restore(engine, Path(kit), Path(folder), Path(archive), 1, interrupt=True)
        raise AssertionError('missed kill point')
    if mode == 'fresh':
        engine, kit, folder, started = args
        print(encode(fresh(engine, Path(kit), Path(folder), int(started))))
    else:
        assert mode == 'measure'
        root, kit, fs = args
        print(encode(collect(Path(kit), Path(root), fs)))
