"""A key already received by the workspace must not follow a newer focus."""

import argparse
import json
import os
import signal
import subprocess
import sys
import traceback
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import monotonic

from PIL import Image

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
sys.path[:0] = [str(LAB / "matrix"), str(LAB)]
from boundaries.checkpoint.probe import compare
from study import CLIENTS, Guests, Host, Surface, Workspace, command, process, workspace


def ms(start):
    return round((monotonic() - start) * 1000, 2)


def catalog(kit, engine, name, drafts, record, log):
    result = record["catalogs"][engine] = {"cuts": []}
    directory = Path.home() / f"{name}-{engine}"
    for cut, marker in [
        ("begin", "after-write"),
        ("retry", "after-commit"),
        ("resolve", None),
    ]:
        start = monotonic()
        child = subprocess.run(
            [
                sys.executable,
                str(HERE / "receipt.py"),
                str(directory),
                str(kit),
                engine,
                cut,
            ],
            check=False,  # Two cuts require SIGKILL, not a successful exit.
            input=json.dumps(drafts),
            text=True,
            stdout=subprocess.PIPE,
            stderr=log,
            timeout=15,
            env={
                **os.environ,
                "PYTHONPATH": str(kit / "wheels"),
                "RAYON_NUM_THREADS": "2",
                "TOKIO_WORKER_THREADS": "2",
            },
        )
        line = child.stdout.splitlines()[-1] if child.stdout else ""
        result["cuts"].append([cut, child.returncode, ms(start)])
        if marker:
            assert child.returncode == -signal.SIGKILL and line == marker, (
                child.returncode,
                line[:50],
            )
        else:
            child.check_returncode()
            reply = json.loads(line)
            restored = reply.pop("drafts")
            assert drafts == restored
            result.update(reply)
            return restored
    raise AssertionError("missing recovery")


def coverage(data, width):
    image = Image.frombuffer("RGBA", (width, 448), data, "raw", "RGBA", 0, 1)
    red, green, blue, alpha = image.getextrema()
    if alpha != (255, 255):
        return "transparent"
    if all(low == high for low, high in (red, green, blue)):
        return "flat"
    return None


class CheckedGuests(Guests):
    def __init__(self, renderer, record):
        super().__init__(renderer)
        self.record = record

    def images(self, request):
        # Drain the entire pair before requesting a replacement. An input
        # may already have committed even if its first image is unusable.
        replies = list(super().images(request))
        for item, (reply, pixels) in zip(request, replies, strict=True):
            gap = coverage(pixels, item["width"])
            if self.record["phase"] == "drain" and item.get("key") == "x":
                self.record["injection"] = gap or "valid"
                # Lose the pixels after the draft has changed. The renderer
                # must refresh the image without entering x a second time.
                pixels = bytes((11, 21, 18, 255)) * (item["width"] * 448)
                gap = coverage(pixels, item["width"])
                assert gap == "flat"
            if gap:
                self.record.setdefault("withheld", []).append(
                    [self.record["phase"], item["index"], gap]
                )
                repaint = {
                    "index": item["index"],
                    "width": item["width"],
                    "initial": reply["draft"],
                }
                ((new, pixels),) = super().images([repaint])
                assert new["pid"] == reply["pid"] and new["draft"] == reply["draft"]
                assert not coverage(pixels, item["width"]), "no valid replacement"
            yield reply, pixels


@contextmanager
def composers(desk, log, record):
    with process(
        [
            os.environ["TRIAL_ELECTRON"],
            "--ozone-platform=x11",
            str(LAB / "matrix/guests.cjs"),
        ],
        log,
    ) as renderer:
        guests = (
            Guests(renderer)
            if os.getenv("FOCUS_REFERENCE") == "unchecked"
            else CheckedGuests(renderer, record)
        )
        guests.update([0, 1], desk.split, desk.drafts)
        desk.guests = guests
        try:
            yield guests.pids.copy()
        finally:
            desk.guests = None


