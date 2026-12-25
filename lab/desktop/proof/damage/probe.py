"""Closed-loop retained desk transport. Run only via run.sh."""

import argparse
import json
import os
import sys
import traceback
from contextlib import ExitStack, closing, contextmanager
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from select import select
from socket import socketpair
from struct import Struct, pack
from subprocess import PIPE, Popen, TimeoutExpired
from time import monotonic_ns, sleep
from zlib import crc32

from PIL import ImageChops

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "boundaries/transport"))
from feed import COMMAND, HEIGHT, produce, render
from probe import CLIENTS, PATTERN, SIDES, Host, Surface, command, fields
from run import wait_for
from trial import BLUE, MINT

ACK = Struct("!10I")
GPU = Struct("!4I")
STATUS = (
    "commit",
    "short",
    "invalid",
    "obsolete",
    "need pair",
    "stale",
    "await key",
    "gap",
)
KEYS = (
    "step",
    "L",
    "R",
    "result",
    "wire_B",
    "copy_B",
    "app_B",
    "peak_L",
    "peak_R",
    "ack_us",
    "root_us",
)


def us():
    return monotonic_ns() // 1000


@lru_cache(maxsize=128)
def pane(side, epoch, width, tick, force):
    source = BytesIO(COMMAND.pack(side, epoch, width, tick, force))
    stream = BytesIO()
    produce(source, stream)
    return stream.getvalue()


@lru_cache(maxsize=64)
def reference(side, epoch, width, tick):
    image = render(side, epoch, width, tick)
    return crc32(image.tobytes()), image.convert("RGB").crop(
        (5, 5, width - 5, HEIGHT - 5)
    )


@contextmanager
def endpoint(app, route, args, log):
    with ExitStack() as stack:
        stream, client = socketpair()
        stack.enter_context(stream)
        stack.enter_context(client)
        stream.settimeout(8)
        options = {"stderr": log, "cwd": os.environ["HOME"], "bufsize": 0}
        argv = command(app, args.release)
        children = []
        try:
            if route == "proxy":
                adapter = Popen(
                    [args.out / route], stdin=client, stdout=PIPE, **options
                )
                children.append(adapter)
                native = Popen(argv, stdin=adapter.stdout, stdout=PIPE, **options)
                adapter.stdout.close()
            else:
                env = dict(os.environ, LD_PRELOAD=str(args.out / route))
                native = Popen(argv, stdin=client, stdout=PIPE, env=env, **options)
            children.append(native)
            client.close()
            yield stream, native
        finally:
            stream.close()
            for child in children:
                try:
                    child.wait(timeout=4)
                except TimeoutExpired:
                    child.kill()
                    child.wait()
                child.stdout.close()
        if any(child.returncode for child in children):
            raise RuntimeError("exit", [child.returncode for child in children])


