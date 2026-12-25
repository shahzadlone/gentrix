"""Run via run.sh on the disposable X11 seat only."""

import argparse
import json
import os
import sys
import traceback
from contextlib import ExitStack
from functools import reduce
from operator import xor
from pathlib import Path
from select import select
from subprocess import SubprocessError
from time import monotonic, sleep, time_ns

from PIL import Image, ImageChops, ImageStat

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "matrix"))
from study import (
    CLIENTS,
    Host,
    Surface,
    Workspace,
    command,
    process,
    wait_for,
    workspace,
)


def ms(start):
    return round((monotonic() - start) * 1000, 2)


def tag(row, center):
    # Decode an RGB scanline of both panes. Sample green in each cell's center.
    codes = row[(center - 192 + 2) * 3 + 1 : (center + 192) * 3 : 12]
    value = 0
    for green in codes:
        value = value << 1 | (green > 128)
    return value.to_bytes(12)


def word(text):
    value = 0
    for c in text:
        value = value * 27 + ord(c) - 96
    return value


class Live:
    def __init__(self, desk, renderer, row, out):
        self.desk, self.renderer, self.row, self.out = desk, renderer, row, out
        self.screen = desk.host.screen
        self.pixels = [b"", b""]
        self.keys = [None, None]
        self.serials = [0, 0]
        self.versions = [1, 1]
        self.words = ["", ""]
        self.absent = set()
        self.redraws = 0
        self.injected = 0
        self.wire = 0
        desk.guests = self

    def width(self, i):
        return 1120 - self.desk.split if i else self.desk.split

    def accept(self, i, pixels):
        w = self.width(i)
        if i in self.absent or len(pixels) != w * 448 * 4:
            return False
        img = Image.frombuffer("RGBA", (w, 448), pixels, "raw", "RGBA", 0, 1)
        key, mirror = [
            tag(img.crop((0, y, w, y + 1)).convert("RGB").tobytes(), w // 2)
            for y in (12, 436)
        ]
        if key != mirror or reduce(xor, key) or key[0] != 0xD0 + i or key[2] * 4 != w:
            raise ValueError("invalid optical frame")
        if key[1] != self.versions[i]:
            return False
        serial = int.from_bytes(key[3:5])
        if serial <= self.serials[i]:
            return False
        assert int.from_bytes(key[5:8]) == word(self.words[i])
        self.keys[i], self.serials[i], self.pixels[i] = key, serial, pixels
        return True

    def invalidate(self, sides):
        for i in sides:
            self.versions[i] += 1
            self.pixels[i], self.keys[i] = b"", None
            self.serials[i] = 0

    def replay(self, old):
        for i, pixels in enumerate(old):
            # Same geometry, nonempty genuine old image. Deliver before the
            # first new serial so ordering alone cannot explain rejection.
            assert pixels and len(pixels) == self.width(i) * 448 * 4
            assert self.serials[i] == 0 and i not in self.absent
            assert not self.accept(i, pixels)
            self.injected += 1

    def visible(self):
        for y in (12, 436):
            row = self.screen.grab(224, 60 + y, 1120, 1).tobytes()
            for i, center in enumerate(
                (self.desk.split // 2, 560 + self.desk.split // 2)
            ):
                key = tag(row, center)
                if i in self.absent:
                    if key[0] == 0xD0 + i:
                        return False
                elif key != self.keys[i]:
                    return False
        return True

    def pull(self, op="next", **kwargs):
        request = {"op": op, **kwargs}
        self.renderer.stdin.write((json.dumps(request) + "\n").encode())
        self.renderer.stdin.flush()
        if not select([self.renderer.stdout], [], [], 12)[0]:
            raise TimeoutError("guest control")
        reply = json.loads(self.renderer.stdout.readline())
        if op in ("state", "suspend"):
            return reply["state"]
        for i in reply["sides"]:
            width = self.width(i)
            bgra = self.renderer.stdout.read(width * 448 * 4)
            pixels = Image.frombytes(
                "RGBA", (width, 448), bgra, "raw", "BGRA"
            ).tobytes()
            assert self.accept(i, pixels), "unexpected late live frame"
        self.wire += self.desk.draw()
        if not self.visible():
            self.redraws += 1
            try:
                wait_for(self.visible, "both optical tags", 3)
            except TimeoutError:
                self.screen.capture(self.out / (self.row["client"] + "-timeout.webp"))
                self.row["mismatch"] = {
                    "op": op,
                    "expected": [k.hex() if k else None for k in self.keys],
                    "actual": [
                        [
                            tag(
                                self.screen.grab(224, 60 + y, 1120, 1).tobytes(), x
                            ).hex()
                            for x in (self.desk.split // 2, 560 + self.desk.split // 2)
                        ]
                        for y in (12, 436)
                    ],
                }
                raise
        now = time_ns() // 1_000_000
        reply["age"] = [
            (now - int.from_bytes(k[8:11])) % (1 << 24) if k else None
            for k in self.keys
        ]
        return reply

    def verify(self, phase):
        # The guest keeps painting. The reference is the actual accepted image,
        # not a newer read of the live page whose trace may have advanced.
        results = []
        for i, x in enumerate((224, 224 + self.desk.split)):
            w = self.width(i)
            actual = self.screen.grab(x, 60, w, 448)
            expected = Image.frombuffer(
                "RGBA", (w, 448), self.pixels[i], "raw", "RGBA", 0, 1
            )
            diff = ImageChops.difference(actual, expected.convert("RGB")).crop(
                (5, 5, w - 5, 443)
            )
            results.append(round(sum(ImageStat.Stat(diff).mean) / 3, 5))
        self.row.setdefault("rgb_mae", {})[phase] = results
        assert max(results) < 2

    def ready(self):
        states = self.pull("state")
        for i, state in enumerate(states):
            assert state["draft"] == self.words[i] and state["width"] == self.width(i)
            assert (
                state["focused"] and state["ready"] == "complete" and state["painting"]
            )
        return states

    def type(self, text):
        i = self.desk.active
        for c in text:
            start = monotonic()
            received = self.desk.host.press(c)
            self.words[i] += c
            self.pull("type", side=i, key=received)
            self.row.setdefault("key_ms", []).append(ms(start))

    def stream(self):
        start = monotonic()
        trace = [[0, *self.serials]]
        while monotonic() - start < 1.6:
            packet = self.pull()
            trace.append([ms(start), *self.serials, *packet["age"]])
        self.row["trace"] = trace
        assert all(b > a for a, b in zip(trace[0][1:], self.serials))
        # Intentionally miss several ticks. The next pull should get the
        # latest paints, not a backlog of every intermediate 2 MB pair.
        prior = self.serials.copy()
        sleep(0.25)
        packet = self.pull()
        self.row["stall"] = {
            "advance": [b - a for a, b in zip(prior, self.serials)],
            "age": packet["age"],
        }

    def resize(self):
        old = self.pixels.copy()
        records = self.row["resize"] = []
        for target in (624, 688, 624, 560, 496, 432, 496, 560):
            start = monotonic()
            self.desk.host.press("Right" if target > self.desk.split else "Left")
            self.desk.split = target
            self.invalidate((0, 1))
            if target == 560:
                self.replay(old)
            packet = self.pull("resize", split=target)
            elapsed = ms(start)
            first = self.serials.copy()
            while not all(b > a for a, b in zip(first, self.serials)):
                self.pull()
                if monotonic() - start > 5:
                    raise TimeoutError("independent update after resize")
            records.append([target, elapsed, *packet["age"], *first, *self.serials])
        self.verify("resized")

    def park(self):
        old = self.pixels.copy()
        start = monotonic()
        self.desk.host.press("F8")
        self.desk.parked = True
        self.absent = {0, 1}
        self.invalidate((0, 1))
        before = self.pull("park")["state"]
        self.row["park_ms"] = ms(start)
        start = monotonic()
        self.desk.host.press("z")  # no guest writer while parked
        sleep(0.25)
        after = self.pull("state")
        assert self.visible() and all(not s["painting"] for s in before + after)
        self.row["park"] = {
            "ms": ms(start),
            "visibility": [s["visibility"] for s in after],
            **{
                k: [b[k] - a[k] for a, b in zip(before, after)]
                for k in ("count", "paints")
            },
        }
        before = self.pull("suspend")
        start = monotonic()
        sleep(0.25)
        after = self.pull("state")
        assert self.visible() and all(not s["focused"] for s in after)
        self.row["suspended"] = {
            "ms": ms(start),
            **{
                k: [b[k] - a[k] for a, b in zip(before, after)]
                for k in ("count", "paints")
            },
        }
        start = monotonic()
        self.desk.host.press("F8")
        self.desk.parked = False
        self.absent.clear()
        self.replay(old)
        self.pull("recover")
        self.row["recover_ms"] = ms(start)
        self.ready()
        self.verify("resumed")

    def lose(self):
        old = self.pixels[:1]
        self.desk.host.press("2")
        self.desk.active = 1
        self.desk.host.press("F9")
        self.absent.add(0)
        self.invalidate((0,))
        start = monotonic()
        first = self.serials[1]
        self.row["loss"] = self.pull("crash")["loss"]
        self.row["clear_ms"] = ms(start)
        self.type("y")
        for _ in range(3):
            self.pull()
        self.row["sibling_advance"] = self.serials[1] - first
        assert self.row["sibling_advance"] >= 5
        start = monotonic()
        self.absent.clear()
        self.replay(old)
        self.pull("rebind")
        self.row["rebind_ms"] = ms(start)
        self.ready()
        self.desk.host.press("1")
        self.desk.active = 0
        self.type("l")


def trial(screen, jobs, row, args, log):
    with process(command(row["client"], args.packages), log) as native:
        host = Host(screen, native)
        desk = Workspace(host, jobs, None)
        desk.draw()
        row["stage"] = "open"
        start = monotonic()
        with process(
            [
                os.environ["TRIAL_ELECTRON"],
                "--ozone-platform=x11",
                str(HERE / "live.cjs"),
            ],
            log,
        ) as renderer:
            live = Live(desk, renderer, row, args.out)
            row["electron"] = live.pull("open")["electron"]
            row["first_ms"] = ms(start)
            row["visibility"] = [s["visibility"] for s in live.ready()]
            live.verify("open")
            row["stage"] = "keys"
            live.type("tra")
            host.press("2")
            desk.active = 1
            live.type("sk")
            row["stage"] = "stream"
            live.stream()
            row["stage"] = "resize"
            live.resize()
            row["stage"] = "park"
            live.park()
            host.press("1")
            desk.active = 0
            live.type("i")
            row["stage"] = "crash"
            live.lose()
            row["stage"] = "final"
            states = live.ready()
            row["drafts"] = [s["draft"] for s in states]
            assert row["drafts"] == ["trail", "sky"]
            live.verify("final")
            row.update(
                replayed=live.injected,
                header_early=live.redraws,
                wire_bytes=live.wire,
                paint_discards=[s["discarded"] for s in states],
            )
            if row["client"] == "egui":
                screen.capture(args.out / "live.webp")
    row["stage"] = "pass"


def main(args):
    result = {
        "path": os.environ["GENTRIX_BACKEND"],
        "clock_hz": [30, 12],
        "stall_ms": 250,
        "trace": "[elapsed ms, L tick, R tick, L age ms, R age ms]; initial ticks only on row zero",
        "resize": "[split, key-to-both ms, L age, R age, L tick, R tick, next L tick, next R tick]",
        "clients": [],
    }
    with ExitStack() as stack:
        screen = Surface()
        stack.callback(screen.conn.close)
        log = stack.enter_context((args.out / "private.log").open("w"))
        jobs = [stack.enter_context(workspace(None, log)) for _ in range(4)]
        for app in args.clients or CLIENTS:
            row = {"client": app, "stage": "native"}
            result["clients"].append(row)
            try:
                trial(screen, jobs, row, args, log)
            except (
                AssertionError,
                OSError,
                RuntimeError,
                ValueError,
                SubprocessError,
            ) as exc:
                row["failure"] = type(exc).__name__
                traceback.print_exc(file=log)
            log.flush()
            print(app, row["stage"], row.get("failure"), row.get("park"), flush=True)
            (args.out / "results.json").write_text(
                json.dumps(result, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") not in (":754", ":755", ":842")
        or os.environ["DISPLAY"] != os.environ.get("GENTRIX_PRIVATE_DISPLAY")
    ):
        raise RuntimeError("use run.sh")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("packages", type=Path)
    parser.add_argument("clients", nargs="*")
    args = parser.parse_args()
    if set(args.clients) - set(CLIENTS):
        parser.error("unrecognized matrix client")
    main(args)
