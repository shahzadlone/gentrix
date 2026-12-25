"""Kill the matrix presenter, not its owner. Linux private seats only."""

import argparse
import ctypes
import json
import os
import re
import sys
import traceback
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Queue
from subprocess import PIPE, Popen, SubprocessError
from threading import Thread
from time import monotonic, sleep

import psutil
from fixture import BURST

HERE = Path(__file__).resolve().parent
sys.path[:0] = [
    str(HERE.parents[1] / d) for d in ("matrix", "integrated", "next/selection")
]
from study import CLIENTS, Host, Surface, command, launch, send, stop, wait_for

ROWS = re.compile(r"^ridge (\d{6})$", re.MULTILINE)
ROUNDING = os.environ.get("SESSION_ROUNDING") == "1"


def same(first, second):
    # Separate diagnostic only. Keep the primary byte-exact.
    if not ROUNDING:
        return first == second
    return all(abs(a - b) <= 1 for a, b in zip(first, second, strict=True))


def ms(start):
    return round(1000 * (monotonic() - start), 2)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def numbers(text):
    return [int(x) for x in ROWS.findall(text)]


def running(p):
    try:
        return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def release(procs):
    # Subreap orphaned PTY jobs and Chromium helpers; never signal by name.
    start = monotonic()
    while any(map(running, procs)) and ms(start) < 1500:
        sleep(0.01)
    remaining = [p for p in procs if running(p)]
    for p in remaining:
        try:
            p.kill()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(procs, 1)
    return {"tracked": len(procs), "forced": len(remaining), "cleanup_ms": ms(start)}


class Owner:
    def __init__(self, path, log, expanded=False):
        path.mkdir()
        (path / "fixture.py").symlink_to(HERE / "fixture.py")
        env = os.environ.copy()
        if expanded:
            env["GENTRIX_LONG_HISTORY"] = "1"
        self.proc = launch([os.environ["TRIAL_OWNER"]], path, env, log)
        self.reply = Queue()
        self.grid = [None, None]
        self.views = Counter()
        self.events = 0
        self.reader = Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        for line in self.proc.stdout:
            f = line.split()
            if f[0] == "closed":
                continue
            pane = int(f[1])
            text = bytes.fromhex(f[4]).decode()
            if f[0] == "scroll":
                self.reply.put((int(f[2]), int(f[3]), text))
            else:
                if pane == 1:
                    self.views.update(numbers(text))
                    self.events += 1
                self.grid[pane] = (text, int(f[5]), int(f[6]), int(f[8]))

    def write(self, pane, text):
        send(self.proc, f"{pane} {text.encode().hex()}")

    def at(self, pane, start):
        send(self.proc, f"scroll {pane} {start}")
        first, total, text = self.reply.get(timeout=3)
        require(first == min(start, total), "incorrect scroll clamp")
        return total, text

    def snapshot(self):
        # Two scroll replies bracket the request. Only the snapshot produces
        # a new grid for the stationary prompt; do not reuse a saved edit.
        self.at(0, 0)
        old = self.grid[0]
        send(self.proc, "snapshot")
        self.at(0, 0)
        require(self.grid[0] is not old, "missing snapshot")
        return tuple(self.grid)

    def shells(self):
        wait_for(
            lambda: all(g and "gentrix $" in g[0] for g in self.grid), "owner shells"
        )

    def start(self):
        self.shells()
        for i, job in enumerate(("prompt", "stream")):
            self.write(i, f"python3 -B fixture.py {job}\r")
        wait_for(
            lambda: self.prompt() == "pending >" and self.tail() >= 16,
            "foreground jobs",
        )
        require(
            all(g[1] != g[2] and g[2] > 1 for g in self.grid), "foreground identity"
        )
        return [psutil.Process(pid) for g in self.grid for pid in g[1:3]]

    def prompt(self):
        return self.grid[0][0].split("\n")[0]

    def tail(self):
        return max(numbers(self.grid[1][0]), default=0)

    def close(self, killed=False):
        children = (
            psutil.Process(self.proc.pid).children(recursive=True)
            if self.proc.poll() is None
            else []
        )
        if killed:
            self.proc.kill()
            self.proc.wait(timeout=3)
        stop(self.proc)
        self.reader.join(timeout=2)
        self.proc.stdout.close()
        return {
            "rc": self.proc.returncode,
            "reader_stopped": not self.reader.is_alive(),
            **release(children),
        }


