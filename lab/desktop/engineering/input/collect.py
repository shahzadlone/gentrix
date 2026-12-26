"""Collect complete, non-overlapping per-client observations, never private logs."""

import ast
import json
import re
import sys
from pathlib import Path

LAB = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LAB))
from matrix.package import CLIENTS

VOCABULARY = {
    "ridgeline",
    "review",
    "message",
    "reply",
    "workspace",
    "replies",
    "text",
    "entry",
    "frame",
    "window",
    "blank",
    "selected",
    "unselected",
    "selection",
    "left",
    "shift",
    "control",
    "line",
    "all",
    "enter",
    "space",
    "backspace",
    "editing",
    "edit",
    "moss",
    "mossr",
    "wren",
    "cedar",
    "cedarr4",
    "cedart",
    "cedart好",
    "cedarb",
    "brook",
    "raven",
    "rin",
    "mat",
    "map",
    "mat好",
    "mat好p",
    "matp",
    "r4",
    "ave",
    "screen",
    "reader",
    "on",
    "could",
    "not",
    "find",
    "current",
    "location",
    "é",
    "euro",
    "alt",
    "gr",
    "yz€x",
    "yz€é",
    "t好",
    "ri你n",
    "i你",
    "rxn",
    "f6",
    "f8",
    "password",
    "protected",
    "bullet",
    "dot",
    "escape",
    "characters",
}


def fixture_phrase(phrase):
    return re.fullmatch(r"[\w€ .,!?;:●•*]+", phrase) and all(
        len(word) == 1 or word.lower() in VOCABULARY
        for word in re.findall(r"[\w€]+", phrase)
    )


def speech(row, log):
    samples = {
        k: s for k, s in row.items() if isinstance(s, dict) and "utterances" in s
    }
    stage = None
    for line in log.read_text().splitlines():
        if line in samples:
            stage = line
        elif stage and line.startswith("[") and line.endswith("]"):
            phrases = ast.literal_eval(line)
            assert isinstance(phrases, list) and all(
                isinstance(p, str) for p in phrases
            )
            sample = samples.pop(stage)
            assert len(phrases) == sample["utterances"]
            sample["spoken"] = [p for p in phrases if fixture_phrase(p)]
            stage = None
    assert not samples, (log, samples.keys())


def collect(dest, *directories):
    assert __debug__
    rows = {arm: {} for arm in ("desk", "gate", "native", "still", "layout", "direct")}
    for directory in directories:
        paths = sorted((Path(directory) / "records").glob("*.json"))
        assert paths, directory
        for path in paths:
            row = json.loads(path.read_text())
            arm, name = row.pop("arm"), row.pop("name")
            assert name in CLIENTS and path.stem == name and name not in rows[arm], path
            assert row["dispatches"] > 0
            speech(row, Path(directory) / f"{name}.log")
            if arm == "desk":
                assert row["right"]["active"] == 1 and row["left"]["active"] == 0
                assert row["keys"][0][0] == "KP_Up"
                assert row["open"]["epoch"] == 1 and row["return"]["epoch"] == 2
                assert row["narrow"]["split"] == 432 and row["wide"]["split"] == 688
                assert row["command"] == {
                    "active": 3,
                    "echo": True,
                    "writes": row["final"]["writes"] + 1,
                }
                assert row["reveal_line"]["pane"] == 1
            elif arm == "gate":
                assert sorted(row["order"]) == ["eager", "registered"]
                assert all(row[trial]["pane"] == 1 for trial in row["order"])
            elif arm in ("native", "still"):
                target = [242, 142] if arm == "native" else [50, 70]
                assert row["latin"]["xy"] == row["move"]["xy"] == [50, 70]
                assert row["move_range"]["xy"] == row["hao"]["xy"] == target
                assert "suffix" in row
            else:
                assert ("line" if arm == "layout" else "quiet") in row
                assert all(
                    k in row
                    for k in ("plain", "qwertz", "euro", "acute", "accent", "restore")
                )
            rows[arm][name] = row
    for arm, records in rows.items():
        assert set(records) == set(CLIENTS), (arm, set(CLIENTS) - set(records))
        rows[arm] = {name: records[name] for name in CLIENTS}
    encoded = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    assert not any(
        t in encoded
        for t in ("/home/", "/run/", "/tmp/", "@", "://", "unix:", "XAUTHORITY")
    )
    Path(dest).write_text(encoded + "\n")


if __name__ == "__main__":
    collect(*sys.argv[1:])
