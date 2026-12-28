"""Exercise two released DefraDB.rs engines and two Rust layout readers on private disk."""

from contextlib import closing
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess as sp
import sys
import tempfile
from time import perf_counter_ns

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3]))
from desktop.engineering.advance.catalog import measure as k
from storage.stores import binding

KIT = Path(os.environ['DEFRA_KIT']).resolve()
GHOST = Path(os.environ['GHOSTTY_PREFIX']).resolve() / 'lib'
OLD, NEW = KIT / 'old', KIT
SCHEMA = b'type Workspace { revision: Int payload: String }'
BATCH, WINDOWS = 128, 8


def encode(value):
    return json.dumps(value, separators=(',', ':'))


def checksum(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def describe(reference):
    head, history = reference
    return dict(revision=head['revision'], schema=json.loads(head['payload'])['schema'],
                document=head['_docID'], payload_bytes=len(head['payload'].encode()),
                payload_sha256=hashlib.sha256(head['payload'].encode()).hexdigest(), commits=len(history),
                history_sha256=checksum(sorted(history.items())))


def release(directory):
    os.environ['LD_LIBRARY_PATH'] = f'{directory}:{GHOST}'


def check_loaded(t, directory):
    maps = Path(f'/proc/{t.owner.pid}/maps').read_text().splitlines()
    assert {line.split(maxsplit=5)[-1] for line in maps if 'libdefra_ffi.so' in line} == {
        str(directory / 'libdefra_ffi.so')}


def close(t):
    t.disconnect()
    assert t.owner.returncode == 0


def shape(head):
    layout = json.loads(head['payload'])
    ratio = layout.pop('ratio')
    assert layout['schema'] == 1 and type(ratio) is int and 25 <= ratio <= 75
    layout.update(schema=2, split=[ratio, 100 - ratio])
    return dict(head, revision=head['revision'] + 1, payload=encode(layout))


def write_head(db, head):
    if '_docID' in head:
        method = 'update_Workspace'
        prefix = 'docID:' + encode(head['_docID']) + ','
    else:
        method, prefix = 'add_Workspace', ''
    request = (f'mutation {{ {method}({prefix}input: {{revision:{head["revision"]},'
               f'payload:{encode(head["payload"])}}}) {{ _docID revision payload }} }}')
    result, = db.query(request)[method]
    assert head.items() <= result.items()
    return result


def die():
    os.kill(os.getpid(), signal.SIGKILL)


def migrate(store, original, cut=None):
    # Exclusive owner is stopped. Compare the whole v1 head inside the transaction.
    target = shape(original)
    with closing(k.catalogs.Defra(store, binding(KIT, False))) as db:
        db.begin()
        current, = db.query('{ Workspace { _docID revision payload } }')['Workspace']
        if current == target:
            db.rollback()
            return 'already applied'
        if current != original:
            db.rollback()
            return 'source changed'
        write_head(db, target)
        if cut == 'before':
            die()
        db.commit()
        if cut == 'after':
            die()
        return 'applied'


def exchange(root):
    # Both real directories exist and have the same parent. No absent-catalog interval.
    swap = ctypes.CDLL(None, use_errno=True).renameat2
    swap.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    with_dir = os.open(root, os.O_DIRECTORY)
    try:
        if swap(with_dir, b'catalog', with_dir, b'stage', 2):  # RENAME_EXCHANGE
            raise OSError(ctypes.get_errno(), 'renameat2')
    finally:
        os.close(with_dir)


def subprocess_task():
    _, action, path, point = sys.argv
    path = Path(path)
    if action == 'old':
        head, chain = k.snapshot(path, binding(KIT, True))
        print(encode([head, list(chain.items())]))
    elif action == 'migrate':
        migrate(path, json.load(sys.stdin), point)
    elif action == 'swap':
        if point == 'after':
            exchange(path)
        die()


def interrupt(action, path, point, original=None):
    child = sp.run([sys.executable, __file__, action, path, point], text=True,
                   input=encode(original), timeout=10)
    assert child.returncode == -signal.SIGKILL
    return -child.returncode


def inspect(store, old=False):
    # Even opening a native catalog can rewrite files. Never inspect the archive in place.
    with tempfile.TemporaryDirectory(dir=store.parent, prefix='probe.') as tmp:
        probe = shutil.copytree(store, Path(tmp) / 'copy')
        if old:
            raw = sp.check_output([sys.executable, __file__, 'old', probe, '-'], timeout=10)
            head, records = json.loads(raw)
            return head, {tuple(key): cid for key, cid in records}
        return k.snapshot(probe, binding(KIT, False))


def extends(previous, current, changes):
    head, history = current
    assert previous[0]['_docID'] == head['_docID']
    assert previous[0]['revision'] + changes == head['revision']
    assert previous[1].items() <= history.items() and len(history) == len(previous[1]) + 3 * changes


def verify_copy(path, manifest):
    if k.manifest(path) != manifest:
        raise ValueError('native file manifest differs')


def native(t, root):
    store, source, upgraded = t.root / 'catalog', root / 'original', root / 'upgraded'
    release(OLD)
    state = k.seed(t)
    check_loaded(t, OLD)
    for i in range(64):
        state = k.change(t, state, 32 + i % 31)
    close(t)
    store.rename(source)
    seal = k.manifest(source)
    original = inspect(source, old=True)
    assert len(original[1]) == 3 * state['revision'] and original[0]['revision'] == state['revision']
    assert json.loads(original[0]['payload'])['owner'] == t.epoch
    result = dict(original=describe(original), files=len(seal), closed=k.size(source),
                  manifest_sha256=checksum(sorted(seal.items())))

    release(NEW)
    shutil.copytree(source, store)
    verify_copy(store, seal)
    assert inspect(store) == original
    result['forward_ms'] = k.reopen(t, state)
    check_loaded(t, NEW)
    newer = k.change(t, state, 58)
    close(t)
    store.rename(upgraded)
    snapshot = inspect(upgraded)
    extends(original, snapshot, 1)
    assert json.loads(snapshot[0]['payload']) == dict(json.loads(original[0]['payload']), ratio=58)
    result['forward'] = describe(snapshot)

    # Downgrade probe on another clone, not the source or the forward path.
    release(OLD)
    shutil.copytree(upgraded, store)
    assert inspect(store, old=True) == snapshot
    result['backward_ms'] = k.reopen(t, newer)
    check_loaded(t, OLD)
    backward = k.change(t, newer, 62)
    close(t)
    reverse = inspect(store, old=True)
    extends(snapshot, reverse, 1)
    assert inspect(store) == reverse
    release(NEW)
    result['reread_ms'] = k.reopen(t, backward)
    check_loaded(t, NEW)
    close(t)
    assert inspect(store) == reverse
    result['backward'] = describe(reverse)
    shutil.rmtree(store)
    return result, state, seal, original, newer, snapshot


def conversion(t, root, candidate, state, reference):
    store = t.root / 'catalog'
    legacy = t.app[0]
    original, target = reference[0], shape(reference[0])
    cuts = {}
    for point in ('before', 'after'):
        shutil.copytree(root / 'upgraded', store)
        sig = interrupt('migrate', store, point, original)
        recovered = inspect(store)
        after = point == 'after'
        extends(reference, recovered, int(after))
        assert recovered[0] == (target if after else original)
        expected = dict(state, revision=recovered[0]['revision'])
        t.app[0] = candidate if after else legacy
        elapsed = k.reopen(t, expected)
        check_loaded(t, NEW)
        close(t)
        assert inspect(store) == recovered
        retry = migrate(store, original)
        assert retry == ('already applied' if after else 'applied')
        applied = inspect(store)
        assert applied[0] == target
        extends(reference, applied, 1)
        if after:
            assert applied == recovered
        cuts[point] = dict(signal=sig, recovered=describe(recovered), reopen_ms=elapsed,
                           retry=retry, retried_revision=applied[0]['revision'])
        if not after:
            shutil.rmtree(store)

    t.app[0] = legacy
    incompatible = k.refused(t, t.epoch, 'missing field `ratio`')
    assert inspect(store) == applied
    t.app[0] = candidate
    k.reopen(t, expected)
    stale = t.client.ask('ratio', revision=state['revision'], ratio=69)['error']
    assert 'stale' in stale
    edited = k.change(t, expected, 69)
    close(t)
    current = inspect(store)
    extends(applied, current, 1)
    assert json.loads(current[0]['payload']) == dict(json.loads(target['payload']), split=[69, 31])
    conflict = migrate(store, original)
    assert conflict == 'source changed' and inspect(store) == current
    k.reopen(t, edited)
    close(t)
    store.rename(root / 'start')

    # A shape-compatible but impossible pair must not be normalized on open.
    shutil.copytree(root / 'start', store)
    bad = dict(json.loads(current[0]['payload']), split=[69, 32])
    with closing(k.catalogs.Defra(store, binding(KIT, False))) as db:
        db.begin()
        write_head(db, dict(current[0], revision=edited['revision'] + 1, payload=encode(bad)))
        db.commit()
    invalid = inspect(store)
    corrupt = k.refused(t, t.epoch, 'inconsistent layout split')
    assert inspect(store) == invalid
    shutil.rmtree(store)
    return dict(cuts=cuts, v1_refusal=incompatible, bad_pair_refusal=corrupt,
                stale_edit=stale, late_retry=conflict, edited=describe(current)), edited, current


def sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def stable(path):
    for file in k.files(path):
        sync(file)
    sync(path)
    return k.size(path)


def fresh(stage, reference):
    head, history = reference
    stage.mkdir()
    with closing(k.catalogs.Defra(stage, binding(KIT, False))) as db:
        db.consume(db.lib.add_schema(db.node, db.null, SCHEMA))
        db.begin()
        created = write_head(db, dict(revision=head['revision'], payload=head['payload']))
        db.commit()
        db.begin()
        old = db.query('{ _commits(docID: "%s") { cid } }' % head['_docID'])['_commits']
        db.rollback()
    assert not old and created['_docID'] != head['_docID']
    sample = inspect(stage)
    assert sample[0] == created and len(sample[1]) == 3
    assert set(history.values()).isdisjoint(sample[1].values())
    return sample


def total(sizes):
    return {key: sum(item[key] for item in sizes) for key in ('files', 'bytes', 'allocated')}


def rotate(root, point, current, previous, index):
    store, stage = root / 'catalog', root / 'stage'
    start = perf_counter_ns()
    candidate = fresh(stage, current)
    point['fresh'] = stable(stage)
    point['staged_total'] = total([point['closed'], point['fresh'], *previous])
    sync(root)
    point['build_check_sync_ms'] = k.ms(start)
    native, rebuilt = k.manifest(store), k.manifest(stage)
    if index in (1, 2):
        cut = 'before' if index == 1 else 'after'
        sig = interrupt('swap', root, cut)
        swapped = cut == 'after'
        verify_copy(store, rebuilt if swapped else native)
        verify_copy(stage, native if swapped else rebuilt)
        live = inspect(store)
        assert live == (candidate if swapped else current)
        point['cut'] = dict(point=cut, signal=sig, active_commits=len(live[1]),
                            staged_commits=len(current[1] if swapped else candidate[1]))
        if not swapped:
            exchange(root)
    else:
        exchange(root)
    sync(root)
    verify_copy(store, rebuilt)
    verify_copy(stage, native)
    assert inspect(stage) == current
    return candidate


def maintenance(store, reference):
    # Isolate an ordinary open/close from the effect of the advertised downsample GC.
    seal = k.manifest(store)
    result = dict(input=stable(store), commits=len(reference[1]))
    for operation in ('reopen', 'downsample'):
        with tempfile.TemporaryDirectory(dir=store.parent) as tmp:
            clone = shutil.copytree(store, Path(tmp) / 'copy')
            verify_copy(clone, seal)
            with closing(k.catalogs.Defra(clone, binding(KIT, False))) as db:
                if operation == 'downsample':
                    reply = db.consume(db.lib.gc_downsample_histories(db.node, db.null))
                    result['reply'] = json.loads(reply)
            result[operation] = stable(clone)
            assert inspect(clone) == reference
    verify_copy(store, seal)
    return result


def repeated(t, root, state, reference, rolling):
    store, stage, reserve = (t.root / name for name in ('catalog', 'stage', 'reserve'))
    shutil.copytree(root / 'start', store)
    k.reopen(t, state)
    check_loaded(t, NEW)
    points = []
    previous = []
    for index in range(1, WINDOWS + 1):
        timings = []
        for edit in range((index - 1) * BATCH, index * BATCH):
            start = perf_counter_ns()
            state = k.change(t, state, 25 + (edit * 19) % 51)
            timings.append(k.ms(start))
        timings.sort()
        point = dict(edits=index * BATCH, live=k.size(store),
                     edit_ms_p50=timings[BATCH // 2 - 1],
                     edit_ms_p95=timings[(95 * BATCH + 99) // 100 - 1])
        point['live_total'] = total([point['live'], *previous])
        start = perf_counter_ns()
        close(t)
        point['closed'] = stable(store)
        current = inspect(store)
        extends(reference, current, BATCH)
        ratio = state['ratio']
        assert current[0]['revision'] == state['revision']
        assert json.loads(current[0]['payload']) == dict(json.loads(reference[0]['payload']),
                                                         split=[ratio, 100 - ratio])
        point['head'] = describe(current)
        if rolling:
            reference = rotate(t.root, point, current, previous, index)
            point['renewed'] = describe(reference)
        else:
            reference = current
        point['reopen_ms'] = k.reopen(t, state)
        assert 'stale' in t.client.ask('ratio', ratio=60, revision=state['revision'] - 1)['error']
        point['pause_ms'] = k.ms(start)
        if rolling:
            if previous:
                assert k.size(reserve) == previous[0]
                point['retired'] = previous[0]
                shutil.rmtree(reserve)
            stage.rename(reserve)
            sync(t.root)
            previous = [point['closed']]
            point['retained'] = total([point['fresh'], *previous])
        points.append(point)
    close(t)
    assert inspect(store) == reference
    points[-1]['final_closed'] = total([stable(store), *previous])
    if not rolling:
        points[-1]['maintenance'] = maintenance(store, reference)
    else:
        # Same-revision rollback: recover the full last window before admitting new writes.
        shutil.rmtree(store)
        shutil.copytree(reserve, store)
        verify_copy(store, k.manifest(reserve))
        assert inspect(store) == current
        points[-1]['rollback_ms'] = k.reopen(t, state)
        close(t)
        assert inspect(store) == current
        shutil.rmtree(reserve)
    shutil.rmtree(store)
    return points


def restore(t, root, seal, reference, state):
    release(OLD)
    t.app[0] = t.bin / 'gentrix-workbench'
    store, source = t.root / 'catalog', root / 'original'
    verify_copy(source, seal)
    shutil.copytree(source, store)
    largest = max(k.files(store), key=lambda p: p.stat().st_size)
    with largest.open('r+b') as stream:
        value = stream.read(1)[0]
        stream.seek(0)
        stream.write(bytes([value ^ 1]))
    try:
        verify_copy(store, seal)
    except ValueError as error:
        refusal = str(error)
    else:
        raise AssertionError('damaged copy accepted')
    shutil.rmtree(store)
    shutil.copytree(source, store)
    verify_copy(store, seal)
    assert inspect(store, old=True) == reference
    elapsed = k.reopen(t, state)
    check_loaded(t, OLD)
    close(t)
    assert inspect(store, old=True) == reference
    verify_copy(source, seal)
    return dict(rejected=refusal, revision=state['revision'], reopen_ms=elapsed,
                unchanged_archive=True, identical_head_and_history=True)


def run(binaries, candidate, root):
    binding(KIT, False)
    hashes = {name: k.digest(binaries / name) for name in ('gentrix-workbench', 'gentrix-keeper-lab', 'panes')}
    hashes.update(k.catalogs.FILES)
    hashes['old/libdefra_ffi.so'] = k.digest(OLD / 'libdefra_ffi.so')
    hashes['libghostty-vt.so'] = k.digest(GHOST / 'libghostty-vt.so')
    hashes['v2'] = k.digest(candidate)
    assert hashes['defra.h'] == k.digest(OLD / 'defra.h')
    fs = sp.check_output(['stat', '-f', '-c', '%T', root], text=True).strip()
    assert fs not in ('tmpfs', 'ramfs')
    data = dict(kernel=platform.release(), fs=fs, python=platform.python_version(),
                hashes=hashes, batch=BATCH, windows=WINDOWS)
    with k.workspace(binaries, root, 24) as t:
        data['native'], state, seal, original, newer, snapshot = native(t, root)
        data['migration'], ready, reference = conversion(t, root, candidate, newer, snapshot)
        data['control'] = repeated(t, root, ready, reference, False)
        data['rolling'] = repeated(t, root, ready, reference, True)
        branch = data['native']['backward']
        cut = data['migration']['cuts']['after']['recovered']
        assert branch['revision'] == cut['revision'] and branch['document'] == cut['document']
        assert branch['history_sha256'] != cut['history_sha256']
        assert branch['payload_sha256'] != cut['payload_sha256']
        assert len({row['renewed']['document'] for row in data['rolling']}) == WINDOWS
        for full, bounded in zip(data['control'], data['rolling'], strict=True):
            for key in ('revision', 'schema', 'payload_sha256'):
                assert full['head'][key] == bounded['head'][key]
        data['restore'] = restore(t, root, seal, original, state)
    return data


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    os.umask(0o077)
    if sys.argv[1] in ('old', 'migrate', 'swap'):
        subprocess_task()
    else:
        binaries, candidate, scratch = (Path(arg).resolve() for arg in sys.argv[1:])
        with tempfile.TemporaryDirectory(dir=scratch, prefix='up.') as tmp:
            print(json.dumps(run(binaries, candidate, Path(tmp)), indent=2))
