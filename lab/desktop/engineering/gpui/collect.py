"""Collect public evidence only; no logs, live session directories or absolute paths."""

from hashlib import sha256
import json
from pathlib import Path
import sys
import tomllib

from PIL import Image

HERE = Path(__file__).resolve().parent
ARMS = (
    "stock",
    "upstream",
    "vendor",
    "adapter",
    "localpatch",
    "egui",
    "qt",
    "cadence",
    "guard",
)
LIVE = ("stock", "upstream", "vendor", "egui", "qt")


def load(folder, name):
    return json.loads((folder / "results.json").read_text())[name]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def collect(work, first, extra, wl, followup):
    if not __debug__:
        raise RuntimeError("run with assertions enabled")
    result = {}
    for arm in ARMS:
        tuned = arm in ("guard", "cadence")
        app = {"egui": "egui", "guard": "egui", "qt": "qt"}.get(arm, "gpui")
        folder = "followup" if tuned else "refs" if app != "gpui" else arm
        client = work / folder / "release" / app
        traces = result[arm] = {"binary": digest(client / "run")}
        if app != "qt":
            traces["lock"] = digest(client / "Cargo.lock")
            traces["main"] = digest(client / "src/main.rs")
        for name in (
            "forward",
            "reverse",
            "software",
            "pointer",
            "assist",
            "order",
            "keyboard",
        ):
            row = traces[name] = load(
                followup / name if tuned else first / f"{folder}-{name}", app
            )
            if name == "order":
                assert len(row) == 26 and [r["case"] for r in row[:12]] == [
                    r["case"] for r in reversed(row[12:24])
                ]
                assert all(r["case"] == "takeover" for r in row[24:])
            elif name != "keyboard":
                assert row["phase"] == "complete", (arm, name, row["phase"])
        if arm == "cadence":
            traces["presenter"] = digest(client / "desk")
            traces["pace"] = load(followup / "pace", app)
            assert traces["pace"]["phase"] == "complete"
        if not tuned and arm != "localpatch":
            for clock in ("60000", "144000"):
                source = extra / f"{folder}-{clock}"
                record = traces[clock] = load(source, app)
                record["mode"] = json.loads((source / "mode.json").read_text())
                assert record["phase"] == "complete"
        if arm in LIVE:
            traces["presenter"] = digest(client / "desk")
            traces["live"] = load(first / f"{folder}-live", app)
            traces["stage"] = load(extra / f"{folder}-stage", app)
            traces["pace"] = load(extra / f"{folder}-pace", app)
            traces["wayland"] = load(wl / ("wayland" if app != "gpui" else arm), app)
            for mode in ("live", "stage", "pace"):
                assert traces[mode]["phase"] == "complete", (
                    arm,
                    mode,
                    traces[mode]["phase"],
                )
            assert len(traces["pace"]["trials"]) == 8
            assert len(traces["wayland"]["states"]) == 6

    # Compare the actual resolved dependency sets, not just the declared top-level version.
    def packages(which):
        records = tomllib.loads((work / which / "release/gpui/Cargo.lock").read_text())[
            "package"
        ]
        return {(p["name"], p["version"], p.get("source", "path")) for p in records}

    a, b = packages("upstream"), packages("vendor")
    assert result["upstream"]["main"] == result["vendor"]["main"]
    assert result["stock"]["main"] == result["localpatch"]["main"]
    result["dependencies"] = {
        "upstream_only": sorted(a - b),
        "vendor_only": sorted(b - a),
    }
    images = HERE / "images"
    images.mkdir(exist_ok=True)
    for label in (
        "source",
        "swap",
        "inbox",
        "resize",
        "snap",
        "iris-theme",
        "lotus-theme",
        "focus",
        "gather",
        "files",
        "changes",
        "map",
        "copy",
        "verified",
        "draft",
        "roam",
        "profiles",
        *(
            p + suffix
            for p in ("park", "recover")
            for suffix in ["", *(f"-{i}" for i in range(1, 10))]
        ),
    ):
        with Image.open(extra / "vendor-stage/pictures" / f"{label}.png") as picture:
            picture.save(images / f"{label}.webp", lossless=True, method=5)
    for arm in ("adapter", "egui", "qt"):
        app = "gpui" if arm == "adapter" else arm
        folder = arm if arm == "adapter" else "refs"
        with Image.open(first / f"{folder}-forward" / app / "wide.webp") as picture:
            picture.save(images / f"{app}.webp", lossless=True, method=5)
    (HERE / "results.json").write_text(
        json.dumps(result, allow_nan=False, separators=(",", ":")) + "\n"
    )


if __name__ == "__main__":
    collect(*map(Path, sys.argv[1:]))
