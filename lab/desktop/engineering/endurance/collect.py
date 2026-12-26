"""Collect only finished timelines, including failed arms. Never retain process or terminal data."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAMES = {
    v["id"]
    for v in json.loads((ROOT.parents[1] / "wide/platforms.json").read_text())[:15]
}


def events(folder):
    return [
        json.loads(line) for line in (folder / "samples.jsonl").read_text().splitlines()
    ]


def wide(folder, seconds):
    items = events(folder)
    start = items[0]
    end = items[-1]
    assert set(start["clients"]) == NAMES and end["event"] == "finish"
    assert start.get("requested", start.get("requested_seconds")) == seconds
    assert end["seconds"] >= seconds and start["interval"] == 120
    for e in items:
        assert e["event"] in ("start", "attached", "sample", "failure", "finish") and e[
            "client"
        ] in NAMES | {"host"}
    result = {"seconds": end["seconds"], "epochs": end["epochs"], "arms": {}}
    lost = {e["client"] for e in items if e["event"] == "failure"}
    if "failed" in end:
        assert set(end["failed"]) == lost
    else:
        assert set(end["survivors"]) - lost == NAMES - lost
    for name in sorted(NAMES):
        failures = [
            {
                "seconds": e["seconds"],
                "phase": e.get("stage", e.get("phase")),
                "error": e.get("reason", e.get("error")),
            }
            for e in items
            if e["client"] == name and e["event"] == "failure"
        ]
        trials = [e for e in items if e["event"] == "sample" and e["client"] == name]
        assert [e["epoch"] for e in trials] == list(range(len(trials)))
        assert failures or len(trials) == end["epochs"]
        result["arms"][name] = {
            "failures": failures,
            "samples": [
                {k: v for k, v in e.items() if k not in ("client", "event")}
                for e in trials
            ],
        }
    return result


def isolated(folder):
    rows = {}
    for name in sorted(NAMES | {"quick"}):
        start, *samples, end = events(folder / name)
        assert start == dict(client=name, interval=180, requested=32400, event="start")
        assert end["event"] in ("finish", "failure")
        assert all(
            v["event"] == "sample" and v["max_mae"] <= 1.5 and v["epoch"] == i
            for i, v in enumerate(samples)
        )
        if end["event"] == "finish":
            assert (
                end["seconds"] >= 32400
                and samples[-1]["seconds"] >= 32400
                and end["epochs"] == len(samples)
            )
        assert all(
            b["job"] > a["job"]
            for a, b in zip(samples, samples[1:])
            if b["seconds"] - a["seconds"] > 10
        )
        rows[name] = {"end": end, "samples": samples}
    return rows


def control(folder, mode):
    results = json.loads((folder / "results.json").read_text())
    expected = NAMES | {"quick"} if mode == "workspace" else NAMES
    assert set(results) == expected
    for samples in results.values():
        assert 1 <= len(samples) <= 6
        assert len(samples) == 6 or "error" in samples[-1]
        assert all(v["step"] == "finished" for v in samples[:-1])
    return results


def baseline(original, rotations):
    return {
        "original": wide(original, 28800),
        "rotation": {
            mode: {
                order: control(rotations / f"received-{mode}-{order}", mode)
                for order in ("immediate", "fenced")
            }
            for mode in ("original", "workspace")
        },
    }


def main(original, focus, paint, desktops, rotations, output):
    result = baseline(original, rotations)
    result["map"] = wide(focus, 32400)
    result["paint"] = wide(paint, 30600)
    result["isolated"] = isolated(desktops)
    output.write_text(json.dumps(result, allow_nan=False, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("original", "focus", "paint", "desktops", "rotations", "output"):
        p.add_argument(key, type=Path)
    main(**vars(p.parse_args()))
