"""Export sampled measurements and a small contact sheet, never raw session logs."""

import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "effects/platforms"))
from smoke import CASES, CLIENTS, visible


def pointer_positions(text):
    # Several clients subscribe twice; count each compositor serial only once.
    last, presses = {}, {}
    for event in re.finditer(
        r"wl_pointer#(\d+)\.(enter|motion|button)\(([^)]*)\)", text
    ):
        pointer, kind, args = event.groups()
        fields = args.split(", ")
        if kind == "button":
            if fields[-2:] == ["272", "1"]:
                presses[fields[0]] = last.get(pointer)
        else:
            last[pointer] = [round(float(c), 2) for c in fields[-2:]]
    return list(presses.values())


def matched_frame(path):
    with Image.open(path) as frame:
        return {
            "matched": next(
                (
                    name
                    for i, (name, split) in enumerate(CASES)
                    if visible(frame, i, split)
                ),
                "none",
            ),
            "pulse_rgb": frame.getpixel((1315, 27)),
            "left_rgb": frame.getpixel((234, 75)),
            "right_rgb": frame.getpixel((1330, 490)),
            "all_black": frame.getbbox() is None,
        }


def changed(work):
    # Pulse and status intentionally differ on return. Exclude the entire top bar.
    body = (0, 60, 1344, 900)
    with (
        Image.open(work / "structured.webp") as a,
        Image.open(work / "restored.webp") as b,
    ):
        red, green, blue = ImageChops.difference(a.crop(body), b.crop(body)).split()
        peak = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        return sum(peak.histogram()[9:])


def main():
    source, dest = map(Path, sys.argv[1:])
    data = json.loads((source / "results.json").read_text())
    if list(data["clients"]) != CLIENTS:
        raise ValueError("expected a full matrix")
    dest.mkdir(exist_ok=True)
    for name, routes in data["clients"].items():
        if set(routes) != {"direct", "compat", "hidpi"}:
            raise ValueError("missing display route")
        for route, row in routes.items():
            work = source / name / route
            text = (work / "trace.log").read_text(errors="replace")
            row["trace"]["pressed_at"] = pointer_positions(text)
            for label, step in row["steps"].items():
                if step.get("paint") == "miss":
                    step["observed"] = matched_frame(work / f"{label}.webp")
                if step.get("retained") == "miss":
                    step["observed_retained"] = matched_frame(
                        work / f"{label}-retained.webp"
                    )
            if row.get("structured") == row.get("restored") == "fit":
                row["changed_body_pixels"] = changed(work)
    for desk, route, step in (
        ("qt", "direct", "dense"),
        ("qt", "hidpi", "dense"),
        ("qt", "hidpi", "fractional"),
        ("qt", "hidpi", "return"),
        ("floem", "direct", "fractional"),
    ):
        with Image.open(source / desk / route / f"{step}.webp") as image:
            image.thumbnail((448, 300), Image.Resampling.LANCZOS)
            image.save(dest / f"{desk}-{route}-{step}.webp", lossless=True)
    (dest / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
