"""Disposable broker: the only process translating between a presenter and PTYs."""

import hashlib
import json
import os
import signal
import sys
from contextlib import contextmanager
from pathlib import Path
from subprocess import PIPE, Popen
from time import monotonic

from jobs import AFTER, FIRST, NEXT, PAD, WARM, record

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parents[1]
sys.path[:0] = [str(DESKTOP), str(DESKTOP / "proof/sessions")]
from proof.sessions.probe import audit, ms, require, settled
from study import Host, Surface, command, wait_for


def event(stage, **data):
    print(json.dumps({"stage": stage, **data}), flush=True)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()[:16]


@contextmanager
def connection(read_fd, write_fd):
    with open(read_fd, "rb", closefd=False) as output:
        yield Terminal(output, write_fd)


class Terminal:
    def __init__(self, output, write_fd):
        self.output = output
        self.input = write_fd
        self.grids = [None, None]

    def request(self, line):
        raw = (line + "\n").encode()
        require(os.write(self.input, raw) == len(raw), "short owner write")

    def write(self, pane, text):
        self.request(f"{pane} {text.encode().hex()}")

    def sync(self):
        # The dead process could have consumed part of a frame. No scroll
        # request was outstanding at either cut. Discard through our own fence.
        self.request("scroll 0 0")
        discarded = 0
        first = True
        torn = False
        for line in self.output:
            if line.startswith(b"scroll 0 "):
                return {"discard_bytes": discarded, "fragment": torn}
            if first:
                torn = not line.startswith(b"grid ")
                first = False
            discarded += len(line)
        raise EOFError("owner stopped before fence")

    def at(self, pane, start):
        self.request(f"scroll {pane} {start}")
        for line in self.output:
            fields = line.split()
            index = int(fields[1])
            text = bytes.fromhex(fields[4].decode()).decode()
            if fields[0] == b"scroll":
                first, total = map(int, fields[2:4])
                require(index == pane and first == min(start, total), "wrong scroll")
                return total, text.replace(PAD, "")
            require(fields[0] == b"grid", "unexpected frame")
            self.grids[index] = (
                text,
                tuple(map(int, fields[5:7])),
                fields[2:5] + fields[7:],
            )
        raise EOFError("owner stopped before reply")

    def snapshot(self):
        self.grids = [None, None]
        self.request("snapshot")
        self.at(0, 0)
        require(all(self.grids), "incomplete snapshot")
        self.line, self.stream = [g[0] for g in self.grids]
        return self

    def identities(self):
        return [pid for g in self.grids for pid in g[1]]

    def start(self, burst):
        wait_for(
            lambda: all("gentrix $" in g[0] for g in self.snapshot().grids), "shells"
        )
        self.write(0, "python3 -B jobs.py receiver\r")
        self.write(1, f"python3 -B jobs.py stream {burst}\r")
        self.echo("")
        self.held(WARM)
        jobs = self.identities()
        require(len(set(jobs)) == 4 and min(jobs) > 1, "foreground jobs")

    def held(self, count):
        wait_for(
            lambda: f"held {count}" in self.snapshot().stream.splitlines(),
            "stream checkpoint",
        )

    def echo(self, text):
        expected = ("pending > " + text).rstrip()
        wait_for(lambda: self.snapshot().line.rstrip() == expected, "canonical echo", 3)


def draw(host, terminal, status):
    fields = [
        "560",
        "Laptop    /    Ridgeline",
        "Local    /    Two terminals",
        "01   Request",
        "02   Stream",
        "",
        "",
        "Delivery   /   " + status,
        "One local record per request ID.",
        "",
        "First request   /   ridgea",
        "Next request    /   ridgeb",
        "",
        "Never retry an uncertain request.",
        "",
        "",
        "",
        "",
        "Output   /   recent samples",
        *[line[:30] for line in terminal.stream.split("\n")[:10]],
        "Terminal   /   foreground receiver",
        *terminal.line.split("\n"),
        "",
        "",
    ]
    host.paint(fields, (b"", b""))


def type_line(host, term, current, keys):
    for key in keys:
        got = host.press(key)
        if got == "backspace":
            current = current[:-1]
            term.write(0, "\x7f")
        else:
            current += got
            term.write(0, got)
        term.echo(current)


