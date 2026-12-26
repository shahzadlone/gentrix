"""Run the GPU lease fault sequence on private seats via run.sh."""

import argparse
import json
import os
import sys
import traceback
from contextlib import closing
from pathlib import Path
from subprocess import SubprocessError

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from resilience.surfaces.probe import SIZE, difference, digest, pane, study


def paint(host, sample, key=""):
    title = f"Survey {sample:02}    /    " + chr(64 + sample) * 12
    left = pane(0, 560, f"{title}    /    Notes: {key}", True)
    left[0] = f"Ridgeline    /    {title}"
    model = [
        "560",
        "Laptop    /    Ridgeline",
        "Structured   /   Survey",
        *(f"  Codex {i}   Ready" for i in range(1, 5)),
        *left,
        *pane(1, 560, "Review", False),
        "Vim   /   trails.py",
        *([""] * 14),
    ]
    return host.paint(model, (b"", b"")) + host.paint(model, (b"", b""))


class Trial:
    def __init__(self, host, broker, row, out):
        self.host = host
        self.broker = broker
        self.row = row
        self.out = out
        self.strict = out.name == "strict"
        self.refs = {}

    def command(self, op, n=0):
        self.broker.stdin.write(f"{op} {n}\n".encode())
        self.broker.stdin.flush()

    def event(self, op, n, result, **expected):
        self.row["stage"] = f"{op} {n} → {result}"
        self.command(op, n)
        rec = json.loads(self.broker.stdout.readline())
        rec["command"] = [op, n]
        self.row["events"].append(rec)
        assert rec["result"] == result and expected.items() <= rec.items(), rec
        assert rec["allocated"] <= rec["quota"] <= 2
        return rec

    def offer(self, n, result, key="", **expected):
        self.row["stage"] = f"paint {n}"
        size = paint(self.host, n if not key else n - 1, key)
        rec = self.event("f", n, result, latest=n, **expected)
        # The X root reference is independent of both GL contexts. Compare the
        # whole composition including the vacated area to the right of the crop.
        ref = Image.new("RGB", SIZE)
        ref.paste(self.host.screen.grab(224, 60, 560, 448), (8, 8))
        self.refs[n] = ref
        rec.update(text_B=size, reference=digest(ref))

    def verify(self, label, sample, alternate=None):
        self.row["stage"] = label
        self.command("v")
        rgba = self.broker.stdout.read(SIZE[0] * SIZE[1] * 4)
        actual = Image.frombytes("RGBA", SIZE, rgba).convert("RGB")
        peak, pixels = difference(actual, self.refs[sample])
        check = {
            "label": label,
            "sample": sample,
            "rgb": digest(actual),
            "peak": peak,
            "pixels": pixels,
        }
        if alternate:
            check["other"] = alternate
            check["other_pixels"] = difference(actual, self.refs[alternate])[1]
        self.row["checks"].append(check)
        if self.row["client"] == "qt" and label in ("death", "input"):
            actual.save(self.out / f"{label}.webp", lossless=True)

    def run(self):
        self.offer(1, "admitted", slot=0, serial=1, held=[1, 0])
        self.event("d", 1, "committed", shown=1)
        self.verify("initial", 1)
        self.event("a", 1, "released", release=[1, 0, 1], held=[0, 0])
        self.offer(2, "admitted", slot=0, planes=0, held=[2, 0])
        self.event("r", 0, "rejected", release=[1, 0, 1], held=[2, 0])
        self.event("l", 2, "lost", release=[1, 0, 2], held=[2, 0])
        self.event("c", 1, "quota")
        self.offer(3, "refused", allocated=1, quota=1, held=[2, 0])
        self.verify("refusal", 1, 3)
        self.event("c", 2, "quota")
        self.offer(4, "admitted", slot=1, held=[2, 3])
        for n in (5, 6, 7):
            self.offer(n, "full", held=[2, 3], allocated=2)
            self.verify(f"full {n}", 1, n)
        # Both policies receive a genuine composition of 4 after offer 7.
        kept, other = (1, 4) if self.strict else (4, 1)
        self.event(
            "d", 3, "stale" if self.strict else "committed", shown=kept, latest=7
        )
        self.verify("late", kept, other)
        self.event(
            "k", 3, "reaped", signal=9, retired=2, epoch=2, allocated=0, held=[0, 0]
        )
        self.verify("death", kept, other)
        self.event("n", 0, "authenticated", epoch=2)
        self.event("c", 0, "quota")
        self.offer(8, "refused", quota=0, allocated=0)
        self.verify("restart refusal", kept, 8)
        self.event("c", 2, "quota")
        # Retry the latest sample without asking the host to paint again.
        self.event("f", 8, "admitted", epoch=2, slot=0, serial=1, held=[1, 0])
        self.event("r", 0, "rejected", release=[1, 0, 1], held=[1, 0])
        self.verify("before commit", kept, 8)
        self.event("d", 1, "committed", latest=8, shown=8)
        self.verify("recovered", 8, kept)
        self.event("a", 1, "released", held=[0, 0])
        self.row["stage"] = "key"
        self.row["key"] = self.host.press("v")
        self.offer(9, "admitted", key=self.row["key"], planes=0, held=[2, 0])
        self.event("r", 0, "rejected", release=[2, 0, 1], held=[2, 0])
        self.event("d", 2, "committed", shown=9)
        self.event("a", 2, "released", held=[0, 0])
        self.verify("input", 9, 8)
        self.command("q")