def audit(owner, total):
    # A clamped last page overlaps the previous page. Keep physical rows
    # exactly once. Otherwise the observer itself manufactures duplicates.
    history, tail = owner.at(1, 10**8)
    pages = 1
    values = []
    for first in range(0, history, 12):
        size, text = owner.at(1, first)
        require(size == history, "moving checkpoint")
        values.extend(numbers("\n".join(text.split("\n")[: history - first])))
        pages += 1
    values.extend(numbers(tail))
    unique = set(values)
    return {
        "rows": history + 12,
        "pages": pages,
        "expected": total,
        "first": values[0],
        "last": values[-1],
        "gaps": total - len(unique),
        "duplicates": len(values) - len(unique),
        "exact": values == list(range(1, total + 1)),
        "contiguous": values == list(range(values[0], total + 1)),
    }


def overflow(path, log, expanded):
    owner = Owner(path, log, expanded)
    try:
        owner.shells()
        owner.write(1, "seq -f 'ridge %06g' 1 14000\r")
        wait_for(lambda: "ridge 014000\ngentrix $" in owner.grid[1][0], "overflow tail")
        return audit(owner, 14000)
    finally:
        owner.close()


def draw(host, grid=None, stream=None):
    fields = [
        "560",
        "Laptop    /    Ridgeline",
        "Session parked" if not grid else "Local    /    Two terminals",
        "01   Line editor",
        "02   Stream",
        "",
        "",
    ]
    if not grid:
        fields.extend(["Parked"] + [""] * 36)
    else:
        output = stream if stream is not None else grid[1][0]
        fields.extend(
            [
                "Input   /   canonical line",
                "Type below. Return writes one local record.",
                "",
                "Backspace   /   erase one letter",
                "Return   /   accept",
                "",
                "",
                "",
                "",
                "",
                "",
                "Output   /   recent samples",
                *output.split("\n")[:10],
                "Terminal   /   unsent input",
                *grid[0][0].split("\n"),
                "",
                "",
            ]
        )
    host.paint(fields, (b"", b""))


def crops(screen):
    image = screen.grab(235, 120, 920, 510)
    return image.crop((0, 425, 330, 510)).tobytes(), image.crop(
        (570, 5, 900, 375)
    ).tobytes()


def settled(screen, test):
    last = None

    def check():
        nonlocal last
        got = crops(screen)
        if got == last and test(*got):
            return got
        last = got
        sleep(0.017)

    return wait_for(check, "terminal pixels", 2)


@contextmanager
def presenter(argv, screen, log, result, hard, path):
    with Popen(
        argv,
        stdin=PIPE,
        stdout=PIPE,
        stderr=log,
        cwd=os.environ["HOME"],
        start_new_session=True,
    ) as proc:
        host = Host(screen, proc)
        try:
            yield host
        finally:
            failed = sys.exception() is not None
            if failed:
                screen.capture(path / "failure.webp")
            children = (
                psutil.Process(proc.pid).children(recursive=True)
                if proc.poll() is None
                else []
            )
            start = monotonic()
            if hard:
                proc.kill()
            else:
                proc.stdin.close()
            try:
                result["rc"] = proc.wait(timeout=5)
                result["exit_ms"] = ms(start)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                result.update(release(children))
            if host.window:
                wait_for(
                    lambda: host.window not in screen.root.query_tree().children,
                    "old window still mapped",
                    2,
                )
            if not failed:
                require(result["rc"] == (-9 if hard else 0), "unexpected desktop exit")


def type_input(host, owner, before, keys):
    for key in keys:
        event = host.press(key)
        if event == "backspace":
            before = before[:-1]
            owner.write(0, "\x7f")
        else:
            before += event
            owner.write(0, event)
        wait_for(
            lambda line=before: owner.prompt() == "pending > " + line, "line echo", 2
        )
        draw(host, owner.grid)


