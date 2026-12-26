"""Physical page layout for the original catalog API. No arithmetic assumptions about application IDs."""

import json
from collections import defaultdict
from contextlib import contextmanager
from copy import copy
from itertools import batched
from zlib import crc32

from journal import Document, Relational, binding, encode
from workspace import CATALOG, COLUMNS, active

BUCKETS = 256
LAYOUT = CATALOG[:-1]
KEYS = {('Space', 'number'): 's', ('Tab', 'number'): 't', ('Pane', 'number'): 'p', ('Pane', 'title'): 'n'}
SELECT = {**KEYS, ('Tab', 'space'): 's', ('Pane', 'tab'): 't'}


def slot(key):
    # This hash selects a directory page only. Equality always checks the complete key.
    return crc32(key.encode()) % BUCKETS


def pack_catalog(state, width):
    tabs, panes = defaultdict(list), defaultdict(list)
    for tab in state['Tab']:
        tabs[tab[1]].append(tab)
    for pane in state['Pane']:
        panes[pane[1]].append(pane)
    directory = defaultdict(dict)
    for index, group in enumerate(batched(state['Space'], width), BUCKETS):
        children = [t for room in group for t in tabs[room[0]]]
        page = {'Space': group, 'Tab': children, 'Pane': [p for t in children for p in panes[t[0]]]}
        for (table, field), prefix in KEYS.items():
            column = COLUMNS[table].split().index(field)
            for row in page[table]:
                key = prefix + str(row[column])
                targets = directory[slot(key)].setdefault(key, [])
                if not targets or targets[-1] != index:
                    targets.append(index)
        yield index, encode(page)
    for index, entries in sorted(directory.items()):
        yield index, encode(entries)


class Catalog:
    def locate(self, prefix, match):
        key = prefix + str(match)
        _, directory = self.get(slot(key))
        return directory.get(key, ())

    def rows(self, table, field=None, match=None, op='eq'):
        if table == 'Change':
            return super().rows(table, field, match, op)
        assert op == 'eq'
        if field is None:
            return [tuple(row) for index, body in self.all_pages() if index >= BUCKETS
                    for row in json.loads(body)[table]]
        column = COLUMNS[table].split().index(field)
        result = []
        for index in self.locate(SELECT[table, field], match):
            _, page = self.get(index)
            result.extend(tuple(row) for row in page[table] if row[column] == match)
        return result

    def room(self, name):
        number = active(name)
        with self.reading():
            index, = self.locate('s', number)
            _, page = self.get(index)
            room, = [tuple(row) for row in page['Space'] if row[0] == number]
            tabs = sorted(tuple(row) for row in page['Tab'] if row[1] == number)
            keys = {tab[0] for tab in tabs}
            panes = sorted(tuple(row) for row in page['Pane'] if row[1] in keys)
        return {'space': room, 'tabs': tabs, 'panes': panes}

    def lookup(self, tab):
        index, = self.locate('t', tab)
        identity, page = self.get(index)
        target, = [row for row in page['Tab'] if row[0] == tab]
        return (identity, page, target), target[4]

    def edit(self, tab, revision, split, key):
        identity, page, target = key
        assert target[0] == tab
        target[3:5] = [split, revision]
        body = encode(page)
        self.overwritten = len(body.encode())
        self.replace(identity, body)

    def state(self):
        restored = {table: [] for table in LAYOUT}
        directory = {}
        with self.reading():
            for index, body in self.all_pages():
                if index < BUCKETS:
                    assert index not in directory
                    directory[index] = body
                else:
                    page = json.loads(body)
                    for table in LAYOUT:
                        restored[table].extend(map(tuple, page[table]))
            restored['Change'] = self.rows('Change')
        return {k: sorted(v) for k, v in restored.items()}, directory


class SqlPages(Catalog, Relational):
    def schema(self):
        self.create('Change')
        self.db.execute('CREATE TABLE Page (number INTEGER PRIMARY KEY, body TEXT NOT NULL)')

    def put(self, pages):
        self.db.executemany('INSERT INTO Page VALUES (?,?)', pages)

    def get(self, index):
        body, = self.db.execute('SELECT body FROM Page WHERE number=?', (index,)).fetchone()
        return index, json.loads(body)

    def replace(self, identity, body):
        assert self.db.execute('UPDATE Page SET body=? WHERE number=?', (body, identity)).rowcount == 1

    def all_pages(self):
        return self.db.execute('SELECT number, body FROM Page')

    def plans(self):
        return [self.db.execute(f'EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE {field}=?', (5,)).fetchone()[3]
                for table, field in (('Page', 'number'), ('Change', 'operation'), ('Change', 'tab'))]


class DefraPages(Catalog, Document):
    def schema(self):
        self.create('Change')
        self.consume(self.lib.add_schema(self.node, self.null, b'type Page { number: Int @index body: String }'))

    def put(self, pages):
        values = ','.join(f'{{number:{index},body:{encode(body)}}}' for index, body in pages)
        result = self.query(f'mutation {{ add_Page(input:[{values}]) {{ _docID }} }}')
        assert len(result['add_Page']) == len(pages)

    def get(self, index):
        item, = self.query(f'{{ Page(filter:{{number:{{_eq:{index}}}}}) {{ _docID body }} }}')['Page']
        return item['_docID'], json.loads(item['body'])

    def replace(self, identity, body):
        result = self.query(f'mutation {{ update_Page(docID:"{identity}",input:{{body:{encode(body)}}}) {{ _docID }} }}')
        assert result['update_Page'] == [{'_docID': identity}]

    def all_pages(self):
        for item in self.query('{ Page { number body } }')['Page']:
            yield item['number'], item['body']

    def plans(self):
        plans = []
        for table, field in (('Page', 'number'), ('Change', 'operation'), ('Change', 'tab')):
            data = self.query(f'query @explain {{ {table}(filter:{{{field}:{{_eq:5}}}}) {{ {field} }} }}')
            scan = data['explain']['operationNode'][0]['selectTopNode']['selectNode']['scanNode']
            plans.append(scan['indexName'])
        return plans


def open_pages(engine, kit, folder, new=False):
    path = folder / 'store'
    if new:
        folder.mkdir(mode=0o700)
    elif not path.exists():
        raise FileNotFoundError('missing generation')
    return SqlPages(path) if engine == 'sqlite' else DefraPages(path, binding(kit, False))


@contextmanager
def reader_handle(db):
    if isinstance(db, DefraPages):
        # CFFI transaction IDs must be thread-private. Borrow the node, not the
        # writer's transaction. Only the writer closes it, after every reader exits.
        yield copy(db)
    else:
        reader = SqlPages(db.path)
        try:
            yield reader
        finally:
            reader.close()
