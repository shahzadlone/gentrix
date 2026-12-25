"""Freeze complete matrix batches. Read no profile or account files."""

import json
import sys
from pathlib import Path
from shutil import copyfile

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from composition.collect import HOSTS, load, resident


def export(root, monitor, out):
    out.mkdir(exist_ok=True)
    data = {}
    for seat, folders in [
        ("gpu", ("primary", "checked", "mask")),
        ("xvfb", ("fallback", "checkedx", "maskx")),
    ]:
        for key, folder in zip(("first", "checked", "cover"), folders, strict=True):
            batch = load(root / folder / "results.json")
            assert batch["seat"] == seat and set(batch["clients"]) == HOSTS
            data.setdefault(key, {})[seat] = batch["clients"]
    data["long"] = resident(monitor)
    experiments = {}
    for build in ("control", "slots"):
        directory = root / build
        experiments[build] = {
            "checked": load(directory / "focus/results.json")["clients"]["floem"],
            "damage": load(directory / "damage/results.json")["runs"],
            "review": load(directory / "review/results.json")["floem"],
        }
    data["diagnostic"] = experiments
    for source, step, dest in [
        ("primary", "restored", "blank"),
        ("checked", "restored", "restore"),
        ("checked", "continued", "next"),
        ("mask", "before", "before"),
        ("mask", "veil", "veil"),
        ("mask", "review", "review"),
    ]:
        shot = root / source / (step + ".webp")
        with Image.open(shot) as frame:
            assert frame.size == (1344, 900)
            if source != "mask":
                colors = frame.crop((789, 65, 1339, 503)).getcolors(550 * 438)
                data.setdefault("colors", {})[dest] = len(colors)
        copyfile(shot, out / (dest + ".webp"))
    blob = json.dumps(data, separators=(",", ":"))
    if any(s in blob for s in ("/tmp/", "/home/", "/run/", "://")):
        raise ValueError("private identifier")
    (out / "results.json").write_text(blob + "\n")


if __name__ == "__main__":
    export(*map(Path, sys.argv[1:]))
