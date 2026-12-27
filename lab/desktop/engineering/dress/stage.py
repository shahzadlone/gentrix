"""Witness changes on an isolated X server; never measure an acknowledgement as a paint."""

import json
from pathlib import Path
import sys
from time import monotonic, sleep
from types import SimpleNamespace
from contextlib import ExitStack

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "surface"))
from client import (
    Client,
    NAMES,
    button,
    click,
    clipboard,
    changes,
    running,
    process,
    require_seat,
    wait_for,
)
from probe import live, clock, ms, resources

sys.path.insert(0, str(HERE.parents[2] / "keeper"))
# The desktop runner has its own module named trial.
from importlib.util import spec_from_file_location, module_from_spec

spec = spec_from_file_location("keeper_trial", HERE.parents[2] / "keeper/trial.py")
keeper_trial = module_from_spec(spec)
spec.loader.exec_module(keeper_trial)

# Load the existing guest readiness check separately from this stage's main.
surface = spec_from_file_location("surface_stage", HERE.parent / "surface/stage.py")
surface_stage = module_from_spec(surface)
surface.loader.exec_module(surface_stage)
settled = surface_stage.settled


class Workspace(Client):
    def marker(self, side):
        return self.screen.grab(628 + 560 * side, 156, 1, 1).getpixel((0, 0))

    def editor(self, side):
        click(self.screen, 282 + 560 * side, 376)
        sleep(0.06)

    def transcript(self, side):
        return self.screen.grab(224 + 560 * side, 175, 528, 174)

    def picture(self, guest, i):
        data = guest.pixels[i]
        expected = Image.frombytes("RGBA", (560, 448), data).convert("RGB")
        self.post(f"image {i}\n".encode() + data)

        def match():
            actual = self.screen.grab(212 + 560 * i, 436, 560, 448)
            return (
                max(x[1] for x in ImageChops.difference(expected, actual).getextrema())
                <= 4
            )

        wait_for(match, "guest pixels", 4)

    def frame(self, action, zone=0, progress=0):
        start = monotonic()
        self.controller.stdin.write((action + "\n").encode())
        self.controller.stdin.flush()
        data = self.controller.stdout.readline()
        _, n, _, _, z, p, _ = data.split()
        assert (int(z), int(p)) == (zone, progress), (action, data, zone, progress)
        self.post(data)
        # Separate successive samples by 12 levels so small color conversions
        # cannot satisfy the NEXT barrier. Do not quantize the rain clock.
        witness = 60 + 12 * (int(n) % 16), 220, 100
        while True:
            actual = self.screen.grab(1320, 25, 1, 1).getpixel((0, 0))
            if max(abs(a - b) for a, b in zip(actual, witness)) <= 3:
                break
            if monotonic() - start > 3:
                raise TimeoutError((witness, actual))
            sleep(0.001)
        return ms(start)

    def action(self, key, kind, **kwargs):
        self.keys(key)
        event = self.receive(kind)
        assert event == kind, event
        return self.frame(event, **kwargs)


def shell(c, row, links):
    # No raw PTY data goes to the GUI. Switch screens while a peer remains visible.
    previous = c.transcript(1)
    left = links[0]
    left.grant()
    left.key(
        "printf '\\033[?1049h\\033[2J\\033[H\\033[36mRIDGE-ALT\\033[0m\\r\\n'; read -r x; printf '\\033[?1049l\\rDone 0%%\\r\\033[KDone 100%%\\n'\r"
    )
    left.expect("RIDGE-ALT", lambda s: s.alt)
    c.load(0)
    assert "RIDGE-ALT" in c.text[0] and "cedar map" not in c.text[0]
    alt = c.transcript(0)
    left.key(b"\r")
    left.expect("Done 100%\nlab $", lambda s: not s.alt)
    c.load(0)
    row["alt_delta"] = changes(alt, c.transcript(0))
    assert (
        "Done 100%" in c.text[0]
        and "Done 0%\n" not in c.text[0]
        and row["alt_delta"] > 100
    )
    # Reflow and restore around an actual live prompt.
    for width in (40, 64):
        c.owner.request("resize", 0, width, 29)
        left.expect("lab $", lambda s: s.cols == width)
        c.load(0)
    left.key(
        'clear; echo "Ridgeline     界    café    e\u0301"; echo "Trail review ready"\r'
    )
    left.expect("Trail review ready\nlab $")
    c.load(0)
    row["peer_delta"] = changes(previous, c.transcript(1))
    assert row["peer_delta"] < 20
    click(c.screen, 256, 187)
    # A new frame must have a chance to move keyboard focus before selection.
    sleep(0.08)
    c.keys("Control_L+a", "Control_L+c")
    text = clipboard()
    row["copy"] = text.rstrip() == c.text[0].rstrip()
    row["unicode"] = [s in text for s in ("界", "café", "e\u0301")]
    c.editor(0)
    c.keys(*"echo", "space", *"ridge", "Return")
    event = c.receive("send")
    assert event == "send 0 echo ridge", event
    start = monotonic()
    left.key(event.split(" ", 2)[2] + "\r")
    left.expect("\nridge\nlab $")
    c.load(0)
    row["pty_ms"] = ms(start)
    assert "\nridge\nlab $" in c.text[0]
    c.keys(*"draft")
    c.keys("Control_L+a", "Control_L+c")
    assert clipboard() == "draft"
    c.keys("End")


