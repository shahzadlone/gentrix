"""Export only instrument records and representative root screenshots."""

import json
import sys
from pathlib import Path
from shutil import copyfile

from PIL import Image


def collect(gpu, xvfb, out):
    data = {}
    for key, root in (("gpu", gpu), ("xvfb", xvfb)):
        seat = json.loads((root / "results.json").read_text())
        data[key] = seat.pop("runs")
        for name, value in seat.items():
            assert data.setdefault(name, value) == value
    out.mkdir(exist_ok=True)
    for photo in ("replace.webp", "floem-damage-mismatch.webp"):
        if (gpu / photo).exists():
            with Image.open(gpu / photo) as image:
                assert image.size == (1344, 900)
            copyfile(gpu / photo, out / photo)
    (out / "results.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    collect(*map(Path, sys.argv[1:]))
