"""Compare motion coalescing and prompt draft publication on a private seat."""

import argparse
import json
import os
import re
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import pairwise
from pathlib import Path
from select import select
from statistics import median
from subprocess import SubprocessError
from time import sleep

import psutil
from Xlib import XK, X
from Xlib.ext import xtest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "composition/pacing"))
from measure_pacing import (
    CLIENTS,
    POLL,
    TEXT,
    Host,
    Surface,
    calibrate,
    command,
    encode,
    fields,
    now,
    process,
    seat,
    stable,
    workspace,
)

ARMS = ("motion", "full", "step", "cap", "urgent", "draft")
FOCUS = ("motion", "route", "replay", "full", "half", "bypass")
KEYS = TEXT[:8]
END = 1_150_000


def read_pixels(screen, maps):
    # Read all three witnesses together; the divider is the brightest green
    # pixel on this blank line in the structured panes, not the terminal ID.
    im = screen.grab(235, 445, 675, 135)
    stamp = now()
    strip = im.crop((425, 0, 675, 1)).getchannel("G").tobytes()
    peak = max(strip)
    width = 660 + strip.index(peak) - 224 if strip.count(peak) == 1 else None
    hi, lo, draft = (
        lookup.get(im.crop(rect).tobytes())
        for lookup, rect in zip(
            maps, ((0, 100, 86, 135), (86, 100, 290, 135), (0, 0, 290, 50))
        )
    )
    marker = None if hi is None or lo is None else hi * 16 + lo
    return stamp, marker, draft, width


def sample(observer, maps, start, initial):
    ticks, changes = [], []
    last = (0, 0, initial)
    wake = start
    while wake < start + END:
        if (delay := wake - now()) > 0:
            sleep(delay / 1e6)
        stamp, marker, draft, width = read_pixels(observer, maps)
        ticks.append(stamp - start)
        if (marker, draft, width) != last:
            changes.append([stamp - start, marker, draft, width])
            last = (marker, draft, width)
        wake = max(wake + POLL, stamp)
    gaps = sorted(b - a for a, b in pairwise(ticks))
    return changes, [len(ticks), median(gaps), gaps[int(0.95 * len(gaps))], max(gaps)]


def cpu(root):
    usage = {}
    for p in [root, *root.children(recursive=True)]:
        try:
            t = p.cpu_times()
            usage[p.pid] = t.user + t.system
        except psutil.NoSuchProcess:
            continue
    return usage