def guests(c, g, row):
    g.reset()
    g.show(["blue", "gents"])
    settled(g, row)
    row["electron"] = g.info["electron"]
    row["guest_ms"] = []
    for i, word in enumerate(("trail", "review")):
        c.picture(g, i)
        x, y = g.state[i]["field"]
        click(c.screen, 212 + i * 560 + x, 436 + y)
        event = c.receive("guest")
        assert event == f"guest {i} {x} {y}", event
        for ch in word:
            start = monotonic()
            c.keys(ch)
            action = c.receive("guestkey")
            assert action == f"guestkey {i} {ch}", action
            g.key(i, ch)
            c.picture(g, i)
            row["guest_ms"].append(ms(start))
        assert g.state[i]["draft"] == word
    g.revoke(1)
    g.key(1, "x")
    assert g.info["denied"] == "revoked"
    g.grant(1)
    c.editor(0)


def drag(c, root, row):
    screen = c.screen

    def mini():
        return screen.grab(212, 52, 218, 73)

    def press():
        screen.move(380, 155)
        sleep(0.04)
        button(screen, True)
        event = c.receive("grab")
        assert event == "grab 380 155", event
        c.frame(event, -1)

    press()
    try:
        states = []
        for x, z in (
            (600, -1),
            (771, -1),
            (787, -1),
            (821, 1),
            (758, 1),
            (746, -1),
            (935, 1),
        ):
            screen.move(x, 250)
            event = c.receive("drag")
            assert event == f"drag {x} 250", event
            c.frame(event, z)
            states.append(mini())
            if x in (600, 935):
                c.render(root / ("left.webp" if z < 0 else "right.webp"))
        row["map_delta"] = changes(states[0], states[3])
        assert row["map_delta"] > 5
    finally:
        button(screen, False)
    drop = c.receive("drop")
    assert drop == "drop 935 250", drop
    c.frame(drop)
    press()
    try:
        c.action("Escape", "cancel")
    finally:
        button(screen, False)
    assert c.receive("drop", 0.08) is None


def effects(c, root, row):
    def rail():
        return c.screen.grab(0, 0, 200, 900)

    def cursor():
        return c.screen.grab(910, 245, 120, 35)

    c.frame("reduce 1")
    c.frame("move 1010 260")
    before = rail()
    still = cursor()
    for i in range(3):
        c.frame("tick 0")
    assert ImageChops.difference(before, rail()).getbbox() is None
    c.frame("reduce 0")
    row["trail_px"] = changes(still, cursor())
    active = rail()
    for _ in range(6):
        c.frame("tick 0")
    row["rain_px"] = sum(
        ImageChops.difference(active, rail()).convert("L").histogram()[3:]
    )
    assert row["trail_px"] > 4 and row["rain_px"] > 10, row
    c.render(root / "workspace.webp")
    c.frame("move 1130 45")


