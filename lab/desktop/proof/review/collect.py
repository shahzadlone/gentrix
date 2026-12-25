"""Export paired results and only the synthetic pane interiors for offline review."""

import argparse
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from matrix.report import NAMES


def paired(gpu, soft):
    result = {}
    for label, path in [("gpu", gpu), ("xvfb", soft)]:
        runs = json.loads((path / "results.json").read_text())
        if runs.keys() != NAMES.keys():
            raise ValueError("Expected all 15 clients")
        result[label] = runs
    return result


def collect(args):
    data = paired(args.gpu, args.xvfb)
    if args.pilot:
        data["pilot"] = paired(*args.pilot)
    shots = []
    for route, folder in [("gpu", args.gpu), ("xvfb", args.xvfb)]:
        for app, run in data[route].items():
            if run["stage"] == "complete":
                assert run["arrivals"] == [3, 2, 1, *range(5, 13)]
                assert run["requests"][3]["lost"]
                assert len(run["frames"]) == 14
                assert [offer["decision"] for offer in run["offers"]] == [
                    "delivered",
                    "recipient changed",
                    "content changed",
                    "revision changed",
                    "delivered",
                ]
                assert run["offers"][-1]["counts"] == {
                    "naive-Robin": 4,
                    "naive-Jules": 1,
                    "guarded-Robin": 2,
                }
            for step, frame in run["frames"].items():
                if (
                    app == "qt"
                    and route == "gpu"
                    and step in ("late first", "wrong recipient", "stale", "delivered")
                    or max(frame["peak"]) > 3
                    and step == "late first"
                ):
                    image = f"{app}-{step.replace(' ', '-')}.webp"
                    filename = f"{route}-{image}"
                    shutil.copyfile(folder / image, args.output / filename)
                    shots.append([route, app, step, filename])
    data["shots"] = shots
    (args.output / "results.json").write_text(
        json.dumps(data, separators=(",", ":")) + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gpu", type=Path)
    parser.add_argument("xvfb", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pilot", nargs=2, type=Path)
    collect(parser.parse_args())
