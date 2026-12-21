"""Import complete measure.sh runs. Never publish logs, profiles, machine paths or process IDs."""

import argparse
import json
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLIENTS = ("qt", "electron", "rune")
STEPS = ("editor", "agent", "split", "park", "recovered", "reattached")


def verify(rows):
    expected = {
        (backend, client, turn) for backend in ("gpu", "xvfb") for client in CLIENTS for turn in range(1, 4)
    }
    for row in rows:
        expected.remove((row["backend"], row["client"], row["round"]))
        assert row["same_pty"] and row["real_shell"] and row["split_restored"]
        assert row["preserved_drafts"] == 2 and row["replacement_drafts"] == 0
        assert len(row["pixels_ms"]) == len(row["echo_ms"]) == 6 and min(row["echo_ms"]) > 0
        assert row["matrix"]["changed"] > 0 and row["off"]["changed"] == 0
        assert all(
            row[k]["unreadable"] == 0 and row[k]["pss_mib"] > 0 for k in ("busy", "live", "parked", "runtime")
        )
        drag = row["drag"]
        assert len(drag["issued"]) == 24 and drag["samples"] and drag["width"] in (670, 671)
        if row["round"] == 1:
            assert "accessibility" in row
        if row["backend"] == "xvfb":
            assert "composed" in row
    if expected:
        raise ValueError(f"Missing trials: {expected}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gpu", type=Path)
    parser.add_argument("xvfb", type=Path)
    parser.add_argument("dest", type=Path, help="new directory for the reviewed dataset")
    args = parser.parse_args()
    if not __debug__:
        parser.error("assertions required")
    rows = [
        json.loads(file.read_text())
        for root in (args.gpu, args.xvfb)
        for file in sorted(root.glob("*/record.json"))
    ]
    verify(rows)
    args.dest.mkdir()
    (args.dest / "results.json").write_text("[\n" + ",\n".join(json.dumps(row) for row in rows) + "\n]\n")
    for name in CLIENTS:
        for step in STEPS:
            shutil.copyfile(args.gpu / f"1-{name}" / (step + ".webp"), args.dest / f"{name}-{step}.webp")
    print(f"{len(rows)} journeys · {len(CLIENTS) * len(STEPS)} captures · inspect images before publication")


if __name__ == "__main__":
    main()
