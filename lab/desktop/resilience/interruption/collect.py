"""Export only structured measurements, verified adapter fingerprints and two crops."""

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path


def fingerprint(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_text())


def load(folder):
    seat = read(folder / "results.json")
    seat["renderer"] = next(
        line.split(": ", 1)[1]
        for line in (folder / "gl.txt").read_text().splitlines()
        if line.startswith("OpenGL renderer string:")
    )
    for row in seat["runs"]:
        if "/" in row.get("reason", ""):
            raise ValueError("review private diagnostic before exporting")
        if any(
            "jobs" in row.get(k, {})
            for k in ("pending", "returned", "decision", "resumed")
        ):
            raise ValueError("do not publish process identities")
    return seat


def collect(args):
    data = {}
    for group in ("primary", "control"):
        data[group] = [
            load(args.root / f"{group}-{cut}") for cut in ("before", "after")
        ]
    data["pilots"] = [load(folder) for folder in args.pilots]
    data["diagnostics"] = [load(folder) for folder in args.diagnostics]
    before, after = [s["runs"] for s in data["primary"]]
    names = list(dict.fromkeys(r["name"] for r in before))
    if len(names) != 15 or list(dict.fromkeys(r["name"] for r in after)) != names[::-1]:
        raise ValueError("expected all presenters in opposite order")
    expected = Counter(
        (n, c, f) for n in names for c in ("before", "after") for f in ("hold", "pump")
    )
    if (
        Counter(
            (r["name"], r["cut"], r["flow"]) for arm in (before, after) for r in arm
        )
        != expected
    ):
        raise ValueError("incomplete matrix")
    fingerprints = data["sha256"] = {"owner": fingerprint(args.build / "owner")}
    packages = args.build / "release"
    for name in names:
        manifest = read(packages / f"{name}.json")
        if manifest["profile"] != "release":
            raise ValueError("release profile required")
        actual = {
            path: fingerprint(packages / name / path) for path in manifest["digests"]
        }
        if manifest["digests"] != actual:
            raise ValueError("changed package: " + name)
        fingerprints[name] = actual
    args.out.mkdir()
    for stage in ("returned", "decision"):
        source = args.root / "primary-after/slint-pump-primary" / (stage + ".webp")
        shutil.copyfile(source, args.out / source.name)
    (args.out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "root", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--pilots", nargs="+", type=Path, default=[])
    parser.add_argument("--diagnostics", nargs="+", type=Path, default=[])
    collect(parser.parse_args())
