"""Publish only measured rows and allowlisted disposable-workspace readbacks."""

from collections import Counter
import json
from pathlib import Path
import sys
from PIL import Image

HERE = Path(__file__).resolve().parent
SCENES = [
    "source",
    "peek",
    "inbox",
    "review",
    "profiles",
    "resize",
    "snap",
    "moved",
    "turn",
    "undo",
    "restored",
    "lotus-return",
]


def load(path):
    return json.loads((path / "results.json").read_text())


def collect(native, journey, forward, backward):
    launches = load(journey)
    orders = [load(forward), load(backward)]
    keys = set(load(HERE / "access"))
    if (
        not __debug__
        or len(keys) != 16
        or any(
            set(x) != keys
            for x in (
                launches,
                *orders,
                load(HERE / "pressure")["runs"],
                load(HERE / "roam")["rows"],
            )
        )
    ):
        raise ValueError("incomplete coverage")
    assert list(orders[0]) == list(reversed(orders[1]))
    results = {}
    for name, run in launches.items():
        control = load(native / name)[name]
        assert len(control) == 26 and run["phase"] == "complete"
        assert len(run["checks"]) == 59 and len(run["equivalent"]) == 12
        assert len(run["crash_ms"]) == 2
        modes = ["full", "relay"]
        if name in ("gpui", "egui", "qt", "quick"):
            modes.extend(["direct", "patched"])
        for order in orders:
            assert Counter(b["mode"] for b in order[name]) == Counter(modes * 2)
            for block in order[name]:
                assert len(block["timings"]) == 24 and len(block["paired"]) == 12
                assert all(
                    t[2] <= 1.5
                    for t in [*block["timings"], *block["paired"], block["reset"]]
                )
        results[name] = dict(
            control=control, journey=run, regions=[order[name] for order in orders]
        )
    images = HERE / "images"
    images.mkdir(exist_ok=True)
    for name in SCENES:
        with Image.open(journey / "gpui" / "images" / (name + ".png")) as im:
            assert im.size == (1344, 900)
            im.convert("RGB").save(images / (name + ".webp"), lossless=True)
    (HERE / "results.json").write_text(
        json.dumps(results, separators=(",", ":")) + "\n"
    )


if __name__ == "__main__":
    collect(*map(Path, sys.argv[1:]))
