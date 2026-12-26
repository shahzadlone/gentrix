"""Validate both orders and publish observations only, never session logs."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from matrix.report import NAMES


def collect(root):
    if not __debug__:
        raise RuntimeError("run with assertions enabled")
    grouped = {name: [] for name in NAMES}
    for seat in range(821, 825):
        rows = json.loads((root / str(seat) / "results.json").read_text())
        order = list(NAMES)[:8] if seat in (821, 824) else list(NAMES)[8:]
        assert list(rows) == (order if seat < 823 else order[::-1])
        for name, row in rows.items():
            assert row["stage"] == "complete", (seat, name, row["stage"])
            steps = row["steps"]
            assert all(
                stage in steps
                for stage in (
                    "open",
                    "right",
                    "repeat",
                    "append_right",
                    "left",
                    "append_left",
                    "overlap",
                    "at_range",
                    "replace",
                    "tab",
                    "collapse",
                    "all",
                    "rewrite",
                    "clear",
                    "commit",
                    "park",
                    "recover",
                    "handoff",
                )
            )
            grouped[name].append(row)
    data = json.dumps(grouped, indent=2, ensure_ascii=False)
    assert not any(
        x in data
        for x in ("/home/", "/run/", "/tmp/", "://", "@", "org.a11y", "org.freedesktop")
    )
    return data + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    (args.root / "results.json").write_text(collect(args.root))
