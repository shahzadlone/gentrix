"""Two outstanding shared snapshots from each packaged desk. Use run.sh."""

import argparse
import hashlib
import json
import os
import sys
import traceback
from contextlib import ExitStack, closing
from pathlib import Path
from time import monotonic_ns

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "matrix"))
import study
from desk import pane

WIDTHS = [560, 432, 688, 560]
SIZE = (704, 464)


def digest(image):
    return hashlib.sha256(image.tobytes()).hexdigest()[:16]


def difference(a, b):
    r, g, b = ImageChops.difference(a, b).split()
    diff = ImageChops.lighter(r, ImageChops.lighter(g, b))
    return diff.getextrema()[1], diff.width * diff.height - diff.histogram()[0]


def present(host, epoch, w, n):
    # Structured mode: the packaged toolkit rasterizes the varying content.
    text = f"Survey {epoch:02} / sample {n:02} / " + "ABCDEFGH"[n - 1] * 14
    left = pane(0, w, text, True)
    left[0] = f"Ridgeline    /    {text}"
    model = [
        str(w),
        "Laptop    /    Ridgeline",
        "Structured   /   Survey",
        *(f"  Codex {i}   Ready" for i in range(1, 5)),
        *left,
        *pane(1, 1120 - w, "Review", False),
        "Vim   /   trails.py",
        *([""] * 14),
    ]
    # The header changes independently; repeat the same content before capture.
    return host.paint(model, (b"", b"")) + host.paint(model, (b"", b""))


