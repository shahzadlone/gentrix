"""Drive live matrix windows; read rendered images only outside query batches."""

import argparse
import json
import os
import sys
import traceback
from contextlib import ExitStack
from pathlib import Path
from subprocess import SubprocessError

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "matrix"))
from study import CLIENTS, Host, Surface, Workspace, command, process, workspace

BG = (8, 12, 22)
WIDTHS = [560, 432, 688, 496, 624, 560, 432, 688, 496, 624, 560]
PATH = [
    (72, 316),
    (102, 305),
    (136, 293),
    (174, 265),
    (211, 254),
    (247, 251),
    (280, 264),
    (311, 278),
    (343, 280),
    (376, 261),
    (414, 219),
    (446, 202),
]


class Renderer:
    def __init__(self, proc, row):
        self.proc, self.row = proc, row
        self.gpu = self.reply()

    def reply(self):
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("native renderer stopped")
        return json.loads(line)

    def send(self, action, value=0):
        self.proc.stdin.write(f"{action} {value}\n".encode())
        self.proc.stdin.flush()
        if action == "q":
            return
        if action == "v":
            data = self.proc.stdout.read(self.size[0] * self.size[1] * 4)
            self.row["readbacks"] += 1
            return Image.frombytes("RGBA", self.size, data).convert("RGB")
        reply = self.reply()
        if action == "b":
            assert len(reply["ns"]) == 72 and min(reply["ns"]) > 0, "invalid GPU query"
            return reply["ns"]
        assert reply["stale"] == (action == "l"), "epoch mismatch"
        if action == "g":
            assert self.gpu["broker"] == reply["renderer"], "GPU mismatch"
            assert "llvmpipe" not in reply["renderer"].lower(), "software renderer"
            self.size = (value + 208, 584)
            self.row["pixmap"] = reply["pixmap"]
            self.row["imports_ms"].append(reply["total_ms"])
        return reply

    def frame(self, action, value=0):
        self.send(action, value)
        return self.send("v")

    def expect(self, actual, reference=None, *, parked=False):
        expected = Image.new("RGB", self.size, BG)
        if reference:
            w, h = reference.size
            if parked:
                reference = reference.transform(
                    (w // 8, h // 8),
                    Image.Transform.AFFINE,
                    (8, 0, 0, 0, 8, 0),
                    Image.Resampling.BILINEAR,
                )
                expected.paste(reference, (w + 128 - w // 16, h + 76 - h // 16))
            else:
                expected.paste(reference, (32, 32))
        error = max(
            high for _, high in ImageChops.difference(expected, actual).getextrema()
        )
        key = "dock_max_error" if parked else "max_error"
        self.row[key] = max(error, self.row.get(key, 0))
        assert error <= int(parked), f"RGB mismatch: {error}"
        self.row["reference_checks"] += 1

    def fds(self):
        broker = self.proc.pid
        (child,) = Path(f"/proc/{broker}/task/{broker}/children").read_text().split()
        return [len(list(Path(f"/proc/{pid}/fd").iterdir())) for pid in (broker, child)]


def changed(a, b):
    r, g, blue = ImageChops.difference(a, b).split()
    diff = ImageChops.lighter(r, ImageChops.lighter(g, blue))
    return diff.width * diff.height - diff.histogram()[0]


def sheet(out, frames):
    board = Image.new("RGB", (3 * 384 + 8, 2 * 292 + 4), "#394358")
    for i, frame in enumerate(frames):
        board.paste(
            frame.resize((384, 292), Image.Resampling.LANCZOS),
            (388 * (i % 3), 296 * (i // 3)),
        )
    board.save(out, quality=90, method=5)


def validate(screen, desk, fx, row):
    # Start each new import with a partially warped old canvas. Replacing the
    # texture must also replace the output dimensions and clear every old pixel.
    for i, width in enumerate(WIDTHS):
        desk.drafts[0] = f"Ridgeline / checkpoint {i}"
        desk.resize(width)
        desk.draw()  # Re-present: a header marker alone is not a full-pane fence.
        initial = fx.frame("g", width)
        reference = screen.grab(224, 60, width, 448)
        fx.expect(initial, reference)
        bent = fx.frame("s", 500)
        assert changed(initial, bent) > width * 100, "no displacement"
        # Compare identical widths after the shader cache and allocations have warmed.
        if i == len(WIDTHS) // 2:
            row["fd_start"] = fx.fds()
            first = initial
    row["fd_end"] = fx.fds()
    assert row["fd_start"] == row["fd_end"], "descriptor drift"
    assert changed(first, initial) > 0, "new draft missing"

    # The ribbon consumes actual root positions from a scripted private-seat path.
    for x, y in PATH:
        screen.root.warp_pointer(224 + x, 60 + y)
        sample = screen.root.query_pointer()
        point = (sample.root_x - 224, sample.root_y - 60)
        assert point == (x, y), "private pointer did not move"
        fx.send("h", point[0] * 1000 + point[1])
    trace = fx.frame("t", 12)
    row["trace_pixels"] = changed(initial, trace)
    assert 2000 < row["trace_pixels"] < 40000, "trail not localized"
    for x, y in PATH[2:]:
        p = (x + 32, y + 32)
        assert trace.getpixel(p)[2] > initial.getpixel(p)[2], "missing trail sample"

    # Geometric checks at half-pull, including coverage outside the old rect.
    for p in [(45, 70), (545, 150)]:
        assert bent.getpixel(p) == BG, "vacated region not cleared"
    for p in [(260, 145), (610, 535)]:
        assert bent.getpixel(p) != BG, "ribbon coverage"
    dock = fx.frame("s", 1000)
    fx.expect(dock, reference, parked=True)
    reverse = fx.frame("s", 500)
    assert not changed(bent, reverse), "reverse diverged"
    restored = fx.frame("s", 0)
    fx.expect(restored, reference)
    fx.expect(fx.frame("d", 0), reference)
    burst = fx.frame("d", 460)
    row["burst_pixels"] = changed(initial, burst)
    assert row["burst_pixels"] > 50000, "no disintegration"
    fx.expect(fx.frame("d", 1000))
    row["seed_delta"] = changed(burst, fx.frame("e", 460))
    assert row["seed_delta"] > 5000, "seed ignored"
    assert not changed(burst, fx.frame("d", 460)), "non-deterministic seed"
    fx.expect(fx.frame("p"), reference, parked=True)
    fx.expect(fx.frame("r"), reference)
    fx.expect(fx.frame("f"))
    row["ns"] = {
        name: fx.send("b", ord(op))
        for name, op in [("direct", "r"), ("pull", "s"), ("trace", "t"), ("break", "d")]
    }

    # Old snapshots remain valid at the kernel level: reject them in the consumer.
    fx.expect(fx.frame("x"))
    stale = fx.send("l")
    fx.expect(fx.send("v"))
    desk.press("s")
    desk.draw()
    resumed = fx.send("g", 560)
    assert stale["epoch"] == resumed["epoch"] == 2, "unexpected generation"
    new = screen.grab(224, 60, 560, 448)
    assert changed(new, reference), "typed update missing"
    fx.expect(fx.send("v"), new)
    fx.expect(fx.frame("p"), new, parked=True)
    return new, [initial, trace, bent, dock, restored, burst]


def trial(screen, jobs, row, args, log):
    app = row["client"]
    with ExitStack() as stack:
        with process(command(app, args.packages), log) as proc:
            host = Host(screen, proc)
            desk = Workspace(host, jobs, None)
            desk.draw()
            child = stack.enter_context(
                process([str(args.out / "render"), str(host.window.id)], log)
            )
            fx = Renderer(child, row)
            stack.callback(fx.send, "q")
            reference, frames = validate(screen, desk, fx, row)
        assert proc.returncode == 0, "unclean producer exit"
        fx.expect(fx.frame("s", 0), reference)
        fx.expect(fx.frame("x"))
        assert fx.send("l")["epoch"] == 3, "late replay generation"
        fx.expect(fx.send("v"))
    sheet(args.out / f"{app}.webp", frames)
    return fx.gpu


def main(args):
    data = {
        "widths": WIDTHS,
        "height": 448,
        "samples": 72,
        "warmup": 8,
        "path": PATH,
        "seeds": [7331, 1919],
        "clients": [],
    }
    screen = Surface()
    with ExitStack() as stack:
        stack.callback(screen.conn.close)
        log = stack.enter_context((args.out / "private.log").open("w"))
        jobs = [stack.enter_context(workspace(None, log)) for _ in range(4)]
        for app in args.clients or CLIENTS:
            row = {
                "client": app,
                "imports_ms": [],
                "reference_checks": 0,
                "readbacks": 0,
            }
            data["clients"].append(row)
            try:
                data["gpu"] = trial(screen, jobs, row, args, log)
                row["status"] = "ok"
            except (
                AssertionError,
                OSError,
                RuntimeError,
                ValueError,
                SubprocessError,
            ) as exc:
                traceback.print_exc(file=log)
                row["status"] = (
                    f"{type(exc).__name__} at {traceback.extract_tb(exc.__traceback__)[-1].name}"
                )
            print(app, row["status"], row["readbacks"], flush=True)
            log.flush()
            (args.out / "results.json").write_text(
                json.dumps(data, separators=(",", ":")) + "\n"
            )
    return int(any(row["status"] != "ok" for row in data["clients"]))


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") != ":751"
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != ":751"
    ):
        raise RuntimeError("use run.sh")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("packages", type=Path)
    parser.add_argument("clients", nargs="*")
    args = parser.parse_args()
    if set(args.clients) - set(CLIENTS):
        parser.error("unrecognized matrix client")
    sys.exit(main(args))