def evidence(host, term, name, stage, since):
    prompt, stream = settled(host.screen, lambda *_: True)
    event(
        stage,
        jobs=term.identities(),
        ms=ms(since),
        grid=digest(b" ".join(term.grids[0][2])),
        prompt=digest(prompt),
        stream=digest(stream),
    )
    if name == "slint":
        host.screen.grab(224, 60, 1120, 580).save(stage + ".webp", lossless=True)


def interrupt(host, term, name, action, start):
    draw(host, term, "Ready")
    empty, _ = settled(host.screen, lambda *_: True)
    type_line(host, term, "", FIRST)
    draw(host, term, "Awaiting Return")
    settled(host.screen, lambda a, _: a != empty)
    evidence(host, term, name, "pending", start)
    require(host.press("Return") == "enter", "no submit event")
    record("intent", FIRST)
    if action == "after":
        term.write(0, "\r")
    # No more reads, including any owner echo. The supervisor can observe
    # the receiver's independent journal, but the eventual broker cannot use it.
    event("cut", forwarded=action == "after", window=host.window.id)
    signal.raise_signal(signal.SIGSTOP)
    raise RuntimeError("interrupted broker resumed")


def replace(host, term, name, total, start):
    term.held(total)
    term.echo(FIRST)
    draw(host, term, "Unknown   /   input locked")
    evidence(host, term, name, "returned", start)
    token = Path("intent").read_text().strip()
    require(token == FIRST, "wrong intent")
    query = monotonic()
    record("resolve.tmp", token)
    Path("resolve.tmp").rename("resolve")
    answer = Path("answer")
    try:
        wait_for(answer.exists, "no receipt", 1)
    except TimeoutError:
        verdict = "unknown"
    else:
        key, verdict = answer.read_text().split()
        require(key == token and verdict in ("cancelled", "applied"), "invalid receipt")
    event("receipt", verdict=verdict, ms=ms(query))
    if verdict != "unknown":
        old = token if verdict == "cancelled" else ""
        term.echo(old)
        draw(host, term, "First request " + verdict)
        type_line(host, term, old, ["BackSpace", NEXT[-1]] if old else NEXT)
        draw(host, term, "New ID   /   ready")
        require(host.press("Return") == "enter", "no new submit")
        term.write(0, "\r")
        wait_for(lambda: f"accepted > {NEXT}" in term.snapshot().line, "new commit")
        draw(host, term, "New request accepted")
    else:
        # Consume a fresh hardware-path Return in the locked state, not the PTY.
        require(host.press("Return") == "enter", "missing locked key")
        term.echo(FIRST)
        draw(host, term, "No receipt   /   input locked")
    evidence(host, term, name, "decision", start)
    event("audit")
    history = audit(term, total)
    Path("resume").touch()
    term.held(total + AFTER)
    draw(host, term, "Output resumed" if verdict != "unknown" else "Input still locked")
    event("resumed", history=history, jobs=term.identities(), last=total + AFTER)


def main(action, name, packages, count, term):
    require(
        os.environ["DISPLAY"]
        == os.environ["GENTRIX_PRIVATE_DISPLAY"]
        in (":785", ":786"),
        "private display required",
    )
    start = monotonic()
    burst = int(count)
    event("attached", **term.sync(), ms=ms(start))
    if action != "replace":
        term.start(burst)
    screen = Surface()
    proc = Popen(
        command(name, Path(packages)),
        stdin=PIPE,
        stdout=PIPE,
        cwd=os.environ["HOME"],
        start_new_session=True,
    )
    event("presenter", pid=proc.pid)
    host = Host(screen, proc)
    try:
        if action != "replace":
            interrupt(host, term, name, action, start)
        else:
            replace(host, term, name, WARM + burst, start)
    finally:
        proc.stdin.close()
        require(proc.wait(timeout=5) == 0, "presenter exit")
        screen.conn.close()
    event("closed")


if __name__ == "__main__":
    with connection(int(sys.argv[-2]), int(sys.argv[-1])) as terminal:
        main(*sys.argv[1:-2], terminal)
