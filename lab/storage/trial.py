"""Run with run.sh. Only emit measurements, versions and public artifact digests."""

import hashlib
import json
import math
import os
import platform
import resource
import shutil
import signal
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import decisions as ops
import lineage
import outage
from stores import catalogs, open_store, transaction


def elapsed(start):
    return round((perf_counter_ns() - start) / 1_000_000, 3)


def disk(root):
    stats = [p.stat() for p in root.rglob("*") if p.is_file()]
    return {
        "logical": sum(st.st_size for st in stats),
        "allocated": sum(st.st_blocks * 512 for st in stats),
    }


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fingerprint(root):
    return {p.relative_to(root): digest(p) for p in root.rglob("*") if p.is_file()}


def series(engine, kit, root):
    path = root / "series"
    t = perf_counter_ns()
    db = open_store(engine, kit, path, create=True)
    opened = elapsed(t)
    ops.prepare(db)
    result = {"open_ms": opened, "ready_ms": elapsed(t), "initial": disk(path)}
    expected = [(1, 0, 65)]
    timings = []
    with db.reader() as read:
        assert read() == 1
        for i in range(1, 31):
            action = i + 1, i, 25 + i % 51
            start = perf_counter_ns()
            status = catalogs.apply(db, *action)
            duration = elapsed(start)
            assert status == "applied"
            if i > 5:
                timings.append(duration)
            expected.append(action)
        result["checkpoint_held"] = db.checkpoint()
        result["pinned"] = disk(path)
        assert read() == 1
    result["checkpoint_free"] = db.checkpoint()
    with db.reader() as read:
        assert read() == len(expected)
    result["released"] = disk(path)
    result.update(
        p50_ms=median(timings),
        p95_ms=sorted(timings)[math.ceil(0.95 * len(timings)) - 1],
        samples_ms=timings,
    )
    db.close()
    result["retained"] = disk(path)
    result["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    layout = (len(expected), expected[-1][-1])
    with closing(open_store(engine, kit, path)) as db:
        for create in (False, True):
            db.index(create)
            catalogs.verify(db, layout, expected)
            assert catalogs.apply(db, *expected[len(expected) // 2]) == "duplicate"
    with closing(open_store(engine, kit, path)) as db:
        catalogs.verify(db, layout, expected)
    return result


def selection(root, generation):
    with (root / "next").open("x") as f:
        f.write(str(generation))
        f.flush()
        os.fsync(f.fileno())
    os.replace(root / "next", root / "current")
    fd = os.open(root, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def admit(root, supported):
    current = int((root / "current").read_text())
    if current not in supported:
        raise ValueError("unsupported generation")
    return root / f"v{current}"


def legacy_read(engine, kit, path):
    if engine == "sqlite":
        sql = "SELECT name,generation,viewer FROM space; SELECT * FROM decision; SELECT * FROM layout; SELECT * FROM receipt;"
        out = subprocess.check_output(
            [kit / "sqlite3", "-batch", "-bail", "-readonly", path / "store", sql], text=True
        )
        return out.splitlines()
    with closing(open_store(engine, kit, path, old=True)) as db, transaction(db):
        rows = [*db.state(), db.layout(), *db.receipts()]
        return ["|".join(map(str, row)) for row in rows]


def command(engine, kit, root, scenario, *args):
    return [sys.executable, __file__, root, kit, engine, scenario, *args]


def child(*args):
    return json.loads(subprocess.check_output(command(*args), timeout=35))


def verify_backup(db):
    assert ops.snapshot(db) == (("Work", 1, 1), (1, *ops.APPROVE[:4], 3))
    catalogs.verify(db, (1, 65), [(1, 0, 65)])
    assert ops.intent(db, ops.APPROVE) == "acknowledged"


def upgrade(engine, kit, root):
    # The receipt covers an effect before backup. The old installation's grant cannot travel.
    backup = root / "snapshot"
    witness = root / "witness"
    witness.write_bytes(b"")
    with closing(open_store(engine, kit, root / "v1", create=True)) as db:
        ops.prepare(db)
        assert ops.intent(db, ops.APPROVE) == "accepted"
        ops.dispatch(db, witness)
        db.backup(backup)
        # Deliberate post-snapshot divergence: not part of the restored state.
        assert catalogs.apply(db, 2, 1, 77) == "applied"
    selection(root, 1)
    with closing(open_store(engine, kit, root / "restore", create=True)) as db:
        db.restore(backup)
        verify_backup(db)
        with transaction(db):
            db.state()
            db.permissions(2)
    with closing(open_store(engine, kit, root / "restore")) as db:
        assert ops.snapshot(db) == (("Work", 2, 0), (1, *ops.APPROVE[:4], 3))
        assert ops.intent(db, ops.APPROVE) == "retired"
        assert ops.intent(db, (41, 1, 1, 2, 0)) == "conflict"
        assert witness.read_bytes() == b"41\n"
    # Re-back up the frozen original: the first restore intentionally lacked the later edit.
    with closing(open_store(engine, kit, admit(root, {1}))) as db:
        db.backup(root / "upgrade")
    before = fingerprint(root / "v1")
    with closing(open_store(engine, kit, root / "v2", create=True)) as db:
        db.restore(root / "upgrade")
        db.migrate()
    assert admit(root, {1}) == root / "v1" and before == fingerprint(root / "v1")
    with closing(open_store(engine, kit, root / "v2")) as db:
        with transaction(db):
            assert db.version() == 2
        catalogs.verify(db, (2, 77), [(1, 0, 65), (2, 1, 77)])
        assert ops.intent(db, ops.APPROVE) == "acknowledged"
    selection(root, 2)
    assert child(engine, kit, root, "legacy_gate") == "refused"
    # Only this isolated copy is opened by an old engine, not the selected generation.
    shutil.copytree(admit(root, {2}), root / "legacy")
    old = child(engine, kit, root, "legacy_read")
    assert old[:3] == ["Work|1|1", "1|41|1|1|1|3", "2|77"]
    assert sorted(old[3:]) == ["1|0|65", "2|1|77"]
    selection(root, 1)
    assert before == fingerprint(root / "v1")
    with closing(open_store(engine, kit, admit(root, {1}))) as db:
        catalogs.verify(db, (2, 77), [(1, 0, 65), (2, 1, 77)])
        assert ops.intent(db, ops.APPROVE) == "acknowledged"
    return {
        "backup_bytes": backup.stat().st_size,
        "restored_generation": 2,
        "old_reader_on_copy": old,
        "v1_gate": "refused before open",
        "rollback_before_writes": True,
        "effects": 1,
    }


def worker(root, kit, engine, case, *args):
    if case == "series":
        return series(engine, kit, root)
    if case == "legacy_gate":
        before = fingerprint(root / "v2")
        try:
            admit(root, {1})
        except ValueError:
            assert before == fingerprint(root / "v2")
            return "refused"
        raise AssertionError("opened future format")
    if case == "legacy_read":
        return legacy_read(engine, kit, root / "legacy")
    if case == "outage":
        outage.fail_full(engine, kit, root.parent)
    if case == "inspect":
        return outage.inspect(engine, kit, root.parent)
    (cut,) = args
    path = root / cut
    witness = root / "witness"
    if case == "cut":
        witness.write_bytes(b"")
        db = open_store(engine, kit, path, create=True)
        ops.prepare(db)
        assert ops.intent(db, ops.APPROVE, cut) == "accepted"
        ops.dispatch(db, witness, cut)
        raise AssertionError("missed cut")
    assert case == "recover"
    t = perf_counter_ns()
    with closing(open_store(engine, kit, path)) as db:
        state = ops.snapshot(db)
        latency = elapsed(t)
        observed, effects = ops.recover(db, cut, witness)
    return {"cut": cut, "state": state[1], "observed": observed, "effects": effects, "read_ms": latency}


def exercise(engine, kit, root):
    root.mkdir()
    result = {"series": child(engine, kit, root, "series")}
    with closing(open_store(engine, kit, root / "race", create=True)) as db:
        ops.prepare(db)
        result["race_approve_deny"] = ops.race(db)
        ops.revoke(db)
    with closing(open_store(engine, kit, root / "race")) as db:
        assert ops.snapshot(db)[0] == ("Work", 1, 0)
    result["revoked_after_restart"] = True
    try:
        open_store(engine, kit, root / "missing")
    except FileNotFoundError:
        assert not (root / "missing").exists()
    else:
        raise AssertionError("missing catalog recreated")
    result["cuts"] = []
    for cut in ops.CUTS:
        killed = subprocess.run(command(engine, kit, root, "cut", cut), check=False, timeout=12)
        assert killed.returncode == -signal.SIGKILL
        result["cuts"].append(child(engine, kit, root, "recover", cut))
    result["upgrade"] = upgrade(engine, kit, root)
    result["lineage"] = lineage.exercise(engine, kit, root, fingerprint)
    result["outage"] = outage.exercise(command(engine, kit, root, "outage"), root.parent)
    result["outage"]["after_space_returned"] = child(engine, kit, root, "inspect")
    return result


def run(root, kit, fs):
    assert sqlite3.sqlite_version == "3.54.1"
    hashes = {
        name: digest(kit / name)
        for name in ("sqlite3", "libdefra_ffi.so", "old/libdefra_ffi.so", "defra.h")
    }
    assert hashes["sqlite3"] == "0730506bb157309fa882e6023fe99d002430c87c2a9c3de30c4447aa43b90dfb"
    with closing(sqlite3.connect(":memory:")) as db:
        (source_id,) = db.execute("SELECT sqlite_source_id()").fetchone()
    manifest = {
        "python": platform.python_version(),
        "linux": platform.release(),
        "libc": platform.libc_ver(),
        "arch": platform.machine(),
        "filesystem": fs,
        "sqlite": sqlite3.sqlite_version,
        "source_id": source_id,
        "sqlite_old": subprocess.check_output([kit / "sqlite3", "-version"], text=True).split()[0],
        "defra": "0.20.0 lean",
        "defra_old": "0.19.0",
        "sha256": hashes,
    }
    return {
        "manifest": manifest,
        **{engine: exercise(engine, kit, root / engine) for engine in ("sqlite", "defra")},
    }


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    root, kit = map(Path, sys.argv[1:3])
    if len(sys.argv) == 4:
        print(json.dumps(run(root, kit, sys.argv[3]), indent=2))
    else:
        print(json.dumps(worker(root, kit, *sys.argv[3:])))