def lifecycle(c, root, row, g, links):
    # Reverse before the park boundary. Neither a duplicate transfer nor a new writer.
    c.action("F8", "park")
    c.frame("tick 400", progress=400)
    c.action("F8", "park", progress=400)
    c.frame("tick 150", progress=250)
    c.frame("tick 250")
    before = g.state.copy()
    for link in links:
        generation = link.grant()
        # A later write is observable even though the UI has relinquished control.
        link.key("(sleep 0.15; echo continued-$((6*7))) &\r")
        assert link.ask("park") == "parked"
        assert link.ask(f"key {generation} 2 78") == "parked"
    c.action("F8", "park")
    c.frame("tick 100", progress=100)
    c.render(root / "park-1.webp")
    g.park()
    g.key(0, "x")
    assert g.info["denied"] == "parked"
    row["park_ms"] = []
    for n in range(2, 11):
        row["park_ms"].append(c.frame("tick 100", progress=n * 100))
        c.render(root / f"park-{n}.webp")
    for link in links:
        link.expect("continued-42")
    click(c.screen, 920, 612)
    c.keys("q")
    assert c.events.empty(), "parked guest took input"
    c.editor(0)
    c.keys("x")
    sleep(0.05)
    assert c.events.empty(), "parked editor took input"
    start = monotonic()
    c.action("F8", "park", progress=1000)
    g.recover()
    settled(g, row)
    for i, link in enumerate(links):
        assert link.ask("resume") == "live"
        assert link.ask(f"key {link.grants['writer']} 2 78") == "stale"
        assert g.state[i]["pid"] != before[i]["pid"]
        g.key(i, "z", before[i]["lease"])
        assert g.info["denied"] == "stale" and g.state[i]["draft"] == before[i]["draft"]
        c.post(f"image {i}\n".encode() + g.pixels[i])
    for n in range(9, -1, -1):
        c.frame("tick 100", progress=n * 100)
    for i in range(2):
        c.picture(g, i)
        c.load(i)
        assert "continued-42" in c.text[i]
    row["return_ms"] = ms(start)
    c.editor(0)
    c.keys("Control_L+a", "Control_L+c")
    assert clipboard() == "draft"
    c.keys("End")
    c.render(root / "return.webp")
    c.frame("reduce 1")
    c.action("F8", "park", progress=1000)
    c.action("F8", "park")
    c.frame("reduce 0")


def measure(c, row):
    # Closed loop: each new command waits for a distinct client paint. No FPS inference.
    pid = c.proc.pid
    start = clock(pid)
    sleep(0.4)
    row["idle_cpu_ms"] = round((clock(pid) - start) * 1000)
    row["samples"] = {}
    for mode in ("ambient", "drag", "park"):
        times = []
        t = monotonic()
        cpu = clock(pid)
        for i in range(40):
            if mode == "ambient":
                value = c.frame(f"move {480 + i * 10} 275")
            elif mode == "drag":
                x = 400 if i % 2 == 0 else 1050
                value = c.frame(
                    ("grab" if not i else "drag") + f" {x} 155", -1 if x == 400 else 1
                )
            elif i % 10 == 0:
                value = c.frame("park", progress=1000 if i % 20 else 0)
            else:
                n = min(1000, 125 * (i % 10))
                value = c.frame("tick 125", progress=1000 - n if i % 20 > 9 else n)
            times.append(value)
        row["samples"][mode] = dict(
            wall_ms=ms(t), cpu_ms=round(1000 * (clock(pid) - cpu)), ms=times
        )
        if mode == "drag":
            c.frame("cancel")
    row["memory"] = resources(pid)


def main(out, release, keeper, *names):
    require_seat()
    mode = out / "mode.json"
    data = dict(mode=json.loads(mode.read_text()) if mode.exists() else None, rows={})
    with (
        (out / "private.log").open("w") as log,
        process(live.command(), log) as provider,
    ):
        g = live.Live(provider)
        for name in names or NAMES:
            root = out / name
            root.mkdir()
            row = data["rows"][name] = dict(phase="start", unsettled=0)
            try:
                with (
                    running(
                        root, release.parent, keeper, name, log, client_type=Workspace
                    ) as c,
                    process([release.parent / "motion"], log) as c.controller,
                    ExitStack() as stack,
                ):
                    rig = SimpleNamespace(
                        stack=stack, root=c.owner.directory, epoch=c.owner.epoch
                    )
                    links = [keeper_trial.Stream(rig, i) for i in range(2)]
                    row["phase"] = "shell"
                    shell(c, row, links)
                    row["phase"] = "guests"
                    guests(c, g, row)
                    row["phase"] = "effects"
                    effects(c, root, row)
                    row["phase"] = "magnet"
                    drag(c, root, row)
                    row["phase"] = "park"
                    lifecycle(c, root, row, g, links)
                    row["phase"] = "timing"
                    measure(c, row)
                    row["phase"] = "complete"
            finally:
                (out / "results.json").write_text(
                    json.dumps(data, separators=(",", ":")) + "\n"
                )
                print(name, row["phase"], flush=True)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), *sys.argv[4:])
