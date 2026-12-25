"""Closed-loop image transport on private Xwayland displays only. Use run.sh."""

import argparse
import json
import os
import sys
import traceback
from contextlib import closing
from pathlib import Path
from subprocess import SubprocessError
from time import monotonic_ns, sleep

from feed import COMMAND, HEIGHT, Plane, receive, render
from PIL import ImageChops

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "matrix"))
from study import CLIENTS, Host, Surface, command, process

PATTERN = "B" + "LBLRB" * 3 + "LB"
SIDES = {"L": (0,), "R": (1,), "B": (0, 1)}


def micros():
    return monotonic_ns() // 1000


def fields(split):
    return [
        str(split),
        "Laptop    /    Ridgeline",
        "Survey   /   Instruments",
        *(f"  Codex {i}   Ready" for i in range(1, 5)),
        *([""] * 22),
        "Survey    /    two instruments",
        "Independent sample clocks    |    Ridge and Pass",
        "Move the split: both charts redraw. Replace the ridge sensor: only the left clock restarts.",
        *([""] * 12),
    ]


class Probe:
    def __init__(self, source, host, run, out):
        self.source, self.host, self.run, self.out = source, host, run, out
        self.planes = [Plane(1, 560), Plane(1, 560)]
        self.mode = run["mode"]

    def fetch(self, side, tick, *, force=False, old=None):
        plane = old or self.planes[side]
        cmd = COMMAND.pack(
            side, plane.gen, plane.width, tick, force or self.mode == "full"
        )
        self.source.stdin.write(cmd)
        self.source.stdin.flush()
        return receive(self.source.stdout)

    def apply(self, packet):
        return self.planes[packet[0]].apply(packet)

    def publish(self, event, expected, label):
        # A single root read checks both panes together. Never accept the header
        # pulse as proof the host uploaded either of the reconstructed images.
        width = self.planes[0].width
        model = fields(width)
        buffers = [plane.rgba for plane in self.planes]
        start = micros()
        event["host_B"] = self.host.paint(model, buffers)
        event["header_us"] = micros() - start
        polls = 0
        while True:
            both = self.host.screen.grab(224, 60, 1120, HEIGHT)
            cost = micros() - start
            peaks = []
            for x, reference in zip((0, width), expected):
                actual = both.crop((x + 5, 5, x + reference.width - 5, HEIGHT - 5))
                diff = ImageChops.difference(
                    actual, reference.crop((5, 5, reference.width - 5, HEIGHT - 5))
                )
                peaks.append(max(high for _, high in diff.getextrema()))
            polls += 1
            if max(peaks) <= 3 or cost >= 1_500_000:
                break
            sleep(0.003)
        event.update(visible_us=cost, peak=peaks, observations=polls)
        if max(peaks) > 3:
            self.host.screen.capture(
                self.out / f"{self.run['client']}-{self.mode}-mismatch.webp"
            )
            raise TimeoutError("pane pixels")
        if (
            self.run["client"] == "egui"
            and self.mode == "damage"
            and label in ("resize", "replace")
        ):
            self.host.screen.capture(self.out / f"{label}.webp")

    def step(self, label, ticks, actions):
        # Generate the full-frame oracle outside both timing intervals. It never
        # sees rectangle coordinates, transport headers or receiver storage.
        event = {"step": label, "ticks": ticks, "packets": []}
        self.run["events"].append(event)
        expected = [
            render(i, p.gen, p.width, t)
            for i, (p, t) in enumerate(zip(self.planes, ticks))
        ]
        start = micros()
        for side, tick, decision, options in actions:
            size, packet = self.fetch(side, tick, **options)
            if decision == "hold":
                self.held = packet
                result = "hold"
            elif decision == "drop":
                result = "drop"
            else:
                result = self.apply(packet)
            event["packets"].append([side, packet[1], tick, size, result])
            assert result == decision, (result, decision)
        if label == "late base":
            result = self.apply(self.held)
            event["packets"].append(
                [self.held[0], self.held[1], self.held[3], 0, result]
            )
            assert result == "await key"
        event["bridge_us"] = micros() - start
        for plane, image, tick in zip(self.planes, expected, ticks):
            assert plane.tick == tick and plane.rgba == image.tobytes(), label
        self.publish(event, [image.convert("RGB") for image in expected], label)

    def clean(self):
        clocks = [0, 0]
        for update in PATTERN:
            actions = []
            for i in SIDES[update]:
                clocks[i] += 1
                key = self.mode == "full" or clocks[i] in (1, 9)
                actions.append((i, clocks[i], "key" if key else "patch", {}))
            self.step(update, clocks.copy(), actions)

    def faults(self):
        l, r = [p.tick for p in self.planes]
        self.step("duplicate", [l, r], [(0, l, "stale", {})])
        self.step(
            "out of order", [l, r], [(0, l + 1, "hold", {}), (0, l + 2, "gap", {})]
        )
        self.step("late base", [l, r + 1], [(1, r + 1, "patch", {})])
        self.repair(0, [l + 2, r + 1])
        self.step(
            "loss", [l + 3, r + 1], [(1, r + 2, "drop", {}), (0, l + 3, "patch", {})]
        )
        self.step(
            "missing base",
            [l + 4, r + 1],
            [(1, r + 3, "gap", {}), (0, l + 4, "patch", {})],
        )
        self.repair(1, [l + 4, r + 3])
        before = self.planes
        self.planes = [Plane(2, 624), Plane(2, 496)]
        self.step(
            "resize",
            [1, 1],
            [
                (0, l + 5, "obsolete", {"old": before[0]}),
                (0, 1, "key", {}),
                (1, 1, "key", {}),
            ],
        )
        self.step("resize motion", [2, 2], [(0, 2, "patch", {}), (1, 2, "patch", {})])
        old = self.planes[0]
        self.planes[0] = Plane(3, old.width)
        self.step(
            "replace",
            [1, 3],
            [(0, 3, "obsolete", {"old": old}), (0, 1, "key", {}), (1, 3, "patch", {})],
        )
        self.step(
            "delayed key",
            [2, 4],
            [
                (0, 4, "obsolete", {"old": old, "force": True}),
                (1, 4, "patch", {}),
                (0, 2, "patch", {}),
            ],
        )

    def repair(self, i, ticks):
        assert self.planes[i].need_key and not self.planes[1 - i].need_key
        self.step(
            "repair " + "LR"[i],
            ticks,
            [(i, ticks[i], "key", {"force": self.planes[i].need_key})],
        )


