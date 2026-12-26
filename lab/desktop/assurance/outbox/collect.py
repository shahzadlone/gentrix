"""Join both private seats. Retain measured failures; exclude homes and TLS material."""

import argparse
import json
import sys
from pathlib import Path
from shutil import copyfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from matrix.package import CLIENTS, digests
from resilience.collect import write


def load(folder):
    return json.loads((folder / "results.json").read_text())


def collect(build, root, output):
    groups = [root / "group-a", root / "group-b"]
    seats = [load(group) for group in groups]
    primary = seats[0] | seats[1]
    if set(seats[0]) & set(seats[1]) or set(primary) != set(CLIENTS):
        raise ValueError("Expected a single run of each release")
    fingerprints = {}
    for name, row in primary.items():
        manifest = json.loads((build / "release" / (name + ".json")).read_text())
        actual = digests(build / "release" / name)
        if (
            name != row["client"]
            or manifest["profile"] != "release"
            or manifest["digests"] != actual
        ):
            raise ValueError(f"Unexpected release: {name}")
        fingerprints[name] = sorted(actual.values())
    renderers = {
        line.split(": ", 1)[1]
        for seat in groups
        for line in (seat / "gl.txt").read_text().splitlines()
        if line.startswith("OpenGL renderer string:")
    }
    if len(renderers) != 1:
        raise ValueError("Expected one software GL renderer")
    output.mkdir(exist_ok=True)
    write(
        output / "results.json",
        {
            "pilot": load(root / "pilot"),
            "primary": primary,
            "file_sha256": fingerprints,
            "renderer": renderers.pop(),
        },
    )
    qt = next(
        folder for folder, seat in zip(groups, seats, strict=True) if "qt" in seat
    )
    for stage in ("1-held", "6-unresolved"):
        file = "qt-" + stage + ".webp"
        copyfile(qt / file, output / file)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "root", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    collect(args.build, args.root, args.output)
