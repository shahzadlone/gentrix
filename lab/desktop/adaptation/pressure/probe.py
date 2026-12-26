"""Two independent readers of one two-slot GPU pool. Launch with run.sh."""

import argparse
import json
import os
import sys
import traceback
from contextlib import closing
from pathlib import Path
from subprocess import SubprocessError

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from assurance.leases.probe import SIZE, difference, digest, paint, study

ARMS = ("drain", "greedy", "capped")
FAST, SLOW = 0, 1


class Trial:
    def __init__(self, host, broker, arm, row, out):
        self.host = host
        self.broker = broker
        self.arm = arm
        self.row = row
        self.out = out
        self.refs = {}

    def command(self, op, reader=FAST, serial=0):
        self.broker.stdin.write(f"{op} {reader} {serial}\n".encode())
        self.broker.stdin.flush()

    def event(self, op, result, reader=FAST, serial=0, **expected):
        self.row["stage"] = f"{op} {reader} {serial} → {result}"
        self.command(op, reader, serial)
        rec = json.loads(self.broker.stdout.readline())
        rec.update(op=op, reader=reader, sample=self.sample)
        self.row["events"].append(rec)
        assert rec["result"] == result and expected.items() <= rec.items(), rec
        assert not serial or rec["serial"] == serial
        assert all(
            bool(owner) == bool(number)
            for owner, number in zip(rec["owners"], rec["held"], strict=True)
        )
        return rec

    def offer(self, sample, result, **expected):
        self.sample = sample
        self.row["stage"] = f"paint {sample}"
        size = paint(self.host, sample)
        rec = self.event("f", result, **expected)
        ref = Image.new("RGB", SIZE)
        ref.paste(self.host.screen.grab(224, 60, 560, 448), (8, 8))
        self.refs[sample] = ref
        rec.update(text_B=size, reference=digest(ref))
        return rec["serial"]

    def verify(self, reader, sample, label):
        self.row["stage"] = label
        self.command("v", reader)
        rgba = self.broker.stdout.read(SIZE[0] * SIZE[1] * 4)
        actual = Image.frombytes("RGBA", SIZE, rgba).convert("RGB")
        peak, pixels = difference(actual, self.refs[sample])
        check = {
            "label": label,
            "reader": reader,
            "sample": sample,
            "latest": self.sample,
            "rgb": digest(actual),
            "peak": peak,
            "pixels": pixels,
            "latest_pixels": difference(actual, self.refs[self.sample])[1]
            if sample != self.sample
            else pixels,
        }
        self.row["checks"].append(check)
        if self.out and label in ("fast 10", "thawed 3", "queued 4"):
            actual.save(
                self.out / f"{self.arm}-{label.replace(' ', '-')}.webp", lossless=True
            )

    def draw_release(self, reader, serial, sample, label):
        self.event("d", "drawn", reader, serial)
        self.event("a", "released", reader, serial)
        self.verify(reader, sample, label)

    def run(self):
        stalled = self.arm != "drain"
        greedy = self.arm == "greedy"
        for n in range(1, 4):
            s = self.offer(n, "shared", held=[n, 0], owners=[3, 0], slot=0)
            self.draw_release(FAST, s, n, f"fast {n}")
            if n == 3:
                # The same slot and serial still belong to the other reader.
                self.event("r", "rejected", FAST, s, owners=[2, 0], held=[s, 0])
                if stalled:
                    self.event("s", "stopped", SLOW, owners=[2, 0])
                    continue
            self.draw_release(SLOW, s, n, f"slow {n}")
        for n in range(4, 11):
            if greedy and n > 4:
                self.offer(n, "full", owners=[2, 2], held=[3, 4], pending=4)
                self.verify(FAST, 4, f"fast {n}")
                continue
            s = self.offer(
                n,
                "fast" if self.arm == "capped" else "shared",
                slot=int(stalled),
                pending=4 if greedy else 0,
            )
            self.draw_release(FAST, s, n, f"fast {n}")
            if not stalled:
                self.draw_release(SLOW, s, n, f"slow {n}")
        if stalled:
            self.event(
                "c", "continued", SLOW, owners=[2, 2 if greedy else 0], pending=0
            )
            self.draw_release(SLOW, 3, 3, "thawed 3")
            # Retry the latest from the same host pixels, not a backlog of updates.
            retry = self.event(
                "f", "shared", slot=0, planes=0, owners=[3, 2 if greedy else 0]
            )
            s = retry["serial"]
            self.event("r", "rejected", SLOW, 3, held=[s, 4 if greedy else 0])
            self.draw_release(SLOW, s, 10, "slow catchup")
            self.event("r", "rejected", SLOW, s, owners=[1, 2 if greedy else 0])
            self.draw_release(FAST, s, 10, "fast catchup")
            if greedy:
                # Inspect the older lease on the diagnostic canvas only.
                self.draw_release(SLOW, 4, 4, "queued 4")
        s = self.offer(11, "shared", owners=[3, 0], slot=0, planes=0)
        self.draw_release(FAST, s, 11, "fast 11")
        self.draw_release(SLOW, s, 11, "slow 11")
        self.command("q")


