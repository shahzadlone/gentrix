"""Summarize the private compositor runs, never copying profiles or debug logs."""

import json
import re
import sys
from pathlib import Path

from PIL import Image

root, dest = map(Path, sys.argv[1:])
dest.mkdir(exist_ok=True)
clients = {"electron", "gpui", "gtk", "qt", "rune"}
paths = {
    "common": clients,
    "baseline": clients,
    "gtkdpi": {"gtk"},
    "xft": {"gtk"},
    "fixed": {"gpui", "rune"},
    "trace": {"gpui", "rune"},
    "switched": {"gpui", "rune"},
}
results = {}
for key, names in paths.items():
    folder = root / key
    series = json.loads((folder / "results.json").read_text())
    assert {t["client"] for t in series["trials"]} == names
    for t in series["trials"]:
        name = t["client"]
        stages = t["stages"]
        assert t["ready"] == ["review", "work"]
        assert [s["scale"] for s in stages] == [1, 1.25, 1, 2, 1, 1.5, 1]
        assert all(s["capture"] == s["mode"] for s in stages)
        if key in ("trace", "switched", "fixed"):
            log = (folder / f"{name}.log").read_text()
            t["screen_callback"] = sorted(
                set(re.findall(r"^SCREEN work ([0-9.]+)$", log, re.MULTILINE))
            )
            t["override"] = sorted(
                set(
                    re.findall(
                        r"Overriding scale for screen .*? from ([0-9.]+) with windows scale ([0-9.]+)",
                        log,
                    )
                )
            )
            t["paint"] = [
                list(map(int, p))
                for p in re.findall(
                    r"^PAINT_STATS work (\d+) (\d+) (\d+)$", log, re.MULTILINE
                )
            ]
    results[key] = series

# Each row is the same native pixel region, not a reconstructed page.
for name, variant in [("gpui", "switched"), ("rune", "switched"), ("gtk", "xft")]:
    sheet = Image.new("RGB", (800, 412), "#254837")
    for i, key in enumerate(("common", variant)):
        with Image.open(root / key / f"{name}-detail.webp") as im:
            sheet.paste(im.crop((0, 0, 800, 204)), (0, i * 208))
    sheet.save(dest / f"{name}.webp", lossless=True)
with Image.open(root / "common" / "qt-3.webp") as shot:
    shot.save(dest / "qt.webp", lossless=True)
text = json.dumps(results, indent=2)
assert not any(v in text for v in ("/tmp/", "/home/", "127.0.0.1", "unix:path="))
(dest / "results.json").write_text(text + "\n")
