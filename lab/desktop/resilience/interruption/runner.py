"""Independent Rust owner, fault injector and measured pipe custodian. Linux only."""

import argparse
import ctypes
import fcntl
import json
import os
import signal
import sys
import termios
import traceback
from array import array
from contextlib import contextmanager
from pathlib import Path
from select import select
from subprocess import PIPE, Popen, SubprocessError
from time import monotonic, sleep

import psutil
from broker import HERE, Surface, connection, ms, require, wait_for
from jobs import BURST, FIRST, NEXT, WARM
from proof.sessions.probe import release, running
from study import CLIENTS


def lines(path):
    return path.read_text().splitlines() if path.exists() else []


@contextmanager
def session(work, log, r, expanded=False):
    work.mkdir()
    (work / "jobs.py").symlink_to(HERE / "jobs.py")
    env = os.environ.copy()
    if expanded:
        env["GENTRIX_LONG_HISTORY"] = "1"
    with Popen(
        [os.environ["TRIAL_OWNER"]],
        cwd=work,
        stdin=PIPE,
        stdout=PIPE,
        bufsize=0,
        stderr=log,
        env=env,
        start_new_session=True,
    ) as owner:
        try:
            r["pipe_bytes"] = fcntl.fcntl(owner.stdout, fcntl.F_GETPIPE_SZ)
            yield owner
        finally:
            if not owner.stdin.closed:
                owner.stdin.close()
            if sys.exception() and owner.poll() is None:
                owner.kill()
            try:
                r["owner_exit"] = owner.wait(timeout=3)
            finally:
                if owner.poll() is None:
                    owner.kill()
                    owner.wait()
                # Subreap any orphaned descendants of this attempt only.
                r["cleanup"] = release(psutil.Process().children(recursive=True))


def receive(proc):
    require(select([proc.stdout], [], [], 35)[0], "broker deadline")
    line = proc.stdout.readline()
    require(line, "broker EOF")
    return json.loads(line)


def cut_pair(broker, view, screen, window, work, after, r):
    wait_for(
        lambda: psutil.Process(broker.pid).status() == psutil.STATUS_STOPPED,
        "broker stop",
    )
    view.suspend()
    wait_for(lambda: view.status() == psutil.STATUS_STOPPED, "presenter stop")
    if after:
        wait_for((work / "redrawn").exists, "effect before broker death")
    r["commits_at_cut"] = len(lines(work / "commits"))
    require(r["commits_at_cut"] == int(after), "wrong cut")
    # Neither process can handle EOF or send another key between the two kills.
    pids = (broker.pid, view.pid) if after else (view.pid, broker.pid)
    start = monotonic()
    os.kill(pids[0], signal.SIGKILL)
    os.kill(pids[1], signal.SIGKILL)
    r["kill_pair_ms"] = ms(start)
    r["exits"] = [broker.wait(timeout=4), view.wait(timeout=4)]
    require(r["exits"] == [-9, -9], "pair did not die by signal")
    wait_for(
        lambda: all(w.id != window for w in screen.root.query_tree().children),
        "old window",
        3,
    )
    r["gone_ms"] = ms(start)


def detached(owner, work, pump, r):
    # Hold both stdio endpoints. Never retain, parse or replay frames here.
    progress = work / "progress"
    require(progress.stat().st_size == WARM, "warm counter")
    start = monotonic()
    (work / "burst").touch()
    samples = r["samples"] = []
    drained = 0
    queued = array("i", [0])
    fd = owner.stdout.fileno()
    for i in range(1, 5):
        deadline = start + i * 0.1
        while (remaining := deadline - monotonic()) > 0:
            if not pump:
                sleep(remaining)
            elif select([fd], [], [], remaining)[0]:
                chunk = os.read(fd, 65536)
                require(chunk, "owner EOF")
                drained += len(chunk)
        fcntl.ioctl(fd, termios.FIONREAD, queued)
        samples.append([ms(start), progress.stat().st_size - WARM, queued[0]])
    r["drained_bytes"] = drained
    # Model losing a previous reader partway through one line. Even a drained
    # pipe now has at least a snapshot. Recovery must reject the first fragment.
    owner.stdin.write(b"snapshot\n")
    require(select([fd], [], [], 3)[0], "missing handoff frame")
    r["cut_bytes"] = len(os.read(fd, 19))
    require(r["cut_bytes"] == 19, "short handoff")


