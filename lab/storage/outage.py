"""Real ENOSPC in a private 64 MiB mount. No host or user volume is filled."""

import json
import os
import select
import signal
import sqlite3
import subprocess
from contextlib import closing

from decisions import APPROVE, dispatch, intent, prepare, snapshot
from stores import open_store


def error_class(error):
    if isinstance(error, sqlite3.Error):
        return error.sqlite_errorname
    if "No space left" in str(error) or "os error 28" in str(error):
        return "ENOSPC"
    return type(error).__name__


def fail_full(engine, kit, root):
    volume = root / "quota"
    stat = os.statvfs(volume)
    assert os.path.ismount(volume) and stat.f_blocks * stat.f_frsize == 64 * 1024 * 1024
    db = open_store(engine, kit, volume / engine, create=True)
    prepare(db)
    target = volume / "backup"
    db.backup(target)
    preserved = target.read_bytes()
    with (volume / "fill").open("xb") as fill:
        fs = os.statvfs(volume)
        os.posix_fallocate(fill.fileno(), 0, fs.f_bavail * fs.f_frsize)
        assert os.statvfs(volume).f_bavail == 0
        tmp = volume / "staging"
        try:
            db.backup(tmp)
        except (RuntimeError, OSError, sqlite3.Error) as exc:
            publication = error_class(exc)
        else:
            raise AssertionError("backup appeared to succeed on a full mount")
        assert target.read_bytes() == preserved
        # Wait for the independent emergency route to finish while the store is unavailable.
        print("full", flush=True)
        assert input() == "continue"
        try:
            result = intent(db, APPROVE)
        except (RuntimeError, OSError, sqlite3.Error) as exc:
            result = error_class(exc)
        else:
            assert result == "accepted"
            dispatch(db, root / "witness")
        print(
            json.dumps(
                {"backup_error": publication, "prior_bytes_unchanged": len(preserved), "intent": result}
            ),
            flush=True,
        )
        os._exit(0)  # Don't flush the failed engine on a now-replenished filesystem.


def inspect(engine, kit, root):
    try:
        with closing(open_store(engine, kit, root / "quota" / engine)) as db:
            state = snapshot(db)
            with db.reader() as read:
                revision = read()
            return {"decision": list(state[1]), "layout_revision": revision}
    except (RuntimeError, OSError, sqlite3.Error) as exc:
        return {"reopen_error": error_class(exc)}


def stop_route():
    master, slave = os.openpty()
    try:
        with subprocess.Popen(["yes", "offline"], stdout=slave, start_new_session=True) as child:
            try:
                drained = 0
                while drained < 65536:
                    assert select.select([master], [], [], 2)[0]
                    drained += len(os.read(master, min(4096, 65536 - drained)))
                child.terminate()
                assert child.wait(timeout=2) == -signal.SIGTERM
            finally:
                if child.poll() is None:
                    child.kill()
    finally:
        os.close(master)
        os.close(slave)
    return drained


def exercise(cmd, root):
    witness = root / "witness"
    witness.write_bytes(b"")
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stdin=subprocess.PIPE, text=True) as proc:
        try:
            assert select.select([proc.stdout], [], [], 8)[0] and proc.stdout.readline().strip() == "full"
            drained = stop_route()
            output, _ = proc.communicate("continue\n", timeout=8)
            assert proc.returncode == 0
        finally:
            if proc.poll() is None:
                proc.kill()
    volume = root / "quota"
    (volume / "fill").unlink()
    for name in ("backup", "staging"):
        (volume / name).unlink(missing_ok=True)
    assert not witness.read_bytes()
    return {**json.loads(output), "pty_bytes": drained, "stop": "SIGTERM", "effects": 0}
