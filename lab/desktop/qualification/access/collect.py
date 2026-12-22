"""Combine fresh sessions locally. Inspect speech and cropped images before sharing."""

import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sessions, out = map(Path, sys.argv[1:])
out.mkdir()
clients = {"qt": "Qt Quick + WebEngine", "electron": "Electron", "rune": "Rune + CEF"}
records = []
for client in clients:
    (record,) = json.loads((sessions / client / "results.json").read_text())
    assert record["client"] == client
    if client == "electron":
        # Save only the fixture entry, character offset and inserted text;
        # never include AT-SPI object addresses or application metadata.
        record["entry_insertions"] = re.findall(
            r"Queueing object:text-changed:insert for \[entry: '(Codex input|Shell input)'"
            r".*?\((\d+), \d+, ([a-z\u4e00-\u9fff]+)\)$",
            (sessions / client / "reader.log").read_text(),
            re.MULTILINE,
        )
    records.append(record)
(out / "results.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n")

# A common crop per row, always original pixels. No home, command history or logs.
rows = [
    ("Work", 240, 380, 145),
    ("Agent", 240, 767, 84),
    ("AgentSelected", 240, 767, 57),
    ("Vim", 409, 604, 79),
    ("VimSelected", 409, 604, 55),
]
width, gap = 470, 8
sheet = Image.new("RGB", ((width + gap) * 3 + gap, 46 + sum(h + gap for _, _, _, h in rows)), "#202b2b")
draw = ImageDraw.Draw(sheet)
font = ImageFont.truetype("DejaVuSans.ttf", 20)
for i, (client, title) in enumerate(clients.items()):
    left = gap + (width + gap) * i
    draw.text((left + 12, 9), title, "#f1ffff", font=font)
    top = 46
    for stage, x, y, height in rows:
        with Image.open(sessions / client / (client + stage + ".png")) as frame:
            sheet.paste(frame.crop((x, y, x + width, y + height)), (left, top))
        top += height + gap
sheet.save(out / "pinyin.webp", lossless=True)
with Image.open(sessions / "electron/electronAfterZ.png") as frame:
    frame.crop((240, 554, 1030, 728)).save(out / "handoff.webp", lossless=True)
