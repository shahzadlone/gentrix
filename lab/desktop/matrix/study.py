"""Identical single-window workspace journeys on private displays only."""

import argparse
import json
import os
import sys
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import monotonic, sleep

from PIL import ImageChops

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "integrated"), str(HERE.parent / "next/selection")]
from desk import Guests, Host, Workspace, command, process
from measure import Surface, accessibility, service_process, tree
from package import CLIENTS
from run import Desk, launch, send, stop, wait_for, workspace
from trial import elapsed, resources


class History:
    def __init__(self, proc):
        self.proc = proc
        self.lines = 0

    def fill(self):
        start = monotonic()
        send(self.proc, "0 " + b"seq 1 100000\r".hex())
        for line in self.proc.stdout:
            fields = line.split()
            if fields[:2] == ["grid", "0"] and int(fields[8]) > 99000:
                screen = bytes.fromhex(fields[4]).decode()
                if "100000\ngentrix $" in screen:
                    self.lines = int(fields[8])
                    return elapsed(start)
        raise RuntimeError("history producer stopped early")

    def read(self, first):
        send(self.proc, f"scroll 0 {first}")
        for line in self.proc.stdout:
            fields = line.split()
            if fields[0] == "scroll":
                assert (
                    int(fields[2]) == min(self.lines, first)
                    and int(fields[3]) == self.lines
                )
                return bytes.fromhex(fields[4]).decode()
        raise RuntimeError("no history reply")


@contextmanager
def history(log):
    with tempfile.TemporaryDirectory() as root:
        proc = launch(
            [os.environ["TRIAL_OWNER"]],
            root,
            dict(os.environ, GENTRIX_LONG_HISTORY="1"),
            log,
        )
        try:
            yield History(proc)
        finally:
            stop(proc)


def accessible(bus):
    nodes, missing = tree(bus)
    words = " ".join(s for _, name, _, text in nodes for s in (name, text) if s)
    return {
        "nodes": len(nodes) - 1,
        "unknown": len(missing),
        "prompt": "Compare the two routes" in words,
        "terminal": "TRAILS" in words,
        "rail": "Ridgeline" in words,
        "focused": sum(1 for n in nodes if n[2]),
    }


def image(screen):
    return screen.grab(224, 60, 1120, 448)


def compare(screen, guest, split):
    # Some toolkits paint their header before uploading the new textures.
    def matches():
        errors = guest.compare(screen, split)
        return errors if max(errors) < 2 else None

    return wait_for(matches, "guest interior differs from component pixels", 5)


def capture(screen, out, name):
    if os.environ["GENTRIX_BACKEND"] == "gpu":
        screen.capture(out / f"{name}.webp")


# Two more live PTYs on an independent owner. Both keep producing while
# the visible split moves; collect the end markers rather than infer drainage.
STREAM = """import sys,time,pathlib
stop=pathlib.Path('stop')
n=0
while not stop.exists():
    print(''.join(f'{n+j:09}   ridge  ' + 'storm '*9 + '\\n' for j in range(100)),end='',flush=True)
    n+=100
    time.sleep(.01)
print('drained',n)
"""


def under_load(desk, widths, log):
    with tempfile.TemporaryDirectory() as path:
        root = Path(path)
        (root / "stream.py").write_text(STREAM)
        owner = Desk(root, None, log)
        try:
            wait_for(
                lambda: all("gentrix $" in t for t in owner.output), "stream shells"
            )
            for pane in (0, 1):
                owner.write(pane, "python3 stream.py\r")
            wait_for(lambda: all("storm" in t for t in owner.output), "stream output")
            result = cycle(desk, widths)
            (root / "stop").touch()
            wait_for(
                lambda: all("drained " in t for t in owner.output), "drain both streams"
            )
            result["drained"] = [
                int(t.split("drained ")[-1].split()[0]) for t in owner.output
            ]
            assert min(result["drained"]) >= 100
            return result
        finally:
            owner.close()