class Journey:
    def __init__(self, record, screen, stream, native, out):
        self.record = record
        self.stream = stream
        self.host = Host(screen, native)
        self.out = out
        self.pulse = False
        self.epoch, self.split, self.ticks = 1, 560, (0, 0)

    def visible(self, label, start):
        if self.host.window is None:
            wait_for(self.host.locate, "native window", 12)
        screen = self.host.screen
        target = MINT if self.pulse else BLUE
        refs = [
            reference(i, self.epoch, w, t)[1]
            for i, (w, t) in enumerate(zip((self.split, 1120 - self.split), self.ticks))
        ]
        deadline = us() + 1_500_000
        while True:
            shots = screen.grab(224, 0, 1120, HEIGHT + 60)
            elapsed = us() - start
            marker = shots.getpixel((1315 - 224, 27))
            peaks = []
            for x, ref in zip((0, self.split), refs):
                crop = shots.crop((x + 5, 65, x + 5 + ref.width, 65 + ref.height))
                diff = ImageChops.difference(crop, ref)
                peaks.append(max(hi for _, hi in diff.getextrema()))
            pulse_error = max(abs(x - y) for x, y in zip(target, marker))
            if pulse_error <= 5 and max(peaks) <= 3:
                break
            if us() >= deadline:
                self.record["mismatch"] = {"peak": peaks, "pulse_error": pulse_error}
                screen.capture(
                    self.out
                    / f"{self.record['client']}-{self.record['mode']}-{self.record['route']}-miss.webp"
                )
                raise TimeoutError("stale root", label, self.ticks, peaks, marker)
            sleep(0.003)
        if self.record["route"] == "textures" and label in (
            "short resize",
            "new split",
        ):
            shots.save(self.out / (label.replace(" ", "-") + ".webp"), lossless=True)
        return peaks, elapsed

    def send(
        self,
        label,
        ticks,
        sides=(0, 1),
        *,
        epoch=1,
        split=560,
        expected="commit",
        force=False,
        pause=False,
    ):
        self.record["stage"] = label
        header = "\t".join([str(int(not self.pulse)), *fields(split), "3\n"]).encode()
        planes = [
            pane(i, epoch, split if i == 0 else 1120 - split, ticks[i], force)
            for i in sides
        ]
        body = [
            pack("!BHBH", epoch, split, sum(1 << i for i in sides), len(header)),
            header,
            *planes,
        ]
        if expected == "short":
            body[-1] = memoryview(body[-1])[: len(body[-1]) // 2]
        total = sum(map(len, body))
        if expected == "commit":
            target_epoch, target_split, target_ticks = epoch, split, ticks
        else:
            target_epoch, target_split, target_ticks = (
                self.epoch,
                self.split,
                self.ticks,
            )
        checks = [
            reference(i, target_epoch, w, t)[0]
            for i, (w, t) in enumerate(
                zip((target_split, 1120 - target_split), target_ticks)
            )
        ]
        start = us()
        self.stream.sendall(pack("!I", total))
        for piece in body[:-1]:
            self.stream.sendall(piece)
        if pause:
            tail = memoryview(body[-1])
            half = len(tail) // 2
            self.stream.sendall(tail[:half])
            assert not select([self.stream], [], [], 0.060)[0], "early acknowledgement"
            peaks, elapsed = self.visible("pending", start)
            self.record["hold"] = [*peaks, elapsed]
            body[-1] = tail[half:]
        self.stream.sendall(body[-1])
        raw = bytearray(ACK.size)
        view = memoryview(raw)
        while view:
            n = self.stream.recv_into(view)
            if not n:
                raise EOFError("endpoint")
            view = view[n:]
        ack = us() - start
        code, wire, copied, app, gen, width, left, right, *hashes = ACK.unpack(raw)
        assert STATUS[code] == expected, (label, expected, code)
        assert (gen, width, left, right) == (target_epoch, target_split, *target_ticks)
        assert hashes == checks and wire == total + 4
        if code:
            assert not copied and not app
        else:
            assert app == len(header) + 1120 * 448 * 4
            self.pulse = not self.pulse
            self.epoch, self.split, self.ticks = (
                target_epoch,
                target_split,
                target_ticks,
            )
        if self.record["route"] == "textures" and not code:
            calls = []
            for side in range(2):
                fd = self.host.proc.stdout
                assert select([fd], [], [], 4)[0], "no GL report"
                index, size, count, err = GPU.unpack(fd.read(GPU.size))
                assert index == side and not err, (index, side, err)
                calls.append([size, count])
            self.record["gl"].append([label, *calls])
            assert sum(c[0] for c in calls) == copied
        peaks, seen = self.visible(label, start)
        self.record["events"].append(
            [label, left, right, STATUS[code], wire, copied, app, *peaks, ack, seen]
        )

    def play(self):
        mode = self.record["mode"]
        for step in PATTERN:
            active = SIDES[step]
            ticks = tuple(t + (i in active) for i, t in enumerate(self.ticks))
            self.send(
                step,
                ticks,
                (0, 1) if mode == "pair" else active,
                force=mode != "damage",
            )
        if mode != "damage":
            return
        assert self.ticks == (15, 11)
        self.send("short pair", (16, 12), expected="short")
        self.send("paused pair", (16, 12), pause=True)
        self.send("skip L17", (18, 12), (0,), expected="gap")
        self.send("right only", (16, 13), (1,))
        self.send("late L17", (17, 13), (0,), expected="await key")
        self.send("repair L18", (18, 13), (0,), force=True)
        self.send("stale L17", (17, 13), (0,), expected="stale")
        self.send("short resize", (1, 1), epoch=2, split=624, expected="short")
        self.send("half resize", (1, 1), (0,), epoch=2, split=624, expected="need pair")
        self.send("new split", (1, 1), epoch=2, split=624)
        self.send("old geometry", (19, 14), expected="obsolete")
        self.send("resumed", (2, 2), epoch=2, split=624)


def run(args):
    screen = Surface()
    data = {"pattern": PATTERN, "columns": KEYS, "ack_B": ACK.size, "runs": []}
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for app in args.clients or CLIENTS:
            proxy = app in ("electron", "qt") or os.environ.get("DAMAGE_PROXY") == "1"
            route = "proxy" if proxy else "direct"
            modes = ["pair", "active", "damage"]
            shift = CLIENTS.index(app) % len(modes)
            trials = [(route, mode) for mode in modes[shift:] + modes[:shift]]
            if app == "imgui" and not proxy:
                trials.extend(("textures", mode) for mode in ("pair", "damage"))
            for route, mode in trials:
                r = {
                    "client": app,
                    "mode": mode,
                    "route": route,
                    "events": [],
                    "stage": "launch",
                }
                if route == "textures":
                    r["gl"] = []
                data["runs"].append(r)
                print(app, mode, route, file=log, flush=True)
                try:
                    with endpoint(app, route, args, log) as (stream, native):
                        Journey(r, screen, stream, native, args.out).play()
                        r["stage"] = "exit"
                    r["stage"] = "pass"
                except (OSError, EOFError, RuntimeError, AssertionError) as exc:
                    r["error"] = type(exc).__name__
                    traceback.print_exc(file=log)
                log.flush()
                print(
                    app,
                    mode,
                    route,
                    len(r["events"]),
                    r["stage"],
                    r.get("error", ""),
                    flush=True,
                )
                (args.out / "results.json").write_text(
                    json.dumps(data, separators=(",", ":")) + "\n"
                )
    return any("error" in r for r in data["runs"])


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") not in (":773", ":774")
        or os.environ["DISPLAY"] != os.environ.get("GENTRIX_PRIVATE_DISPLAY")
    ):
        raise RuntimeError("use run.sh")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("release", type=Path)
    p.add_argument("clients", nargs="*")
    args = p.parse_args()
    if set(args.clients) - set(CLIENTS):
        p.error("unknown client")
    sys.exit(run(args))
