"""Open-loop workspace updates; private seats created by run.sh only."""

import argparse
import itertools
import json
import os
import re
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from select import select
from statistics import median
from subprocess import SubprocessError
from time import monotonic_ns, sleep

from Xlib import XK, X
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [
    str(HERE.parents[1] / folder)
    for folder in ("matrix", "integrated", "next/selection")
]

from desk import pane
from study import CLIENTS, Host, Surface, command, process, wait_for, workspace
from wire import encode

TEXT = (
    "quickbrownfxjams"  # unique letters, so lost keys cannot shift the latency pairing
)
DURATION = 2_000_000
DRAIN = 200_000
POLL = 2_000


def now():
    return monotonic_ns() // 1000


def fields(rows, marker, draft, width):
    high, low = divmod(marker, 16)
    return [
        str(width),
        "Laptop    /    Ridgeline",
        "Structured   /   Ridgeline",
        "> Codex 1   Ready",
        *(f"  Codex {i}   Ready" for i in (2, 3, 4)),
        *pane(0, width, draft, True),
        *pane(1, 1120 - width, "", False),
        "Vim   /   trails.py",
        f"{high:02}..........|..........{low:02}   # Ridgeline",
        *rows,
    ]


def patches(screen):
    # One XGetImage reply per observation. Separate draft and terminal crops;
    # the two halves of the terminal ID are separated by fixed-width padding.
    image = screen.grab(235, 445, 290, 135)
    stamp = now()
    return stamp, (
        image.crop((0, 100, 86, 135)).tobytes(),
        image.crop((86, 100, 290, 135)).tobytes(),
        image.crop((0, 0, 290, 50)).tobytes(),
    )


def decode(screen, maps):
    stamp, crops = patches(screen)
    hi, lo, draft = (table.get(rgb) for table, rgb in zip(maps, crops))
    return stamp, None if hi is None or lo is None else 16 * hi + lo, draft


def stable(screen, expected):
    # Even calibration needs to wait for content, not just the header. Confirm
    # the same crops in two snapshots a compositor interval apart.
    previous = None

    def settled():
        nonlocal previous
        current = expected(screen)
        if current and current == previous:
            return current
        previous = current
        sleep(0.017)
        return None

    return wait_for(settled, "stable calibration pixels", 2)


def calibrate(host, rows):
    # Never use the matrix's alternating header bit to count timed updates.
    maps = ({}, {}, {})
    for i in range(17):
        marker = i * 17 if i < 16 else 39
        host.paint(fields(rows, marker, TEXT[:i], 560), (b"", b""))
        crops = stable(host.screen, lambda s: patches(s)[1])
        if i < 16:
            maps[0][crops[0]] = maps[1][crops[1]] = i
        maps[2][crops[2]] = i
    sizes = tuple(map(len, maps))
    if sizes != (16, 16, 17):
        raise ValueError(f"ambiguous calibration: {sizes}")
    for marker, prefix, width in [
        (39, 16, 560),
        (181, 7, 672),
        (12, 13, 448),
        (0, 0, 448),
    ]:
        host.paint(fields(rows, marker, TEXT[:prefix], width), (b"", b""))
        stable(
            host.screen,
            lambda s, expected=(marker, prefix): decode(s, maps)[1:] == expected,
        )
    return maps


def sample(observer, maps, start):
    ticks, changes = [], []
    last = (0, 0)
    wake = start
    while wake < start + DURATION + DRAIN:
        delay = wake - now()
        if delay > 0:
            sleep(delay / 1e6)
        stamp, marker, draft = decode(observer, maps)
        ticks.append(stamp - start)
        if (marker, draft) != last:
            changes.append([stamp - start, marker, draft])
            last = (marker, draft)
        wake = max(wake + POLL, stamp)
    gaps = sorted(b - a for a, b in itertools.pairwise(ticks))
    return changes, [len(ticks), median(gaps), gaps[int(0.95 * len(gaps))], max(gaps)]