def run(args):
    screen = Surface()
    data = {
        "pattern": PATTERN,
        "packet": "pane, generation, tick, received bytes incl header, disposition",
        "command_B": COMMAND.size,
        "runs": [],
    }
    with (
        closing(screen.conn),
        (args.out / "private.log").open("w") as log,
        process([sys.executable, str(HERE / "feed.py")], log) as source,
    ):
        for app in args.clients or CLIENTS:
            modes = ["full", "damage"]
            if CLIENTS.index(app) % 2:
                modes.reverse()
            for mode in modes:
                record = {"client": app, "mode": mode, "events": [], "stage": "startup"}
                data["runs"].append(record)
                try:
                    with process(command(app, args.release), log) as native:
                        host = Host(screen, native)
                        host.paint(fields(560), (b"", b""))
                        probe = Probe(source, host, record, args.out)
                        record["stage"] = "clean"
                        probe.clean()
                        if mode == "damage":
                            record["stage"] = "faults"
                            probe.faults()
                        record["stage"] = "exit"
                    record["stage"] = "pass"
                except (
                    AssertionError,
                    OSError,
                    RuntimeError,
                    ValueError,
                    SubprocessError,
                ) as exc:
                    record["error"] = type(exc).__name__
                    traceback.print_exc(file=log)
                log.flush()
                print(
                    app,
                    mode,
                    record["stage"],
                    len(record["events"]),
                    record.get("error", ""),
                    flush=True,
                )
                (args.out / "results.json").write_text(
                    json.dumps(data, separators=(",", ":")) + "\n"
                )


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") not in (":762", ":763")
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
