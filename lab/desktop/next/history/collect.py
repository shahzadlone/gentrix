"""Collect only complete GPUI study outputs into a new review directory, never over old results."""

import json
import shutil
import sys
from pathlib import Path

from PIL import Image

root, out = map(Path, sys.argv[1:])
if not __debug__:
    raise SystemExit("The evidence checks require assertions enabled")


def read(name):
    return json.loads((root / name).read_text())


def launches(backend):
    trials = []
    for i in range(1, 5):
        pair = read(f"launch-{backend}/{i}-gpui/results.json")
        first, second = pair
        assert (
            not first["restart"] and first["profiles"] and first["overlay_and_action"] and first["drafts"]
        )
        assert len(first["echo_ms"]) == 12
        assert (
            second["restart"]
            and second["profiles"]
            and second["survived_sidecar_loss"]
            and second["same_shell"]
        )
        trials.append(pair)
    return trials


def motion(backend, client="gpui"):
    trials = []
    for i in range(1, 4):
        run = read(f"motion-{backend}/{i}-{client}/trace.json")
        assert run["client"] == client and run["final_clicks"]
        assert len(run["steps_ms"]) == len(run["sweeps"]) == 3
        assert all(len(s["issued"]) == 24 and s["samples"] for s in run["sweeps"])
        cap = run["capabilities"]
        assert cap["renderer_exit"] and cap["isolated_sibling"] and not cap["old_work_header_visible"]
        assert cap["same_page"] and cap["keyboard"] and cap["login"] and cap["devtools"]
        if backend == "gpu":
            assert run["drm_clients"] and run["drm_gfx_ms"] > 0
        paint = "dma-buf" if client == "gpui-texture" else "bgra"
        assert all(f"PAINT {role} {paint}" in run["renderer"] for role in ["work", "review"])
        trials.append(run)
    return trials


inputs = read("input/results.json")
assert [row["requested"] for row in inputs] == [1, 1.25]
for row in inputs:
    assert row["client"] == "gpui"
    for stage in ["draft", "tab", "review"]:
        assert not row[stage]["unavailable"]

results = {
    "client": "gpui",
    "launch": {"xvfb": launches("x"), "wayland": launches("w")},
    "motion": {
        "xvfb": motion("x"),
        "wayland": motion("w"),
        "xwayland": motion("gpu"),
        "xwayland-texture": motion("gpu", "gpui-texture"),
    },
    "input": inputs,
    "browser": read("browser/results.json")["gpui"],
    "workspace": read("workspace/results.json")["gpui"],
}
text = json.dumps(results, ensure_ascii=False, separators=(",", ":"))
if any(token in text.lower() for token in ("/home/", "/tmp/", "/run/", "pid", "127.0.0.1", "http://")):
    raise ValueError("Review private identifiers before export")
out.mkdir()
(out / "results.json").write_text(text + "\n")
for src, name, height in [
    ("launch-x/1-gpui/overlay.png", "overlay", 480),
    ("motion-gpu/1-gpui-texture/renderer.png", "renderer", 480),
    ("browser/gpui-console.png", "console", 480),
    ("input/gpui-1.25.png", "input", 600),
]:
    with Image.open(root / src) as image:
        image.crop((0, 0, image.width, height)).save(out / (name + ".webp"), lossless=True, method=5)
shutil.copy(root / "workspace/inbox.webp", out / "inbox.webp")
