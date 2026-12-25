"""Offscreen-independent checks of real windows on a disposable X server."""

import argparse
import json
import os
import sys
from pathlib import Path
from subprocess import Popen, TimeoutExpired
from time import monotonic, sleep

from PIL import Image, ImageChops, ImageStat
from Xlib import X
from Xlib.error import BadDrawable, BadWindow

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
sys.path[:0] = [
    str(LAB / sub) for sub in ("matrix", "integrated", "next/selection", ".")
]
from desk import Host, command, process
from measure import Surface
from package import CLIENTS

DIRECT = (
    "qt",
    "gtk",
    "egui",
    "vizia",
    "freya",
    "rune",
    "electron",
    "imgui",
    "iced",
    "slint",
)
PHASES = ("0.0", "1.8")


def error(a, b):
    return round(max(ImageStat.Stat(ImageChops.difference(a, b)).mean), 4)


def current(screen):
    for win in reversed(screen.root.query_tree().children):
        try:
            geo = win.get_geometry()
            if (geo.width, geo.height) == (
                1120,
                448,
            ) and win.get_attributes().map_state == X.IsViewable:
                return screen.grab(geo.x, geo.y, 1120, 448)
        except (BadDrawable, BadWindow):
            continue
    return None


def specimen(screen, app, phase, bin_dir, out, reference):
    cmd = [bin_dir / app]
    if app == "electron":
        cmd = [
            os.environ["TRIAL_ELECTRON"],
            "--ozone-platform=x11",
            HERE / "electron.cjs",
        ]
    image = None
    with (
        (out / f"{app}-{phase}.log").open("w") as log,
        Popen(
            cmd,
            cwd=Path.home(),
            env=dict(os.environ, PHASE=phase),
            stderr=log,
            stdout=log,
        ) as child,
    ):
        try:
            deadline = monotonic() + 5
            while child.poll() is None and monotonic() < deadline:
                image = current(screen)
                if image is not None:
                    reduced = image.resize((112, 45))
                    green = ImageStat.Stat(reduced).stddev[1]
                    if green > 8 and (
                        reference is None or error(image, reference) < 1.5
                    ):
                        break
                sleep(0.025)
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except TimeoutExpired:
                    child.kill()
    if image is not None:
        image.save(out / f"{app}-{phase}.png")
    return image


def direct(args, screen):
    result = {}
    refs = []
    for app in DIRECT:
        row = []
        for i, phase in enumerate(PHASES):
            sample = specimen(
                screen, app, phase, args.bin, args.out, None if app == "qt" else refs[i]
            )
            if app == "qt":
                # Do not accept a blank or identical pair as our reference.
                if (
                    sample is None
                    or ImageStat.Stat(sample).stddev[1] < 8
                    or (i and error(refs[0], sample) < 5)
                ):
                    raise ValueError("invalid Qt reference pair")
                refs.append(sample)
            row.append(None if sample is None else error(refs[i], sample))
        print("direct", app, row, flush=True)
        result[app] = row
    (args.out / "direct.json").write_text(json.dumps(result) + "\n")


def accept(image, receipt):
    # The matrix contract requires opaque pixels. Missing coverage is not a
    # request for transparency. Never reveal the RGB of a rejected frame.
    if image.mode == "RGBA" and image.getextrema()[3][0] != 255:
        return receipt
    return image


def feed(screen, host, reference, probe):
    # For zero-alpha tests, keep the other pane opaque and change its phase.
    # Require the visible phase to change before comparing the hidden swatches.
    left = reference.crop((0, 0, 560, 448)) if probe is None else probe
    right = reference.crop((560, 0, 1120, 448))
    fields = [
        "560",
        "Prism",
        "Visibility",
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
    host.paint(
        fields,
        (
            left.tobytes() if left.mode == "RGBA" else left.convert("RGBA").tobytes(),
            right.convert("RGBA").tobytes(),
        ),
    )
    deadline = monotonic() + 0.45
    while True:
        image = screen.grab(224, 60, 1120, 448)
        errors = [
            error(image.crop(box), reference.crop(box))
            for box in [(5, 5, 555, 443), (565, 5, 1115, 443)]
        ]
        if (
            errors[1] < 1.5 and (probe is not None or errors[0] < 1.5)
        ) or monotonic() >= deadline:
            return errors, image
        sleep(0.01)


def projection(args, screen):
    refs = [
        Image.open((args.source or args.out) / f"qt-{phase}.png").convert("RGB")
        for phase in PHASES
    ]
    probes = [
        Image.new("RGBA", (560, 448), color)
        for color in ((255, 0, 0, 0), (0, 0, 255, 0))
    ]
    receipt = Image.new("RGB", (560, 448), (31, 58, 74))
    receipt.paste((125, 218, 212), (90, 180, 172, 188))
    receipt.paste((83, 134, 138), (90, 204, 460, 211))
    bad_edge = refs[1].crop((0, 0, 560, 448)).convert("RGBA")
    bad_edge.putpixel((559, 447), (0, 255, 0, 254))
    assert accept(bad_edge, receipt) is receipt
    result = {}
    with (args.out / "guest.log").open("w") as log:
        for name in args.clients or CLIENTS:
            with process(command(name, args.release), log) as proc:
                host = Host(screen, proc)
                opaque = []
                for i, ref in enumerate(refs):
                    errors, image = feed(screen, host, ref, None)
                    opaque.append(errors)
                    if max(errors) >= 1.5:
                        image.save(args.out / f"{name}-missing-{i}.png")
                witness = []
                crops = []
                for ref, probe in zip(refs, probes, strict=True):
                    errors, image = feed(screen, host, ref, probe)
                    witness.append(errors[1])
                    crops.append(image.crop((80, 64, 480, 384)))
                delta = error(*crops) if max(witness) < 1.5 else None
                if delta is not None and delta > 1:
                    image.save(args.out / f"{name}-rgb.png")
                guard = []
                for i, candidate in enumerate(
                    [
                        probes[0],
                        bad_edge,
                        refs[0].crop((0, 0, 560, 448)).convert("RGBA"),
                    ]
                ):
                    approved = accept(candidate, receipt)
                    assert approved is (receipt if i < 2 else candidate)
                    expected = refs[i % 2].copy()
                    expected.paste(approved, (0, 0))
                    errors, image = feed(screen, host, expected, None)
                    guard.append(errors)
                    if i == 0 and name == "electron":
                        image.save(args.out / "receipt.png")
                row = {
                    "opaque": opaque,
                    "witness": witness,
                    "hidden_delta": delta,
                    "guard": guard,
                }
                result[name] = row
                print(name, row, flush=True)
    (args.out / "projected.json").write_text(json.dumps(result) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("bin", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument(
        "--source",
        type=Path,
        help="use previously captured Qt pair and skip direct tests",
    )
    parser.add_argument("--clients", nargs="+", choices=CLIENTS)
    args = parser.parse_args()
    if os.environ["DISPLAY"] != os.environ[
        "GENTRIX_PRIVATE_DISPLAY"
    ] or Path.home() != Path(os.environ["XDG_RUNTIME_DIR"]):
        raise RuntimeError("use integrated/measure.sh --prism")
    screen = Surface()
    screen.move(1320, 850)
    try:
        if not args.source:
            direct(args, screen)
        projection(args, screen)
    finally:
        screen.conn.close()


if __name__ == "__main__":
    main()
