"""The same logical projections over SQLite WAL/FULL and embedded DefraDB.rs."""

import hashlib
import json
import sys
from contextlib import contextmanager
from itertools import batched
from pathlib import Path
from time import perf_counter_ns

LAB = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(LAB / "storage"), str(LAB / "desktop")]
from matrix.report import NAMES
from stores import SQL, Defra, binding, transaction

CLIENTS = tuple(NAMES)
PER_CLIENT = 140
KINDS = ("Terminal", "Agent", "Changes", "Browser")
# The same indexes on the same scalar fields. No engine-specific identity in the portable state.
COLUMNS = {
    "Space": "number parent title",
    "Tab": "number space title split revision",
    "Pane": "number tab title kind",
    "Change": "operation tab base split",
    "Position": "tab leftppm",
    "Chunk": "seq body",
    "Intent": "operation actor target split prior other",
    "Scalar": "target split",
}
TEXT = {"title", "kind", "body"}
INDEXED = {"number", "space", "tab", "operation", "seq", "target"}
CATALOG = ("Space", "Tab", "Pane", "Change")


def elapsed(start):
    return round((perf_counter_ns() - start) / 1_000_000, 4)


def digest(data):
    return hashlib.sha256(json.dumps(data, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def value(v):
    return json.dumps(v, ensure_ascii=False) if isinstance(v, str) else str(v)


class Relational(SQL):
    def create(self, *tables):
        with transaction(self):
            for table in tables:
                columns = COLUMNS[table].split()
                types = ", ".join(f"{k} {'TEXT' if k in TEXT else 'INTEGER'}" for k in columns)
                self.db.execute(f"CREATE TABLE {table} ({types})")
                for k in columns:
                    if k in INDEXED:
                        self.db.execute(f"CREATE INDEX {table}_{k} ON {table}({k})")

    @contextmanager
    def reading(self):
        self.db.execute("BEGIN")
        try:
            yield
        finally:
            self.rollback()

    def insert(self, table, rows):
        params = ",".join("?" for _ in COLUMNS[table].split())
        self.db.executemany(f"INSERT INTO {table} VALUES ({params})", rows)

    def rows(self, table, field=None, match=None, op="eq"):
        sql = f"SELECT * FROM {table}"
        if field is None:
            return self.db.execute(sql).fetchall()
        comp = {"eq": "=", "ge": ">="}[op]
        return self.db.execute(f"{sql} WHERE {field} {comp} ?", (match,)).fetchall()

    def lookup(self, tab):
        (saved,) = self.db.execute("SELECT rowid, revision FROM Tab WHERE number=?", (tab,))
        return saved

    def edit(self, tab, revision, split, key=None):
        field, target = ("number", tab) if key is None else ("rowid", key)
        cursor = self.db.execute(f"UPDATE Tab SET revision=?, split=? WHERE {field}=?", (revision, split, target))
        assert cursor.rowcount == 1

    def index_titles(self):
        self.db.execute("CREATE INDEX by_title ON Pane(title)")

    def plan(self, title):
        return self.db.execute("EXPLAIN QUERY PLAN SELECT * FROM Pane WHERE title=?", (title,)).fetchone()[3]

    def trim(self, stop):
        return self.db.execute("DELETE FROM Chunk WHERE seq < ?", (stop,)).rowcount


class Document(Defra):
    def create(self, *tables, indexed=True):
        types = []
        for table in tables:
            fields = " ".join(
                f"{k}: {'String' if k in TEXT else 'Int'}{' @index' if indexed and k in INDEXED else ''}"
                for k in COLUMNS[table].split()
            )
            types.append(f"type {table} {{ {fields} }}")
        self.consume(self.lib.add_schema(self.node, self.null, "\n".join(types).encode()))

    @contextmanager
    def reading(self):
        result = self.lib.begin_txn(self.node, 1)
        self.check(result)
        self.tx = self.take(result.txn_id)
        try:
            yield
        finally:
            self.rollback()

    def insert(self, table, rows):
        columns = COLUMNS[table].split()
        data = ",".join(
            "{" + ",".join(f"{k}:{value(v)}" for k, v in zip(columns, row, strict=True)) + "}"
            for row in rows
        )
        field = f"add_{table}"
        saved = self.query(f"mutation {{ {field}(input:[{data}]) {{ _docID }} }}")[field]
        assert len(saved) == len(rows)

    def rows(self, table, field=None, match=None, op="eq"):
        where = "" if field is None else f"(filter:{{{field}:{{_{op}:{value(match)}}}}})"
        columns = COLUMNS[table]
        items = self.query(f"{{ {table}{where} {{ {columns} }} }}")[table]
        keys = columns.split()
        return [tuple(row[k] for k in keys) for row in items]

    def lookup(self, tab):
        (saved,) = self.query(f"{{ Tab(filter:{{number:{{_eq:{tab}}}}}) {{ _docID revision }} }}")["Tab"]
        return saved["_docID"], saved["revision"]

    def edit(self, tab, revision, split, key=None):
        target = f"filter:{{number:{{_eq:{tab}}}}}" if key is None else f'docID:"{key}"'
        result = self.query(
            f"mutation {{ update_Tab({target}, "
            f"input:{{revision:{revision},split:{split}}}) {{ number }} }}"
        )
        assert result["update_Tab"] == [{"number": tab}]

    def index_titles(self):
        config = b'{"Name":"by_title","Fields":[{"Name":"title","Descending":false}],"Unique":false}'
        self.consume(self.lib.create_index(self.node, self.null, b"Pane", config))

    def plan(self, title):
        result = self.query(
            f"query @explain {{ Pane(filter:{{title:{{_eq:{value(title)}}}}}) {{ {COLUMNS['Pane']} }} }}"
        )
        scan = result["explain"]["operationNode"][0]["selectTopNode"]["selectNode"]["scanNode"]
        return scan.get("indexName", "SCAN Pane")

    def trim(self, stop):
        result = self.query(f"mutation {{ delete_Chunk(filter:{{seq:{{_lt:{stop}}}}}) {{seq}} }}")
        return len(result["delete_Chunk"])


def open_db(engine, kit, root, *, new=False):
    path = root / "store"
    if new:
        root.mkdir()
    elif not (path.is_file() if engine == "sqlite" else path.is_dir() and any(path.iterdir())):
        raise FileNotFoundError("catalog missing")
    return Relational(path) if engine == "sqlite" else Document(path, binding(kit, False))


def active(client):
    return CLIENTS.index(client) * PER_CLIENT + PER_CLIENT - 1


def fixture(table):
    for i, client in enumerate(CLIENTS):
        for offset in range(PER_CLIENT):
            space = i * PER_CLIENT + offset
            if table == "Space":
                yield space, space - offset % 10 if offset % 10 else -1, f"{client} / {offset}"
            for n in range(2):
                tab = 2 * space + n
                if table == "Tab":
                    yield tab, space, f"{client} / tab {tab}", 50, 0
                if table == "Pane":
                    for side in range(2):
                        pane = 2 * tab + side
                        kind = KINDS[pane % len(KINDS)]
                        yield pane, tab, f"{kind} / {client} / {pane}", kind


def populate(db, table, rows):
    for batch in batched(rows, 256):
        with transaction(db):
            db.insert(table, batch)


def view(db, client):
    space = active(client)
    with db.reading():
        (room,) = db.rows("Space", "number", space)
        tabs = sorted(db.rows("Tab", "space", space))
        panes = sorted(p for tab in tabs for p in db.rows("Pane", "tab", tab[0]))
    return {"space": room, "tabs": tabs, "panes": panes}


def snapshot(db):
    with db.reading():
        return {table: sorted(db.rows(table)) for table in CATALOG}


def mutate(db, action):
    op, target, base, split = action
    prior = db.rows("Change", "operation", op)
    if prior:
        return "duplicate" if prior == [action] else "conflict"
    key, current = db.lookup(target)
    if current != base:
        return "stale"
    db.edit(target, base + 1, split, key)
    db.insert("Change", [action])
    return "applied"
