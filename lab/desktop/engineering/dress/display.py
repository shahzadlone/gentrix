"""Linux only: query DRM sequence numbers. No framebuffer reads or modesets."""

import argparse
import ctypes as c
import json
from pathlib import Path
from time import sleep


def measure(card, crtc):
    drm = c.CDLL("libdrm.so.2", use_errno=True)
    sequence = drm.drmCrtcGetSequence
    sequence.argtypes = (
        c.c_int,
        c.c_uint,
        c.POINTER(c.c_uint64),
        c.POINTER(c.c_uint64),
    )
    points = []
    with card.open("rb", buffering=0) as dev:
        count, ns = c.c_uint64(), c.c_uint64()
        for i in range(9):
            if i:
                sleep(0.125)
            if sequence(dev.fileno(), crtc, c.byref(count), c.byref(ns)) != 0:
                raise OSError(c.get_errno(), "cannot read CRTC sequence")
            points.append((count.value, ns.value))
    intervals = []
    for (a, t), (b, u) in zip(points, points[1:]):
        if a >= b or t >= u:
            raise ValueError("inactive or reset display clock")
        intervals.append(
            dict(frames=b - a, ns=u - t, hz=round((b - a) * 1e9 / (u - t), 3))
        )
    return dict(
        intervals=intervals,
        system_batteries=sum(
            (p / "type").read_text().strip() == "Battery"
            and (
                not (p / "scope").exists()
                or (p / "scope").read_text().strip() != "Device"
            )
            for p in Path("/sys/class/power_supply").iterdir()
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("card", type=Path)
    parser.add_argument("crtc", type=int)
    args = parser.parse_args()
    print(json.dumps(measure(args.card, args.crtc)))
