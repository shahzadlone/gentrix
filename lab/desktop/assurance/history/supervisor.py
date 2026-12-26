"""Fault injector. Retain descriptors across reader changes, never replay from the observer."""

import argparse
import ctypes
import hashlib
import json
import sqlite3
import sys
import traceback
from contextlib import contextmanager
from pathlib import Path
from subprocess import PIPE, Popen, SubprocessError
from time import monotonic

import psutil
from attachment import HERE, Surface, ms, private, require, wait_for
from jobs import NEXT
from runner import CLIENTS, cut_pair, lines, receive, running, session
from stream import BLOCKED, CAPACITY, COMMITTED, END, LIVE


@contextmanager
def actor(role, owner, work, log, packages, row):
    row["phase"] = role
    fds = owner.stdout.fileno(), owner.stdin.fileno()
    argv = [
        sys.executable,
        str(HERE / "attachment.py"),
        role,
        row["name"],
        str(packages),
        row["mode"],
        row["control"],
        *map(str, fds),
    ]
    with Popen(
        argv,
        cwd=work,
        stdout=PIPE,
        stderr=log,
        bufsize=0,
        pass_fds=fds,
        start_new_session=True,
    ) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def stage(proc, expected):
    msg = receive(proc)
    require(msg.pop("stage") == expected, "unexpected recorder state")
    return msg


def presenter(proc):
    view = psutil.Process(stage(proc, "presenter")["pid"])
    require(view.ppid() == proc.pid, "presenter parent")
    return view


def stopped(proc):
    wait_for(lambda: proc.status() == psutil.STATUS_STOPPED, "reader stop")


def same_jobs(message, jobs):
    require(
        message.pop("jobs") == [p.pid for p in jobs] and all(map(running, jobs)),
        "different PTY jobs",
    )


def interrupt(screen, work, row, spawn):
    with spawn("initial") as old:
        view = presenter(old)
        msg = stage(old, "attached")
        jobs = [psutil.Process(pid) for pid in msg["jobs"]]
        row["warm"] = msg["pixels"]
        broker = psutil.Process(old.pid)
        stopped(broker)
        view.suspend()
        stopped(view)
        start = monotonic()
        with spawn("recorder") as recorder:
            checkpoints = row["checkpoints"] = []
            for _ in range(4):
                point = stage(recorder, "checkpoint")
                checkpoints.append(point)
                if point["end"] == BLOCKED:
                    row["blocked_ms"] = ms(start)
                    require(
                        broker.status() == view.status() == psutil.STATUS_STOPPED,
                        "unblocked viewer",
                    )
                    cut_pair(old, view, screen, msg["window"], work, False, row)
                    (work / "detached").touch()
            row["dirty"] = stage(recorder, "dirty")
            stopped(psutil.Process(recorder.pid))
            recorder.kill()
            row["recorder_exit"] = recorder.wait(timeout=3)
            require(
                row["recorder_exit"] == -9 and row["dirty"]["sidecar"] > 0,
                "dirty interruption",
            )
            require(all(map(running, jobs)), "lost PTYs")
    return old.pid, view.pid, jobs


def check_oracle(oracle, output, end, expected):
    require(output["missing"] == expected, "wrong gap")
    h = hashlib.sha256()
    prev = count = 0
    for first, last in [*expected, (end + 1, end + 1)]:
        count += first - 1 - prev
        h.update(oracle[prev * 32 : (first - 1) * 32])
        prev = last
    output["source_sha256"] = h.hexdigest()
    require(
        count == output["rows"] and h.hexdigest() == output["sha256"], "source mismatch"
    )


def audit(work, row):
    oracle = memoryview((work / "oracle").read_bytes())
    require(len(oracle) == LIVE * 32, "missing source evidence")
    cap = CAPACITY[row["mode"]]
    hole = [[1024, 1024]] if row["control"] in ("hole", "damage") else []
    missing = [[1, COMMITTED - cap]] if cap < COMMITTED else hole
    persisted = [[1, LIVE - cap]] if cap < LIVE else hole
    replay = row["replay"]
    check_oracle(oracle, replay, END, missing)
    check_oracle(oracle, row["live"]["persisted"], LIVE, persisted)
    require(
        replay["rejected"] == ([1024] if row["control"] == "damage" else []),
        "corruption detection",
    )
    require(
        replay["overlap"] and replay["backfill"] and replay["owner_first"] > 1024,
        "no backfill pressure",
    )
    require(row["review"]["marker"] == bool(missing), "gap visibility")
    row["source_match"] = True
    row["attempts"] = lines(work / "attempts")
    row["commits"] = lines(work / "commits")
    require(
        row["attempts"] == row["commits"] == [NEXT] and not lines(work / "rejected"),
        "unexpected input",
    )
    require(
        row["review"]["latest"] == row["review"]["returned"], "changed return pixels"
    )


def trial(work, log, screen, packages, row):
    with session(work, log, row) as owner:
        (work / "stream.py").symlink_to(HERE / "stream.py")

        def spawn(role):
            return actor(role, owner, work, log, packages, row)

        broker, presenter_pid, jobs = interrupt(screen, work, row, spawn)
        start = monotonic()
        with spawn("replace") as new:
            row["replay"] = stage(new, "replay")
            view = presenter(new)
            require(new.pid != broker and view.pid != presenter_pid, "stale processes")
            for key in ("review", "live"):
                row["phase"] = key
                msg = stage(new, key)
                same_jobs(msg, jobs)
                row[key] = msg
                row[key + "_ms"] = ms(start)
            row["same_jobs"] = True
            stage(new, "closed")
            require(new.wait(timeout=4) == 0, "broker exit")
    row["phase"] = "audit"
    audit(work, row)
    require(row["owner_exit"] == 0 and not row["cleanup"]["forced"], "cleanup")
    row["phase"] = "complete"


def run(args):
    private()
    require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "cannot subreap")
    screen = Surface()
    mode = "wrap" if screen.conn.get_display_name() == ":808" else "complete"
    names = args.names or (["slint"] if args.controls else CLIENTS)
    require(
        set(names) <= set(CLIENTS) and (not args.controls or mode == "complete"),
        "invalid cell",
    )
    result = {"mode": mode, "sqlite": sqlite3.sqlite_version, "runs": []}
    with (args.out / "private.log").open("w") as log:
        for name in reversed(names) if mode == "wrap" else names:
            for control in (
                ["hole", "overlap", "damage"] if args.controls else ["primary"]
            ):
                row = {"name": name, "mode": mode, "control": control, "phase": "start"}
                result["runs"].append(row)
                try:
                    trial(
                        args.out / f"{name}-{control}", log, screen, args.packages, row
                    )
                except (
                    OSError,
                    ValueError,
                    AssertionError,
                    SubprocessError,
                    psutil.Error,
                ) as exc:
                    traceback.print_exc(file=log)
                    log.flush()
                    row["error"] = type(exc).__name__
                    if type(exc) in (TimeoutError, ValueError):
                        row["reason"] = str(exc)[:70]
                print(
                    mode,
                    name,
                    control,
                    row["phase"],
                    row.get("reason", row.get("review_ms")),
                    flush=True,
                )
                (args.out / "results.json").write_text(
                    json.dumps(result, indent=2) + "\n"
                )
    screen.conn.close()
    return any(r["phase"] != "complete" for r in result["runs"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("packages", type=Path)
    parser.add_argument("--controls", action="store_true")
    parser.add_argument("names", nargs="*")
    sys.exit(run(parser.parse_intermixed_args()))
