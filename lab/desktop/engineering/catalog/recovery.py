"""Fresh-process loss and shadow schema upgrades. Never run the quota-filling trial."""

import json
import os
import shutil
import signal
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from time import perf_counter_ns

from workspace import CATALOG, CLIENTS, active, digest, elapsed, fixture, mutate, open_db, populate, snapshot, transaction, view
import lineage
from trial import admit, disk, fingerprint, selection

CUTS = ("mid_batch", "before_commit", "after_commit")
ACTIONS = [(2000 + i, 2 * active(name) + 1, 0, 37 + i) for i, name in enumerate(CLIENTS)]


def kill():
    os.kill(os.getpid(), signal.SIGKILL)


def cut(db, where):
    with transaction(db):
        for i, op in enumerate(ACTIONS):
            assert mutate(db, op) == "applied"
            if where == "mid_batch" and i == 6:
                kill()
        if where == "before_commit":
            kill()
    assert where == "after_commit"
    kill()


def interrupt(engine, kit, path, where):
    cmd = [sys.executable, __file__, engine, kit, path, where]
    result = subprocess.run(cmd, timeout=20, check=False)
    assert result.returncode == -signal.SIGKILL


def recover(engine, kit, root):
    before = {name: list(fixture(name)) for name in ("Space", "Tab", "Pane", "Change")}
    after = {**before, "Tab": before["Tab"].copy(), "Change": ACTIONS}
    for _, tab, _, split in ACTIONS:
        after["Tab"][tab] = (*before["Tab"][tab][:3], split, 1)
    evidence = []
    for where in CUTS:
        path = root / where
        shutil.copytree(root / "base", path)
        interrupt(engine, kit, path, where)
        start = perf_counter_ns()
        with closing(open_db(engine, kit, path)) as db:
            first = view(db, CLIENTS[0])
            active_ms = elapsed(start)
            found = snapshot(db)
            all_ms = elapsed(start)
            committed = where == "after_commit"
            assert found == (after if committed else before)
            assert first["tabs"][1] == found["Tab"][ACTIONS[0][1]]
            with transaction(db):
                retry = [mutate(db, op) for op in ACTIONS]
                assert set(retry) == ({"duplicate"} if committed else {"applied"})
        with closing(open_db(engine, kit, path)) as db:
            assert snapshot(db) == after
        evidence.append({"phase": where, "open_active_ms": active_ms, "open_all_ms": all_ms,
                         "receipts": len(found["Change"]), "replay": retry[0], "final_sha256": digest(after)})
        shutil.rmtree(path)
    return evidence


def positions(state):
    return [(tab, split * 10_000) for tab, _, _, split, _ in state["Tab"]]


def migrate(db, stop=False):
    projected = positions(snapshot(db))
    db.create("Position")
    populate(db, "Position", projected[:len(projected) // 2] if stop else projected)
    if stop:
        kill()


def upgrade(engine, kit, root):
    # Use the real contended catalog: nonuniform splits, competing revisions and receipts.
    arena = root / "upgrade"
    arena.mkdir()
    prior, candidate = arena / "v1", arena / "v2"
    shutil.copytree(root / "contended", prior)
    selection(arena, 1)
    with closing(open_db(engine, kit, prior)) as db:
        expected = snapshot(db)
    frozen = fingerprint(prior)
    shutil.copytree(prior, candidate)
    interrupt(engine, kit, candidate, "migration")
    assert admit(arena, {1}) == prior and frozen == fingerprint(prior)
    with closing(open_db(engine, kit, candidate)) as db:
        with db.reading():
            partial = sorted(db.rows("Position"))
        assert partial == positions(expected)[:len(expected["Tab"]) // 2]
    shutil.rmtree(candidate)
    started = perf_counter_ns()
    shutil.copytree(prior, candidate)
    cloned_ms = elapsed(started)
    with closing(open_db(engine, kit, candidate)) as db:
        migrate(db)
    with closing(open_db(engine, kit, candidate)) as db:
        assert snapshot(db) == expected
        with db.reading():
            assert sorted(db.rows("Position")) == positions(expected)
    selection(arena, 2)
    switched_ms = elapsed(started)
    assert admit(arena, {2}) == candidate
    try:
        admit(arena, {1})
    except ValueError:
        pass
    else:
        raise AssertionError("old application admitted a future schema")
    # Roll back only while no v2-only work has been acknowledged.
    selection(arena, 1)
    assert frozen == fingerprint(prior)
    with closing(open_db(engine, kit, admit(arena, {1}))) as db:
        assert snapshot(db) == expected
        with transaction(db):
            assert mutate(db, expected["Change"][0]) == "duplicate"
    return {"killed_positions": len(partial), "verified_positions": len(expected["Tab"]),
            "receipts_after_rollback": len(expected["Change"]), "state_sha256": digest(expected),
            "old_gate_refused": True, "frozen_unchanged": True, "clone_ms": cloned_ms,
            "clone_through_switch_ms": switched_ms, "v1": disk(prior), "v2": disk(candidate),
            "previous_engine": lineage.exercise(engine, kit, arena, fingerprint)}


def rebuild(db, state):
    db.create(*CATALOG)
    for table in CATALOG:
        populate(db, table, state[table])
    db.index_titles()


def verify_copy(engine, kit, path, expected):
    with closing(open_db(engine, kit, path)) as db:
        assert snapshot(db) == expected
        for client in CLIENTS:
            assert view(db, client)["tabs"][0][-1] == 6
        with transaction(db):
            assert mutate(db, expected["Change"][0]) == "duplicate"


def restore(engine, kit, root):
    # Portable projection of all rows; preserves application keys, not native DAGs.
    export = root / "projection"
    with closing(open_db(engine, kit, root / "contended")) as db:
        t = perf_counter_ns()
        expected = snapshot(db)
        with export.open("x") as f:
            json.dump(expected, f, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        backup_ms = elapsed(t)
    restored = root / "restored"
    t = perf_counter_ns()
    with closing(open_db(engine, kit, restored, new=True)) as db:
        rebuild(db, json.loads(export.read_bytes()))
    restore_ms = elapsed(t)
    verify_copy(engine, kit, restored, expected)
    return {"backup_ms": backup_ms, "export_bytes": export.stat().st_size, "restore_ms": restore_ms,
            "state_sha256": digest(expected), "verified_receipts": len(expected["Change"])}


if __name__ == "__main__":
    engine, kit, path, phase = sys.argv[1:]
    db = open_db(engine, Path(kit), Path(path))
    if phase == "migration":
        migrate(db, stop=True)
    else:
        cut(db, phase)
