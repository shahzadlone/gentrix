"""Export measurements and selected desktop crops, never the local history or oracle."""

import argparse
import json
import shutil
import sys
from pathlib import Path

DESKTOP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(DESKTOP))
from matrix.package import CLIENTS, digests
from resilience.interruption.collect import fingerprint, read


def load(folder):
    result = read(folder / "results.json")
    result["renderer"] = next(
        line.split(": ", 1)[1]
        for line in (folder / "gl.txt").read_text().splitlines()
        if line.startswith("OpenGL renderer string:")
    )
    for row in result["runs"]:
        if "/" in row.get("reason", "") or any(
            "jobs" in row.get(k, {}) for k in ("review", "live")
        ):
            raise ValueError("review private diagnostic before export")
    return result


def collect(build, root, out):
    primary = [load(root / ("primary-" + mode)) for mode in ("complete", "wrap")]
    for seat, mode, names in zip(
        primary, ("complete", "wrap"), (CLIENTS, CLIENTS[::-1]), strict=True
    ):
        if [(r["mode"], r["name"], r["control"]) for r in seat["runs"]] != [
            (mode, name, "primary") for name in names
        ]:
            raise ValueError("incomplete matrix")
    controls = load(root / "controls")
    if [r["control"] for r in controls["runs"]] != ["hole", "overlap", "damage"]:
        raise ValueError("missing diagnostics")
    packages = build / "release"
    hashes = {"owner": fingerprint(build / "owner")}
    for name in CLIENTS:
        manifest = read(packages / f"{name}.json")
        actual = digests(packages / name)
        if manifest["profile"] != "release" or actual != manifest["digests"]:
            raise ValueError("changed release: " + name)
        hashes[name] = actual
    data = {
        "primary": primary,
        "controls": controls,
        "pilots": [load(folder) for folder in sorted(root.glob("pilot-*"))],
        "sha256": hashes,
    }
    out.mkdir()
    for stage, source in [
        ("complete", "primary-complete/slint-primary"),
        ("wrap", "primary-wrap/slint-primary"),
        ("hole", "controls/slint-hole"),
    ]:
        shutil.copyfile(root / source / "review.webp", out / f"{stage}.webp")
    (out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("build", "root", "out"):
        parser.add_argument(field, type=Path)
    collect(**vars(parser.parse_args()))
