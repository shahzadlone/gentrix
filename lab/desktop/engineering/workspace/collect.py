"""Keep measured values and selected synthetic scenes only, never a private session tree."""

import argparse
import json
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
NAMES = {
    x["id"]
    for x in json.loads((HERE.parents[1] / "wide/platforms.json").read_text())[:15]
} | {"quick"}


def read(folder):
    return json.loads((folder / "results.json").read_text())


def checked(folder):
    arms = read(folder)
    assert arms.keys() == NAMES, folder
    for name, row in arms.items():
        if row["phase"] != "complete":
            raise ValueError((folder, name, row["phase"]))
    return arms


def validate(name, a, b, c, d):
    assert len(a["frames"]) == 136 and len(a["checks"]) == 63
    assert a["progress"][-1] == 100 and a["progress"] == sorted(a["progress"])
    assert all(0 <= error <= 1.5 for _, error in a["checks"])
    assert len(b["open_ms"]) == 2 and b["return_ms"] > 0
    assert c["restored"] and c["phase"] == "complete" and len(c["cuts"]) == 96
    assert all(error <= 1 and drift <= 100 for _, error, drift in c["cuts"])
    trials = d["trials"]
    for mode in ("fifo", "latest"):
        for rate in (60, 120):
            pair = [t for t in trials if (t["mode"], t["rate"]) == (mode, rate)]
            assert len(pair) == 2
            for t in pair:
                submitted = [i for i, *_ in t["submitted"]]
                seen = [i for i, _ in t["visible"]]
                assert (
                    seen[-1] == 59
                    and set(seen) <= set(submitted)
                    and t["final_mae"] < 1.5
                )
                assert submitted == sorted(set(submitted)) and len(t["keys"]) == 3
                if mode == "fifo":
                    assert len(submitted) == 60
                if seen != sorted(set(seen)):
                    raise ValueError(("nonmonotonic presentation", name, seen))


def collect(root, out):
    bundle = {}
    for route, id in [("gpu", "A"), ("xvfb", "B")]:
        runs = checked(root / ("full" + id))
        sessions = checked(root / ("open" + id))
        projections = read(root / ("history" + id))
        race = checked(root / ("frequency" + id))
        assert (
            len(projections["index"]) == 96 and projections["clients"].keys() == NAMES
        )
        if "cuts" in bundle:
            assert bundle["cuts"] == projections["index"]
        bundle["cuts"] = projections["index"]
        bundle[route] = {}
        for name, scene in runs.items():
            client = projections["clients"][name]
            attach = sessions[name]
            pressure = race[name]
            validate(name, scene, attach, client, pressure)
            bundle[route][name] = dict(
                stage=scene, attach=attach, history=client, pace=pressure
            )
    legs = {
        route: read(root / ("relay" + tag))
        for route, tag in (("gpu", "A"), ("xvfb", "B"))
    }
    for rows in legs.values():
        assert len(rows) == len(NAMES) ** 2 + 1
        assert {(row["from"], row["to"]) for row in rows[1:]} == {
            (a, b) for a in NAMES for b in NAMES
        }
    pictures = root / "fullA/pictures"
    chosen = [
        "source",
        "inbox",
        "resize",
        "snap",
        "swap",
        "park",
        "recover",
        "iris-theme",
        "lotus-theme",
        "focus",
        "gather",
        "files",
        "changes",
        "map",
        "copy",
        "verified",
        "review",
        "draft",
        "roam",
        "profiles",
    ]
    chosen.extend(f"{phase}-{i}" for phase in ["park", "recover"] for i in range(1, 10))
    (out / "images").mkdir(parents=True, exist_ok=True)
    for label in [*chosen, "editor", "layout"]:
        origin = root / "historyA" if label in ("editor", "layout") else pictures
        with Image.open(origin / (label + ".png")) as png:
            assert png.size == (1344, 900)
            png.save(out / "images" / (label + ".webp"), lossless=True, method=4)
    (out / "relay.json").write_text(
        json.dumps(legs, separators=(",", ":"), allow_nan=False) + "\n"
    )
    (out / "results.json").write_text(
        json.dumps(bundle, separators=(",", ":"), allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("private", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    collect(args.private, args.out)
