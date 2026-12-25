"""Collect paired primary runs, retaining earlier attempts separately."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops


def load(path):
    return json.loads((path / "results.json").read_text())


def pilot(trial):
    # The pilot incorrectly required the mutable last (cursor) row to
    # remain identical. Keep every outcome but not its invalid timings.
    return {
        name: {
            arm: [r["phase"], r.get("diagnostic", r.get("error"))]
            for arm, r in arms.items()
        }
        for name, arms in trial["runs"].items()
    }


def collect(args):
    out = args.output
    out.mkdir()
    data = {}
    for src in (args.gl, args.soft):
        trial = load(src)
        assert not trial.get("rounding")
        for name, arms in trial["runs"].items():
            assert arms.keys() == {"loss", "park"}
            for arm, r in arms.items():
                if (
                    r["phase"] == "replacement"
                    and r.get("diagnostic") == "terminal pixels"
                ):
                    path = src / f"{name}-{arm}"
                    a, b = [
                        Image.open(path / f"{stage}.webp").crop((235, 545, 565, 630))
                        for stage in ("initial", "failure")
                    ]
                    diff = ImageChops.difference(a, b).tobytes()
                    r["prompt_delta"] = {
                        "max": max(diff),
                        "changed_channels": len(diff) - diff.count(0),
                    }
        data[trial["mode"]] = trial
    assert data["gpu"]["runs"].keys() == data["xvfb"]["runs"].keys()
    data["pilots"] = {trial["mode"]: pilot(trial) for trial in map(load, args.pilots)}
    data["pressure"] = load(args.pressure)
    data["diagnostics"] = [load(p) for p in args.diagnostics]
    for stage in ("initial", "restored"):
        picture = Image.open(args.soft / "egui-loss" / f"{stage}.webp")
        picture.crop((224, 60, 1344, 640)).save(out / f"{stage}.webp", lossless=True)
    (out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("gl", "soft", "pressure", "output"):
        parser.add_argument(field, type=Path)
    parser.add_argument("--pilots", nargs="+", type=Path, default=[])
    parser.add_argument("--diagnostics", nargs="+", type=Path, default=[])
    collect(parser.parse_args())
