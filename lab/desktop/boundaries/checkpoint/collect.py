"""Collect only fixture screenshots and measurements from the private seats."""

import argparse
import json
import sys
from pathlib import Path
from shutil import copyfile

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from composition.collect import HOSTS, load, resident


def captures(source, out):
    for step in (
        "preedit",
        "move",
        "commit",
        "select",
        "pending",
        "lost",
        "replace",
        "park",
        "resumed",
    ):
        shot = source / f"{step}.webp"
        with Image.open(shot) as image:
            assert image.size == (1344, 900)
        copyfile(shot, out / shot.name)
    with (
        Image.open(source / "held.webp") as old,
        Image.open(source / "fresh.webp") as new,
    ):
        diff = ImageChops.difference(old, new)
        x, y, right, bottom = diff.getbbox()
        assert right - x < 12 and bottom - y < 24
        box = (x - 64, y - 13, x + 24, y + 23)
        for label, image in [("old", old), ("new", new), ("diff", diff)]:
            image.crop(box).resize((528, 216), Image.Resampling.NEAREST).save(
                out / f"{label}.webp", lossless=True
            )


def controls(root, variant):
    results = {}
    for test in ("test", "stream", "transport"):
        d = root / f"{test}-{variant}"
        lines = (d / "private.log").read_text(errors="replace").splitlines()
        data = load(d / "results.json")
        results[test] = {
            "observations": data["runs"] if test == "transport" else data["clients"][0],
            "allocations": [
                line.split() for line in lines if line.startswith(("MISS ", "RESERVE "))
            ],
        }
    return results


def collect(root, samples, out, runs, guards, optimized):
    out.mkdir(parents=True, exist_ok=True)
    evidence = {}
    for folder in ("accelerated", "fallback", "active", "software"):
        item = load(root / folder / "results.json")
        assert (
            len(item["clients"]) == 15
            and {r["client"] for r in item["clients"]} == HOSTS
        )
        evidence[folder] = item
    evidence["controls"] = {
        name: controls(root, name) for name in ("stock", "reset", "slots")
    }
    evidence["long"] = resident(samples)
    variants = {}
    for run in runs:
        entries = load(run / "results.json")["clients"]
        assert not entries.keys() & variants.keys()
        variants.update(entries)
    assert set(variants) == {
        "dioxus",
        "electron",
        "egui",
        "floem",
        "iced",
        "vizia",
        "slint",
    }
    evidence["variants"] = variants
    evidence["optimized"] = load(optimized / "results.json")["clients"]["dioxus"]
    reviews = {}
    for folder in guards:
        for r in load(folder / "results.json"):
            reviews.setdefault(r["client"], []).append(r)
    assert set(reviews) == HOSTS
    evidence["guards"] = reviews
    captures(root / "accelerated", out)
    encoded = json.dumps(evidence, separators=(",", ":"))
    if any(p in encoded for p in ("/home/", "/tmp/", "/run/", "://")):
        raise ValueError("unexpected local identifier")
    (out / "results.json").write_text(encoded + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "samples", "out"):
        p.add_argument(key, type=Path)
    p.add_argument("runs", nargs="+", type=Path)
    p.add_argument("--guards", required=True, nargs="+", type=Path)
    p.add_argument("--optimized", required=True, type=Path)
    collect(**vars(p.parse_args()))