def run(args):
    arm = args.out.name
    clients = args.clients or list(study.CLIENTS)
    if arm == "late":
        clients = clients[::-1]
    data = {"runs": {}}
    screen = study.Surface()
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for name in clients:
            row = data["runs"][name] = {"stage": "launch", "events": [], "checks": []}
            row["client"] = name
            try:
                with study.process(study.command(name, args.release), log) as proc:
                    host = study.Host(screen, proc)
                    paint(host, 0)
                    argv = [args.out.parent / "broker", str(host.window.id), arm]
                    with study.process(argv, log) as broker:
                        row["stage"] = "reader startup"
                        gpu = json.loads(broker.stdout.readline())
                        assert data.setdefault("gpu", gpu) == gpu
                        assert "llvmpipe" not in gpu["renderer"].lower()
                        Trial(host, broker, row, args.out).run()
                row["stage"] = "complete"
            except (
                AssertionError,
                OSError,
                ValueError,
                RuntimeError,
                SubprocessError,
            ) as exc:
                row["error"] = type(exc).__name__
                traceback.print_exc(file=log)
            log.flush()
            print(
                arm,
                name,
                row["stage"],
                sum(c["pixels"] for c in row["checks"]),
                flush=True,
            )
            (args.out / "trace.json").write_text(json.dumps(data) + "\n")


def collect(out):
    strict, late = [
        json.loads((out / arm / "trace.json").read_text()) for arm in ("strict", "late")
    ]
    assert strict["gpu"] == late["gpu"]
    assert list(strict["runs"]) == list(reversed(late["runs"]))
    data = {
        "gpu": strict["gpu"],
        "platform": "Private Weston GL / Xwayland glamor seats. Release packages, structured input twice per change. Each reader paired on its own inherited Unix socket after checking SCM_CREDENTIALS against the spawned PID and local UID/GID. Strict drops late compositions. Late commits them.",
        "commands": "f offer sample; d draw lease serial; a release serial; r replay prior release; l lose release; c set slot quota; k draw and kill reader; n new reader. Latest and shown are sample numbers. Slot numbers start at 0. Held entries are per-reader serials, 0 free. Release = [epoch, slot, serial]. Planes counts exported DMA-BUF planes, not the native fence sent with each admission.",
        "checks": "Sample is expected image; 9 = 8 + returned key. Reference and rgb: SHA256 prefixes of 704x464 RGB, root crop (224,60,560,448) at (8,8) on black vs broker GL readback. Peak absolute channel error and pixel mismatch counts against sample; other_pixels compares an alternative sample. Text_B on offer = both structured host writes, no image payload.",
        "strict": strict["runs"],
        "late": late["runs"],
    }
    (out / "results.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--collect":
        collect(Path(sys.argv[2]))
    else:
        if (
            not __debug__
            or os.getenv("DISPLAY") not in (":801", ":802")
            or os.environ["DISPLAY"] != os.getenv("GENTRIX_PRIVATE_DISPLAY")
        ):
            raise SystemExit("use run.sh")
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("out", type=Path)
        parser.add_argument("release", type=Path)
        parser.add_argument("clients", nargs="*")
        args = parser.parse_args()
        if set(args.clients) - set(study.CLIENTS):
            parser.error("unknown client")
        run(args)
