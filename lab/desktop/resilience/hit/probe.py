"""Compare a requested split to the pixels actually surrounding a native press."""

import argparse
import json
import os
import re
import sys
import traceback
from contextlib import closing
from itertools import pairwise
from pathlib import Path
from select import select
from subprocess import SubprocessError
from time import monotonic, sleep

from Xlib import X
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "composition/pacing"))
from measure_pacing import (
    CLIENTS,
    Host,
    Surface,
    command,
    encode,
    fields,
    process,
    stable,
    wait_for,
)

WIDTHS = (448, 512, 608, 672)
STEPS = (*WIDTHS, *WIDTHS[-2::-1])
ARMS = ("now", "8ms", "16ms", "confirmed", "outside")


def elapsed(start):
    return round((monotonic() - start) * 1000, 3)


def patch(screen):
    return screen.grab(650, 425, 270, 28).tobytes()


def model(width):
    return fields([""] * 13, 1, "Which view receives my click?", width)


def trial(host, row, out):
    screen = host.screen
    wire = screen.conn
    refs = {}
    for width in WIDTHS:
        host.paint(model(width), (b"", b""))
        ref = stable(screen, patch)
        refs[ref] = width
        if row["client"] == "qt" and width in (512, 608):
            screen.grab(224, 60, 1120, 448).save(
                out / f"qt-{width}.webp", lossless=True
            )
    assert len(refs) == len(WIDTHS), "ambiguous visible geometry"

    def visible():
        return refs.get(patch(screen))

    def confirm(width):
        wait_for(lambda: visible() == width, "divider", 1.2)

    def send(width):
        host.pulse = not host.pulse
        host.proc.stdin.write(encode([str(int(host.pulse)), *model(width)]))
        host.proc.stdin.flush()

    send(STEPS[0])
    confirm(STEPS[0])
    offset = CLIENTS.index(row["client"]) % len(ARMS)
    for arm in ARMS[offset:] + ARMS[:offset]:
        row["phase"] = arm
        for n, (before, issued) in enumerate(pairwise(STEPS)):
            x = 224 + (
                (before + issued) // 2
                if arm != "outside"
                else (360 if n % 2 == 0 else 758)
            )
            y = 160 + 20 * n
            assert host.owns_focus()
            xtest.fake_input(wire, X.MotionNotify, x=x, y=y)
            wire.sync()
            send(issued)
            start = monotonic()
            if arm == "confirmed":
                confirm(issued)
            elif arm in ("8ms", "16ms"):
                sleep(int(arm[:-2]) / 1000)
            pre = visible()
            press = elapsed(start)
            xtest.fake_input(wire, X.ButtonPress, 1)
            post = visible()
            sampled = elapsed(start)
            sleep(0.016)
            xtest.fake_input(wire, X.ButtonRelease, 1)
            wire.sync()
            observed = None
            if select([host.proc.stdout], [], [], 0.35)[0]:
                line = host.proc.stdout.readline()
                match = re.fullmatch(rb"click (\d+) (\d+)\s*", line)
                assert match, line[:80]
                observed = list(map(int, match.groups()))
            confirm(issued)
            row["samples"].append(
                [
                    arm,
                    before,
                    issued,
                    x,
                    y,
                    pre,
                    post,
                    observed,
                    press,
                    sampled,
                    elapsed(start),
                ]
            )
    host.press("v")
    row["phase"] = "complete"


def run(args):
    screen = Surface()
    rows = {}
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for name in args.clients or CLIENTS:
            row = rows[name] = {"client": name, "phase": "calibration", "samples": []}
            try:
                with process(command(name, args.release), log) as proc:
                    trial(Host(screen, proc), row, args.out)
            except (
                RuntimeError,
                AssertionError,
                OSError,
                ValueError,
                SubprocessError,
            ) as exc:
                row["error"] = type(exc).__name__
                traceback.print_exc(file=log)
            log.flush()
            print(
                name,
                row["phase"],
                row.get("error", ""),
                len(row["samples"]),
                sum(s[7] is None for s in row["samples"]),
                flush=True,
            )
            (args.out / "results.json").write_text(
                json.dumps(rows, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    if (
        not __debug__
        or os.getenv("DISPLAY") not in (":754", ":755", ":842")
        or os.getenv("DISPLAY") != os.getenv("GENTRIX_PRIVATE_DISPLAY")
    ):
        raise SystemExit("use composition/live/run.sh --hit")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("release", type=Path)
    p.add_argument("clients", nargs="*")
    args = p.parse_args()
    if set(args.clients) - set(CLIENTS):
        p.error("unknown client")
    run(args)