def cycle(desk, positions):
    timings = []
    sizes = []
    for width in positions:
        start = monotonic()
        sizes.append(desk.resize(width))
        timings.append(elapsed(start))
    return {"ms": timings, "bytes": sum(sizes), "steps": len(positions)}


def trial(screen, bus, jobs, scroll, app, packages, out, log):
    record = {}
    start = monotonic()
    with process(command(app, packages), log) as proc:
        host = Host(screen, proc)
        desk = Workspace(host, jobs, scroll)
        record["native_bytes"] = desk.draw()
        record["first_ms"] = elapsed(start)
        sleep(0.22)
        record["access"] = accessible(bus)
        record["host"] = resources(proc.pid)
        before = image(screen)
        record["native_keys"] = [desk.press(k) for k in "trail"]
        assert desk.drafts == ["trail", ""]
        desk.press("2")
        for k in "sky":
            desk.press(k)
        assert desk.drafts == ["trail", "sky"]
        changed = image(screen)
        assert ImageChops.difference(before, changed).getbbox()
        desk.press("Right")
        assert desk.split == 624
        capture(screen, out, "structured")
        desk.press("Left")
        assert desk.split == 560
        # Exercise every width in both directions; record frames actually acknowledged.
        widths = [*range(576, 689, 16), *range(672, 431, -16), *range(448, 561, 16)]
        record["native_drag"] = under_load(desk, widths * 3, log)
        comparison = [624, 688, 624, 560, 496, 432, 496, 560]
        record["native_control"] = cycle(desk, comparison)
        assert desk.split == 560
        for index in (1, 2, 3, 0):
            desk.press("Down")
            assert desk.agent == index
            for k in "map" + chr(ord("a") + index):
                desk.press(k)
        assert all(desk.prompts[i] in job.output[1] for i, job in enumerate(jobs))
        record["agents"] = len({job.frames[1]["foreground"] for job in jobs})
        assert record["agents"] == 4
        desk.press("3")
        desk.press("v")
        assert "v#" in jobs[0].output[0]
        # Replay many non-sequential slices, never transporting the entire scrollback.
        ms = []
        previous = screen.terminal()
        for row in [21, 50_000, 98_970, 32_768, 2_000, 80_010, 900, 20_020] * 3:
            start = monotonic()
            desk.scroll = row
            desk.draw()
            ms.append(elapsed(start))
        assert ImageChops.difference(previous, screen.terminal()).getbbox()
        assert "20020" in scroll.read(20_020).splitlines()[:2]
        record["seek_ms"] = ms
        desk.press("1")
        record["before_guest"] = resources(proc.pid)
        start = monotonic()
        assert host.press("Return") == "enter"
        with process(
            [
                os.environ["TRIAL_ELECTRON"],
                "--ozone-platform=x11",
                str(HERE / "guests.cjs"),
            ],
            log,
        ) as renderer:
            guests = Guests(renderer)
            guests.update([0, 1], desk.split, desk.drafts)
            desk.guests = guests
            record["guest_bytes"] = desk.draw()
            record["guest_first_ms"] = elapsed(start)
            record["initial_error"] = compare(screen, guests, desk.split)
            record["guest_keys"] = [desk.press(key) for key in "guide"]
            assert desk.drafts == ["trailguide", "sky"]
            desk.press("2")
            desk.press("s")
            assert desk.drafts == ["trailguide", "skys"]
            record["guest_host"] = resources(proc.pid)
            record["guest_access"] = accessible(bus)
            record["renderers"] = resources(renderer.pid)
            record["guest_drag"] = cycle(desk, comparison)
            record["resize_error"] = compare(screen, guests, desk.split)
            capture(screen, out, "embedded")
            start = monotonic()
            with guests.roam(desk.split):
                desk.draw()
                record["roam_error"] = compare(screen, guests, desk.split)
                record["roam_ms"] = elapsed(start)
                record["three_pages"] = resources(renderer.pid)
                capture(screen, out, "roam")
            desk.draw()
            compare(screen, guests, desk.split)
            before = [job.output.copy() for job in jobs]
            start = monotonic()
            desk.press("F8")
            parked = image(screen)
            assert max(guests.compare(screen, desk.split)) > 2
            desk.press("z")
            assert [job.output for job in jobs] == before and desk.drafts == [
                "trailguide",
                "skys",
            ]
            record["park_ms"] = elapsed(start)
            start = monotonic()
            desk.press("F8")
            record["recovered_error"] = compare(screen, guests, desk.split)
            record["recover_ms"] = elapsed(start)
            assert ImageChops.difference(parked, image(screen)).getbbox()
            # Lose exactly one renderer. Preserve the other, its input and the terminal jobs.
            sibling = guests.pids[1]
            start = monotonic()
            assert host.press("F9") == "f9"
            guests.update([0], desk.split, desk.drafts, crash=True)
            assert guests.pids[1] == sibling
            desk.draw()
            record["rebind_error"] = compare(screen, guests, desk.split)
            record["rebind_ms"] = elapsed(start)
            desk.press("t")
            desk.press("1")
            desk.press("s")
            assert (
                desk.drafts == ["trailguides", "skyst"]
                and [job.output for job in jobs] == before
            )
            assert host.press("Return") == "enter"
            desk.guests = None
            desk.draw()
            wait_for(
                lambda: min(guests.compare(screen, desk.split)) > 2,
                "old texture still visible",
            )
        desk.press("3")
        desk.press("x")
        assert "vx#" in jobs[0].output[0]
        record["after"] = resources(proc.pid)
        record["draft_lengths"] = list(map(len, desk.drafts))
        record["jobs_preserved"] = all(
            desk.prompts[i] in job.output[1] for i, job in enumerate(jobs)
        )
        assert record["jobs_preserved"]
    return record


