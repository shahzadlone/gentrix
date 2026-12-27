"""Only fixture pixels and public job notices leave their private run directories."""

import argparse
import json
from pathlib import Path
import shutil
import sys

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "native"))
from collect import get, REPO

NAMES = ("qt", "egui", "gpui")


def read(path):
    return json.loads(path.read_text())


def notices(root, run):
    jobs = get(root / f"jobs-{run}.json", f"{REPO}/actions/runs/{run}/jobs")
    assert len(jobs["jobs"]) == jobs["total_count"] > 0
    entries = []
    # A cancelled seat has no program notice. Carry the witness cohort from
    # the same workflow run rather than treating it as a baseline result.
    missing = []
    for job in jobs["jobs"]:
        key = job["id"]
        assert job["status"] == "completed" and job["run_id"] == run, (
            "only use completed, uncached runs"
        )
        annotations = get(
            root / f"ann-{key}.json", f"{REPO}/check-runs/{key}/annotations"
        )
        if job["conclusion"] == "cancelled" and not job["runner_name"]:
            # A queued job with no acquired host has no build or window result.
            missing.append(len(entries))
            label, client = (
                job["name"].removeprefix("window (").removesuffix(")").split(", ")
            )
            entries.append(
                dict(
                    run=run,
                    job=key,
                    sha=job["head_sha"],
                    client=client,
                    system="Darwin" if label.startswith("macos") else "Windows",
                    phase="no runner",
                    seat=label,
                )
            )
            continue
        (receipt,) = [
            json.loads(a["message"])
            for a in annotations
            if a["title"] == "Gentrix window"
        ]
        assert (receipt["phase"] == "pass") == (job["conclusion"] == "success")
        assert receipt["client"] in job["name"] and receipt["client"] in NAMES
        entries.append(
            dict(
                run=run,
                job=key,
                sha=job["head_sha"],
                seat=job["name"].split("(")[1].split(",")[0],
                **receipt,
            )
        )
    observed = [r for r in entries if r["phase"] != "no runner"]
    if observed and all(r.get("witness") == "disjoint" for r in observed):
        for index in missing:
            entries[index]["witness"] = "disjoint"
    return entries


def collect(root, runs):
    assert __debug__
    data = {
        "hardware": read(root / "hardware.json"),
        "colors": {
            route: read(root / route / "colors.json")
            for route in ("color-gpu", "color-software")
        },
        "hosted": [e for run in runs for e in notices(root, run)],
    }
    assert {(e["client"], e["system"]) for e in data["hosted"]} == {
        (name, os) for name in NAMES for os in ("Windows", "Darwin")
    }
    for route, prefix in [("gpu", "m"), ("software", "n")]:
        series = data[route] = []
        for n in range(1, 4):
            folder = root / f"{prefix}{n}"
            record = read(folder / "results.json")
            record["renderer"] = next(
                line.split(": ", 1)[1]
                for line in (folder / "gl.txt").read_text().splitlines()
                if "OpenGL renderer string:" in line
            )
            assert ("llvmpipe" in record["renderer"]) == (route == "software")
            assert set(record["rows"]) == set(NAMES)
            for row in record["rows"].values():
                assert (
                    row["phase"] == "complete"
                    and row["map_delta"] > 5
                    and row["rain_px"] > 10
                    and row["trail_px"] > 4
                )
                assert len(row["guest_ms"]) == 11 and all(
                    len(row["samples"][kind]["ms"]) == 40
                    for kind in ("ambient", "drag", "park")
                )
            series.append(record)
        for index in range(3):
            assert {list(sample["rows"])[index] for sample in series} == set(NAMES)
    for name in NAMES:
        images = HERE / "images"
        images.mkdir(exist_ok=True)
        for route, outcome in data["colors"].items():
            for state in ("alternate", "restored"):
                assert outcome[name][state]["worst"] <= 4
                if route == "color-gpu":
                    shutil.copyfile(
                        root / route / name / (state + ".webp"),
                        images / f"{name}-{state}.webp",
                    )
        for stage in [
            "workspace",
            "left",
            "right",
            *(f"park-{i}" for i in range(1, 11)),
            "return",
        ]:
            image = root / "m1" / name / (stage + ".webp")
            with Image.open(image) as pic:
                assert pic.size == (1344, 900) and pic.format == "WEBP"
            shutil.copyfile(image, images / f"{name}-{stage}.webp")
    (HERE / "results.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("runs", type=int, nargs="+")
    args = p.parse_args()
    collect(args.root, args.runs)