class Trial:
    def __init__(self, row, out, host, proc):
        self.row = row
        self.host = host
        self.proc = proc
        self.out = out
        self.width = None
        self.epoch = 0
        self.refs = {}
        self.gpu = self.reply() | self.reply()
        assert self.gpu["broker"] == self.gpu["consumer"]
        assert "llvmpipe" not in self.gpu["broker"].lower()

    def reply(self):
        buf = self.proc.stdout.readline()
        if not buf:
            raise RuntimeError("pool exited")
        return json.loads(buf)

    def send(self, op, frame=0):
        self.proc.stdin.write(f"{op} {frame}\n".encode())
        self.proc.stdin.flush()
        if op == "q":
            return
        if op == "v":
            buf = self.proc.stdout.read(SIZE[0] * SIZE[1] * 4)
            return Image.frombytes("RGBA", SIZE, buf).convert("RGB")
        reply = self.reply()
        if op != "f":
            assert reply["op"] == op
        return reply

    def publish(self, n):
        self.row["stage"] = f"{self.epoch}: publish {n}"
        host_bytes = present(self.host, self.epoch, self.width, n)
        start = monotonic_ns()
        msg = self.send("f", n)
        # Get the independent root reference only after publication.
        image = self.host.screen.grab(224, 60, self.width, 448)
        self.refs[n] = image
        h = digest(image)
        expected = "f"
        if 3 <= n <= 5:
            expected = "skip" if self.out.name == "leased" else "w"
        assert msg["op"] == expected, (msg, n)
        if expected != "skip":
            assert (msg["planes"] > 0) == (n <= 2)
            if msg["planes"]:
                layouts = self.row["formats"]
                key = str(self.width)
                fmt = [msg["source"], msg["pane"]]
                assert layouts.setdefault(key, fmt) == fmt
        self.cycle["frames"].append(
            [
                n,
                h,
                host_bytes,
                expected,
                msg.get("slot"),
                msg.get("planes"),
                msg.get("submit_us"),
                msg.get("admit_us"),
            ]
        )
        if n == 1:
            self.start = start
        if n == 2:
            pid = self.proc.pid
            (peer,) = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
            self.cycle["fds"] = [
                len(list(Path(f"/proc/{p}/fd").iterdir())) for p in (pid, peer)
            ]

    def verify(self, label, n=0, park=False, compare=0):
        self.row["stage"] = f"{self.epoch}: {label}"
        if n:
            self.send("p" if park else "d", n)
        actual = self.send("v")
        expected = Image.new("RGB", SIZE)
        if n:
            ref = self.refs[n]
            if park:
                ref = ref.transform(
                    (self.width // 4, 112),
                    Image.Transform.AFFINE,
                    (4, 0, 0, 0, 4, 0),
                    Image.Resampling.BILINEAR,
                )
            expected.paste(ref, (8, 8))
        peak, changed = difference(actual, expected)
        alternate = None
        if compare:
            expected.paste(self.refs[compare], (8, 8))
            alternate = difference(actual, expected)[0]
        self.cycle["checks"].append(
            [label, n, digest(actual), peak, changed, alternate]
        )
        if (
            self.row["client"] == "qt"
            and self.epoch == 1
            and label in ("first", "lag", "park")
        ):
            actual.save(self.out / f"{label}.webp", lossless=True)

    def ack(self, op, n=0):
        self.row["stage"] = f"{self.epoch}: receipt {op} {n}"
        reply = self.send(op, n)
        self.cycle["receipts"].append([op, *reply["ack"], *reply["held"]])

    def run(self):
        for self.epoch, self.width in enumerate(WIDTHS, 1):
            self.refs.clear()
            self.cycle = {
                "width": self.width,
                "frames": [],
                "receipts": [],
                "checks": [],
            }
            self.row["epochs"].append(self.cycle)
            self.ack("r", self.width)
            self.verify("clear")
            self.publish(1)
            if self.epoch > 1:
                self.ack("o")  # old epoch, same slot and serial
            self.verify("first", 1)
            self.publish(2)
            self.verify("park", 1, park=True)
            # Leave both admitted, no releases or further draws for three updates.
            for n in (3, 4, 5):
                self.publish(n)
            self.cycle["lag_us"] = (monotonic_ns() - self.start) // 1000
            self.verify("lag", 1, compare=5)
            self.verify("queued", 2)
            self.ack("a", 1)
            self.ack("a", 2)
            self.publish(6)
            self.ack("l")  # same epoch and slot, wrong serial
            self.verify("recover", 6)
            self.publish(7)
            self.verify("park again", 7, park=True)
            self.ack("a", 6)
            self.publish(8)
            self.verify("resume", 7)
            self.verify("fresh", 8)
            # No individual release of 7 or 8. The next resize must drain both.

    def after_exit(self):
        self.verify("after exit", 8)
        self.ack("r", 0)
        self.verify("retire")
        self.send("q")


def run(args):
    seat = args.out.name
    assert seat in ("leased", "overwrite")
    apps = args.clients or list(study.CLIENTS)
    if seat == "overwrite":
        apps = apps[::-1]
    data = {"arm": seat, "runs": []}
    screen = study.Surface()
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for app in apps:
            row = {"client": app, "stage": "launch", "formats": {}, "epochs": []}
            data["runs"].append(row)
            try:
                with ExitStack() as stack:
                    with study.process(study.command(app, args.release), log) as proc:
                        host = study.Host(screen, proc)
                        row["warmup_B"] = present(host, 0, 560, 1)
                        pool = stack.enter_context(
                            study.process(
                                [args.out.parent / "pool", str(host.window.id), seat],
                                log,
                            )
                        )
                        trial = Trial(row, args.out, host, pool)
                        assert data.setdefault("gpu", trial.gpu) == trial.gpu
                        trial.run()
                    row["exit"] = proc.returncode
                    trial.after_exit()
                row["stage"] = "complete"
            except (
                AssertionError,
                OSError,
                RuntimeError,
                ValueError,
                TimeoutError,
            ) as error:
                row["error"] = type(error).__name__
                traceback.print_exc(file=log)
            print(seat, app, row["stage"], flush=True)
            (args.out / "trace.json").write_text(json.dumps(data) + "\n")


if __name__ == "__main__":
    if (
        not __debug__
        or not os.getenv("DISPLAY")
        or os.environ["DISPLAY"] != os.getenv("GENTRIX_PRIVATE_DISPLAY")
    ):
        raise RuntimeError("use run.sh")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("clients", nargs="*")
    args = parser.parse_args()
    if set(args.clients) - set(study.CLIENTS):
        parser.error("unknown matrix client")
    run(args)
