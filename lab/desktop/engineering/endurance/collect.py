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


def diagnostics(folder, items):
    """Publish only known diagnostics, and only with a one-to-one event match."""
    allowed = {
        "ValueError: ('f8', 'f9')": "F8 received while expecting F9",
        "AssertionError: changed while parked": "Terminal text changed while parked",
        "AssertionError: wrong input recipient": "Focus check failed before key",
        "TimeoutError: same pane interior": "Pane pixels did not return to reference",
    }
    path = folder / "private.log"
    if not path.exists():
        return
    errors = [e for e in items if e["event"] == "failure"]
    lines = path.read_text(errors="replace").splitlines()
    known = [line for line in lines if line in allowed]
    if len(errors) != len(known) or lines.count(
        "Traceback (most recent call last):"
    ) != len(errors):
        return
    if all(e.get("reason") == msg.split(":", 1)[0] for e, msg in zip(errors, known)):
        for e, msg in zip(errors, known):
            e["diagnostic"] = allowed[msg]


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
    diagnostics(folder, items)
    if (
        "requested" in start
    ):  # Matrix PTY logs; the list control used requested_seconds.
        # Reconstruct the actual dispatch order from the serialized log, not
        # the original roster: retired clients no longer occupy a slot.
        next_tick = dict.fromkeys(NAMES, 0)
        positions = [0] * end["epochs"]
        for item in items:
            if item["event"] not in ("sample", "failure") or item.get("stage") in (
                "attach",
                "close",
            ):
                continue
            name = item["client"]
            tick = next_tick[name]
            assert tick == item.get("epoch", tick)
            positions[tick] += 1
            item["position"] = positions[tick]
            next_tick[name] += 1
        assert all(positions)
        result["visits"] = sum(positions)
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
                "position": e.get("position"),
                "error": e.get("diagnostic", e.get("reason", e.get("error"))),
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
        log = folder / f"{name}.log"
        if end.get("reason") == "TimeoutError" and log.is_file():
            # Keep the triggering failure separate from cleanup. Do not export
            # the exception's command line, user paths or other private output.
            lines = log.read_text(errors="replace").splitlines()
            if "TimeoutError: native input: f9" in lines:
                end["error"] = "No F9 receipt within 2 s"
                end["exit_timeout"] = any(
                    s.startswith("subprocess.TimeoutExpired:") and s.endswith("timed out after 8 seconds")
                    for s in lines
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
    prompts = json.loads((rotations / "prompt/results.json").read_text())
    assert set(prompts) == NAMES | {"quick"}
    for rows in prompts.values():
        assert len(rows) == 2 and {r["when"] for r in rows} == {"visible", "parked"}
        assert all(r["at_prompt"] and r["draft"] and r["once"] for r in rows)
    result["prompt"] = prompts
    marker = json.loads((rotations / "marker/results.json").read_text())
    assert set(marker) == NAMES
    for records in marker.values():
        assert len(records) == 8
        assert sorted(r["width"] for r in records) == [448] * 4 + [672] * 4
        for record in records:
            assert all(
                0 <= v <= 390 * 390 for key, v in record.items() if key != "width"
            )
    result["marker"] = marker
    readiness = json.loads((rotations / "readiness/results.json").read_text())
    assert set(readiness) == NAMES
    for sequence in readiness.values():
        assert sequence["iterations"] == 180
        for field in ("early", "changed", "changed_after_ready", "other"):
            entries = sequence[field]
            assert entries == sorted(set(entries)) and all(
                1 <= n <= 180 for n in entries
            )
    result["readiness"] = readiness
    output.write_text(json.dumps(result, allow_nan=False, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("original", "focus", "paint", "desktops", "rotations", "output"):
        p.add_argument(key, type=Path)
    main(**vars(p.parse_args()))