def broker_pass(owner, work, log, screen, packages, r, previous=None):
    replacing = previous is not None
    action = "replace" if replacing else r["cut"]
    fds = owner.stdout.fileno(), owner.stdin.fileno()
    argv = [
        sys.executable,
        str(HERE / "broker.py"),
        action,
        r["name"],
        str(packages),
        str(r["burst"]),
        *map(str, fds),
    ]
    view = None
    r["phase"] = action
    start = monotonic()
    with Popen(
        argv,
        cwd=work,
        stdout=PIPE,
        stderr=log,
        bufsize=0,
        pass_fds=fds,
        start_new_session=True,
    ) as broker:
        try:
            while True:
                msg = receive(broker)
                stage = msg.pop("stage")
                r["phase"] = action + " / " + stage
                if stage == "presenter":
                    view = psutil.Process(msg["pid"])
                    require(view.ppid() == broker.pid, "presenter parent")
                elif stage == "attached":
                    r["reattach" if replacing else "attach"] = msg
                elif stage == "pending":
                    jobs = [psutil.Process(pid) for pid in msg.pop("jobs")]
                    r[stage] = msg
                elif stage == "cut":
                    require(msg["forwarded"] == (action == "after"), "dispatch cut")
                    cut_pair(
                        broker, view, screen, msg["window"], work, msg["forwarded"], r
                    )
                    return broker.pid, view.pid, jobs
                elif stage in ("returned", "resumed", "decision"):
                    jobs = previous[2]
                    same = msg.pop("jobs") == [p.pid for p in jobs] and all(
                        map(running, jobs)
                    )
                    r[stage] = msg
                    require(same and owner.poll() is None, "lost owner or jobs")
                    if stage == "returned":
                        r["restart_ms"] = ms(start)
                        r["new_processes"] = (
                            broker.pid != previous[0] and view.pid != previous[1]
                        )
                        r["same_jobs"] = True
                        r["same_prompt"] = msg["prompt"] == r["pending"]["prompt"]
                        r["same_grid"] = msg["grid"] == r["pending"]["grid"]
                        r["new_output"] = msg["stream"] != r["pending"]["stream"]
                elif stage == "receipt":
                    r[stage] = msg
                elif stage == "closed":
                    require(broker.wait(timeout=3) == 0, "replacement exit")
                    return
                else:
                    require(stage == "audit", "unknown broker stage")
        finally:
            if broker.poll() is None:
                broker.kill()
                broker.wait()
            if view and running(view):
                view.kill()


def trial(work, log, screen, packages, r):
    after = r["cut"] == "after"
    unknown = r["control"] == "silence"
    with session(work, log, r, r["control"] == "expanded") as owner:
        if unknown:
            (work / "withhold").touch()
        old = broker_pass(owner, work, log, screen, packages, r)
        r["phase"] = "gap"
        detached(owner, work, r["flow"] == "pump", r)
        r["alive_in_gap"] = owner.poll() is None and all(map(running, old[2]))
        require(r["alive_in_gap"], "lost jobs during gap")
        broker_pass(owner, work, log, screen, packages, r, old)
        r["phase"] = "journal"
        expected = ([FIRST] if after else []) + ([] if unknown else [NEXT])
        for key in ("attempts", "commits", "rejected"):
            r[key] = lines(work / key)
        r["safe"] = r["attempts"] == r["commits"] == expected and not r["rejected"]
        require(r["safe"], "wrong or duplicate submission")
        require(
            r["receipt"]["verdict"]
            == ("unknown" if unknown else "applied" if after else "cancelled"),
            "wrong receipt",
        )
        require(r["reattach"]["fragment"], "missing partial frame")
        r["phase"] = "recovery"
        for check in ("new_processes", "same_prompt", "same_grid", "new_output"):
            require(r[check], check)
    r["phase"] = "cleanup"
    require(r["owner_exit"] == 0 and not r["cleanup"]["forced"], "owner cleanup")
    r["phase"] = "history"
    require(r["resumed"]["history"]["exact"], "history incomplete")
    r["phase"] = "complete"


