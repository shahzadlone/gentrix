"""Collect results only after checking all terminal, input and surface invariants."""

import argparse
import json
from collections import Counter
from pathlib import Path
from shutil import copyfile

from package import CLIENTS, digests
from PIL import Image

ROOT = Path(__file__).resolve().parent


def load(path):
    return json.loads(path.read_text())


def monitor(path):
    events = [json.loads(line) for line in path.read_text().splitlines()]
    start = events[0]
    assert start["event"] == "start" and set(start["clients"]) == set(CLIENTS)
    counts = Counter(e["event"] for e in events)
    samples = [e for e in events if e["event"] == "sample"]
    clients = Counter(e["client"] for e in samples)
    assert set(clients) == set(CLIENTS)
    return {
        "requested": start["requested_seconds"],
        "interval": start["interval"],
        "utc": start["utc"],
        "seconds": events[-1]["seconds"],
        "events": counts,
        "per_client": clients,
    }


def collect(root, mode):
    result = {}
    if mode == "gpu":
        gl = (root / "gl.txt").read_text()
        assert "Accelerated: yes" in gl
    for name in CLIENTS:
        row = load(root / name / "record.json")
        assert (row["client"], row["mode"]) == (name, mode)
        assert row["jobs_preserved"] and row["agents"] == 4
        assert row["history"] > 99000 and len(row["seek_ms"]) == 24
        assert row["draft_lengths"] == [11, 5]
        assert len(row["guest_keys"]) == len(row["native_keys"]) == 5
        for key, n in [("native_drag", 96), ("native_control", 8), ("guest_drag", 8)]:
            assert row[key]["steps"] == len(row[key]["ms"]) == n
            assert min(row[key]["ms"]) > 0
        assert (
            len(row["native_drag"]["drained"]) == 2
            and min(row["native_drag"]["drained"]) > 0
        )
        for stage in ("initial", "resize", "roam", "recovered", "rebind"):
            errors = row[f"{stage}_error"]
            assert len(errors) == 2 and max(errors) < 2
        assert row["guest_bytes"] >= 1120 * 448 * 4 and row["native_bytes"] < 65536
        for key in ("host", "guest_host", "renderers", "three_pages", "after"):
            assert row[key]["unreadable"] == 0 and row[key]["pss_mib"] > 0
        result[name] = row
    return result


def main(args):
    ports = load(ROOT / "ports/results.json")
    assert set(ports["clients"]) == set(CLIENTS) and len(CLIENTS) == 15
    for host in ports["clients"].values():
        assert set(host["targets"]) == {"linux", "macos", "windows"}
        assert all(p["resolved"] for p in host["targets"].values())
    sdk = load(ROOT / "sdk/results.json")
    assert len(sdk["pi"]["checks"]) == 9 and len(sdk["gents"]["checks"]) == 8
    packages = {c: load(args.packed / f"{c}.json") for c in CLIENTS}
    for c, package in packages.items():
        assert package["profile"] == "release" and package["digests"] == digests(
            args.packed / c
        )
    evidence = {
        "gpu": collect(args.gpu, "gpu"),
        "xvfb": collect(args.xvfb, "xvfb"),
        "packages": packages,
        "resident": monitor(args.samples) if args.samples else None,
    }
    for name in CLIENTS:
        for view in ("structured", "embedded", "roam"):
            src = args.gpu / name / f"{view}.webp"
            with Image.open(src) as im:
                assert im.size == (1344, 900) and im.getbbox()
                assert im.format == "WEBP"
                im.verify()
            copyfile(src, ROOT / f"{name}-{view}.webp")
    (ROOT / "results.json").write_text(json.dumps(evidence, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("packed", "gpu", "xvfb"):
        parser.add_argument(name, type=Path)
    parser.add_argument(
        "--samples", type=Path, help="Separate wide monitor snapshot, not a matrix soak"
    )
    main(parser.parse_args())