class Journey:
    def __init__(self, desk, record, out):
        self.desk, self.record, self.out = desk, record, out
        self.epoch = 0
        self.record["keys"] = []
        self.record["frames"] = {}

    def capture(self, phase):
        desk = self.desk
        desk.draw()
        screen = desk.host.screen
        expected = [
            Image.frombytes("RGBA", (560, 448), pixels) for pixels in desk.guests.pixels
        ]
        errors, attempts = compare(screen, expected, [None, None], 560)
        self.record["frames"][phase] = [errors, attempts]
        if self.record["client"] == "qt":
            screen.capture(self.out / (phase + ".webp"))

    def key(self, letter):
        source = self.epoch, self.desk.active
        return source, self.desk.host.press(letter)

    def deliver(self, policy, pending):
        (epoch, origin), text = pending
        d = self.desk
        if (
            policy == "identity"
            and origin != d.active
            or policy == "generation"
            and epoch != self.epoch
        ):
            return "refused"
        d.guests.update([d.active], d.split, d.drafts, key=text)
        return (
            "wrong pane"
            if d.active != origin
            else "old writer"
            if self.epoch != epoch
            else "applied"
        )

    def switch(self, commands):
        for command_key in commands:
            self.desk.press(command_key)
            self.epoch += 1

    def exercise(self, policy):
        d = self.desk
        assert d.active == 0
        # Real native command echoes. Hold one accepted edit at the broker while
        # the navigation queue runs. Only drain waits for the current write.
        initial = d.drafts.copy()
        for letter, commands in [("x", ["2"]), ("y", ["2", "1"]), ("z", ["F8", "F8"])]:
            pending = self.key(letter)
            started = monotonic()
            if policy == "drain":
                outcome = self.deliver(policy, pending)
                delay = ms(started)
            self.switch(commands)
            if policy != "drain":
                delay = ms(started)
                outcome = self.deliver(policy, pending)
            self.record["keys"].append([policy, letter, outcome, delay])
            if d.active != 0:
                self.switch(["1"])
        # Never pass a control that simply disables typing. Confirm a fresh key
        # reaches the right composer and does not alter the left one.
        self.switch(["2"])
        before = d.drafts.copy()
        assert self.deliver(policy, self.key("r")) == "applied"
        assert d.drafts == [before[0], before[1] + "r"]
        self.switch(["1"])
        self.capture(policy)
        self.record.setdefault("added", {})[policy] = [
            text[len(old) :] for text, old in zip(d.drafts, initial, strict=True)
        ]


def trial(args, screen, jobs, record, log):
    name = record["client"]
    with process(command(name, args.release), log) as native:
        desk = Workspace(Host(screen, native), jobs, None)
        desk.drafts = ["Ridge: café / e\u0301 / 你好 · ", "Review: "]
        desk.draw()
        journey = Journey(desk, record, args.out)
        record["phase"] = "guests"
        with composers(desk, log, record) as pids:
            journey.capture("start")
            for policy in ["latest", "identity", "generation", "drain"]:
                record["phase"] = policy
                journey.exercise(policy)
            assert record["added"] == {
                "latest": ["yz", "xr"],
                "identity": ["yz", "r"],
                "generation": ["", "r"],
                "drain": ["xyz", "r"],
            }
            journey.switch(["F8"])
        record["catalogs"] = {}
        engines = ["sqlite", "defra"]
        if (CLIENTS.index(name) % 2 == 0) == (os.environ["GENTRIX_BACKEND"] == "gpu"):
            engines.reverse()
        recovered = []
        for engine in engines:
            record["phase"] = engine
            try:
                recovered.append(
                    catalog(args.kit, engine, name, desk.drafts, record, log)
                )
            except (
                AssertionError,
                ValueError,
                OSError,
                subprocess.SubprocessError,
            ) as exc:
                record["catalogs"][engine]["error"] = type(exc).__name__
                traceback.print_exc(file=log)
        if not recovered:
            raise RuntimeError("neither checkpoint recovered")
        record["phase"] = "rebind"
        assert all(values == recovered[0] for values in recovered)
        desk.drafts = recovered[0]
        start = monotonic()
        with composers(desk, log, record) as replacements:
            assert set(pids).isdisjoint(replacements)
            desk.parked = False
            journey.capture("restored")
            record["rebind_ms"] = ms(start)
            expected = desk.drafts.copy()
            assert journey.deliver("generation", journey.key("q")) == "applied"
            assert desk.drafts == [expected[0] + "q", expected[1]]
            journey.capture("continued")
        record["phase"] = "close"
    record["phase"] = "complete"


def run(args):
    screen = Surface()
    result = {"seat": os.environ["GENTRIX_BACKEND"], "clients": {}}
    try:
        with (args.out / "private.log").open("w") as log, ExitStack() as stack:
            jobs = [stack.enter_context(workspace(None, log)) for _ in range(4)]
            for name in args.clients or CLIENTS:
                record = result["clients"][name] = {"client": name, "phase": "start"}
                try:
                    trial(args, screen, jobs, record, log)
                except (
                    AssertionError,
                    RuntimeError,
                    ValueError,
                    OSError,
                    subprocess.SubprocessError,
                ) as exc:
                    record["error"] = type(exc).__name__
                    traceback.print_exc(file=log)
                missed = [k for k, v in record.get("frames", {}).items() if any(v[0])]
                print(
                    name,
                    record["phase"],
                    missed,
                    [k for k, v in record.get("catalogs", {}).items() if "error" in v],
                    flush=True,
                )
                (args.out / "results.json").write_text(
                    json.dumps(result, separators=(",", ":")) + "\n"
                )
    finally:
        screen.conn.close()
    return int(
        any(
            r["phase"] != "complete"
            or any("error" in v for v in r["catalogs"].values())
            for r in result["clients"].values()
        )
    )


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") not in (":754", ":755", ":842")
        or os.environ["DISPLAY"] != os.getenv("GENTRIX_PRIVATE_DISPLAY")
    ):
        raise SystemExit("use composition/live/run.sh --focus")
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("out", "release", "kit"):
        parser.add_argument(key, type=Path)
    parser.add_argument("clients", nargs="*")
    args = parser.parse_args()
    if set(args.clients) - set(CLIENTS) or not args.kit.is_absolute():
        parser.error("use known clients and absolute kit path")
    sys.exit(run(args))
