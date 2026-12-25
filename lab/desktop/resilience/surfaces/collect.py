"""Merge the paired arms without retaining private logs or identifiers."""

import json
import sys
from pathlib import Path


def collect(out):
    leased, overwrite = [
        json.loads((out / arm / "trace.json").read_text())
        for arm in ("leased", "overwrite")
    ]
    assert leased["gpu"] == overwrite["gpu"]
    assert [r["client"] for r in leased["runs"]] == [
        r["client"] for r in overwrite["runs"][::-1]
    ]
    data = {
        "gpu": leased["gpu"],
        "platform": "Two private Weston headless GL / Xwayland glamor seats, unpacked release clients, 1344x900, structured text input twice per sample.",
        "formats": "Width -> [window, exported slot]. Each [fourcc, planes, modifier hex, (first slot stride B)]. ffffffffffffff is implicit.",
        "frames": [
            "serial",
            "root_rgb_sha256_16",
            "host_text_B",
            "action",
            "slot",
            "planes_sent",
            "submit_us",
            "admit_us",
        ],
        "checks": [
            "label",
            "lease_serial",
            "canvas_rgb_sha256_16",
            "peak_rgb",
            "different_pixels",
            "peak_against_5",
        ],
        "receipts": [
            "command",
            "ack_epoch",
            "ack_slot",
            "ack_serial_or_width",
            "held_0",
            "held_1",
        ],
        "commands": "f admit; w rewrite held oldest; skip no transfer; a release; l replay same epoch; o replay previous epoch; r drain and clear. Held 0 means free. Epoch is one-based array position.",
        "measurement": "submit: before X capture to fence ready for transfer; admit: same start to receipt after consumer enqueues wait/import, not GPU completion. lag_us from first publish request through fifth reference. fds counts [broker, compositor] after admitting #2. Times in microseconds.",
        "validation": "Crop x224 y60 width x448; root grabs after submission. Canvas 704x464 RGB from RGBA8 GL readback, 8px inset, black outside. Park bilinear 1:4 allows one level. SHA256 prefixes are diagnostic; checks compare full pixels. Lag compares to #1 and separately #5.",
        "leased": leased["runs"],
        "overwrite": overwrite["runs"],
    }
    (out / "results.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
