"""Cancel a zoom during an incomplete binary frame on a private matrix seat."""

import argparse
import json
import os
import sys
import traceback
from contextlib import closing
from pathlib import Path
from select import select
from subprocess import SubprocessError
from threading import Timer
from time import monotonic, sleep

LAB = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LAB))
from assurance.motion.probe import (
    CLIENTS,
    Host,
    Surface,
    capture,
    command,
    distance,
    frames,
    process,
    wait_for,
)
from wire import encode

MODES = ("drain", "trim", "defer")


def ms(start):
    return round((monotonic() - start) * 1000, 2)


def exercise(host, pictures, mode, record, tolerance):
    fields = [
        "560",
        "Gentrix",
        "Zoom terminal",
        "Laptop",
        "Ridgeline",
        "Review",
        "Studio",
        "Terminal",
        *[""] * 10,
        "Gents",
        *[""] * 10,
        "Logs",
        *[""] * 14,
    ]
    screen = host.screen
    record["phase"] = "structured"
    host.paint(fields, (b"", b""))

    def send(view):
        host.proc.stdin.write(view)
        host.proc.stdin.flush()

    def verify(i, view):
        record["phase"] = f"picture {i}"
        start = monotonic()
        send(view)
        sent = ms(start)

        def seen():
            nonlocal error
            error = distance(screen.grab(224, 60, 1120, 448), pictures[i][0], 560)
            return error < tolerance

        error = None
        wait_for(seen, "zoom picture", 1.5)
        record["steps"].append([i, len(view), sent, ms(start), round(error, 5)])

    packets = [
        memoryview(encode([str(i % 2), *fields], *pixels))
        for i, (_, pixels) in enumerate(pictures)
    ]
    verify(0, packets[0])
    verify(1, packets[1])
    record["phase"] = "hold"
    # Stop between the two guest payloads. In the deferred case nothing has been submitted yet.
    offset = 0 if mode == "defer" else len(packets[2]) - len(pictures[2][1][1])
    record["prefix"] = offset
    if offset:
        send(packets[2][:offset])
    held = monotonic()
    sleep(0.080)

    def check():
        return round(distance(screen.grab(224, 60, 1120, 448), pictures[1][0], 560), 5)

    record["held"] = [check()]
    record["phase"] = "F8"
    start = monotonic()
    try:
        host.press("F8")
        record["echo"] = ms(start)
    except TimeoutError:
        record["echo"] = None
    record["held"].append(check())
    record["pause"] = ms(held)
    # Discard only requests not yet serialized. Already sent bytes cannot be retracted.
    resume = monotonic()
    if offset:
        verify(2, packets[2][offset:])
    if mode == "drain":
        for i in range(3, 7):
            verify(i, packets[i])
    verify(0, packets[0])
    record["return"] = ms(resume)
    record["total"] = ms(start)
    if record["echo"] is None:
        record["late"] = bool(
            select([host.proc.stdout], [], [], 1)[0]
            and host.proc.stdout.readline().strip() == b"f8"
        )
    record["phase"] = "sentinel"
    host.press("v")
    record["phase"] = "complete"


def main():
    if (
        not __debug__
        or os.getenv("DISPLAY") not in (":754", ":755", ":842")
        or os.environ["DISPLAY"] != os.environ["GENTRIX_PRIVATE_DISPLAY"]
    ):
        sys.exit("Use composition/live/run.sh --zoom")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("names", nargs="*")
    parser.add_argument("--frames", type=Path)
    args = parser.parse_args()
    assert set(args.names) <= set(CLIENTS)
    if not args.frames:
        capture(args.out)
    pictures = [
        (image, pixels)
        for scene, _, image, pixels, _ in frames(
            args.frames or args.out / "frames", False
        )
        if scene == "focus"
    ]
    minimum = min(
        distance(pic, other, 560)
        for i, (pic, _) in enumerate(pictures)
        for other, _ in pictures[:i]
    )
    tolerance = min(0.45, minimum / 3)
    print("minimum separation", minimum, "threshold", tolerance, flush=True)
    assert tolerance > 0 and len(pictures) == 7
    rows = {}
    screen = Surface()
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for name in args.names or CLIENTS:
            idx = CLIENTS.index(name) % 3
            order = MODES[idx:] + MODES[:idx]
            if os.environ["GENTRIX_BACKEND"] == "xvfb":
                order = order[::-1]
            r = rows[name] = {
                "minimum": round(minimum, 6),
                "threshold": tolerance,
                "arms": {},
            }
            for mode in order:
                record = r["arms"][mode] = {"phase": "start", "steps": []}
                try:
                    with process(command(name, args.release), log) as proc:
                        guard = Timer(40, proc.kill)
                        guard.start()
                        try:
                            exercise(
                                Host(screen, proc), pictures, mode, record, tolerance
                            )
                        finally:
                            guard.cancel()
                except (
                    AssertionError,
                    RuntimeError,
                    OSError,
                    ValueError,
                    SubprocessError,
                ) as exc:
                    traceback.print_exc(file=log)
                    record["error"] = type(exc).__name__
                print(
                    name,
                    mode,
                    record["phase"],
                    record.get("echo"),
                    record.get("return"),
                    flush=True,
                )
                log.flush()
                (args.out / "results.json").write_text(
                    json.dumps(rows, separators=(",", ":")) + "\n"
                )


if __name__ == "__main__":
    main()
