"""Export matched data and only approved chart captures, never profiles or logs."""

import json
import sys
from pathlib import Path

from PIL import Image


def collect(gl, sw, proxy, dest):
    data = {}
    for label, root in (("gpu", gl), ("xvfb", sw), ("control", proxy)):
        sample = json.loads((root / "results.json").read_text())
        runs = sample.pop("runs")
        data[label] = runs
        for key, value in sample.items():
            if data.setdefault(key, value) != value:
                raise ValueError(key)
        for run in runs:
            if run["stage"] == "pass":
                count = len(data["pattern"]) + (12 if run["mode"] == "damage" else 0)
                if len(run["events"]) != count:
                    raise ValueError(run["client"])
    dest.mkdir(exist_ok=True)
    for name in ("short-resize", "new-split", "floem-damage-direct-miss"):
        path = gl / f"{name}.webp"
        if path.exists():
            with Image.open(path) as img:
                # Keep the chart band only, stripping metadata on export.
                if img.size == (1344, 900):
                    img = img.crop((224, 0, 1344, 508))
                if img.size != (1120, 508):
                    raise ValueError(name)
                img.save(dest / path.name, lossless=True)
    (dest / "results.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    collect(*map(Path, sys.argv[1:]))