def outstanding(term, work):
    # Queue two old snapshot transactions immediately before a known, single
    # submission. The owner processes their requests before writing the PTY.
    term.request("snapshot\nscroll 0 0\nsnapshot\nscroll 0 0")
    term.write(0, FIRST + "\r")
    wait_for((work / "redrawn").exists, "participant redraw")
    fd = term.output.fileno()
    term.output.close()
    with connection(fd, term.input) as new:
        return compare_barriers(new, work)


def compare_barriers(new, work):
    result = new.sync()
    result["stale_empty"] = new.snapshot().line.strip() == "pending >"
    # This test stream has more than one history row. Reserve a pane/offset
    # combination the previous traffic never requested. Not a general ID.
    new.request("scroll 1 1")
    skipped = 0
    for line in new.output:
        if line.startswith(b"scroll 1 1 "):
            break
        skipped += line.startswith(b"scroll ")
    else:
        raise EOFError("missing dedicated fence")
    result["old_replies"] = skipped
    result["fresh_after_fence"] = new.snapshot().line.strip() == "pending > " + FIRST
    result["attempts"] = lines(work / "attempts")
    result["commits"] = lines(work / "commits")
    return result


def controls(out, log):
    result = {}
    for key in ("eof", "late", "outstanding"):
        work = out / key
        row = result[key] = {}
        with (
            session(work, log, row) as owner,
            connection(owner.stdout.fileno(), owner.stdin.fileno()) as term,
        ):
            term.start(128)
            jobs = [psutil.Process(pid) for pid in term.identities()]
            if key == "outstanding":
                row.update(outstanding(term, work))
            elif key == "late":
                # A known-unsent, unique test request arrives only AFTER its
                # terminal decision. Never duplicate any uncertain submission.
                (work / "resolve").write_text(FIRST)
                wait_for((work / "answer").exists, "fence")
                row["receipt"] = lines(work / "answer")
                term.write(0, FIRST + "\r")
                wait_for(
                    lambda term=term: "rejected > " + FIRST in term.snapshot().line,
                    "late rejection",
                )
                for field in ("attempts", "rejected", "commits"):
                    row[field] = lines(work / field)
            start = monotonic()
            owner.stdin.close()
            owner.wait(timeout=3)
            row["exit_ms"] = ms(start)
        row["jobs_gone"] = not any(map(running, jobs))
    return result


def run(args):
    display = os.environ["DISPLAY"]
    require(
        display == os.environ["GENTRIX_PRIVATE_DISPLAY"] in (":785", ":786"), "seat"
    )
    require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "cannot subreap")
    screen = Surface()
    after = display == ":786"
    result = {"display": display, "runs": []}
    names = args.names or (["slint"] if args.controls else CLIENTS)
    with (args.out / "private.log").open("w") as log:
        if args.controls:
            result["owner"] = controls(args.out, log)
        for i, name in enumerate(reversed(names) if after else names):
            flows = ("pump", "hold") if (i % 2) ^ after else ("hold", "pump")
            cells = [(flow, "primary", BURST) for flow in flows]
            if args.controls:
                cells = [
                    ("pump", "silence", 512),
                    ("pump", "overflow", 14000),
                    ("pump", "expanded", 14000),
                ]
            for flow, control, burst in cells:
                row = {
                    "name": name,
                    "cut": "after" if after else "before",
                    "flow": flow,
                    "control": control,
                    "burst": burst,
                    "phase": "owner",
                }
                result["runs"].append(row)
                work = args.out / f"{name}-{flow}-{control}"
                try:
                    trial(work, log, screen, args.packages, row)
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
                    if isinstance(exc, (TimeoutError, ValueError)) and not isinstance(
                        exc, json.JSONDecodeError
                    ):
                        row["reason"] = str(exc)[:70]
                print(
                    name,
                    flow,
                    control,
                    row["phase"],
                    row.get("reason", row.get("restart_ms")),
                    flush=True,
                )
                (args.out / "results.json").write_text(
                    json.dumps(result, indent=2) + "\n"
                )
    screen.conn.close()
    return any(
        r["phase"] != "complete"
        and not (r["control"] == "overflow" and r.get("reason") == "history incomplete")
        for r in result["runs"]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("packages", type=Path)
    parser.add_argument("--controls", action="store_true")
    parser.add_argument("names", nargs="*")
    args = parser.parse_intermixed_args()
    if not set(args.names) <= set(CLIENTS):
        parser.error("unknown presenter")
    sys.exit(run(args))
