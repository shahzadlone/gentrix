"""Export fixture measurements and crops only. Never export compositor traces or profiles."""

import argparse
import json
import sys
from pathlib import Path
from shutil import copyfile

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from assurance.collect import checkpoint
from matrix.report import NAMES
from resilience.collect import write


def collect(root, dest, monitor):
    def load(folder):
        return json.loads((root / folder / "results.json").read_text())

    def misses(log):
        return sum(
            line.startswith("MISS ")
            for line in log.read_text(errors="replace").splitlines()
        )

    for sub in ("zoom", "stream"):
        (dest / sub).mkdir(parents=True, exist_ok=True)
    zoom = {}
    stream = {}
    for lane, suffix in [("gpu", "g"), ("xvfb", "x")]:
        zoom[lane] = load("z" + suffix)
        stream[lane] = load("identities" + suffix)["clients"]
        assert zoom[lane].keys() == stream[lane].keys() == NAMES.keys()
        for name in NAMES:
            src = (
                root / ("identities" + suffix) / ("Café · 東京 " + name) / "labels.webp"
            )
            copyfile(src, dest / "stream" / f"{lane}-{name}.webp")
    for i in range(7):
        with Image.open(root / "pilot/frames" / f"focus-{i}.png") as pic:
            pic.convert("RGBA").resize((1120, 448), Image.Resampling.LANCZOS).convert(
                "RGB"
            ).save(dest / "zoom" / f"{i}.webp", lossless=True)
    for k in ("control", "slots"):
        zoom[k] = load(k)["floem"]
        zoom[k]["misses"] = misses(root / k / "private.log")
    write(dest / "zoom/results.json", zoom)
    write(dest / "stream/results.json", stream)
    alt = load("backends")
    for key, folder in [("stock", "atlas-stock"), ("slots", "atlas-alt")]:
        alt["clients"][key] = load(folder)["clients"]["floem"]
        for route, row in alt["clients"][key].items():
            row["misses"] = misses(root / folder / ("floem-" + route) / "app.log")
    quiet = {k: load(k) for k in ("quiet", "quiet-alt", "optquiet", "quiet-slots")}
    for mode in ("passive", "redraw"):
        alt["clients"][mode] = load(mode + "-main")["clients"]["imgui"]
        quiet[mode] = load(mode + "-idle")
    write(dest / "alternatives.json", alt)
    write(dest / "optimized.json", load("optscale"))
    write(dest / "quiet.json", quiet)
    repeat = {
        k: load(k)
        for k in (
            "passive-again",
            "passive-still",
            "redraw-again",
            "redraw-still",
            "delayed",
            "opt-repeat",
            "dev-repeat",
        )
    }
    write(dest / "repeat.json", repeat)
    write(dest / "resident.json", checkpoint(monitor))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("root", "dest", "monitor"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    collect(args.root, args.dest, args.monitor)
