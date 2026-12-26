"""Collect only fixture data; do not include logs, homes, databases or runtime paths."""

import argparse
import json
import sys
from pathlib import Path
from shutil import copyfile

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from composition.collect import HOSTS, load
from resilience.collect import write


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def checkpoint(path):
    events = read_rows(path)
    assert set(events[0]["clients"]) == HOSTS
    failures = [e for e in events if e["event"] == "failure"]
    live = HOSTS.difference(e["client"] for e in failures)
    samples = [e for e in events if e["event"] == "sample"]
    last = min(max(e["epoch"] for e in samples if e["client"] == n) for n in live)
    return {
        "failed": failures,
        "samples": [e for e in samples if e["epoch"] <= last],
        "finished": events[-1]["event"] == "finish",
    }


def collect(root, out, monitor):
    def batch(folder):
        return load(root / folder / "results.json")

    def lines(*folders):
        return {
            r["name"]: r
            for name in folders
            for r in read_rows(root / name / "records.jsonl")
        }

    def shots(part, folder, *files):
        for file in files:
            copyfile(root / folder / file, out / part / file)

    for part in ("gesture", "focus", "motion"):
        (out / part).mkdir(parents=True, exist_ok=True)
    gesture = {
        key: batch(key)
        for key in (
            "gesture",
            "gesturex",
            "gripg",
            "gripx",
            "repeatg",
            "repeatx",
            "titleg",
            "titlex",
        )
    }
    for key in ("pilotg", "pilotx"):
        if (root / key).exists():
            gesture[key] = batch(key)
    gesture["rate"] = {
        f"{seat}-{speed}": [
            batch(f"rate-{seat}-{i}-{speed}")["rune"] for i in range(1, 4)
        ]
        for seat in ("gpu", "xvfb")
        for speed in ("fast", "slow")
    }
    focus = {key: lines(key) for key in ("prior", "guarded")}
    for key in ("request", "verified", "focus-a", "focus-b", "tk1", "tk2"):
        if (root / key).exists():
            focus[key] = lines(key)
    focus["pair"] = lines("paira", "pairb")
    motion = {key: batch(key) for key in ("motion", "motionx", "control", "slots")}
    for data, keys in [
        (gesture, ("gesture", "gesturex", "gripg", "gripx")),
        (focus, ("prior", "guarded", "pair")),
        (motion, ("motion", "motionx")),
    ]:
        for key in keys:
            assert set(data[key]) == HOSTS and all(
                k == r["name"] for k, r in data[key].items()
            )
    for key in ("control", "slots"):
        motion[key]["floem"]["misses"] = sum(
            line.startswith("MISS ")
            for line in (root / key / "private.log").read_text().splitlines()
        )
    for key in ("gripg", "gripx"):
        for name, r in gesture[key].items():
            for case, policy, *_, entries in r["samples"]:
                folder = root / key / name / case / policy
                assert sorted(p.name for p in folder.iterdir()) == entries
                assert all(
                    p.read_text() == "Check the mobile layout."
                    for p in folder.iterdir()
                )
    write(out / "gesture/results.json", gesture)
    write(out / "focus/results.json", focus)
    write(out / "motion/results.json", motion)
    write(out / "resident.json", checkpoint(monitor))
    shots("gesture", "gripg", "down.webp", "latest.webp", "bound.webp")
    if (root / "repeatx/electron-mismatch.webp").exists():
        shots("gesture", "repeatx", "electron-mismatch.webp")
    shots("focus", "pairb", "preflight.webp", "receipt.webp")
    for i in range(7):
        with Image.open(root / f"motionPilot/frames/park-{i}.png") as image:
            image.convert("RGB").resize((1120, 448), Image.Resampling.LANCZOS).save(
                out / f"motion/park-{i}.webp", lossless=True
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "out", "monitor"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    collect(args.root, args.out, args.monitor)
