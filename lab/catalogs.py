"""Compare two embedded catalogs on disposable local data. See PLAN.md for the exact artifact."""
# /// script
# requires-python = ">=3.11"
# dependencies = ["cffi==2.0.0"]
# ///
import argparse
from contextlib import closing, contextmanager
import hashlib
import json
import math
import multiprocessing as mp
from pathlib import Path
import re
import signal
import sqlite3
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from cffi import FFI


# Only accept the matching Linux x86-64 v0.20.0 lean release pair, not an arbitrary ABI.
FILES = {
    'defra.h': 'd56b613f43ccec406e4b19187eb3643f10dee0a446bd352d1f3e8b155b256381',
    'libdefra_ffi.so': '64ee011709b74e688352456a0ebf6f2ac28b0f6b110ca9e101fb7393ea1cd934',
}


def load_defra(directory):
    for name, expected in FILES.items():
        with (directory / name).open('rb') as file:
            if hashlib.file_digest(file, 'sha256').hexdigest() != expected:
                raise ValueError(f'Expected v0.20.0 lean: {name}')
    ffi = FFI()
    header = (directory / 'defra.h').read_text()
    # cffi needs the C declarations, not preprocessor directives or C++ guards.
    ffi.cdef(re.sub(r'^(#.*|extern "C" \{|\}  // extern "C")$', '', header, flags=re.M))
    lib = ffi.dlopen(str(directory / 'libdefra_ffi.so'))
    lib.defra_init()
    return ffi, lib


class Defra:
    def __init__(self, path, binding):
        self.ffi, self.lib = binding
        self.null = self.ffi.NULL
        options = self.ffi.new('NodeInitOptions *')
        name = self.ffi.new('char[]', bytes(path))
        options.db_path = name
        result = self.lib.new_node(options[0])
        self.check(result)
        self.node = result.node_ptr

    def take(self, ptr):
        if ptr != self.null:
            try:
                return self.ffi.string(ptr)
            finally:
                self.lib.defra_free_string(ptr)

    def check(self, result):
        if result.status:
            raise RuntimeError(self.take(result.error))

    def consume(self, result):
        self.check(result)
        return self.take(result.value)

    def begin(self):
        result = self.lib.begin_txn(self.node, 0)
        self.check(result)
        self.tx = self.take(result.txn_id)

    @contextmanager
    def reader(self):
        result = self.lib.begin_txn(self.node, 1)
        self.check(result)
        tx = self.take(result.txn_id)
        try:
            yield lambda: self.query('{ Layout { revision } }', tx)['Layout'][0]['revision']
        finally:
            self.consume(self.lib.rollback_txn(self.node, tx))

    def query(self, text, tx=None):
        raw = self.consume(self.lib.exec_request_in_txn(
            self.node, self.tx if tx is None else tx, self.null, text.encode(), self.null, self.null, self.null))
        response = json.loads(raw)
        if response.get('errors'):
            raise RuntimeError(response['errors'])
        return response['data']

    def init(self):
        self.consume(self.lib.add_schema(self.node, self.null, b'''
            type Layout { revision: Int split: Int }
            type Receipt { operation: Int @index base: Int split: Int }
        '''))
        self.begin()
        self.query('mutation { add_Layout(input: {revision: 0, split: 50}) { _docID } }')
        self.commit()

    def layout(self):
        row, = self.query('{ Layout { _docID revision split } }')['Layout']
        self.doc = row['_docID']
        return row['revision'], row['split']

    def receipts(self, op=None):
        where = '' if op is None else f'(filter: {{operation: {{_eq: {op}}}}})'
        rows = self.query(f'{{ Receipt{where} {{ operation base split }} }}')['Receipt']
        return sorted((r['operation'], r['base'], r['split']) for r in rows)

    def update(self, base, split):
        self.query(f'mutation {{ update_Layout(docID: "{self.doc}", input: '
                   f'{{revision: {base + 1}, split: {split}}}) {{ _docID }} }}')

    def record(self, op, base, split):
        self.query(f'mutation {{ add_Receipt(input: {{operation: {op}, base: {base}, '
                   f'split: {split}}}) {{ _docID }} }}')

    def commit(self):
        self.consume(self.lib.commit_txn(self.node, self.tx))

    def rollback(self):
        self.consume(self.lib.rollback_txn(self.node, self.tx))

    def close(self):
        self.consume(self.lib.node_close(self.node))


class SQLite:
    def __init__(self, path):
        self.path = path
        self.db = sqlite3.connect(path, isolation_level=None)
        assert self.db.execute('PRAGMA journal_mode=WAL').fetchone() == ('wal',)
        self.db.execute('PRAGMA synchronous=FULL')

    def init(self):
        self.db.executescript('''
            CREATE TABLE layout (revision INTEGER, split INTEGER);
            CREATE TABLE receipt (operation INTEGER PRIMARY KEY, base INTEGER, split INTEGER);
            INSERT INTO layout VALUES (0, 50);
        ''')

    @contextmanager
    def reader(self):
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute('BEGIN')
            yield lambda: db.execute('SELECT revision FROM layout').fetchone()[0]

    def begin(self):
        self.db.execute('BEGIN IMMEDIATE')

    def layout(self):
        row, = self.db.execute('SELECT revision, split FROM layout')
        return row

    def receipts(self, op=None):
        if op is None:
            return self.db.execute('SELECT * FROM receipt ORDER BY operation').fetchall()
        return self.db.execute('SELECT * FROM receipt WHERE operation=?', (op,)).fetchall()

    def update(self, base, split):
        self.db.execute('UPDATE layout SET revision=?, split=?', (base + 1, split))

    def record(self, op, base, split):
        self.db.execute('INSERT INTO receipt VALUES (?, ?, ?)', (op, base, split))

    def commit(self):
        self.db.commit()

    def rollback(self):
        self.db.rollback()

    def close(self):
        self.db.close()


