"""Index physical terminal rows at stationary checkpoints, not input events."""

import hashlib
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from stream import COMMITTED, END, LIVE, fingerprint

DB = Path("scroll.db")
ROW = re.compile(r"ridge (\d{6})   [0-9a-f]{10}-{75}")


def physical(term, count=None):
    # Each request clamps at the top of the live grid. Exclude the overlap
    # on the last history page and append that grid exactly once.
    history, tail = term.at(1, 10**8)
    begin = 0 if count is None else max(0, history + 12 - count - 2)
    for start in range(begin, history, 12):
        size, page = term.at(1, start)
        if size != history:
            raise ValueError("moving history")
        yield from page.split("\n")[: history - start]
    yield from tail.split("\n")


def records(term, end, start=None):
    count = end - start + 1 if start is not None else None
    prev = None
    for line in physical(term, count):
        match = ROW.fullmatch(line)
        if not match:
            if line.startswith("ridge "):
                raise ValueError("malformed projection")
            continue
        n = int(match[1])
        if (prev is None and start is not None and n != start) or (
            prev is not None and n != prev + 1
        ):
            raise ValueError("misordered or missing PTY row")
        yield n, line
        prev = n
    if prev != end:
        raise ValueError("missing PTY tail")


def create():
    db = sqlite3.connect(DB)
    db.executescript("""
        PRAGMA journal_mode=DELETE;
        PRAGMA synchronous=FULL;
        PRAGMA cache_size=8;
        PRAGMA cache_spill=ON;
        CREATE TABLE history (slot INTEGER PRIMARY KEY, n INTEGER NOT NULL UNIQUE,
                              line TEXT NOT NULL, digest BLOB NOT NULL);
    """)
    return db


def append(db, rows, capacity):
    db.executemany(
        "INSERT OR REPLACE INTO history VALUES (?, ?, ?, ?)",
        (((n - 1) % capacity, n, line, fingerprint(line)) for n, line in rows),
    )


def read_journal(db, stats, capacity):
    if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
        raise ValueError("SQLite integrity")
    rows = {}
    bad = []
    previous = 0
    for slot, n, line, digest in db.execute("SELECT * FROM history ORDER BY n"):
        if slot != (n - 1) % capacity or n <= previous:
            raise ValueError("slot or sequence")
        previous = n
        match = ROW.fullmatch(line)
        if not match or int(match[1]) != n or fingerprint(line) != digest:
            bad.append(n)
            continue
        rows[n] = line
    stats.update(integrity=True, rejected=bad, committed=previous, stored=len(rows))
    if previous != COMMITTED or len(rows) + len(bad) > capacity:
        raise ValueError("transaction boundary")
    return rows


def coverage(rows, end):
    missing = []
    digest = hashlib.sha256()
    previous = 0
    for n, line in rows.items():
        if n <= previous or n > end:
            raise ValueError("unordered replay")
        if n != previous + 1:
            missing.append([previous + 1, n - 1])
        previous = n
        digest.update(fingerprint(line))
    if previous < end:
        missing.append([previous + 1, end])
    return {"rows": len(rows), "missing": missing, "sha256": digest.hexdigest()}


def recover(term, capacity, stats):
    # This is the first open after SIGKILL. A hot rollback journal belongs
    # to SQLite; never copy the main database or discard its sidecar.
    with closing(sqlite3.connect(DB)) as db:
        rows = read_journal(db, stats, capacity)
        stats["journal_first"] = next(iter(rows))
        newest = dict(records(term, END))
        first = next(iter(newest))
        overlap = 0
        merged = {n: line for n, line in rows.items() if n < first}
        stats.update(owner_first=first, owner_rows=len(newest), backfill=len(merged))
        for n, line in newest.items():
            if n in rows:
                if rows[n] != line:
                    raise ValueError("disagreeing overlap")
                overlap += 1
            merged[n] = line
        stats.update(overlap=overlap, **coverage(merged, END))
        # Repair the rolled-back tail and any lost overlap from the owner.
        # The immutable view can outlive slots displaced by this append.
        with db:
            db.executemany(
                "DELETE FROM history WHERE n=?", ((n,) for n in stats["rejected"])
            )
            append(db, ((n, v) for n, v in newest.items() if n not in rows), capacity)
    return merged


def persist_live(term, capacity):
    with closing(sqlite3.connect(DB)) as db, db:
        append(db, records(term, LIVE, END + 1), capacity)
    with closing(sqlite3.connect(DB)) as db:
        rows = {
            n: line for n, line in db.execute("SELECT n, line FROM history ORDER BY n")
        }
        if len(rows) > capacity or next(reversed(rows)) != LIVE:
            raise ValueError("live checkpoint")
        return coverage(rows, LIVE)