def exercise(host, observer, maps, rows, hz, typing):
    conn, proc = host.screen.conn, host.proc
    frames = hz * 2
    # Freeze the fixture, not the animation: each ID drives its own split and
    # native text reflow. No pixels on the app pipe, and no ACK waits.
    # The matched stationary trial updates exactly the same text and ID, but
    # keeps the initial 448 px split. Only the requested geometry differs.
    fixed = os.environ.get("PACING_FIXED") == "1"
    models = [
        fields(rows, i, "", 448 if fixed else 448 + round(224 * (1 - abs(i - hz) / hz)))
        for i in range(1, frames + 1)
    ]
    proc.stdin.write(encode(["0", *fields(rows, 0, "", 448)]))
    proc.stdin.flush()
    stable(host.screen, lambda s: decode(s, maps)[1:] == (0, 0))
    if not host.owns_focus():
        raise RuntimeError("lost focus")
    events = [(i * 1_000_000 // hz, 0, i) for i in range(frames)]
    for i, key in enumerate(TEXT if typing else ""):
        code = conn.keysym_to_keycode(XK.string_to_keysym(key))
        assert code
        at = 51_000 + 113_000 * i
        events.extend([(at, X.KeyPress, code), (at + 20_000, X.KeyRelease, code)])
    events.sort()
    events.append((DURATION + DRAIN, -1, None))
    sent, presses, echoes = [], [], []
    draft, partial = "", b""
    with ThreadPoolExecutor(1) as pool:
        start = now() + 25_000
        watching = pool.submit(sample, observer, maps, start)
        for at, action, value in events:
            while (remaining := start + at - now()) > 0:
                if not select([proc.stdout], [], [], remaining / 1e6)[0]:
                    break
                received = os.read(proc.stdout.fileno(), 4096)
                stamp = now() - start
                if not received:
                    raise RuntimeError("host closed input")
                *lines, partial = (partial + received).split(b"\n")
                for line in lines:
                    letter = line.decode("ascii", "replace")
                    letter = letter if re.fullmatch("[a-z]", letter) else "?"
                    echoes.append([stamp, letter])
                    draft += letter
            if action == -1:
                break
            if action:
                if action == X.KeyPress:
                    presses.append(now() - start)
                xtest.fake_input(conn, action, value)
                conn.flush()
            else:
                model = models[value]
                if draft:
                    model[17] = "Draft    " + draft
                frame = encode([str(value % 2), *model])
                assert len(frame) <= 4096
                stamp = now() - start
                # An atomic nonblocking pipe write; backpressure costs the slot.
                try:
                    n = os.write(proc.stdin.fileno(), frame)
                except BlockingIOError:
                    sent.append(None)
                else:
                    assert n == len(frame)
                    sent.append(stamp - at)
        changes, polls = watching.result()
    assert host.owns_focus()
    return {
        "typing": typing,
        "send_offset_us": sent,
        "presses_us": presses,
        "echoes": echoes,
        "changes": changes,
        "polls": polls,
    }


def seat(screen, directory):
    resources = screen.root.xrandr_get_screen_resources_current()
    active = {
        screen.conn.xrandr_get_crtc_info(c, resources.config_timestamp).mode
        for c in resources.crtcs
    }
    (mode,) = [m for m in resources.modes if m.id in active]
    gl = (directory / "gl.txt").read_text()
    output = (directory / "wayland.log").read_text()
    feedback = (directory / "feedback.log").read_text()
    periods = [int(t) for t in re.findall(r"p2p\s+(\d+) us", feedback) if int(t)]
    assert len(periods) >= 10
    return {
        "gl": re.search("OpenGL renderer string: (.*)", gl)[1],
        "driver": re.search("OpenGL version string: (.*)", gl)[1],
        "weston_hz": float(re.search(r"refresh: ([\d.]+) Hz", output)[1]),
        "randr_hz": round(mode.dot_clock / mode.h_total / mode.v_total, 3),
        "feedback_us": periods,
    }


def run(args):
    clients = args.clients or CLIENTS
    if args.repeat == 2:
        clients = clients[::-1]
    screen, observer = Surface(), Surface()
    data = {
        "target": args.hz,
        "repeat": args.repeat,
        "text": TEXT,
        "seat": seat(screen, args.out),
        "runs": [],
    }
    if os.environ.get("PACING_FIXED") == "1":
        data["fixed_width"] = 448
    with (
        closing(screen.conn),
        closing(observer.conn),
        (args.out / "private.log").open("w") as log,
    ):
        with workspace(None, log) as job:
            rows = [
                line.expandtabs().rstrip()[:114]
                for line in job.output[0].split("\n")[1:]
            ]
            assert len(rows) == 11
            rows += ["", ""]
        for app in clients:
            row = {"client": app, "trials": []}
            data["runs"].append(row)
            typed_first = (CLIENTS.index(app) + args.repeat + (args.hz == 120)) % 2 == 0
            stage = "start"
            try:
                with process(command(app, args.packages), log) as proc:
                    host = Host(screen, proc)
                    stage = "calibration"
                    maps = calibrate(host, rows)
                    os.set_blocking(proc.stdin.fileno(), False)
                    for typed in (typed_first, not typed_first):
                        stage = "typing" if typed else "control"
                        trial = exercise(host, observer, maps, rows, args.hz, typed)
                        row["trials"].append(trial)
                        print(
                            args.hz,
                            args.repeat,
                            app,
                            stage,
                            len(trial["changes"]),
                            trial["polls"],
                            len(trial["echoes"]),
                            flush=True,
                        )
                    stage = "exit"
            except (
                AssertionError,
                OSError,
                RuntimeError,
                ValueError,
                SubprocessError,
            ) as exc:
                # Isolate client failures and keep them in the public evidence.
                traceback.print_exc(file=log)
                log.flush()
                row["failure"] = f"{stage}: {type(exc).__name__}"
                print(app, row["failure"], flush=True)
            (args.out / "batch.json").write_text(
                json.dumps(data, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") != ":752"
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != ":752"
    ):
        raise RuntimeError("use run.sh")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("packages", type=Path)
    parser.add_argument("hz", type=int, choices=(60, 120))
    parser.add_argument("repeat", type=int, choices=(1, 2))
    parser.add_argument("clients", nargs="*")
    args = parser.parse_args()
    if set(args.clients) - set(CLIENTS):
        parser.error("unknown matrix client")
    run(args)