def trial(host, observer, maps, models, arm, reverse, replay):
    proc, conn = host.proc, host.screen.conn
    initial = 672 if reverse else 448
    os.set_blocking(proc.stdin.fileno(), True)
    proc.stdin.write(encode(["0", *models[0]]))
    proc.stdin.flush()
    stable(observer, lambda s: read_pixels(s, maps)[1:] == (0, 0, initial))
    os.set_blocking(proc.stdin.fileno(), False)
    assert host.owns_focus()
    stride = {"cap": 4, "urgent": 4, "half": 2, "bypass": 2}.get(arm, 1)
    events = [
        ((i - 1) * 1_000_000 // 120, 0, i)
        for i in range(stride, 121, stride)
        if arm != "draft"
    ]
    for i, letter in enumerate("" if arm in ("motion", "replay") else KEYS):
        code = conn.keysym_to_keycode(XK.string_to_keysym(letter))
        assert code
        at = 51_000 + 113_000 * i
        events.extend([(at, X.KeyPress, code), (at + 20_000, X.KeyRelease, code)])
    events.sort()
    events.append((END, -1, None))
    writes, presses, echoes = [], [], []
    draft, partial, marker = "", b"", 0

    def publish(scheduled):
        width_id = marker // 4 * 4 if arm == "step" else marker
        # The terminal continues updating at 120 Hz in the step arm, even
        # when a group of four updates shares a layout.
        model = models[width_id].copy()
        model[-14] = models[marker][-14]
        if draft:
            model[17] = "Draft    " + draft
        frame = encode([str((len(writes) + 1) % 2), *model])
        assert len(frame) <= 4096
        stamp = now() - start
        try:
            n = os.write(proc.stdin.fileno(), frame)
        except BlockingIOError:
            n = 0
        assert n in (0, len(frame))
        writes.append([scheduled, stamp, marker, int(model[0]), len(draft), n])

    root = psutil.Process(proc.pid)
    before = cpu(root)
    with ThreadPoolExecutor(1) as pool:
        start = now() + 25_000
        watching = pool.submit(sample, observer, maps, start, initial)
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
                    key = line.decode("ascii", "replace")
                    key = key if re.fullmatch("[a-z]", key) else "?"
                    echoes.append([stamp, key])
                    if arm != "route":
                        draft += key
                if lines and arm in ("urgent", "draft", "bypass"):
                    publish(None)
            if action == -1:
                break
            if action:
                if action == X.KeyPress:
                    presses.append(now() - start)
                xtest.fake_input(conn, action, value)
                conn.flush()
            else:
                marker = value
                if arm == "replay":
                    draft = KEYS[: replay[reverse, marker]]
                publish(at)
        changes, polls = watching.result()
    after = cpu(root)
    assert host.owns_focus()
    return {
        "arm": arm,
        "reverse": reverse,
        "writes": writes,
        "presses": presses,
        "echoes": echoes,
        "changes": changes,
        "polls": polls,
        "cpu_ms": round(
            1000 * sum(after[k] - before[k] for k in after.keys() & before.keys())
        ),
        "tree_changed": before.keys() != after.keys(),
    }


def run(out, packages, clients):
    screen, observer = Surface(), Surface()
    data = {
        "seat": seat(screen, out),
        "text": KEYS,
        "schema": "Times in microseconds from trial start. writes=[scheduled (null on echo), attempted, terminal ID, requested left width, draft length, bytes (0 blocked)]. echoes=[received, letter]. changes=[observed, terminal ID, exact draft prefix length, divider width] (null unknown). polls=[count, median, p95, max interval]. cpu_ms: summed user+system delta, surviving host processes only.",
        "runs": [],
    }
    base = os.environ.get("SCHEDULING_BASE")
    if base:
        combined = json.loads(Path(base).read_text())
        assert combined["text"] == KEYS and "focus" not in combined
        combined["focus"] = data
    else:
        combined = data
    with (
        closing(screen.conn),
        closing(observer.conn),
        (out / "private.log").open("w") as log,
    ):
        with workspace(None, log) as job:
            rows = [
                line.expandtabs().rstrip()[:114]
                for line in job.output[0].split("\n")[1:]
            ]
            assert len(rows) == 11
            rows += ["", ""]
        for app in clients or CLIENTS:
            row = {"client": app, "trials": []}
            data["runs"].append(row)
            stage = "launch"
            try:
                with process(command(app, packages), log) as proc:
                    host = Host(screen, proc)
                    stage = "calibration"
                    maps = calibrate(host, rows)
                    for width in (448, 560, 672):
                        host.paint(fields(rows, 57, KEYS, width), (b"", b""))
                        stable(
                            observer,
                            lambda s, w=width, palette=maps: (
                                read_pixels(s, palette)[1:] == (57, len(KEYS), w)
                            ),
                        )
                    replay = {}
                    if base:
                        source = next(r for r in combined["runs"] if r["client"] == app)
                        for t in source["trials"]:
                            if t["arm"] == "full":
                                assert "".join(k for _, k in t["echoes"]) == KEYS
                                for _, _, marker, _, length, _ in t["writes"]:
                                    replay[t["reverse"], marker] = length
                        assert len(replay) == 240
                    arms = FOCUS if base else ARMS
                    offset = CLIENTS.index(app) % len(arms)
                    order = arms[offset:] + arms[:offset]
                    for reverse in (False, True):
                        models = [
                            fields(
                                rows,
                                i,
                                "",
                                672 - round(224 * i / 120)
                                if reverse
                                else 448 + round(224 * i / 120),
                            )
                            for i in range(121)
                        ]
                        for arm in order[::-1] if reverse else order:
                            stage = arm
                            result = trial(
                                host, observer, maps, models, arm, reverse, replay
                            )
                            row["trials"].append(result)
                            print(
                                app,
                                reverse,
                                arm,
                                len(result["changes"]),
                                len(result["echoes"]),
                                result["cpu_ms"],
                                flush=True,
                            )
                    stage = "exit"
            except (
                AssertionError,
                OSError,
                RuntimeError,
                ValueError,
                SubprocessError,
                psutil.Error,
            ) as exc:
                traceback.print_exc(file=log)
                log.flush()
                row["failure"] = f"{stage}: {type(exc).__name__}"
                print(app, row["failure"], flush=True)
            (out / "results.json").write_text(
                json.dumps(combined, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") != ":761"
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != ":761"
    ):
        raise RuntimeError("use run.sh")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("packages", type=Path)
    parser.add_argument("clients", nargs="*")
    args = parser.parse_args()
    run(args.out, args.packages, args.clients)