def run(args):
    data = {
        "platform": "Private headless Weston GL with Xwayland glamor. Each release paints the structured model twice per change. Same host across three rotated arms; fresh two-slot broker, two SCM_CREDENTIALS-checked processes and two diagnostic canvases per arm.",
        "arms": "drain: both consumers release after each offer. greedy and capped: SIGSTOP reader 1 after acquiring sample 3, SIGCONT after 10. Greedy permits two outstanding leases, capped one. Retry 10 without repaint after resume. Draw queued 4 late for verification, never as live output.",
        "events": "f offer, d draw, a release after glFinish, r replay saved release on its original reader, s stop, c continue. Reader 0 fast, 1 secondary (ignored on f); sample is latest host state. Owners are bit masks by slot (1 fast, 2 secondary, 3 both). Held and pending are lease serials; 0 none. Planes per recipient, excluding the acquire fence. Initial offers record both structured writes in text_B and independent reference digest.",
        "checks": "Sample is expected canvas content. RGB SHA256 prefixes for 704x464 glReadPixels vs independent X root crop (224,60,560,448) at (8,8) on black. Peak absolute channel difference and count of pixels differing from expected, latest_pixels against latest host sample.",
        "runs": {},
    }
    screen = study.Surface()
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for index, name in enumerate(args.clients or study.CLIENTS):
            k = ARMS.index(args.audit_first) if args.audit_first else index % len(ARMS)
            arms = ARMS[k:] + ARMS[:k]
            rows = data["runs"][name] = {
                arm: {"stage": "launch", "events": [], "checks": []} for arm in arms
            }
            try:
                with study.process(study.command(name, args.release), log) as proc:
                    host = study.Host(screen, proc)
                    paint(host, 0)
                    first_refs = None
                    for arm, row in rows.items():
                        argv = [
                            args.out / "fanout",
                            str(host.window.id),
                            "1" if arm == "capped" else "2",
                        ]
                        row["stage"] = "start broker"
                        with study.process(argv, log) as broker:
                            gpu = json.loads(broker.stdout.readline())
                            assert data.setdefault("gpu", gpu) == gpu
                            assert "llvmpipe" not in gpu["renderer"].lower()
                            trial = Trial(
                                host,
                                broker,
                                arm,
                                row,
                                args.out if name == "qt" else None,
                            )
                            trial.run()
                            if args.audit_first:
                                if first_refs is None:
                                    first_refs = trial.refs
                                else:
                                    row["vs_first"] = reference_changes(
                                        first_refs, trial.refs
                                    )
                            del trial
                        row["stage"] = "complete"
                        print(
                            name,
                            arm,
                            sum(c["pixels"] for c in row["checks"]),
                            flush=True,
                        )
            except (
                AssertionError,
                OSError,
                ValueError,
                RuntimeError,
                SubprocessError,
            ) as exc:
                traceback.print_exc(file=log)
                print(name, type(exc).__name__, flush=True)
                for row in rows.values():
                    if row["stage"] != "complete":
                        row["error"] = type(exc).__name__
                if all(row["stage"] == "complete" for row in rows.values()):
                    rows[arms[-1]]["stage"] = "host exit"
                    rows[arms[-1]]["error"] = type(exc).__name__
            log.flush()
            (args.out / "results.json").write_text(
                json.dumps(data, separators=(",", ":")) + "\n"
            )


def reference_changes(first, later):
    changes = []
    for sample, before in first.items():
        after = later[sample]
        box = ImageChops.difference(before, after).getbbox()
        if box:
            peak, pixels = difference(before, after)
            changes.append(
                {"sample": sample, "box": box, "peak": peak, "pixels": pixels}
            )
    return changes


def collect(out, matrix, *repeats):
    data = json.loads((matrix / "results.json").read_text())
    data["audit"] = []
    for path in repeats:
        repeat = json.loads((path / "results.json").read_text())
        assert data["gpu"] == repeat["gpu"]
        (rows,) = repeat["runs"].values()
        checks = [c for row in rows.values() for c in row["checks"]]
        data["audit"].append(
            {
                "client": next(iter(repeat["runs"])),
                "complete": all(row["stage"] == "complete" for row in rows.values()),
                "checks": len(checks),
                "exact": sum(c["pixels"] == 0 for c in checks),
                "order": list(rows),
                "references": {
                    arm: [e["reference"] for e in row["events"] if "reference" in e]
                    for arm, row in rows.items()
                },
                "vs_first": {
                    arm: row["vs_first"]
                    for arm, row in rows.items()
                    if "vs_first" in row
                },
            }
        )
    out.write_text(json.dumps(data, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "--collect":
        collect(*map(Path, sys.argv[2:]))
        raise SystemExit
    if (
        not __debug__
        or os.getenv("DISPLAY") != ":830"
        or os.getenv("GENTRIX_PRIVATE_DISPLAY") != ":830"
    ):
        raise SystemExit("use run.sh")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("clients", nargs="*")
    parser.add_argument(
        "--audit-first",
        choices=ARMS,
        help="Fix the first arm and compare later root images to it",
    )
    args = parser.parse_args()
    if set(args.clients) - set(study.CLIENTS):
        parser.error("unknown client")
    run(args)
