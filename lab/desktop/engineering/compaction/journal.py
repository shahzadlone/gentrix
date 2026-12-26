"""Immutable application receipts. Portable identity is independent of rowid and _docID."""

import base64
import json
import os
import signal
import sys
import zlib
from collections import defaultdict
from itertools import batched, groupby
from operator import itemgetter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'catalog'))
from workspace import Document, Relational, binding, digest as digest, elapsed as elapsed, transaction


def encode(value):
    return json.dumps(value, separators=(',', ':'), sort_keys=True)


def pack(rows, width, compress=False):
    for space, group in groupby(sorted(rows, key=itemgetter(1, 0)), key=itemgetter(1)):
        for chunk in batched(group, width):
            body = encode(chunk)
            if compress:
                body = 'z:' + base64.b64encode(zlib.compress(body.encode(), 1)).decode()
            yield space, chunk[0][0], body


def unpack(blocks):
    rows = []
    for space, first, body in blocks:
        raw = zlib.decompress(base64.b64decode(body[2:], validate=True)) if body.startswith('z:') else body
        chunk = json.loads(raw)
        assert first == chunk[0][0] and all(item[1] == space for item in chunk)
        rows.extend(chunk)
    return sorted(rows, key=itemgetter(0))


class SQLite(Relational):
    def schema(self):
        self.db.execute('CREATE TABLE Journal (space INTEGER NOT NULL, firstop INTEGER NOT NULL, body TEXT NOT NULL)')

    def index(self):
        self.db.execute('CREATE INDEX by_space ON Journal(space)')

    def append(self, blocks):
        self.db.executemany('INSERT INTO Journal VALUES (?,?,?)', blocks)

    def scan(self, space=None):
        query = 'SELECT space, firstop, body FROM Journal'
        return unpack(self.db.execute(query) if space is None else self.db.execute(query + ' WHERE space=?', (space,)))

    def plan(self):
        return self.db.execute('EXPLAIN QUERY PLAN SELECT * FROM Journal WHERE space=0').fetchone()[3]


class DefraDB(Document):
    def schema(self):
        schema = b'type Journal { space: Int firstop: Int body: String }'
        self.consume(self.lib.add_schema(self.node, self.null, schema))

    def index(self):
        config = b'{"Name":"by_space","Fields":[{"Name":"space","Descending":false}],"Unique":false}'
        self.consume(self.lib.create_index(self.node, self.null, b'Journal', config))

    def append(self, blocks):
        values = ','.join(f'{{space:{space},firstop:{first},body:{encode(body)}}}' for space, first, body in blocks)
        result = self.query(f'mutation {{ add_Journal(input:[{values}]) {{ _docID }} }}')
        assert len(result['add_Journal']) == len(blocks)

    def scan(self, space=None):
        where = '' if space is None else f'(filter:{{space:{{_eq:{space}}}}})'
        rows = self.query(f'{{ Journal{where} {{ space firstop body }} }}')['Journal']
        return unpack((row['space'], row['firstop'], row['body']) for row in rows)

    def plan(self):
        result = self.query('query @explain { Journal(filter:{space:{_eq:0}}) { space firstop body } }')
        return result['explain']['operationNode'][0]['selectTopNode']['selectNode']['scanNode']['indexName']


def open_store(engine, kit, folder, *, new=False):
    path = folder / 'db'
    if new:
        folder.mkdir(mode=0o700)
    elif not path.exists():
        raise FileNotFoundError('journal missing')
    if engine == 'sqlite':
        return SQLite(path)
    assert engine == 'defra'
    return DefraDB(path, binding(kit, False))


def seed(db, rows):
    db.schema()
    db.index()
    with transaction(db):
        db.append(list(pack(rows, 64)))


def snapshot(db):
    with db.reading():
        return db.scan()


class Rejected(ValueError):
    pass


def heads(rows):
    seen = {}
    active = defaultdict(set)
    for row in rows:
        op, space, parent, other, _, action, _ = row
        if op in seen:
            raise Rejected('duplicate stored receipt')
        if parent == 0:
            if action != 'create' or active[space]:
                raise Rejected('second root')
        elif seen.get(parent) != space or parent >= op:
            raise Rejected('missing or foreign parent')
        if other:
            if action != 'decision' or parent == other or active[space] != {parent, other}:
                raise Rejected('wrong decision parents')
        elif action == 'decision':
            raise Rejected('missing decision parent')
        active[space].difference_update((parent, other))
        active[space].add(op)
        seen[op] = space
    return {key: sorted(values) for key, values in active.items()}


def admit(db, incoming, cut=None):
    # A single owner validates ancestry and deduplicates against durable history
    # inside the write transaction. No in-memory cursor is trusted on restart.
    with transaction(db):
        stored = db.scan()
        known = {row[0]: row for row in stored}
        fresh = []
        for row in incoming:
            op = row[0]
            if op in known:
                if encode(known[op]) != encode(row):
                    raise Rejected('receipt collision')
            else:
                fresh.append(row)
                known[op] = row
        if fresh:
            heads(sorted(stored + fresh, key=itemgetter(0)))
            blocks = list(pack(fresh, 64))
            if cut == 'half':
                db.append(blocks[:len(blocks) // 2])
                os.kill(os.getpid(), signal.SIGKILL)
            db.append(blocks)
            if cut == 'staged':
                os.kill(os.getpid(), signal.SIGKILL)
    if cut == 'committed':
        os.kill(os.getpid(), signal.SIGKILL)
    return len(fresh)
