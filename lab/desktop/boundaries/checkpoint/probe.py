"""Exercise the real guest composer through the private matrix workspace."""

import argparse
import json
import os
import sys
import traceback
from contextlib import ExitStack
from pathlib import Path
from select import select
from subprocess import SubprocessError
from time import monotonic, sleep

from PIL import Image, ImageChops, ImageStat

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "matrix"))
from study import CLIENTS, Host, Surface, command, process, workspace

OPS = (
    "start",
    "preedit",
    "move",
    "commit",
    "select",
    "pending",
    "lost",
    "sibling",
    "replace",
    "replace-key",
    "park",
    "recover",
    "resumed",
)
KEYS = {
    "sibling": "r",
    "replace-key": "x",
    "park": "F8",
    "recover": "F8",
    "resumed": "y",
}


def receive(proc, op, key, width):
    proc.stdin.write((json.dumps({"op": op, "key": key}) + "\n").encode())
    proc.stdin.flush()
    if not select([proc.stdout], [], [], 15)[0]:
        raise TimeoutError("guest transition")
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError("renderer exited")
    reply = json.loads(line)
    images = []
    for side, w in enumerate((width, 1120 - width)):
        size = reply["bytes"][side]
        absent = op == "park" or (op in ("lost", "sibling") and not side)
        assert size == (0 if absent else w * 448 * 4)
        if not size:
            images.append(None)
            continue
        image = Image.frombytes("RGBA", (w, 448), proc.stdout.read(size), "raw", "BGRA")
        assert image.getextrema()[3] == (255, 255)
        images.append(image)
    return reply, images


def interior(image):
    return image.crop((5, 5, image.width - 5, 443)).convert("RGB")


def changed(a, b):
    diff = ImageChops.difference(a, b)
    r, g, blue = diff.split()
    return sum(ImageChops.lighter(ImageChops.lighter(r, g), blue).histogram()[9:])


def compare(screen, images, previous, split):
    # Compare actual visible interiors, not the changing title or a broad MAE.
    reference = [interior(im) if im else None for im in images]
    old = [interior(im) if im else None for im in previous]
    end = monotonic() + 0.45
    attempts = 0
    while True:
        actual = screen.grab(224, 60, 1120, 448)
        errors = []
        for i, (x, w) in enumerate(((0, split), (split, 1120 - split))):
            crop = actual.crop((x + 5, 5, x + w - 5, 443))
            if reference[i] is not None:
                errors.append(changed(crop, reference[i]))
            else:
                # Missing panes must not keep the old editor or a stale sibling.
                assert old[i] is not None
                errors.append(0 if changed(crop, old[i]) > w * 100 else -1)
        attempts += 1
        if not any(errors) or monotonic() >= end:
            return errors, attempts
        sleep(0.012)


def trial(args, screen, rows, log, row):
    with (
        process(command(row["client"], args.release), log) as host,
        process(
            [
                os.environ["TRIAL_ELECTRON"],
                "--ozone-platform=x11",
                str(HERE / "handoff.cjs"),
            ],
            log,
        ) as guest,
    ):
        desk = Host(screen, host)
        width = 560
        previous = [None, None]
        for op in OPS:
            row["phase"] = op
            start = monotonic()
            key = desk.press(KEYS[op]) if op in KEYS else None
            if op == "move":
                width = 656
            reply, images = receive(guest, op, key, width)
            if "exposed" in reply:
                row["provisional"].append(reply["exposed"])
            if "events" in reply:
                row["events"] = reply["events"]
            if "autoRange" in reply:
                row["automatic_range"] = reply["autoRange"]
            if op == "sibling":
                # Negative control: score a deliberately held previous right pane
                # against the fresh one. Never send the stale image to the client.
                a, b = interior(previous[1]), interior(images[1])
                row["one_key"] = [
                    round(sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3, 5),
                    changed(a, b),
                ]
                assert row["one_key"][1] > 0
                if row["client"] == "qt":
                    for label, crop in (("held", a), ("fresh", b)):
                        crop.save(args.out / (label + ".webp"), lossless=True)
            fields = [
                str(width),
                "Laptop    /    Ridgeline",
                "Gents   /   " + op,
                "> Ridge",
                "  Review",
                "  Vim",
                "  Shell",
            ]
            for im in images:
                title = "Parked" if op == "park" else "Reconnecting…"
                fields += [""] * 11 if im else [title] + [""] * 10
            fields += ["Vim   /   trails.py", *rows]
            sent = monotonic()
            desk.paint(fields, tuple(im.tobytes() if im else b"" for im in images))
            header = monotonic()
            errors, attempts = compare(screen, images, previous, width)
            finish = monotonic()
            row["frames"].append(
                [
                    op,
                    *errors,
                    attempts,
                    *[
                        round(1000 * t, 2)
                        for t in (sent - start, header - sent, finish - header)
                    ],
                ]
            )
            if row["client"] == "qt" and op in (
                "preedit",
                "move",
                "commit",
                "pending",
                "select",
                "lost",
                "replace",
                "park",
                "resumed",
            ):
                screen.capture(args.out / (op + ".webp"))
            # Retain the last present left image to check that it stays cleared.
            previous = [
                im if im else prev for im, prev in zip(images, previous, strict=True)
            ]
            if op == "park":
                assert desk.press("z") == "z"
            if op == "resumed":
                assert reply["stale"] == 3 and reply["revisions"] == [4, 2]
                row["stale"] = reply["stale"]
        row["phase"] = "exit"
    row["phase"] = "complete"


def run(args):
    screen = Surface()
    screen.move(1300, 850)
    result = {
        "path": os.environ["GENTRIX_BACKEND"],
        "fields": [
            "phase",
            "left mismatched pixels",
            "right mismatched pixels",
            "reads",
            "input and guest ms",
            "header ms",
            "pixel check ms",
        ],
        "clients": [],
    }
    with ExitStack() as stack:
        stack.callback(screen.conn.close)
        log = stack.enter_context((args.out / "private.log").open("w"))
        with workspace(None, log) as job:
            rows = [
                line.expandtabs().rstrip()[:114] for line in job.output[0].split("\n")
            ] + ["", ""]
            assert len(rows) == 14
            for name in args.clients or CLIENTS:
                row = {"client": name, "phase": "open", "frames": [], "provisional": []}
                result["clients"].append(row)
                try:
                    trial(args, screen, rows, log, row)
                except (
                    AssertionError,
                    RuntimeError,
                    OSError,
                    SubprocessError,
                    ValueError,
                ) as err:
                    row["error"] = type(err).__name__
                    traceback.print_exc(file=log)
                print(
                    name,
                    row["phase"],
                    len(row["frames"]),
                    row["provisional"],
                    [f[0] for f in row["frames"] if any(f[1:3])],
                    flush=True,
                )
                (args.out / "results.json").write_text(
                    json.dumps(result, separators=(",", ":")) + "\n"
                )
    return int(any(r["phase"] != "complete" for r in result["clients"]))


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") not in (":754", ":755", ":842")
        or os.environ["DISPLAY"] != os.environ.get("GENTRIX_PRIVATE_DISPLAY")
    ):
        raise RuntimeError("use composition/live/run.sh with --checkpoint")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("clients", nargs="*")
    options = parser.parse_args()
    if set(options.clients) - set(CLIENTS):
        parser.error("unrecognized matrix client")
    sys.exit(run(options))