def exercise(path, log, screen, argv, hard, r):
    work = path / "jobs"
    owner = Owner(work, log)
    killed = False
    try:
        r["phase"] = "jobs"
        jobs = owner.start()
        identities = [g[1:3] for g in owner.grid]
        journal = work / "commits"
        r["owner_fds"] = [psutil.Process(owner.proc.pid).num_fds()]
        r["phase"] = "initial launch"
        r["original"] = {}
        with presenter(argv, screen, log, r["original"], hard, path) as old:
            draw(old, owner.grid)
            empty, _ = settled(screen, lambda *_: True)
            r["phase"] = "initial physical input"
            type_input(old, owner, "", "ridgex")
            initial = owner.snapshot()
            draw(old, initial)
            echo, past = settled(screen, lambda a, _: a != empty)
            require(not journal.exists(), "early commit")
            r["before"] = max(numbers(initial[1][0]))
            screen.capture(path / "initial.webp")
            if not hard:
                r["phase"] = "park"
                old.press("F8")
                draw(old)
                settled(screen, lambda a, b: a != echo and b != past)
            r["phase"] = "detach"
        r["phase"] = "absent"
        absent = monotonic()
        r["departed"] = owner.tail()
        (work / "burst").touch()
        wait_for(
            lambda: owner.tail() >= r["departed"] + BURST + 48,
            "stream during absence",
            3,
        )
        r["absent_ms"] = ms(absent)
        r["absent_rows"] = owner.tail() - r["departed"]
        r["phase"] = "replacement"
        start = monotonic()
        r["replacement"] = {}
        with presenter(argv, screen, log, r["replacement"], False, path) as new:
            require(old.proc.pid != new.proc.pid, "desktop identity reused")
            snapshot = owner.snapshot()
            r["snapshot_ms"] = ms(start)
            r["restored"] = max(numbers(snapshot[1][0]))
            r["same_jobs"] = all(map(running, jobs)) and identities == [
                g[1:3] for g in snapshot
            ]
            require(
                r["same_jobs"] and initial[0] == snapshot[0] and not journal.exists(),
                "lost pending line or jobs",
            )
            draw(new, snapshot)
            _, recent = settled(
                screen, lambda a, b: same(a, echo) and not same(b, past)
            )
            r["restore_ms"] = ms(start)
            screen.capture(path / "restored.webp")
            r["phase"] = "history replay"
            for view, reference, prior in (
                (initial, past, recent),
                (snapshot, recent, past),
            ):
                _, text = owner.at(1, view[1][3])
                # With LF-terminated output the last row is the live cursor,
                # not an immutable record. It fills as the stream advances.
                previous = view[1][0].split("\n")
                replay = text.split("\n")
                r.setdefault("cursor_filled", []).append(
                    not previous[-1] and bool(replay[-1])
                )
                require(
                    previous[:11] == replay[:11] and len(numbers(view[1][0])) == 11,
                    "complete rows differ from indexed replay",
                )
                draw(new, snapshot, text)
                settled(
                    screen,
                    lambda a, b, ref=reference, old_pixels=prior: (
                        same(a, echo) and same(b, ref) and not same(b, old_pixels)
                    ),
                )
            r["replay"] = True
            r["phase"] = "edit"
            start = monotonic()
            type_input(new, owner, "ridgex", ["BackSpace", *"way"])
            settled(screen, lambda a, _: not same(a, empty) and not same(a, echo))
            require(not journal.exists(), "edit auto-submitted")
            r["edit_ms"] = ms(start)
            new.press("Return")
            owner.write(0, "\r")
            wait_for(
                lambda: "accepted > ridgeway" in owner.grid[0][0], "local commit", 2
            )
            draw(new, owner.grid)
            r["phase"] = "scrollback"
            (work / "hold").touch()
            total = int(
                wait_for(
                    lambda: re.search(r"^held (\d+)$", owner.grid[1][0], re.MULTILINE),
                    "held counter",
                )[1]
            )
            r["live_grids"] = owner.events
            r["unseen_in_grids"] = total - len(owner.views)
            r["repeated_in_grids"] = sum(owner.views.values()) - len(owner.views)
            r["history"] = audit(owner, total)
            require(
                total > r["restored"] and r["history"]["exact"], "scrollback mismatch"
            )
            (work / "hold").unlink()
            wait_for(lambda: owner.tail() > total + 12, "stream resume")
            require(journal.read_text() == "ridgeway\n", "wrong or duplicate commit")
            r["single_commit"] = True
            r["owner_fds"].append(psutil.Process(owner.proc.pid).num_fds())
            if hard:
                r["phase"] = "owner death"
                # Leave another line pending. No presenter or owner persistence.
                for key in "snow":
                    owner.write(0, new.press(key))
                wait_for(
                    lambda: "pending > snow" in owner.grid[0][0], "second pending line"
                )
                draw(new, owner.grid)
                stale = settled(screen, lambda a, _: a != empty)
                killed = True
                r["owner"] = owner.close(killed=True)
                sleep(0.1)
                r["stale_after_owner"] = crops(screen) == stale
                r["jobs_gone"] = not any(map(running, jobs))
                fresh = Owner(path / "fresh", log)
                try:
                    fresh.start()
                    grid = fresh.snapshot()
                    r["reset"] = (
                        grid[0][0].strip() == "pending >"
                        and fresh.tail() < total
                        and grid[1][3] < snapshot[1][3]
                    )
                    draw(new, grid)
                    settled(
                        screen, lambda a, b: same(a, empty) and not same(b, stale[1])
                    )
                    require(r["reset"] and r["jobs_gone"], "new owner did not reset")
                finally:
                    r["fresh"] = fresh.close()
            r["phase"] = "replacement exit"
    finally:
        if not killed:
            r["owner"] = owner.close()
    r["phase"] = "cleanup"
    require(
        all(
            not r[k]["forced"]
            for k in ("owner", "fresh", "original", "replacement")
            if k in r
        ),
        "descendants still running",
    )
    require(
        r["owner"]["rc"] == (-9 if hard else 0) and r["owner"]["reader_stopped"],
        "owner exit",
    )
    r["phase"] = "complete"


