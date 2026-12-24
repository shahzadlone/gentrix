"""Publish only action observations and selected crops, never raw session logs."""

import json
import sys
from pathlib import Path

from PIL import Image

CLIENTS = ("electron", "gpui", "gtk", "qt", "rune")


def collect(root, out):
    out.mkdir(exist_ok=True)
    results = {}
    modes = ("forward", "reverse", "boundary")
    runs = {mode: CLIENTS for mode in modes}
    runs["parking"] = ("gpui",)
    for variant in ("listeners", "isolated", "owner"):
        # The initial property-handler treatment is archival, not a launch option.
        if variant != "owner" or (root / "owner-forward").exists():
            for mode in modes:
                runs[f"{variant}-{mode}"] = ("electron",)
            if variant != "owner":
                runs[f"{variant}-cursor"] = ("electron",)
    for name, clients in runs.items():
        results[name] = {}
        for client in clients:
            data = json.loads((root / name / client / "results.json").read_text())
            assert data["dispatches"] > 0
            for step in data["steps"].values():
                step["fields"] = sorted(set(step["fields"]))
                step["vim"] = step["vim"].removeprefix(
                    "# Ridgeline   /   route planner"
                )
                if step["agent"]:
                    step["agent"] = step["agent"].removeprefix("› ")
            results[name][client] = data
    if "owner-boundary" in results:
        results["owner-boundary"]["electron"]["separate_trace"] = {
            "columns": [
                "field",
                "event",
                "data",
                "key",
                "isComposing",
                "value",
                "composingClass",
            ],
            "rows": json.loads((root / "owner-trace.json").read_text()),
        }
    encoded = json.dumps(results, ensure_ascii=False, separators=(",", ":"))
    assert not any(
        token in encoded for token in ("/tmp/", "/home/", "/run/", "://", "@")
    )
    (out / "results.json").write_text(encoded + "\n")
    captures(root, out)


def captures(root, out):
    def strip(file, panels):
        images = []
        for run, client, name, region in panels:
            with Image.open(root / run / client / (name + ".webp")) as img:
                images.append(img.crop(region))
        width = max(i.width for i in images)
        height = sum(i.height for i in images) + 6 * (len(images) - 1)
        sheet = Image.new("RGB", (width, height), "#324042")
        y = 0
        for image in images:
            sheet.paste(image, (0, y))
            y += image.height + 6
        sheet.save(out / (file + ".webp"), lossless=True)

    strip(
        "crossover",
        [
            ("forward", "electron", "agent ma", (245, 766, 695, 847)),
            ("forward", "electron", "after commit", (245, 549, 695, 658)),
            ("reverse", "electron", "same pane", (245, 766, 695, 821)),
        ],
    )
    strip(
        "duplicate",
        [
            ("forward", "gtk", "work ma", (242, 380, 652, 488)),
            ("forward", "gtk", "to review", (242, 380, 652, 488)),
            ("forward", "gtk", "hidden resume", (242, 380, 652, 488)),
        ],
    )
    strip(
        "parked",
        [
            ("parking", "gpui", "restored park", (0, 780, 460, 877)),
            ("parking", "gpui", "restored key", (0, 780, 460, 877)),
            ("parking", "gpui", "restored off", (240, 549, 700, 660)),
        ],
    )


if __name__ == "__main__":
    collect(*map(Path, sys.argv[1:]))
