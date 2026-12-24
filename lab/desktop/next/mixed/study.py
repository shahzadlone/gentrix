"""Run one mixed desk at a time, on an isolated 2304×900 display."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep

D = Path(__file__).resolve().parents[2]
sys.path[:0] = [
    str(D / "integrated"),
    str(D / "next/selection"),
    str(D / "qualification"),
]
from bridge import check, observe
from load.study import GUEST, PRODUCER, cpu, cpu_rate, keystroke, park, select, top
from measure import (
    Surface,
    accessibility,
    attach,
    elapsed,
    page,
    resources,
    service_process,
    snapshot,
    tree,
    type_keys,
)
from presenter import CLIENTS, presenter
from run import Desk, site, wait_for, workspace


class MixedDesk(Desk):
    """The relay owns a per-view grant. The Rust PTY owner has one trusted pipe."""

    def __init__(self, *args):
        super().__init__(*args)
        self.writer = None
        self.rejected = threading.Event()

    def current(self):
        # A view that has left cannot hold its source hostage.
        if self.writer and self.writer[1].poll() is not None:
            self.writer = None
        return self.writer

    def forward(self, proc, payload):
        if self.current() and payload.startswith(f"{self.writer[0]} "):
            self.rejected.set()
            return
        super().forward(proc, payload)

    def claim(self, pane, view, dirty):
        with self.lock:
            if dirty or self.current() or self.app is None or view.poll() is not None:
                return False
            self.writer = (pane, view, object())
            return self.writer

    def mirror_key(self, grant, key):
        with self.lock:
            if not grant or self.current() is not grant:
                return False
            self.write(grant[0], key)
            return True

    def release(self, grant):
        with self.lock:
            if self.writer is grant:
                self.writer = None


@contextmanager
def producer(server, log):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "stream.py").write_text(PRODUCER)
        d = Desk(root, server, log)
        try:
            wait_for(lambda: all("gentrix $" in s for s in d.output), "producer ready")
            yield d
        finally:
            d.close()


def frame(desk, source, row, status):
    def clip(text):
        return " ".join(text.split())[:86]

    stream = [clip(x) for x in source.output[0].splitlines() if "altitude" in x][-7:]
    rows = [
        "Vim     / trails.py      " + clip(desk.output[0].splitlines()[0])[:54],
        "Codex   / unsent         "
        + ("compare ridge" if "compare ridge" in desk.output[1] else "Waiting"),
        "",
        "Bench   / altitude       600 lines per second · last complete samples",
        *stream,
        *([""] * (7 - len(stream))),
        "Source   / local         Relay · bounded view · no shell replay",
    ]
    return (
        "\t".join(
            [
                str(row),
                "Gentrix   /   Focus                                    Live investigation",
                "Linked sessions   /   Drafts stay with their source until input is explicitly moved",
                status,
                *rows,
                "↑↓  Select session       Enter  Request or release input       V  Test input",
            ]
        )
        + "\n"
    )


def capture(screen, dest):
    # Simultaneous windows, no compositing or pasted-in layers.
    screen.grab(0, 0, 2304, 900).save(dest, lossless=True, method=3)


def compose(desk, screen, main, side, notes):
    before = desk.output.copy()
    select(screen, main)
    screen.click(390, 434)
    type_keys(screen, ["End", "acute"])
    side.focus()
    # A host managing native pre-edit must refuse a transfer before it forwards bytes.
    assert not desk.claim(0, side.proc, dirty=True)
    select(screen, main)
    type_keys(screen, ["e"])
    screen.click(700, 497)
    value = page(desk.server, "check", "work")["draft"]
    assert desk.output == before
    notes["work"] = value
    side.focus()
    return value


def handoff(desk, screen, main, side, source, out):
    original = desk.output.copy()
    assert side.key("Down") == "down"
    side.send(frame(desk, source, 1, "Codex   /   Read only"))
    side.wait(1)
    assert side.key("Return") == "enter"
    # The host knows this particular fixture has an unsent draft. Not generic TUI detection.
    assert not desk.claim(1, side.proc, dirty="compare ridge" in desk.output[1])
    side.send(
        frame(desk, source, 1, "Blocked   /   Return to Codex to finish the draft")
    )
    assert not desk.mirror_key(None, side.key("v"))
    assert side.key("Up") == "up"
    side.send(frame(desk, source, 0, "Vim   /   Read only"))
    side.wait(0)
    assert desk.output == original
    assert side.key("Return") == "enter"
    grant = desk.claim(0, side.proc, dirty=False)
    assert grant
    try:
        side.send(
            frame(
                desk,
                source,
                0,
                "Input here   /   Vim only · source locked · Return to release",
            )
        )
        select(screen, main)
        screen.click(410, 700)
        screen.keys("x")
        assert desk.rejected.wait(2) and desk.output == original
        side.focus()
        assert desk.mirror_key(grant, side.key("v"))
        wait_for(lambda: "ridgev" in desk.output[0], "Focus key did not enter Vim")
        assert side.key("Return") == "enter"
    finally:
        desk.release(grant)
    assert not desk.mirror_key(grant, side.key("v"))
    assert desk.output[1] == original[1]
    select(screen, main)
    screen.click(410, 700)
    screen.keys("a")
    wait_for(lambda: "ridgeva" in desk.output[0], "original did not regain input")
    side.send(
        frame(
            desk, source, 0, "Released   /   Input back in Vim · Codex draft untouched"
        )
    )
    side.wait(0)
    sleep(0.08)
    capture(screen, out / "focus.webp")


def stress(desk, source, screen, side, out):
    # A second real PTY produces the rows; the mirror gets only a bounded projection.
    stop = threading.Event()
    samples = []

    def publish():
        while not stop.wait(0.05):
            data = frame(
                desk, source, 0, "Watching   /   Live samples · original owns input"
            )
            samples.append(side.send(data))

    thread = threading.Thread(target=publish)
    roots = [desk.app.pid, side.proc.pid]
    start_ticks = cpu(roots)
    started = monotonic()
    thread.start()
    try:
        old = screen.grab(1344, 270, 890, 230)
        word = "ridgeva"
        keys = []
        for ch in "lidation":
            word += ch
            keys.append(keystroke(screen, desk, word))
        drag = screen.drag()
        desk.expect("event split 670")
        wait_for(
            lambda: screen.grab(1344, 270, 890, 230) != old, "frozen data presenter"
        )
        assert thread.is_alive() and samples and "altitude" in source.output[0]
    finally:
        stop.set()
        thread.join(timeout=3)
    assert not thread.is_alive()
    last = cpu(roots)
    dt = monotonic() - started
    capture(screen, out / "load.webp")
    return {
        "keys_ms": keys,
        "drag": drag,
        "live_ms": round(1000 * dt, 1),
        "busy_cpu": cpu_rate(start_ticks, last, dt),
        "view_updates": len(samples),
        "view_bytes": sum(samples),
        "desktop": resources(roots[0]),
        "focus": resources(roots[1]),
        "producer_history": source.frames[0]["history"],
    }


def exercise(screen, bus, client, desk, source, out):
    # A fixed host isolates the cost and behavior of a cooperating Focus view.
    host = os.environ.get("GENTRIX_MIXED_HOST", client)
    result = {"client": client, "host": host, "backend": os.environ["GENTRIX_BACKEND"]}
    owners = [(f["shell"], f["foreground"]) for f in desk.frames]
    result["attach_ms"], docs = attach(desk, screen, host)
    main = top(screen)
    screen.click(168, 222)
    desk.expect("event inbox 1")
    screen.click(100, 350)
    desk.expect("event terminal 1")
    screen.click(410, 700)
    screen.keys("compare ridge")
    wait_for(lambda: "compare ridge" in desk.output[1], "Codex draft")
    screen.click(60, 222)
    desk.expect("event inbox 0")
    screen.click(100, 290)
    desk.expect("event terminal 0")
    screen.click(410, 700)
    type_keys(screen, ["Shift_L+a"])
    wait_for(lambda: "INSERT" in desk.output[0], "Vim editing")
    screen.keys(" ridge")
    wait_for(lambda: desk.output[0].splitlines()[0].endswith(" ridge"), "Vim draft")
    before = desk.output.copy()
    notes = {"work": "alpine", "review": "summit"}
    for role, x in [("work", 390), ("review", 930)]:
        screen.click(x, 434)
        screen.keys(notes[role])
    result["access"] = snapshot(bus)
    result["review"] = observe(bus, notes, "review")
    check(desk, screen, docs, notes, 550)
    assert desk.output == before
    with presenter(
        screen,
        client,
        frame(desk, source, 0, "Read only   /   Source owns input"),
        x=1344,
    ) as side:
        result["mirror_access"] = any(
            "altitude" in (name or "") or "altitude" in (text or "")
            for _, name, _, text in tree(bus)[0]
        )
        if result["backend"] == "xvfb":
            result["dead_key"] = compose(desk, screen, main, side, notes)
        source.write(0, "python3 -u stream.py 12\r")
        wait_for(lambda: "altitude" in source.output[0], "background PTY stream")
        handoff(desk, screen, main, side, source, out)
        result["load"] = stress(desk, source, screen, side, out)
        assert desk.output[1] == before[1]
        sleep(0.15)
        check(desk, screen, docs, notes, 670)
        before_park = desk.output.copy()
        park(screen, desk, True)
        screen.keys("hidden")
        result["parked_access"] = snapshot(bus)
        assert desk.output == before_park, "parked keyboard leaked"
        assert not desk.writer
        desk.write(0, " parked")
        wait_for(
            lambda: "ridgevalidation parked" in desk.output[0],
            "hidden producer stopped",
        )
        side.send(frame(desk, source, 0, "Source parked   /   Read only · no grant"))
        side.focus()
        assert not desk.mirror_key(None, side.key("v"))
        select(screen, main)
        capture(screen, out / "park.webp")
        start = monotonic()
        park(screen, desk, False)
        wait_for(lambda: screen.seam() in (670, 671), "restore divider")
        result["recovery_ms"] = elapsed(start)
        check(desk, screen, docs, notes, 670)
        result["recovered_access"] = snapshot(bus)
        assert desk.output[1] == before_park[1]
        side.focus()
        assert side.key("Return") == "enter"
        orphan = desk.claim(0, side.proc, dirty=False)
        assert orphan
    # Closing a mirror without explicitly returning the grant cannot strand the writer.
    select(screen, main)
    screen.click(410, 700)
    screen.keys(" here")
    wait_for(lambda: "parked here" in desk.output[0], "exited view stranded input")
    assert not desk.mirror_key(orphan, "v")
    result["idle"] = resources(desk.app.pid)
    initial = cpu([desk.app.pid])
    t = monotonic()
    sleep(0.6)
    result["idle_cpu"] = cpu_rate(initial, cpu([desk.app.pid]), monotonic() - t)
    desk.detach()
    wait_for(lambda: screen.seam() is None, "desktop still mapped")
    desk.write(0, " away")
    wait_for(lambda: "parked here away" in desk.output[0], "detached edit")
    result["reopen_ms"], fresh = attach(desk, screen, host)
    assert all(fresh[k]["id"] != docs[k]["id"] for k in docs)
    result["profiles"] = sum(fresh[k]["previous"] == k for k in docs)
    result["forms"] = sum(fresh[k]["draft"] == notes[k] for k in docs)
    assert [(f["shell"], f["foreground"]) for f in desk.frames] == owners
    assert "compare ridge" in desk.output[1]
    screen.click(410, 700)
    screen.keys(" return")
    wait_for(
        lambda: "ridgevalidation parked here away return" in desk.output[0],
        "reattached Vim",
    )
    assert "ridgevalidation" not in (desk.work / "trails.py").read_text()
    result["pty_drafts"] = 2
    result["parked_forms"] = 2
    result["handoff"] = [
        "read-only",
        "dirty refused",
        "original fenced",
        "Focus wrote",
        "expired refused",
        "original resumed",
        "writer returned on exit",
    ]
    desk.detach()
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--clients", nargs="+", choices=CLIENTS, default=CLIENTS)
    p.add_argument("--rounds", type=int, default=3, choices=range(1, 11))
    args = p.parse_args()
    if (
        not __debug__
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != os.environ["DISPLAY"]
    ):
        p.error("use integrated/measure.sh --mixed")
    if os.environ["GENTRIX_BACKEND"] == "xvfb":
        subprocess.run(["setxkbmap", "-layout", "us", "-variant", "intl"], check=True)
    screen = Surface(width=2304)
    clients = (
        args.clients
        if os.environ["GENTRIX_BACKEND"] == "gpu"
        else list(reversed(args.clients))
    )
    with (
        service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"),
        accessibility() as bus,
    ):
        for turn in range(args.rounds * len(clients)):
            cycle, slot = divmod(turn, len(clients))
            client = clients[(cycle + slot) % len(clients)]
            path = args.out / f"{cycle + 1}-{client}"
            path.mkdir()
            print("Starting", client, flush=True)
            with (
                (path / "client.log").open("w") as log,
                site(True, GUEST) as server,
                workspace(server, log, MixedDesk) as desk,
                producer(server, log) as source,
            ):
                try:
                    result = exercise(screen, bus, client, desk, source, path)
                    result["round"] = cycle + 1
                    result["slot"] = slot + 1
                    (path / "record.json").write_text(
                        json.dumps(result, indent=2) + "\n"
                    )
                    print(
                        client,
                        result["handoff"],
                        result["profiles"],
                        result["forms"],
                        flush=True,
                    )
                except Exception:
                    capture(screen, path / "failure.webp")
                    raise
    screen.conn.close()


if __name__ == "__main__":
    main()
