"""Exercise a local, transactional notebook with the real Inspect provider.

One envelope and one receipt share a commit. This is not an exactly-once
claim about a message sent to an external model or another database.
"""

import json
import os
import signal
import sqlite3
import subprocess as sp
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "inspect"))
from fixtures import PRIVATE, create
from provider import Provider


def open_db(root):
    db = sqlite3.connect(root.parent / "notebooks.sqlite", timeout=4)
    db.execute("PRAGMA synchronous=FULL")
    return db


def endpoint(root, request_id, recipient, boundary):
    db = open_db(root)
    print("ready", flush=True)
    assert input() == "deliver"
    db.execute("BEGIN IMMEDIATE")
    owner, ref, preview, revoked = db.execute(
        "SELECT recipient, pin, preview, revoked FROM approvals WHERE id=?",
        (request_id,),
    ).fetchone()
    if owner != recipient:
        return "other recipient"
    if db.execute("SELECT 1 FROM inbox WHERE id=?", (request_id,)).fetchone():
        return "receipt found"
    if revoked:
        return "revoked"
    pin = json.loads(ref)
    state, value = Provider(root, 1).resolve(pin)
    if state != "current" or json.dumps(value) != preview:
        return "source changed"
    db.execute("INSERT INTO inbox VALUES (?, ?, ?)", (request_id, owner, preview))
    if boundary == "before":
        print("before", flush=True)
        input()
    db.commit()
    if boundary == "after":
        print("after", flush=True)
        input()
    return "accepted"


def experiment(root):
    db = open_db(root)
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE approvals(id TEXT PRIMARY KEY, recipient TEXT, pin TEXT, preview TEXT, revoked INTEGER DEFAULT 0);
    CREATE TABLE inbox(id TEXT PRIMARY KEY, recipient TEXT, projected_value TEXT);
    """)
    provider = Provider(root, 1)
    pin = provider.page("JSON", 6, False)[0]["ref"]
    assert pin["selector"] == "/legs/1/height~1m"
    source = root / pin["source"]
    original = source.read_bytes()
    stamp = source.stat()
    events = []

    def approve(key, recipient):
        state, value = provider.resolve(pin)
        assert state == "current" and value == 2140
        db.execute(
            "INSERT INTO approvals(id, recipient, pin, preview) VALUES (?,?,?,?)",
            (key, recipient, json.dumps(pin), json.dumps(value)),
        )
        db.commit()

    def launch(key, target, boundary="normal"):
        p = sp.Popen(
            [sys.executable, __file__, "--endpoint", root, key, target, boundary],
            stdin=sp.PIPE,
            stdout=sp.PIPE,
            text=True,
        )
        assert p.stdout.readline().strip() == "ready"
        return p

    def settle(label, workers, expected):
        for proc in workers:
            print("deliver", file=proc.stdin, flush=True)
        outcomes = []
        for proc in workers:
            with proc:
                result = proc.stdout.readline().strip()
                if result in ("before", "after"):
                    proc.kill()
                    assert proc.wait(timeout=3) == -signal.SIGKILL
                    result = f"killed {result} commit"
                else:
                    assert proc.wait(timeout=3) == 0
                outcomes.append(result)
        assert sorted(outcomes) == sorted(expected), outcomes
        rows = db.execute("SELECT * FROM inbox ORDER BY id").fetchall()
        assert all(v == "2140" for _, _, v in rows)
        events.append({"case": label, "results": sorted(outcomes), "inbox": rows})

    for key, who in [
        ("A", "Review"),
        ("B", "Build"),
        ("C", "Review"),
        ("D", "Build"),
        ("E", "Review"),
    ]:
        approve(key, who)
    settle("Send A to Build", [launch("A", "Build")], ["other recipient"])
    staged = launch("C", "Review")
    source.write_bytes(original.replace(b"2140", b"2190"))
    os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert (
        source.stat().st_size == stamp.st_size
        and source.stat().st_mtime_ns == stamp.st_mtime_ns
    )
    settle("Change a field after approval", [staged], ["source changed"])
    assert not events[-1]["inbox"]
    source.write_bytes(original)
    revoked = launch("D", "Build")
    db.execute("UPDATE approvals SET revoked=1 WHERE id='D'")
    db.commit()
    settle("Revoke D with a receiver waiting", [revoked], ["revoked"])
    settle(
        "Kill A during the write",
        [launch("A", "Review", "before")],
        ["killed before commit"],
    )
    assert not events[-1]["inbox"]
    settle(
        "Retry A twice alongside B",
        [launch("A", "Review"), launch("A", "Review"), launch("B", "Build")],
        ["accepted", "receipt found", "accepted"],
    )
    assert events[-1]["inbox"] == [("A", "Review", "2140"), ("B", "Build", "2140")]
    settle(
        "Kill E before its acknowledgement",
        [launch("E", "Review", "after")],
        ["killed after commit"],
    )
    settle(
        "Reconnect E twice",
        [launch("E", "Review"), launch("E", "Review")],
        ["receipt found"] * 2,
    )
    assert (
        events[-2]["inbox"]
        == events[-1]["inbox"]
        == events[-3]["inbox"] + [("E", "Review", "2140")]
    )
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    db.close()
    return {"pin": pin, "events": events, "integrity": "ok"}


def run(output, control, forced):
    with tempfile.TemporaryDirectory() as scratch:
        result = experiment(create(Path(scratch)))
    for mode, path in [("baseline", control), ("force_renderer_accessibility", forced)]:
        inspections = json.loads((path / "results.json").read_text())
        assert {c["client"] for c in inspections} == {
            "qt",
            "gtk",
            "gpui",
            "electron",
            "rune",
        }
        assert all(
            len(c["trace"]) == 71 and len(c["messages"]) == 7 for c in inspections
        )
        result[mode] = {c["client"]: c["reader"] for c in inspections}
    text = json.dumps(result, indent=2)
    assert PRIVATE not in text
    output.write_text(text + "\n")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    if sys.argv[1] == "--endpoint":
        print(endpoint(Path(sys.argv[2]), *sys.argv[3:]))
    else:
        run(*map(Path, sys.argv[1:]))
