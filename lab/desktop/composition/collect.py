"""Publish selected pixels and measurements, never private run directories."""

import argparse
import json
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
HOSTS = {
    r["client"]
    for r in json.loads((HERE / "shader/results.json").read_text())["clients"]
}


def load(path):
    return json.loads(path.read_text())


def atlas(folder):
    misses = [
        line.split()[1:]
        for line in (folder / "guest.log").read_text().splitlines()
        if line.startswith("MISS ")
    ]
    return {"outcome": load(folder / "projected.json")["floem"], "misses": misses}


def resident(path):
    events = [json.loads(line) for line in path.read_text().splitlines()]
    if events[0]["event"] != "start" or set(events[0]["clients"]) != HOSTS:
        raise ValueError("Expected the 15-host monitor")
    last = min(
        max(
            row["epoch"]
            for row in events
            if row["event"] == "sample" and row["client"] == name
        )
        for name in HOSTS
    )
    return [
        r
        for r in events
        if r["event"] in ("finish", "failure")
        or r["event"] == "sample"
        and r["epoch"] <= last
    ]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for group in ["gpu", "soft", "variants", "baseline", "reset", "live", "samples"]:
        p.add_argument("--" + group, type=Path, required=True)
    args = p.parse_args()
    gpu = args.gpu
    data = {
        "direct": load(gpu / "direct.json"),
        "gpu": load(gpu / "projected.json"),
        "xvfb": load(args.soft / "projected.json"),
        "atlas": {
            "stock": atlas(args.baseline),
            "reset": atlas(args.reset),
            "live": load(args.live / "results.json")["clients"][0],
        },
        "alternates": load(args.variants / "results.json")["clients"],
        "resident": resident(args.samples),
    }
    if (
        set(data["gpu"]) != HOSTS
        or set(data["xvfb"]) != HOSTS
        or len(data["direct"]) != 10
    ):
        raise ValueError("Incomplete Prism series")
    for app, row in data["direct"].items():
        assert len(row) == 2
        if not all(value is not None for value in row):
            raise ValueError(f"Missing direct captures for {app}")
    assert data["atlas"]["live"]["client"] == "floem"
    public = json.dumps(data, separators=(",", ":"))
    if any(term in public for term in ("/home/", "/tmp/", "/run/", "://")):
        raise ValueError("Review private references")
    assets = HERE / "prism"
    for file in ["qt-0.0", "qt-1.8", "electron-rgb", "receipt"]:
        with Image.open(gpu / (file + ".png")) as image:
            assert image.size == (1120, 448)
            image.save(assets / (file + ".webp"), lossless=True)
    (assets / "results.json").write_text(public + "\n")


if __name__ == "__main__":
    main()
