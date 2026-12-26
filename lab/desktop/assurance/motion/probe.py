"""Interrupt a queued parking animation and inspect both pane interiors."""

import argparse
import json
import os
import sys
import traceback
from contextlib import closing
from itertools import islice
from pathlib import Path
from subprocess import SubprocessError
from time import monotonic

from PIL import ImageChops, ImageStat

LAB = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LAB))
from effects.replay import (
    CLIENTS,
    Host,
    Surface,
    capture,
    command,
    frames,
    process,
    wait_for,
)

POLICIES = ("finish", "reverse", "cut")
TOLERANCE = 0.6


def distance(a, b, width):
    diff = ImageChops.difference(a, b)
    return max(
        max(ImageStat.Stat(diff.crop((x + 5, 5, end - 5, 443))).mean)
        for x, end in ((0, width), (width, 1120))
    )


def trial(host, sequence, row):
    fields = [
        "560",
        "Gentrix",
        "Park and undo",
        "Laptop",
        "Ridgeline",
        "Review",
        "Studio",
        "Ridgeline",
        *[""] * 10,
        "Review",
        *[""] * 10,
        "Logs",
        *[""] * 14,
    ]

    def paint(index):
        _, _, image, pixels, width = sequence[index]
        fields[0] = str(width)
        start = monotonic()
        size = host.paint(fields, pixels)
        signaled = monotonic()

        def current():
            nonlocal error
            actual = host.screen.grab(224, 60, 1120, 448)
            error = distance(actual, image, width)
            return error < TOLERANCE

        error = None
        wait_for(current, "park frame", 1.5)
        return [
            index,
            round(1000 * (signaled - start), 2),
            round(1000 * (monotonic() - start), 2),
            round(error, 4),
            size,
        ]

    host.paint(fields, (b"", b""))
    row["phase"] = "first picture"
    row["first"] = paint(0)
    for policy in row["order"]:
        row["phase"] = policy
        track = row["trials"][policy] = {"before": [], "after": []}
        queue = list(range(1, 7))
        for _ in range(3):
            track["before"].append(paint(queue.pop(0)))
        tick = monotonic()
        host.press("F8")
        ack = monotonic()
        track["key"] = round(1000 * (ack - tick), 2)
        if policy == "finish":
            queue.extend(range(5, -1, -1))
        elif policy == "reverse":
            queue = [2, 1, 0]
        else:
            queue = [0]
        for index in queue:
            track["after"].append(paint(index))
        track["elapsed"] = round(1000 * (monotonic() - ack), 2)
        host.press("v")
        track["ready"] = True
    row["phase"] = "complete"


def main():
    if (
        not __debug__
        or os.getenv("DISPLAY") not in (":754", ":755", ":842")
        or os.getenv("DISPLAY") != os.getenv("GENTRIX_PRIVATE_DISPLAY")
    ):
        sys.exit("use composition/live/run.sh --reverse")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("names", nargs="*")
    parser.add_argument("--frames", type=Path)
    args = parser.parse_args()
    assert set(args.names) <= set(CLIENTS)
    if not args.frames:
        capture(args.out)
    sequence = list(islice(frames(args.frames or args.out / "frames", False), 7))
    # A stale frame must not pass as a different step.
    minimum = min(
        distance(image, other, width)
        for i, (_, _, image, _, width) in enumerate(sequence)
        for _, _, other, _, _ in sequence[:i]
    )
    print("Closest two frames", minimum, flush=True)
    assert minimum > 2 * TOLERANCE
    rows = {}
    screen = Surface()
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for name in args.names or CLIENTS:
            offset = CLIENTS.index(name) % 3
            order = POLICIES[offset:] + POLICIES[:offset]
            if os.environ["GENTRIX_BACKEND"] == "xvfb":
                order = order[::-1]
            r = rows[name] = {
                "name": name,
                "phase": "start",
                "trials": {},
                "order": order,
                "minimum": round(minimum, 4),
            }
            try:
                with process(command(name, args.release), log) as proc:
                    trial(Host(screen, proc), sequence, r)
            except (
                AssertionError,
                RuntimeError,
                OSError,
                ValueError,
                SubprocessError,
            ) as exc:
                traceback.print_exc(file=log)
                r["error"] = type(exc).__name__
            log.flush()
            print(name, r["phase"], flush=True)
            (args.out / "results.json").write_text(
                json.dumps(rows, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    main()
