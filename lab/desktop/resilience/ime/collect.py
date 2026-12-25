"""Publish only fixture receipts and selected root crops; no process logs."""

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main(root):
    data = {}
    for arm in (
        "forward",
        "reverse",
        "handoff",
        "immediate",
        "native",
        "alternate",
        "delay",
        "defer-left",
        "defer-right",
    ):
        data[arm] = json.loads((root / arm / "records.json").read_text())
    assert len(data["forward"]) == 15 and list(data["reverse"]) == list(
        reversed(data["forward"])
    )
    assert len(data["native"]) == 5 and list(data["delay"]) == list(
        reversed(data["native"])
    )
    for arm, file in [
        ("forward", "ni.webp"),
        ("reverse", "moved.webp"),
        ("defer-left", "choose.webp"),
        ("native", "swing.webp"),
        ("delay", "electron-settled.webp"),
    ]:
        shutil.copyfile(root / arm / file, HERE / file)
    (HERE / "results.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
