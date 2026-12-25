"""Exercise actual packaged desks with a fault-injected local review provider."""

import argparse
import json
import os
import subprocess
import sys
import traceback
from contextlib import closing, contextmanager
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from time import monotonic_ns

from panes import publish
from provider import (
    LOG,
    PAGE,
    PLACE,
    PLAN,
    ROWS,
    WIDTH,
    git,
    make_log,
    reading,
    revision,
    select_range,
)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "matrix"))
from study import CLIENTS, Host, Surface, command, process

PAGES = {"f": 0, "m": ROWS // 2, "e": ROWS - PAGE}
TARGETS = {"1": "Robin", "2": "Jules"}
BASE = """RIDGE SURVEY
Morning briefing
Gate: closed
Path: blocked
Weather: clear
Call at noon
Check markers
Return by sunset
Water: 2 L
Shelter: north
Radio check
"""
V1 = (
    BASE.replace("closed", "open")
    .replace("blocked", "clear")
    .replace("2 L", "4 L")
    .replace("north", "south")
)
V2 = V1.replace("4 L", "6 L").replace("south", "ridge")


def setup(root, source):
    root.mkdir()
    git(root, "init", "-q")
    (root / PLAN).write_text(BASE)
    git(root, "update-index", "--add", "--", PLAN)
    (root / PLAN).write_text(V1)
    os.link(source, root / LOG)
    return git(root, "rev-parse", ":" + PLAN).strip().decode()


class Wire:
    def __init__(self, proc, row):
        self.proc, self.row = proc, row
        self.inbound = Queue()
        self.reader = Thread(target=self.receive)
        self.reader.start()
        self.start = {}
        self.requests = {}

    def receive(self):
        for line in self.proc.stdout:
            self.inbound.put((monotonic_ns(), line))
        self.inbound.put(None)

    def write(self, payload):
        line = (json.dumps(payload, separators=(",", ":")) + "\n").encode()
        self.proc.stdin.write(line)
        self.proc.stdin.flush()
        return len(line)

    def request(self, op, **params):
        token = len(self.row["requests"]) + 1
        log = {"id": token, "op": op}
        if op == "page":
            log["start"] = params["start"]
        self.row["requests"].append(log)
        self.requests[token] = log
        self.start[token] = monotonic_ns()
        log["up"] = self.write(dict(id=token, op=op, **params))
        return token

    def release(self, token):
        self.write({"release": token})

    def read(self, token):
        try:
            packet = self.inbound.get(timeout=5)
        except Empty as exc:
            raise TimeoutError("provider response") from exc
        if not packet:
            assert self.proc.wait(timeout=2) == -9
            self.requests[token]["lost"] = True
            return None
        at, line = packet
        reply = json.loads(line)
        assert reply["id"] == token
        log = self.requests[token]
        if "queued" in reply:
            log["queued"] = reply["read"]
            return None
        log.update(down=len(line), ms=round((at - self.start[token]) / 1e6, 2))
        assert log["ms"] >= 80
        self.row["arrivals"].append(token)
        return reply["body"]


@contextmanager
def provider(root, row, log):
    with subprocess.Popen(
        [sys.executable, str(HERE / "provider.py"), str(root)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=log,
    ) as proc:
        wire = Wire(proc, row)
        try:
            yield wire
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=3)
            finally:
                if proc.poll() is None:
                    proc.kill()
                wire.reader.join(timeout=2)
        assert proc.returncode == (-9 if row["requests"][-1].get("lost") else 0)


def inboxes(root):
    return {
        p.stem: [json.loads(line) for line in p.read_text().splitlines()]
        for p in root.glob("*.jsonl")
    }


class Journey:
    def __init__(self, root, host, row, base):
        self.root, self.host, self.row, self.base = root, host, row, base
        self.target = "Robin"
        self.views = [None, None]
        self.selected = ()
        self.expected = {}

    def key(self, name):
        self.row["stage"] = "input: " + name
        received = self.host.press(name)
        self.row["keys"].append(received)
        return received

    def show(self, label, left, right=None):
        publish(
            self.host,
            self.root.parent,
            self.row,
            label,
            self.views,
            self.selected,
            (left, right or left),
            self.target,
        )

    def seek(self, name, hold=False):
        key = self.key(name)
        self.latest = self.wire.request("page", start=PAGES[key], hold=hold)
        return self.latest

    def arrived(self, token, label):
        packet = self.wire.read(token)
        offset = packet["start"]
        assert self.row["requests"][token - 1]["start"] == offset
        data = b"".join(reading(n + 1) for n in range(offset, offset + PAGE))
        assert (packet["size"], packet["bytes"], packet["rev"]) == (
            ROWS * WIDTH,
            len(data),
            revision(data),
        )
        assert "".join(packet["lines"]).encode() == data
        self.views[0] = packet
        if token == self.latest:
            self.views[1] = packet
        self.row["positions"].append([v["start"] + 1 for v in self.views])
        self.show(
            label,
            f"Showing row {offset + 1:,}",
            "Latest request"
            if token == self.latest
            else "Ignored older reply  /  kept last page",
        )

    def burst(self, wire):
        self.wire = wire
        self.show("ready", "Choose a file or change")
        begin = monotonic_ns()
        first = self.seek("f", True)
        middle = self.seek("m", True)
        end = self.seek("e")
        self.row["burst_ms"] = round((monotonic_ns() - begin) / 1e6, 2)
        # The first two read notifications may race under load.
        for _ in range(2):
            _at, line = wire.inbound.get(timeout=5)
            notice = json.loads(line)
            assert notice["id"] in (first, middle) and notice["read"] == WIDTH * PAGE
            wire.requests[notice["id"]]["queued"] = notice["read"]
        self.arrived(end, "tail")
        self.row["tail_ms"] = round((monotonic_ns() - begin) / 1e6, 2)
        for token, label in ((middle, "late middle"), (first, "late first")):
            wire.release(token)
            self.arrived(token, label)
        assert self.row["positions"] == [
            [999991, 999991],
            [500001, 999991],
            [1, 999991],
        ]
        active = self.seek("m", True)
        assert (
            wire.read(active) is None
            and wire.requests[active]["queued"] == WIDTH * PAGE
        )
        wire.proc.kill()
        if wire.read(active) is None:
            self.views[1] = None
        self.show("offline", "Showing row 1", "Provider offline  /  selection disabled")

    def select(self, files):
        index = 0
        for _ in range(2 if files else 1):
            if self.key("Down") == "down":
                index += 1
        if self.key("s") == "s":
            self.selected = range(index, index + (3 if files else 1))
            self.message = select_range(self.views[1], index, self.target)
        self.show(
            "select " + ("files" if files else self.views[1]["rev"][:8]),
            "Selection bound to " + self.message["recipient"],
        )

    def changes(self, version):
        if self.key("c") == "c":
            view = self.wire.read(self.wire.request("changes"))
        assert view["rev"] == revision(version.encode()) and view["base"] == self.base
        hunks = view["hunks"]
        assert len(hunks) == 2
        for hunk, first in zip(hunks, (3, 9)):
            assert (hunk["old"], hunk["new"], hunk["removed"], hunk["added"]) == (
                first,
                first,
                2,
                2,
            )
            assert hunk["text"] == patch_text(version, first)
        self.views = [view, view]
        self.select(False)
        assert self.message == {
            "place": PLACE,
            "path": PLAN,
            "rev": revision(version.encode()),
            "recipient": "Robin",
            "base": self.base,
            "index": 1,
            "old": 9,
            "new": 9,
            "removed": 2,
            "added": 2,
            "text": patch_text(version, 9),
        }

    def send(self, label, expected, *, tamper=False, mutate=False):
        proposal = self.message
        if tamper:
            proposal = dict(proposal, text=proposal["text"].replace("4 L", "9 L"))
        assert self.key("Return") == "enter"
        token = self.wire.request(
            "send", message=proposal, target=self.target, hold=mutate
        )
        if mutate:
            assert self.wire.read(token) is None
            # Equal-length concurrent edit, after the provider queued the request.
            (self.root / PLAN).write_text(V2)
            self.wire.release(token)
        reply = self.wire.read(token)
        if reply["decision"] == "revision changed":
            self.views[1] = None
        assert reply["decision"] == expected
        if mutate:
            assert reply["rev"] == revision(V2.encode())
        for lane in ("naive", "guarded"):
            if lane == "naive" or expected == "delivered":
                self.expected.setdefault(lane + "-" + self.target, []).append(proposal)
        observed = inboxes(self.root)
        assert observed == self.expected
        self.row["offers"].append(
            {
                "stage": label,
                "decision": reply["decision"],
                "target": self.target,
                "live": reply["rev"],
                "message": proposal,
                "counts": {k: len(v) for k, v in observed.items()},
            }
        )
        self.show(
            label,
            "Delivered to " + self.target,
            "Delivered to " + self.target
            if expected == "delivered"
            else "Refused  /  " + reply["decision"],
        )

    def review(self, wire):
        self.wire = wire
        self.arrived(self.seek("e"), "reconnected")
        self.select(True)
        expected = "".join(reading(i).decode() for i in (999993, 999994, 999995))
        assert self.message == {
            "place": PLACE,
            "path": LOG,
            "page": 999990,
            "index": 2,
            "line": 999993,
            "count": 3,
            "recipient": "Robin",
            "text": expected,
            "rev": self.views[1]["rev"],
        }
        self.send("file sent", "delivered")
        self.changes(V1)
        self.target = TARGETS[self.key("2")]
        self.send("wrong recipient", "recipient changed")
        self.target = TARGETS[self.key("1")]
        self.send("altered bytes", "content changed", tamper=True)
        self.send("stale", "revision changed", mutate=True)
        self.changes(V2)
        self.send("delivered", "delivered")


def patch_text(version, first):
    return "".join(
        mark + line
        for mark, text in [("-", BASE), ("+", version)]
        for line in text.splitlines(keepends=True)[first - 1 : first + 1]
    )


def run(args):
    screen = Surface()
    runs = {}
    source = args.out / LOG
    make_log(source)
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for app in args.clients or CLIENTS:
            row = runs[app] = {
                "client": app,
                "stage": "start",
                "requests": [],
                "frames": {},
                "offers": [],
                "positions": [],
                "arrivals": [],
                "keys": [],
            }
            root = args.out / app
            try:
                base = setup(root, source)
                with process(command(app, args.release), log) as proc:
                    task = Journey(root, Host(screen, proc), row, base)
                    with provider(root, row, log) as wire:
                        task.burst(wire)
                    with provider(root, row, log) as wire:
                        task.review(wire)
                    row["stage"] = "exit"
                row["stage"] = "complete"
            except (
                OSError,
                AssertionError,
                RuntimeError,
                ValueError,
                Empty,
                subprocess.SubprocessError,
            ) as exc:
                row["error"] = type(exc).__name__
                traceback.print_exc(file=log)
            log.flush()
            failed = [k for k, v in row["frames"].items() if max(v["peak"]) > 3]
            print(app, row["stage"], row.get("error", ""), failed, flush=True)
            (args.out / "results.json").write_text(
                json.dumps(runs, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") not in (":775", ":776")
        or os.environ["DISPLAY"] != os.environ.get("GENTRIX_PRIVATE_DISPLAY")
    ):
        raise RuntimeError("use run.sh")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("clients", nargs="*")
    args = parser.parse_args()
    if set(args.clients) - set(CLIENTS):
        parser.error("unknown client")
    run(args)
