"""Keep only controlled fixture values. Publish no live IDs or reader logs."""

import json
import sys
from pathlib import Path

root, output = map(Path, sys.argv[1:])


def load(folder):
    return json.loads((root / folder / "results.json").read_text())


results = {}
for route in ("edges", "bare"):
    rows = results[route] = {}
    for candidate in (
        "electron",
        "gpui",
        "gtk",
        "qt",
        "rune",
        "electron-adapted",
        "qt-adapted",
    ):
        name, _, control = candidate.partition("-")
        run = load(f"{route}-{control or 'stock'}/{name}")
        assert bool(run["dispatches"]) == (route == "edges")
        observations = rows[candidate] = []
        for k, v in run["steps"].items():
            if "extra_ms" not in v:
                continue
            target = k.split()[1]
            observations.append(
                {
                    "target": target,
                    "expected": "u" if target == "vim" else "g",
                    "extra_ms": v["extra_ms"],
                    "first": v["sent"],
                    "second": run["steps"][k + " settled"]["sent"],
                }
            )
        assert len(observations) == 12

history = results["history"] = {}
for variant in ("stock", "variant", "variant-raster", "tabs-variant", "tabs-variant-raster"):
    actions = load(f"again-{variant}/run")
    assert actions[-1]["action"] == "Draft settled"
    assert all(a.get("engine", "pinyin") == "pinyin" for a in actions)
    matches = total = 0
    for a in actions:
        if focus := a["terminal"]:
            owner = a["vim" if focus["name"] == "Shell terminal" else "agent"]
            total += 1
            matches += (
                focus["line"] == owner["line"]
                and focus["caret"] - focus["bounds"][0] == owner["column"]
            )
    history[variant] = {
        "focused": total,
        "line_and_column": matches,
        "end": [
            {k: a[k] for k in ("action", "vim", "agent", "speech")}
            for a in actions[-5:]
        ],
    }

steps = load("edges-tabs/qt")["steps"]
results["tab_focus"] = {k: v["sent"] for k, v in steps.items() if k[0].isdigit()}
assert len(results["tab_focus"]) == 24
for key, sent in results["tab_focus"].items():
    assert sent == ([["agent", "g"]] if "agent" in key else [["vim", "u"]])

run = load("reversed")
assert run["backend"] == "gpu" and list(run["clients"]) == [
    "rune",
    "qt",
    "gtk",
    "gpui",
    "electron",
]
for record in run["clients"].values():
    assert len(record["epochs"]) == 3 and not record["live_after_stop"]
    for e in record["epochs"]:
        assert len(e["park_recover_ms"]) == len(e["active"]["keys"]) == 8
        assert all(k["streaming"] for k in e["active"]["keys"])
results["reverse"] = run
text = json.dumps(results, indent=2, ensure_ascii=False)
assert not any(
    item in text for item in ("/tmp/", "/home/", "/run/", "127.0.0.1", "unix:path=")
)
output.write_text(text + "\n")
