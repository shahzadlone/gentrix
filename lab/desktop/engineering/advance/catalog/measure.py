"""Linux: qualify one K08 layout in disposable, private stores. Results on stdout."""

from collections import Counter
from contextlib import closing
import ctypes
import hashlib
import json
import mmap
import os
from pathlib import Path
import platform
import re
import select
import shutil
import signal
import subprocess as sp
import sys
import tempfile
from time import perf_counter_ns

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[3]
sys.path.insert(0, str(LAB))
import catalogs
from workbench.journey import workspace


def ms(start):
    return round((perf_counter_ns() - start) / 1e6, 3)


def digest(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def files(root):
    return sorted(p for p in root.rglob('*') if p.is_file())


def manifest(root):
    return {str(p.relative_to(root)): digest(p) for p in files(root)}


def size(root):
    stats = [p.stat() for p in files(root)]
    return dict(files=len(stats), bytes=sum(s.st_size for s in stats),
                allocated=sum(s.st_blocks for s in stats) * 512)


def evict(root):
    # Only these closed files. Verify residency without touching file data.
    mincore = ctypes.CDLL(None, use_errno=True).mincore
    mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
    resident = pages = 0
    for p in files(root):
        with p.open('rb') as f:
            n = os.fstat(f.fileno()).st_size
            if not n:
                continue
            os.fsync(f.fileno())
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_COPY) as buf:
                flags = (ctypes.c_ubyte * ((n + mmap.PAGESIZE - 1) // mmap.PAGESIZE))()
                if mincore(ctypes.addressof(ctypes.c_char.from_buffer(buf)), n, flags):
                    raise OSError(ctypes.get_errno(), 'mincore')
                resident += sum(v & 1 for v in flags)
                pages += len(flags)
    return dict(resident=resident, pages=pages)


def snapshot(path, binding):
    with closing(catalogs.Defra(path, binding)) as db:
        db.begin()
        head, = db.query('{ Workspace { _docID revision payload } }')['Workspace']
        doc = head['_docID']
        commits = db.query('{ _commits(docID: "%s") { cid height fieldName docID } }' % doc)['_commits']
        db.rollback()
    assert all(c['docID'] == doc for c in commits)
    counts = Counter(c['fieldName'] for c in commits)
    chain = {(c['fieldName'], c['height']): c['cid'] for c in commits}
    assert len(chain) == len(commits) == len(set(chain.values()))
    assert set(counts) == {'_C', 'revision', 'payload'}
    assert all((field, h) in chain for field, count in counts.items() for h in range(1, count + 1))
    return head, chain


def seed(t):
    c = t.start()
    item = c.act('launch', tool='files', host='home')['panes'][1]
    assert item['target'] == 'routes.csv'
    pane = c.act('open', pane=item['id'], pin=item['pin'])['panes'][2]['id']
    c.act('view', pane=pane, view='grid')
    state = c.act('select', pane=pane, row=1)
    assert state['panes'][2]['rows'][1][0] == 'Maple Pass'
    return state


def reopen(t, expected):
    start = perf_counter_ns()
    actual = t.start().state()
    elapsed = ms(start)
    assert not actual['writer'] and actual['grant'] == 0
    assert actual['owner'] == t.epoch
    for field in ('revision', 'ratio', 'parked', 'tools'):
        assert actual[field] == expected[field], field
    assert actual['panes'][1:] == expected['panes'][1:]
    return elapsed


def change(t, state, ratio):
    updated = t.client.act('ratio', revision=state['revision'], ratio=ratio)
    assert updated['revision'] == state['revision'] + 1 and updated['ratio'] == ratio
    return updated


def growth(t, root, binding):
    store = t.root / 'catalog'
    expected = seed(t)
    points = []
    old = {}
    original = None
    for edits in (0, 64, 128, 192):
        timings = []
        for i in range(64 if edits else 0):
            start = perf_counter_ns()
            expected = change(t, expected, 32 + (i * 7) % 31)
            timings.append(ms(start))
        t.disconnect()
        assert t.owner.returncode == 0
        probe = root / f'probe{edits}'
        shutil.copytree(store, probe)
        head, chain = snapshot(probe, binding)
        payload = json.loads(head['payload'])
        assert head['revision'] == expected['revision'] and payload['ratio'] == expected['ratio']
        assert payload['owner'] == t.epoch and payload['schema'] == 1 and len(payload['panes']) == 2
        assert old.items() <= chain.items() and len(chain) == 3 * head['revision']
        if not edits:
            original = head['_docID']
            assert original
        assert head['_docID'] == original
        old = chain
        point = dict(edits=edits, revision=head['revision'], payload_bytes=len(head['payload'].encode()),
                     counts=Counter(field for field, height in chain), closed=size(store),
                     cache=evict(store), reopen_ms=reopen(t, expected), edit_ms=timings)
        points.append(point)
    t.disconnect()
    return points, expected, (head, chain)


def backup_roundtrip(t, root, binding, expected, reference):
    store, archive = t.root / 'catalog', root / 'backup'
    manifest_before = manifest(store)
    start = perf_counter_ns()
    shutil.copytree(store, archive)
    backup_ms = ms(start)
    assert manifest(archive) == manifest_before
    reopen(t, expected)
    ahead = change(t, expected, 62)
    t.disconnect()
    assert snapshot(store, binding)[0]['revision'] == ahead['revision']
    store.rename(root / 'ahead')
    start = perf_counter_ns()
    shutil.copytree(archive, store)
    restore_ms = ms(start)
    assert manifest(store) == manifest_before
    assert snapshot(store, binding) == reference
    opened = reopen(t, expected)
    t.disconnect()
    return dict(copy_ms=backup_ms, restore_ms=restore_ms, reopen_ms=opened,
                manifest=manifest_before, closed=size(archive), advanced=ahead['revision'],
                restored=expected['revision'], identical_head_and_history=True)


def cut(t, library, point, expected, binding, reference):
    # Bare skips provider startup; no writes until the single ratio request.
    proc = sp.Popen([*t.app, 'serve', t.epoch, t.bin / 'panes', '--bare'],
                    env=dict(os.environ, LD_PRELOAD=str(library), CATALOG_CUT=point), stdout=sp.PIPE)
    t.owner = proc
    try:
        assert proc.stdout.readline().strip() == f'ready {t.epoch}'.encode()
        client = t.link()
        assert client.state()['revision'] == expected['revision']
        request = dict(op='ratio', ratio=57, revision=expected['revision'])
        client.conn.sendall((json.dumps(request) + '\n').encode())
        assert select.select([proc.stdout], [], [], 5)[0] and proc.stdout.read(1) == point.encode()
        assert not select.select([client.conn], [], [], 0)[0]
    finally:
        t.disconnect(crash=True)
    assert proc.returncode == -signal.SIGKILL
    next_state = expected if point == 'B' else dict(expected, ratio=57, revision=expected['revision'] + 1)
    elapsed = reopen(t, next_state)
    if point == 'A':
        assert 'stale' in t.client.ask(**request)['error']
    t.disconnect()
    head, chain = snapshot(t.root / 'catalog', binding)
    assert head['_docID'] == reference[0]['_docID'] and head['revision'] == next_state['revision']
    original = json.loads(reference[0]['payload'])
    assert json.loads(head['payload']) == dict(original, ratio=next_state['ratio'])
    assert reference[1].items() <= chain.items() and len(chain) == 3 * next_state['revision']
    return dict(signal=-proc.returncode, acknowledged=False, revision=next_state['revision'],
                ratio=next_state['ratio'], reopen_ms=elapsed, commits=len(chain))


def maintenance(t, root, binding, reference, expected):
    path, output = root / 'maintenance', root / 'head.json'
    shutil.copytree(root / 'backup', path)
    before = size(path)
    with closing(catalogs.Defra(path, binding)) as db:
        gc = db.consume(db.lib.gc_downsample_histories(db.node, db.null))
        assert json.loads(gc) == {}
        config = json.dumps(dict(filepath=str(output), collections=['Workspace'])).encode()
        db.consume(db.lib.basic_export(db.node, config))
    after = size(path)
    assert snapshot(path, binding) == reference
    store = t.root / 'catalog'
    store.rename(root / 'post-crash')
    store.mkdir()
    with closing(catalogs.Defra(store, binding)) as db:
        db.consume(db.lib.add_schema(db.node, db.null, b'type Workspace { revision: Int payload: String }'))
        db.consume(db.lib.basic_import(db.node, bytes(output)))
    rebuilt = size(store)
    head, chain = snapshot(store, binding)
    assert head['revision'] == reference[0]['revision'] and head['payload'] == reference[0]['payload']
    assert head['_docID'] != reference[0]['_docID'] and len(chain) == 3
    opened = reopen(t, expected)
    advanced = change(t, expected, 60)
    t.disconnect()
    reopen(t, advanced)
    t.disconnect()
    return dict(before=before, after_gc=after, gc_commits=len(reference[1]), export_bytes=output.stat().st_size,
                rebuilt=rebuilt, new_doc_id=True, rebuilt_commits=len(chain), reopened_ms=opened,
                next_revision=advanced['revision'])


def refused(t, epoch, reason):
    reply = sp.run([*t.app, 'serve', epoch, t.bin / 'panes', '--bare'],
                   capture_output=True, text=True, timeout=5)
    assert reply.returncode == 1 and not reply.stdout and reason in reply.stderr
    return reply.stderr.strip()


def boundaries(t, root, binding, reference):
    backup = root / 'backup'
    store = t.root / 'catalog'
    store.rename(root / 'rebuilt')
    invalid = refused(t, 'invalid', 'pin the exact keeper epoch')
    assert not store.exists()
    mismatch = 'catalog belongs to a different keeper or version'
    with workspace(t.bin, root, 8) as other:
        assert other.epoch != t.epoch
        second = other.root / 'catalog'
        shutil.copytree(backup, second)
        foreign = refused(other, other.epoch, mismatch)
        assert snapshot(second, binding) == reference
    shutil.copytree(backup, store)
    with closing(catalogs.Defra(store, binding)) as db:
        candidate = dict(json.loads(reference[0]['payload']), schema=2)
        payload = json.dumps(json.dumps(candidate, separators=(',', ':')))
        db.begin()
        db.query('mutation { update_Workspace(docID:"%s", input:{payload:%s}) { _docID } }'
                 % (reference[0]['_docID'], payload))
        db.commit()
    future = snapshot(store, binding)
    assert json.loads(future[0]['payload']) == candidate
    wrong_schema = refused(t, t.epoch, mismatch)
    assert snapshot(store, binding) == future
    return dict(malformed_epoch=invalid, foreign_keeper=foreign, layout_schema_2=wrong_schema)


def run(root, binaries, kit):
    binding = catalogs.load_defra(kit)
    pattern = r'gc|compact|vacuum|checkpoint|prune|flush|maint|histor|retention|rewrite|recover|export|import|snapshot'
    matched = [s for s in dir(binding[1]) if re.search(pattern, s, re.I)]
    library = root / 'cut.so'
    sp.run(['cc', '-shared', '-fPIC', '-I', kit, HERE / 'cut.c', '-ldl', '-o', library], check=True)
    pins = {name: digest(binaries / name) for name in ('gentrix-keeper-lab', 'gentrix-workbench', 'panes')}
    pins.update(catalogs.FILES)
    pins['libghostty-vt.so'] = digest(Path(os.environ['GHOSTTY_PREFIX']) / 'lib/libghostty-vt.so')
    result = dict(kernel=platform.release(), python=platform.python_version(), hashes=pins,
                  fs=sp.check_output(['stat', '-f', '-c', '%T', root], text=True).strip(),
                  abi_pattern=pattern, abi_matches=matched)
    assert result['fs'] not in ('tmpfs', 'ramfs')
    with workspace(binaries, root, 24) as t:
        points, expected, reference = growth(t, root, binding)
        result['growth'] = points
        result['backup'] = backup_roundtrip(t, root, binding, expected, reference)
        result['cuts'] = {name: cut(t, library, mark, expected, binding, reference)
                          for name, mark in [('before', 'B'), ('after', 'A')]}
        result['maintenance'] = maintenance(t, root, binding, reference, expected)
        result['refusals'] = boundaries(t, root, binding, reference)
        assert manifest(root / 'backup') == result['backup']['manifest']
    return result


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=Path(sys.argv[2]).resolve(), prefix='k08.') as tmp:
        print(json.dumps(run(Path(tmp), Path(sys.argv[1]).resolve(), Path(os.environ['DEFRA_KIT'])), indent=2))
