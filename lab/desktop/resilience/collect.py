"""Export reviewed fields and synthetic images, never private homes or issuer material."""

import argparse
import json
import sys
from pathlib import Path
from shutil import copyfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from composition.collect import HOSTS, load


def write(path, data):
    text = json.dumps(data, separators=(",", ":"))
    if any(
        marker in text
        for marker in ("/tmp/", "/home/", "/run/", "PRIVATE KEY", "CERTIFICATE")
    ):
        raise ValueError("unexpected private data")
    path.write_text(text + "\n")


def collect(root, target, monitor):
    target.mkdir(exist_ok=True)
    for name in ("peer", "hit"):
        out = target / name
        out.mkdir(exist_ok=True)
        data = {}
        for seat, suffix in [("gpu", ""), ("xvfb", "x")]:
            batch = load(root / (name + suffix) / "results.json")
            assert set(batch) == HOSTS and all(
                key == v["client"] for key, v in batch.items()
            )
            data[seat] = batch
        if name == "peer":
            data["diagnostics"] = {
                kind: load(root / ("peer-" + kind) / "results.json")["floem"]
                for kind in ("control", "slots")
            }
            for batch in (data["gpu"], data["xvfb"], data["diagnostics"]):
                for row in batch.values():
                    assert row["stage"] == "complete" and row["observed"][
                        "blocked"
                    ] == [1, 2, 3]
                    assert row["interleavings"] == [
                        "replaced",
                        "changed",
                        "expired",
                        "not granted",
                    ]
                    assert len(row["events"]) == 22
        else:
            data["original"] = data.copy()
            for seat, folder in [("gpu", "fresh"), ("xvfb", "freshx")]:
                data[seat] = load(root / folder / "results.json")
                assert set(data[seat]) == HOSTS
                for row in data[seat].values():
                    assert row["phase"] == "complete" and len(row["samples"]) == 30
        write(out / "results.json", data)
        for shot in (root / name).glob("qt-*.webp"):
            copyfile(shot, out / shot.name)
    events = [json.loads(line) for line in monitor.read_text().splitlines()]
    assert set(events[0]["clients"]) == HOSTS
    failures = [e for e in events if e["event"] == "failure"]
    surviving = HOSTS.difference(e["client"] for e in failures)
    samples = [e for e in events if e["event"] == "sample"]
    last = min(max(e["epoch"] for e in samples if e["client"] == n) for n in surviving)
    record = {
        "failures": failures,
        "samples": [e for e in samples if e["epoch"] <= last],
        "finished": events[-1]["event"] == "finish",
    }
    for mode in ("direct", "marker"):
        trials = (root / mode / "results.jsonl").read_text().splitlines()
        record[mode] = {r["client"]: r for r in map(json.loads, trials)}
        assert set(record[mode]) == HOSTS
    write(target / "monitor.json", record)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "target", "monitor"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    collect(args.root, args.target, args.monitor)
