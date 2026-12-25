"""Verify all animation specimens on the matrix clients, not just the marker."""

import argparse
import json
import os
import subprocess as sp
import sys
from pathlib import Path
from statistics import median
from time import monotonic

from PIL import Image, ImageChops, ImageStat

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.path[:0] = [
    str(LAB / sub) for sub in ("matrix", "integrated", "next/selection", ".")
]
from desk import Host, command, process
from measure import Surface
from package import CLIENTS
from run import wait_for


def capture(out):
    from publish import embedded_fonts

    fonts, _ = embedded_fonts()

    def source(ext):
        return (HERE / ("stage." + ext)).read_text()

    html = out / "screen.html"
    html.write_text(
        '<!doctype html><meta charset="utf-8"><style>body{background:#080d0a;color:white}'
        + "".join(fonts)
        + (LAB / "paper.css").read_text()
        + source("css")
        + "</style>"
        + source("html")
        + "<script>"
        + source("js")
        + "</script>"
    )
    sp.run(
        [
            os.environ["TRIAL_ELECTRON"],
            "--ozone-platform=x11",
            HERE / "capture.cjs",
            html,
            out / "frames",
        ],
        check=True,
        timeout=60,
    )


def frames(folder, resize):
    for scene in (
        "park",
        "recover",
        "pane",
        "tab",
        "window",
        "space",
        "focus",
        "trace",
    ):
        for i in range(7):
            with Image.open(folder / f"{scene}-{i}.png") as source:
                frame = source.convert("RGBA").resize(
                    (1120, 448), Image.Resampling.LANCZOS
                )
            split = (
                624
                if resize
                and (i + (scene in ("recover", "tab", "space", "trace"))) % 2 == 0
                else 560
            )
            pixels = [
                frame.crop((x, 0, end, 448)).tobytes()
                for x, end in ((0, split), (split, 1120))
            ]
            yield scene, i, frame.convert("RGB"), pixels, split


def measure(screen, exe, sequence, log, out, warm):
    rows = []
    with process(exe, log) as proc:
        host = Host(screen, proc)
        fields = [
            "560",
            "Motion lab",
            "Expressive",
            "Gentrix",
            "Studio",
            "Laptop",
            "Review",
            "Left",
            *[""] * 10,
            "Right",
            *[""] * 10,
            "Terminal",
            *[""] * 14,
        ]
        if warm:
            # Match a running terminal that first opens guest surfaces on split.
            host.paint(["624", *fields[1:]], (b"", b""))
        fields[0] = str(sequence[0][4])
        host.paint(fields, sequence[0][3])
        for scene, i, ref, pixels, split in sequence:
            fields[0] = str(split)
            fields[2] = scene
            start = monotonic()
            size = host.paint(fields, pixels)
            mark = monotonic()

            def damage(reference=ref, boundary=split):
                nonlocal error
                image = screen.grab(224, 60, 1120, 448)
                diff = ImageChops.difference(image, reference)
                error = max(
                    max(ImageStat.Stat(diff.crop((x + 5, 5, end - 5, 443))).mean)
                    for x, end in ((0, boundary), (boundary, 1120))
                )
                return error < 1.5

            error = None
            try:
                wait_for(damage, "both motion panes", 1)
            except TimeoutError:
                if not (out / "mismatch.png").exists():
                    screen.grab(224, 60, 1120, 448).save(out / "mismatch.png")
                    ref.save(out / "reference.png")
                print("interior mismatch", scene, i, error, flush=True)
            done = monotonic()
            rows.append(
                [
                    scene,
                    i,
                    round((mark - start) * 1000, 2),
                    round((done - start) * 1000, 2),
                    round(error, 4),
                    size,
                ]
            )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("packed", type=Path)
    parser.add_argument("clients", choices=CLIENTS, nargs="+")
    parser.add_argument("--frames", type=Path)
    parser.add_argument(
        "--resize",
        action="store_true",
        help="alternate the pane boundary between 624 and 560",
    )
    parser.add_argument(
        "--warm",
        action="store_true",
        help="mount structured panes first at a different split",
    )
    args = parser.parse_args()
    if os.environ["DISPLAY"] != os.environ[
        "GENTRIX_PRIVATE_DISPLAY"
    ] or Path.home() != Path(os.environ["XDG_RUNTIME_DIR"]):
        raise RuntimeError("use integrated/measure.sh --replay")
    if args.frames is None:
        capture(args.out)
    sequence = list(frames(args.frames or args.out / "frames", args.resize))
    screen = Surface()
    try:
        with (args.out / "replay.log").open("w") as log:
            for name in args.clients:
                rows = measure(
                    screen,
                    command(name, args.packed),
                    sequence,
                    log,
                    args.out,
                    args.warm,
                )
                (args.out / (name + ".json")).write_text(json.dumps(rows) + "\n")
                print(
                    name,
                    len(rows),
                    round(median(r[2] for r in rows), 1),
                    "ms to marker; max mean error",
                    max(r[4] for r in rows),
                    flush=True,
                )
    finally:
        screen.conn.close()


if __name__ == "__main__":
    main()
