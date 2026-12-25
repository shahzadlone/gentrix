"""Merge single- and double-write experiments. Export only the synthetic failure frames."""

import json
import sys
from pathlib import Path

from native import CLIENTS, inventory
from PIL import Image


def main():
    base, double, dest = map(Path, sys.argv[1:])
    result = json.loads((base / "results.json").read_text())
    control = json.loads((double / "results.json").read_text())
    if (
        "second_write_ms" in result
        or control.get("second_write_ms") != 250
        or list(result["clients"]) != CLIENTS
        or any(
            control[key] != result[key]
            for key in ("system", "machine", "weston", "xwayland", "phases")
        )
    ):
        raise ValueError("Need comparable single and double runs")
    dest.mkdir(exist_ok=True)
    result["local"] = inventory()
    result["second_write_ms"] = control["second_write_ms"]
    result["double"] = control["clients"]
    for name, row in result["clients"].items():
        for lane in ("direct", "hidpi", "xwayland"):
            frame = base / name / lane / "mismatch.png"
            if frame.exists():
                with Image.open(frame) as image:
                    row[lane]["content_box"] = image.getbbox()
                    if lane == "hidpi":
                        image.thumbnail((448, 300), Image.Resampling.LANCZOS)
                        image.save(dest / f"{name}-2x.webp", lossless=True)
    with (dest / "results.json").open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
