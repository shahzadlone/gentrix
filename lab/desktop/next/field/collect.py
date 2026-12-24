"""Collect completed GPUI runs in a new directory. Inspect speech and crops before publication."""

import json
import shutil
import sys
from pathlib import Path

from PIL import Image

scratch, output = map(Path, sys.argv[1:])


def trial(name):
    return json.loads((scratch / name / "results.json").read_text())


display = trial("display")
(journey,) = display["trials"]
assert journey["client"] == "gpui" and len(journey["stages"]) == 5
assert journey["ready"] == ["review", "work"]
access = {}
for name in ("access", "access2", "access3", "review-first"):
    (session,) = trial(name)
    assert session["client"] == "gpui" and session["dispatches"]
    access[name] = session
browser = trial("browser")
assert [t["trial"] for t in browser["trials"]] == ["gpui-stock", "gpui-extension"]
release = json.loads((scratch / "gpui-release.json").read_text())
assert list(release["routes"]) == ["gpui"]
assert release["wrong_owner_signature_rejected"]
for key in ("qt_packages", "qt_chromium_and_security_patch", "electron"):
    del release[key]
records = {"display": display, "access": access, "browser": browser, "release": release}
text = json.dumps(records, ensure_ascii=False, indent=2)
assert not any(token in text for token in ("/tmp/", "/home/", "/run/", ":1.", "unix:path=", "127.0.0.1:"))
output.mkdir()
(output / "results.json").write_text(text + "\n")
for path in ["display/gpui-1.webp", "display/gpui-detail.webp", "browser/gpui-extension-console.webp"]:
    shutil.copy(scratch / path, output)

# Capture the field and the actual Fcitx popup, even when it stayed below the Codex draft.
crops = [
    ("Work", 240, 380, 145),
    ("Review", 240, 780, 100),
    ("Agent", 240, 780, 100),
    ("AgentSelected", 240, 767, 57),
    ("Vim", 240, 780, 100),
    ("VimSelected", 409, 604, 55),
]
sheet = Image.new("RGB", (470, sum(h + 8 for _, _, _, h in crops) - 8), "#202b2b")
top = 0
for label, x, y, height in crops:
    with Image.open(scratch / "access" / f"gpui{label}.png") as image:
        sheet.paste(image.crop((x, y, x + 470, y + height)), (0, top))
    top += height + 8
sheet.save(output / "pinyin.webp", lossless=True)
