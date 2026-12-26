"""Collect private display output. Publish only numeric receipts and the lab's fixture pixels."""

import json
from pathlib import Path
from shutil import copyfile
import sys

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
LAB = HERE.parent


def load(directory):
    return json.loads((directory / "results.json").read_text())


def previous(roster):
    seats = json.loads((LAB / "native/fit.json").read_text())["seats"]
    displays = load(LAB / "displays")
    endurance = load(LAB / "endurance")["isolated"]
    workspace = load(LAB / "workspace")["gpu"]
    result = {}
    for name in roster:
        path = "enabled" if name in displays["enabled"] else "native"
        frames = [
            f["matched"]
            for s in displays[path][name]["states"]
            for f in s.get("frames", [])
        ]
        traces = workspace[name]["pace"]["trials"]
        result[name] = {
            "fit": {k: v[name]["receipt"]["stage"] for k, v in seats.items()},
            "wayland": path if len(frames) == 6 and all(frames) else None,
            "endurance": endurance[name]["end"],
            "visible": sum(
                len(t["visible"])
                for t in traces
                if t["rate"] == 60 and t["mode"] == "latest"
            ),
        }
    return result


def collect(root):
    if not __debug__:
        raise RuntimeError("validation requires assertions")
    cohort = root / "native"
    receipts = {
        k: load(cohort / k)
        for k in (
            "forward",
            "reverse",
            "keys",
            "opposite",
            "held",
            "heldReverse",
            "software",
            "actions",
            "cpuRune",
        )
    }
    names = list(receipts["forward"])
    assert len(names) == 16
    if (cohort / "windows/results.json").is_file():
        receipts["windows"] = load(cohort / "windows")
    else:
        log = (cohort / "windows.log").read_text()
        ready = [r.split()[1] for r in log.splitlines() if r.startswith("ready ")]
        assert (
            "TimeoutError: unique window address" in log
            and ready == names[: len(ready)]
        )
        receipts["setup_timeout"] = {"ready": ready, "next": names[len(ready)]}
    for k in (
        "traversal",
        "interrupt",
        "alt-interrupt",
        "keys-interrupt",
        "keys-traversal",
        "alt-traversal",
        "alt-tree",
        "swing-atk",
        "alt-repaint",
        "alt-variants",
        "alt-iced",
        "alt-iced-reverse",
        "alt-keys",
        "swing-flush",
        "swing-sync",
        "swing-keys",
        "swing-reverse",
    ):
        receipts[k] = load(root / k)
    for k in (
        "vizia-traversal",
        "dioxus-traversal",
        "vizia-interrupt",
        "dioxus-interrupt",
        "swing-interrupt",
        "profile-crowd",
        "profile-opposite",
        "assist-first",
        "profile-assist",
        "alt-software",
    ):
        if (root / k / "results.json").exists():
            receipts[k] = load(root / k)
    for k in (
        "forward",
        "reverse",
        "keys",
        "opposite",
        "held",
        "heldReverse",
        "software",
        "actions",
        "traversal",
        "interrupt",
    ):
        assert set(receipts[k]) == set(names), k
    for route in (
        "forward",
        "reverse",
        "software",
        "alt-repaint",
        "alt-variants",
        "alt-iced",
        "alt-iced-reverse",
        "swing-sync",
        "swing-reverse",
        "swing-flush",
    ):
        for name, row in receipts[route].items():
            if row["phase"] == "complete":
                assert len(row["keys"]) == 24 and len(row["bursts"]) == 6
            for b in row.get("bursts", []):
                indexes = [x[0] for x in b["seen"]]
                assert (
                    indexes == sorted(set(indexes))
                    and indexes[-1] == len(b["sent"]) == 15
                )
                assert all(t >= b["sent"][n - 1] for n, t in b["seen"])
    for name in names:
        assert [p[0] for p in receipts["keys"][name]["pulses"]].count(20) == 64
        assert len(receipts["keys"][name]["pulses"]) == 128
        for run in ("held", "heldReverse", "opposite"):
            assert len(receipts[run][name]["visits"]) == 16
    receipts["prior"] = previous(names)
    # A shared bitmap is used only when the two real captures are pixel identical.
    images = HERE / "images"
    images.mkdir(exist_ok=True)
    paths = receipts["images"] = {}
    for name in names:
        source = cohort / "forward" / name
        paths[name] = {}
        for state in ("start", "inbox", "wide", "park", "return"):
            item = source / (state + ".webp")
            with Image.open(item) as image:
                assert image.size == (1000, 640)
                if state == "return":
                    with Image.open(source / "wide.webp") as wide:
                        if not ImageChops.difference(wide, image).getbbox():
                            paths[name][state] = paths[name]["wide"]
                            continue
            dest = f"{name}-{state}.webp"
            paths[name][state] = dest
            copyfile(item, images / dest)
    payload = json.dumps(receipts, allow_nan=False, separators=(",", ":"))
    assert not any(
        s in payload for s in ("/home/", "/run/media/", "/tmp/", "/private/", "/Users/")
    )
    (HERE / "results.json").write_text(payload + "\n")


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
