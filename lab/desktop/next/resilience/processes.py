"""Own and reap just this driver's tree, including detached grandchildren."""

import ctypes
import os
import signal
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep


def subreaper():
    # Linux PR_SET_CHILD_SUBREAPER. A killed wrapper can leave grandchildren.
    if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0):
        raise OSError(ctypes.get_errno(), "prctl")


def children():
    pids = set()
    for path in Path("/proc/self/task").glob("*/children"):
        try:
            pids.update(map(int, path.read_text().split()))
        except (FileNotFoundError, ProcessLookupError):
            continue
    return pids


def drain(*live):
    # Only the explicitly retained Popen roots belong to the next stage.
    keep = {p.pid for p in live}
    start = monotonic()
    seen = set()
    forced = set()
    while True:
        pending = children() - keep
        if not pending:
            if not keep:
                try:
                    os.waitpid(-1, os.WNOHANG)
                except ChildProcessError:
                    pass
                else:
                    raise AssertionError("unreaped child")
            return {
                "adopted": len(seen),
                "forced": len(forced),
                "remaining": len(pending),
            }
        seen.update(pending)
        for pid in pending:
            if os.waitpid(pid, os.WNOHANG)[0]:
                continue
            if monotonic() - start > 1 and pid not in forced:
                # A live direct child cannot have its PID reused before we reap it.
                try:
                    os.kill(pid, signal.SIGKILL)
                    forced.add(pid)
                except ProcessLookupError:
                    pass
        if monotonic() - start > 4:
            raise TimeoutError("surviving fixture children")
        sleep(0.01)


def crash(proc):
    assert proc.poll() is None
    proc.kill()
    assert proc.wait(timeout=4) == -signal.SIGKILL


@contextmanager
def renderers(app):
    from measure import cpu_sample

    pinned = {}
    try:
        for pid in cpu_sample(app.pid):
            try:
                # Chromium process titles can put the flags inside argv[0].
                args = (
                    Path(f"/proc/{pid}/cmdline")
                    .read_bytes()
                    .replace(b"\0", b" ")
                    .split()
                )
                if b"--type=renderer" in args or (
                    args and args[0].endswith(b"/WebKitWebProcess")
                ):
                    pinned[pid] = os.pidfd_open(pid)
            except (FileNotFoundError, ProcessLookupError):
                continue
        assert len(pinned) >= 2, f"only {len(pinned)} guest candidates"
        yield pinned
    finally:
        for fd in pinned.values():
            os.close(fd)


def identify(app, candidates, screen, server, role):
    from measure import cpu_sample, page

    before = cpu_sample(app.pid)
    screen.click(390 if role == "work" else 930, 237)
    page(server, "pulse", role)
    after = cpu_sample(app.pid)
    ticks = sorted(
        (
            (after[p] - before[p], p)
            for p in candidates.keys() & before.keys() & after.keys()
        ),
        reverse=True,
    )
    scores = [round(1000 * value / os.sysconf("SC_CLK_TCK")) for value, _ in ticks]
    assert len(scores) >= 2 and scores[0] >= 120 and scores[0] > 3 * scores[1], scores
    return ticks[0][1], scores
