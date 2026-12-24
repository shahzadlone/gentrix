"""Combine reviewed private fixture observations. Never publish raw client or Orca logs."""

import json
import re
import sys
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from statistics import median

from PIL import Image, ImageDraw, ImageFont

root, out = map(Path, sys.argv[1:])
out.mkdir()


def read(name):
    return json.loads((root / name / "run/results.json").read_text())


def name_for(label):
    return {"variant": "lines", "variant-raster": "lines-raster"}.get(label, label)


pressure = defaultdict(list)
probe = {}
for folder in ["load", "gpui-load", "fixed-load", "probe", "aligned-gpui", "fixed-probe"]:
    batch = read(folder)
    assert batch["seconds"] == 8
    for row in batch["runs"]:
        build = name_for(row.pop("build"))
        if folder.startswith("fixed-"):
            build = build.replace("lines", "gated")
        if "moves" in row:
            assert len(row["moves"]) == 4
            probe[build] = row
        else:
            assert len(row["samples"]) == 8 and len(row["keys_ms"]) == 16
            assert len(row["recover_ms"]) == 4 and min(row["history"]) >= 4780
            pressure[build].append(row)

summary = {}
for name, runs in pressure.items():
    assert len(runs) == 2
    samples = [s for r in runs for s in r["samples"]]
    pixels = sorted(p for r in runs for _, p in r["keys_ms"])
    summary[name] = {
        "cpu_pct": round(median(s["client_cpu"] for s in samples), 1),
        "cpu_by_run": [round(median(s["client_cpu"] for s in r["samples"]), 1) for r in runs],
        "pss_mib": round(median(s["pss"] for s in samples), 1),
        "parked_pct": round(median(r["parked"]["cpu"] for r in runs), 1),
        "key_pixels_p50_ms": pixels[15],
        "key_pixels_p95_ms": pixels[ceil(0.95 * len(pixels)) - 1],
        "recover_ms": round(median(t for r in runs for t in r["recover_ms"]), 1),
        "live_after_stop": sum(r["live_after_stop"] for r in runs),
    }
    print(name, summary[name])

readers = {}
for name, folder in [
    ("stock", "stock"),
    ("lines-raster", "variant-raster"),
    ("gpui", "gpui"),
    ("gpui-trace", "gpui-trace"),
    ("gated-raster", "final-reader"),
]:
    actions = read(folder)
    assert actions[-1]["action"] == "Draft settled"
    assert all(a.get("engine", "pinyin") == "pinyin" for a in actions)
    assert all(
        not re.search(r"/tmp/|/home/|gentrix-[A-Za-z0-9]{7,}|\b\d{5,}\b", word)
        for a in actions
        for word in a["speech"]
    )
    matches = total = 0
    for a in actions:
        view = a["terminal"]
        if not view:
            continue
        owner = a["vim" if view["name"] == "Shell terminal" else "agent"]
        total += 1
        matches += view["line"] == owner["line"] and view["caret"] - view["bounds"][0] == owner["column"]
    readers[name] = {"focused": total, "line_and_column": matches, "actions": actions}
    print(name, "line + column", matches, total)

trace = re.findall(
    r"^IME ([a-z_]+) (vim|draft|page|parked) (other|query|ma|hao|ni|马|好)$",
    (root / "gpui-trace/run/clients.log").read_text(),
    re.MULTILINE,
)
assert trace
callbacks = {"counts": Counter(row[0] for row in trace), "events": trace}
print(callbacks["counts"], [row for row in trace if row[2] not in {"other", "query"}])
results = {
    "readers": readers,
    "gpui_callbacks": callbacks,
    "seconds": 8,
    "pressure": pressure,
    "summary": summary,
    "split": probe,
}
(out / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")

# Native, lossless crops. Cut above any account or environment information.
sheet = Image.new("RGB", (1424, 376), "#15211e")
draw = ImageDraw.Draw(sheet)
font = ImageFont.truetype("DejaVuSans.ttf", 19)
for i, (folder, label) in enumerate([("final-reader", "Qt Quick · raster"), ("gpui", "GPUI + CEF")]):
    x = 8 + 708 * i
    draw.text((x + 12, 8), label, font=font, fill="#def7e8")
    for action, top, bottom, y in [("Draft composing", 770, 884, 40), ("Vim composing", 678, 884, 162)]:
        with Image.open(root / folder / "run" / (action + ".webp")) as image:
            sheet.paste(image.crop((246, top, 946, bottom)), (x, y))
sheet.save(out / "handoff.webp", lossless=True)