def apply(store, op, base, split, checkpoint=None):
    # One serial owner, two clients' competing intentions. No distributed-lock claim.
    store.begin()
    saved = store.receipts(op)
    if saved:
        store.rollback()
        return 'duplicate' if saved == [(op, base, split)] else 'conflict'
    if store.layout()[0] != base:
        store.rollback()
        return 'stale'
    store.update(base, split)
    if checkpoint:
        checkpoint('layout')
    store.record(op, base, split)
    if checkpoint:
        checkpoint('receipt')
    store.commit()
    if checkpoint:
        checkpoint('committed')
    return 'applied'


def cut_worker(path, directory, cut, barrier):
    store = Defra(path, load_defra(directory)) if directory else SQLite(path)

    def checkpoint(phase):
        if phase == cut:
            barrier.send(phase)
            barrier.recv()  # Parent kills only this disposable process at the exact cut.

    apply(store, 2, 1, 80, checkpoint)


def interrupt(path, directory, cut):
    ctx = mp.get_context('spawn')
    parent, child = ctx.Pipe()
    worker = ctx.Process(target=cut_worker, args=(path, directory, cut, child))
    worker.start()
    child.close()
    try:
        if not parent.poll(15) or parent.recv() != cut:
            raise RuntimeError(f'worker failed to reach {cut}')
    finally:
        worker.kill()
        worker.join()
        parent.close()
    assert worker.exitcode == -signal.SIGKILL


def verify(store, layout, receipts):
    store.begin()
    actual = store.layout(), store.receipts()
    store.rollback()
    assert actual == (layout, receipts), actual


def exercise(root, directory):
    binding = load_defra(directory) if directory else None

    def open_store(path):
        return Defra(path, binding) if directory else SQLite(path)

    # Both serial orders, same revision. Check both keys and the complete stored state.
    for left, right in ((30, 70), (70, 30)):
        store = open_store(root / f'order-{left}')
        store.init()
        assert apply(store, 1, 0, left) == 'applied'
        assert apply(store, 2, 0, right) == 'stale'
        assert apply(store, 1, 0, left) == 'duplicate'
        assert apply(store, 1, 0, right) == 'conflict'
        assert apply(store, 1, 1, left) == 'conflict'
        store.begin()
        store.layout()
        store.update(1, right)
        store.record(2, 1, right)
        store.rollback()
        verify(store, (1, left), [(1, 0, left)])
        store.close()

    for cut in ('layout', 'receipt', 'committed'):
        path = root / cut
        store = open_store(path)
        store.init()
        assert apply(store, 1, 0, 60) == 'applied'
        store.close()
        interrupt(path, directory, cut)
        store = open_store(path)
        prior = [(1, 0, 60)]
        both = prior + [(2, 1, 80)]
        committed = cut == 'committed'
        verify(store, (2, 80) if committed else (1, 60), both if committed else prior)
        assert apply(store, 2, 1, 80) == ('duplicate' if committed else 'applied')
        verify(store, (2, 80), both)
        store.close()

    store = open_store(root / 'reader')
    store.init()
    with store.reader() as read:
        assert read() == 0
        assert apply(store, 1, 0, 65) == 'applied'
        assert read() == 0, 'reader changed revisions mid-snapshot'
    with store.reader() as read:
        assert read() == 1
    verify(store, (1, 65), [(1, 0, 65)])
    store.close()

    path = root / 'series'
    store = open_store(path)
    store.init()
    durations = []
    expected = []
    for i in range(105):
        action = i + 1, i, 25 + i % 51
        start = perf_counter_ns()
        result = apply(store, *action)
        elapsed = perf_counter_ns() - start
        assert result == 'applied'
        if i >= 5:
            durations.append(elapsed / 1_000_000)
        expected.append(action)
    store.close()
    store = open_store(path)
    verify(store, (len(expected), expected[-1][-1]), expected)
    store.close()
    print(f'{type(store).__name__}: conflicts, rollback, 3 kill points, pinned reader, reopen passed; '
          f'{len(durations)} edits p50={median(durations):.3f} ms '
          f'p95={sorted(durations)[math.ceil(.95 * len(durations)) - 1]:.3f} ms', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release', type=Path, help='directory with v0.20.0 lean defra.h and libdefra_ffi.so')
    parser.add_argument('--scratch', type=Path, default=Path('/dev/shm'),
                        help='parent for disposable stores; default tmpfs tests process loss, not hardware durability')
    args = parser.parse_args()
    if not __debug__:
        parser.error('assertions required; disable Python optimization')
    print(f'SQLite {sqlite3.sqlite_version} vs DefraDB.rs v0.20.0 lean, serial owner, scratch={args.scratch}', flush=True)
    for library in (None, args.release.resolve()):
        with TemporaryDirectory(dir=args.scratch) as temp:
            exercise(Path(temp), library)