def run(args):
    mode = os.environ["GENTRIX_BACKEND"]
    seat = {"xvfb": ":777", "gpu": ":778"}[mode]
    require(
        os.environ["DISPLAY"] == os.environ["GENTRIX_PRIVATE_DISPLAY"] == seat,
        "private seat required",
    )
    require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "cannot subreap")
    screen = Surface()
    results = {"mode": mode, "runs": {}}
    if ROUNDING:
        results["rounding"] = 1
    with (args.out / "private.log").open("w") as log:
        for expanded in (False, True):
            key = "expanded" if expanded else "default"
            results[key] = overflow(args.out / key, log, expanded)
            print(key, results[key], flush=True)
        for i, name in enumerate(args.clients or CLIENTS):
            row = results["runs"][name] = {}
            for hard in [True, False] if i % 2 else [False, True]:
                arm = "loss" if hard else "park"
                path = args.out / f"{name}-{arm}"
                path.mkdir()
                record = row[arm] = {"phase": "launch"}
                try:
                    exercise(
                        path, log, screen, command(name, args.packages), hard, record
                    )
                except (
                    OSError,
                    Empty,
                    RuntimeError,
                    ValueError,
                    AssertionError,
                    SubprocessError,
                    psutil.Error,
                ) as error:
                    traceback.print_exc(file=log)
                    log.flush()
                    record["error"] = type(error).__name__
                    if isinstance(error, (ValueError, TimeoutError, RuntimeError)):
                        record["diagnostic"] = str(error)[:100]
                print(
                    name,
                    arm,
                    record["phase"],
                    record.get("diagnostic", record.get("restore_ms")),
                    flush=True,
                )
                (args.out / "results.json").write_text(
                    json.dumps(results, indent=2) + "\n"
                )
    screen.conn.close()
    return any(
        r["phase"] != "complete"
        for row in results["runs"].values()
        for r in row.values()
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("packages", type=Path)
    parser.add_argument("clients", nargs="*")
    args = parser.parse_args()
    if not set(args.clients) <= set(CLIENTS):
        parser.error("unknown client")
    sys.exit(run(args))
