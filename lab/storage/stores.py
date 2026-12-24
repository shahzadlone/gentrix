"""Native persistence for one Space, its decision and the original layout workload."""

import json
import sqlite3
import sys
from contextlib import closing, contextmanager
from functools import cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import catalogs

FIELDS = "revision operation actor answer generation stage"
SCHEMA = f"""
    type Space {{ name: String generation: Int viewer: Int }}
    type Decision {{ {" ".join(name + ": Int" for name in FIELDS.split())} }}
    type Layout {{ revision: Int split: Int }}
    type Receipt {{ operation: Int base: Int split: Int }}
""".encode()
INDEX = b'{"Name":"by_op","Fields":[{"Name":"operation","Descending":false}],"Unique":false}'


@contextmanager
def transaction(store):
    store.begin()
    try:
        yield
    except Exception:
        store.rollback()
        raise
    else:
        store.commit()


class SQL(catalogs.SQLite):
    def __init__(self, path):
        super().__init__(path)
        self.db.execute("PRAGMA busy_timeout=40")
        assert self.db.execute("PRAGMA synchronous").fetchone() == (2,)

    def init(self):
        super().init()
        self.db.executescript("""
            CREATE TABLE space (name TEXT, generation INTEGER, viewer INTEGER);
            INSERT INTO space VALUES ('Work', 1, 1);
            CREATE TABLE decision (revision INTEGER, operation INTEGER, actor INTEGER, answer INTEGER,
                                   generation INTEGER, stage INTEGER);
            INSERT INTO decision VALUES (0, 0, 0, 0, 1, 0);
        """)
        self.index(True)

    def state(self):
        (space,) = self.db.execute("SELECT * FROM space")
        (decision,) = self.db.execute("SELECT * FROM decision")
        return space, decision

    def decide(self, values):
        self.db.execute(
            "UPDATE decision SET revision=?, operation=?, actor=?, answer=?, generation=?, stage=?", values
        )

    def permissions(self, generation):
        self.db.execute("UPDATE space SET generation=?, viewer=0", (generation,))

    def index(self, create):
        self.db.execute("CREATE INDEX by_op ON receipt(operation)" if create else "DROP INDEX by_op")
        assert ("by_op" in [r[1] for r in self.db.execute("PRAGMA index_list(receipt)")]) == create

    def checkpoint(self):
        return list(self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())

    def backup(self, path):
        with closing(sqlite3.connect(path)) as target:
            self.db.backup(target)
            assert target.execute("PRAGMA integrity_check").fetchall() == [("ok",)]

    def restore(self, path):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
            source.backup(self.db)
        assert self.db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]

    def migrate(self):
        self.db.executescript(
            "BEGIN IMMEDIATE; CREATE TABLE marker (version INTEGER); INSERT INTO marker VALUES (2); COMMIT;"
        )

    def version(self):
        return self.db.execute("SELECT version FROM marker").fetchone()[0]


class Defra(catalogs.Defra):
    def schema(self):
        self.consume(self.lib.add_schema(self.node, self.null, SCHEMA))
        self.index(True)

    def init(self):
        self.schema()
        with transaction(self):
            self.query('mutation { add_Space(input: {name:"Work", generation:1, viewer:1}) { _docID } }')
            self.query("mutation { add_Layout(input: {revision:0, split:50}) { _docID } }")
            self.query(
                "mutation { add_Decision(input: {revision:0, operation:0, actor:0, answer:0, generation:1, stage:0}) { _docID } }"
            )

    def state(self):
        data = self.query(f"{{ Space {{ _docID name generation viewer }} Decision {{ _docID {FIELDS} }} }}")
        (space,) = data["Space"]
        (decision,) = data["Decision"]
        self.space_id, self.decision_id = space["_docID"], decision["_docID"]
        return (space["name"], space["generation"], space["viewer"]), tuple(
            decision[f] for f in FIELDS.split()
        )

    def decide(self, values):
        fields = ", ".join(f"{k}:{v}" for k, v in zip(FIELDS.split(), values, strict=True))
        self.query(
            f'mutation {{ update_Decision(docID:"{self.decision_id}", input:{{{fields}}}) {{ _docID }} }}'
        )

    def permissions(self, generation):
        self.query(
            f'mutation {{ update_Space(docID:"{self.space_id}", input:{{generation:{generation}, viewer:0}}) {{ _docID }} }}'
        )

    def index(self, create):
        args = self.node, self.null, b"Receipt"
        if create:
            self.consume(self.lib.create_index(*args, INDEX))
        else:
            self.consume(self.lib.delete_index(*args, b"by_op"))
        assert (b"by_op" in self.consume(self.lib.get_indexes(*args))) == create

    def checkpoint(self):
        return None  # v0.20.0 has no compaction request or progress counter in this ABI.

    def backup(self, path):
        config = json.dumps({"filepath": str(path), "collections": []}).encode()
        self.consume(self.lib.basic_export(self.node, config))

    def restore(self, path):
        self.schema()
        self.consume(self.lib.basic_import(self.node, bytes(path)))

    def migrate(self):
        self.consume(self.lib.add_schema(self.node, self.null, b"type Marker { version: Int }"))
        with transaction(self):
            self.query("mutation { add_Marker(input: {version:2}) { _docID } }")

    def version(self):
        return self.query("{ Marker { version } }")["Marker"][0]["version"]


@cache
def binding(kit, old):
    if old:
        # A separate interpreter for 0.19.0 only; the release headers are byte-identical.
        catalogs.FILES["libdefra_ffi.so"] = (
            "cc5042176c17f02d2eed6fa3c87e7bfdea676fb79c7f61c44cffed7b10f6669d"
        )
        kit = kit / "old"
    return catalogs.load_defra(kit)


def open_store(engine, kit, root, *, create=False, old=False):
    path = root / "store"
    if create:
        root.mkdir()
    elif not (path.is_file() if engine == "sqlite" else path.is_dir() and any(path.iterdir())):
        raise FileNotFoundError("missing catalog")
    return SQL(path) if engine == "sqlite" else Defra(path, binding(kit, old))
