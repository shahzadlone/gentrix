"""Join disjoint runs; only method labels, booleans and counts belong in evidence."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from matrix.package import CLIENTS


def validate(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            assert key.replace("_", "").replace(" ", "").isalpha()
            validate(value)
    else:
        assert isinstance(obj, int) or obj in ("written", "closed", "parked", "pane")


def collect(dest, *dirs):
    assert __debug__
    clients = [*CLIENTS, "quick"]
    rows = {}
    for directory in dirs:
        paths = sorted((Path(directory) / "records").glob("*.json"))
        assert paths, directory
        for path in paths:
            row = json.loads(path.read_text())
            name = row.pop("name")
            assert path.stem == name and name not in rows and name in clients
            validate(row)
            assert row["dispatches"] > 0
            assert "accent" in row["native"]["layout"]
            for step in ("empty", "staged", "swap", "restore"):
                assert 0 <= row["companion"][step + "_error"] <= 100
            for tag in ("Shell draft", "Build draft"):
                stage = row["companion"][tag]
                assert stage["send"] == "written"
                assert stage["exact"] and stage["peer"] and stage["quiet"]
                assert "locked" in stage["restored"] and "entry" in stage["draft"]
            rows[name] = row
    assert set(rows) == set(clients), set(clients) - rows.keys()
    Path(dest).write_text(json.dumps({c: rows[c] for c in clients}, indent=2) + "\n")


if __name__ == "__main__":
    collect(*sys.argv[1:])