def run(args):
    screen = Surface()
    try:
        with ExitStack() as stack:
            log = stack.enter_context((args.output / "private.log").open("w"))
            stack.enter_context(
                service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately")
            )
            bus = stack.enter_context(accessibility())
            scroll = stack.enter_context(history(log))
            fill = scroll.fill()
            assert scroll.read(100001) == scroll.read(scroll.lines)
            jobs = [stack.enter_context(workspace(None, log)) for _ in range(4)]
            for job in jobs:
                job.write(0, "i")
            wait_for(lambda: all("INSERT" in d.output[0] for d in jobs), "Vim ready")
            for app in args.clients:
                out = args.output / app
                out.mkdir()
                print("starting", app, flush=True)
                try:
                    row = trial(screen, bus, jobs, scroll, app, args.packages, out, log)
                except Exception:
                    screen.capture(out / "failure.webp")
                    raise
                row.update(
                    client=app,
                    mode=os.environ["GENTRIX_BACKEND"],
                    fill_ms=fill,
                    history=scroll.lines,
                )
                (out / "record.json").write_text(json.dumps(row, indent=2) + "\n")
                print(
                    app,
                    row["first_ms"],
                    row["native_keys"],
                    row["guest_keys"],
                    row["access"],
                    flush=True,
                )
                if app != args.clients[-1]:
                    for i, job in enumerate(jobs):
                        job.write(1, "\x15")
                        if i == 0:
                            job.write(0, "\x08\x08")
                    wait_for(
                        lambda: (
                            all(
                                "map" + chr(97 + i) not in job.output[1]
                                for i, job in enumerate(jobs)
                            )
                            and "vx#" not in jobs[0].output[0]
                        ),
                        "reset private drafts",
                    )
    finally:
        screen.conn.close()


if __name__ == "__main__":
    if (
        not __debug__
        or not os.environ.get("DISPLAY")
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != os.environ["DISPLAY"]
    ):
        raise RuntimeError("use integrated/measure.sh --matrix")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("packages", type=Path)
    p.add_argument("clients", nargs="+", choices=CLIENTS)
    run(p.parse_args())
