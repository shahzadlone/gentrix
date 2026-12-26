"""Publish only the measured rows, reference checksums and selected fixture pixels."""

import argparse
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_text())


def collect(root):
    result = {
        "platform": "Linux software Xvfb, 1344x900. Two independent seats, concurrent reverse orders.",
        "schema": {
            "refs": "Independent unmarked cold launches: left width, draws until composer contrast, RGB CRC32 pair for audit. Seed, resize return/x/y, same return/x/y, cold x/y. Cold return reuses same.y content.",
            "events": "Samples in offer order. Seed is fenced in both arms. Return starts at recover or cold launch. x/y start before native keypress. late and old_process are deliberate delayed deliveries.",
            "times": "Milliseconds since event start. attached: before queued pair inspection or after cold draw. ack: both guest replies. current: first verified visible pair. from_return: return through verified edit, excluding old_process injection.",
            "samples": "at: after classification. pixels: per-pane exact RGB match excluding strip (blank flat; draft composer crop mismatch; body other mismatch). tags: exact strip matches. sent: offered to presenter. visible: observed on X. first_error/error: first/final X interior maximum channel deltas vs supplied pixels.",
            "controls": "Offline left pane [flat, right substituted, old body with current bar]. Each [pixels, marker decision]. Plain has no bar, ignores tag tests.",
        },
        "refs": {},
    }
    for arm in ("immediate", "guarded", "plain", "marker"):
        run = root / arm
        result["refs"][arm] = read(run / "refs.json")
        result[arm] = {
            client: read(run / client / "result.json")
            for client in read(run / "order.json")
        }
    for arm, other in [("guarded", "immediate"), ("marker", "plain")]:
        if list(result[arm]) != list(reversed(result[other])):
            raise ValueError("expected opposite seat orders")
    return result


def captures(root, out):
    from PIL import Image

    out.mkdir()
    for name, arm, stage in [
        ("queued", "immediate", "resize.return"),
        ("guarded", "guarded", "resize.return"),
        ("edited", "guarded", "resize.y"),
    ]:
        with Image.open(root / arm / "egui" / f"{stage}.webp") as image:
            image.save(out / f"{name}.webp", lossless=True)
    # Actual text strips, in order, from independent cold processes. No redraw synthesis.
    sheet = Image.new("RGB", (428, 9 * 29))
    for row, pair in enumerate(
        [
            ("ridge", "valley"),
            ("ridgea", "valleyb"),
            ("ridgeax", "valleyb"),
            ("ridgeax", "valleyby"),
            ("ridgeaxc", "valleybyd"),
            ("ridgeaxcx", "valleybyd"),
            ("ridgeaxcx", "valleybydy"),
            ("ridgeaxcxx", "valleybydy"),
            ("ridgeaxcxx", "valleybydyy"),
        ]
    ):
        for col, draft in enumerate(pair):
            with Image.open(root / "guarded" / f"{draft}.webp") as image:
                sheet.paste(image.crop((32, 276, 246, 305)), (214 * col, 29 * row))
    sheet.save(out / "references.webp", lossless=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--captures", type=Path)
    parser.add_argument(
        "--pilots",
        action="store_true",
        help="include five historical egui attempts if present",
    )
    args = parser.parse_args()
    data = collect(args.root)
    if args.pilots:
        data["pilots"] = {
            name: read(args.root / name / "egui/result.json")
            for name in ("i0", "g0", "g1", "i2", "g2")
        }
    if args.captures:
        captures(args.root, args.captures)
    with args.output.open("x") as dest:
        dest.write(json.dumps(data, separators=(",", ":")) + "\n")
