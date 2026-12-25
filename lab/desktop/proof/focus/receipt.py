"""Serialized, disposable catalog owner. No model or terminal effects."""

import json
import os
import signal
import sys
from contextlib import closing
from pathlib import Path
from time import monotonic_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "storage"))
from stores import SQL, open_store, transaction


class Journal:
    def __init__(self, store):
        self.store = store
        self.sql = isinstance(store, SQL)

    def create(self):
        # Same opaque canonical UTF-8 bytes in both adapters. These tiny fixture
        # records deliberately have no claims about encryption or secure storage.
        if self.sql:
            self.store.db.executescript("""
            CREATE TABLE draft (revision INTEGER, payload TEXT);
            CREATE TABLE applied (op INTEGER PRIMARY KEY, payload TEXT);
            INSERT INTO draft VALUES (0, '');
            """)
        else:
            db = self.store
            db.consume(
                db.lib.add_schema(
                    db.node,
                    db.null,
                    b"""
                type Draft { revision: Int payload: String }
                type Applied { op: Int payload: String }
            """,
                )
            )
            with transaction(db):
                db.query(
                    'mutation { add_Draft(input:{revision:0, payload:""}) { _docID } }'
                )

    def records(self):
        if self.sql:
            (current,) = self.store.db.execute("SELECT revision,payload FROM draft")
            rows = list(
                self.store.db.execute("SELECT op,payload FROM applied ORDER BY op")
            )
        else:
            data = self.store.query(
                "{ Draft { _docID revision payload } Applied { op payload } }"
            )
            (draft,) = data["Draft"]
            self.doc = draft["_docID"]
            current = (draft["revision"], draft["payload"])
            rows = sorted((r["op"], r["payload"]) for r in data["Applied"])
        assert len(dict(rows)) == len(rows)
        return current, dict(rows)

    def apply(self, key, base, payload, fail=False):
        db = self.store
        with transaction(db):
            (revision, _), receipts = self.records()
            if key in receipts:
                return "seen" if receipts[key] == payload else "conflict"
            if revision != base:
                return "stale"
            if self.sql:
                db.db.execute(
                    "UPDATE draft SET revision=?,payload=?", (base + 1, payload)
                )
            else:
                db.query(
                    f'mutation {{ update_Draft(docID:"{self.doc}",input:{{revision:{base + 1},payload:"{payload}"}}) {{ _docID }} }}'
                )
            if fail:
                die("after-write")
            if self.sql:
                db.db.execute("INSERT INTO applied VALUES (?,?)", (key, payload))
            else:
                db.query(
                    f'mutation {{ add_Applied(input:{{op:{key},payload:"{payload}"}}) {{ _docID }} }}'
                )
        return "saved"


def die(marker):
    print(marker, flush=True)
    os.kill(os.getpid(), signal.SIGKILL)


def execute(root, kit, engine, step):
    drafts = json.load(sys.stdin)

    def encode(base, values):
        return (
            json.dumps(
                ["fixture-pair", base, values],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            .encode()
            .hex()
        )

    seed = encode(0, ["Ridge", "Review"])
    payload = encode(1, drafts)
    start = monotonic_ns()
    with closing(open_store(engine, kit, root, create=step == "begin")) as db:
        journal = Journal(db)
        if step == "begin":
            journal.create()
            assert journal.apply(1, 0, seed) == "saved"
            journal.apply(2, 1, payload, fail=True)
            raise AssertionError("missing precommit kill")
        with transaction(db):
            state, receipts = journal.records()
        reopen = (monotonic_ns() - start) // 1000
        if step == "retry":
            assert state == (1, seed) and receipts == {1: seed}
            assert journal.apply(2, 1, payload) == "saved"
            die("after-commit")
        assert state == (2, payload) and receipts == {1: seed, 2: payload}
        outcomes = [
            journal.apply(2, 1, payload),
            journal.apply(2, 1, encode(1, drafts[::-1])),
            journal.apply(3, 1, seed),
        ]
        assert outcomes == ["seen", "conflict", "stale"]
        with transaction(db):
            assert journal.records() == (state, receipts)
        restored = json.loads(bytes.fromhex(state[1]))
        print(
            json.dumps(
                {
                    "drafts": restored[2],
                    "revision": state[0],
                    "receipts": len(receipts),
                    "retries": outcomes,
                    "open_us": reopen,
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    root, kit, engine, step = sys.argv[1:]
    if (
        not __debug__
        or Path(root).parent != Path.home()
        or engine not in ("sqlite", "defra")
        or step not in ("begin", "retry", "resolve")
    ):
        raise RuntimeError("use isolated probe")
    execute(Path(root), Path(kit), engine, step)
