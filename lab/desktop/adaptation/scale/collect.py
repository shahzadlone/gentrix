"""Correlate compositor-side wl_surface commits with private capture checkpoints."""

import json
import re
import sys
from pathlib import Path

from PIL import Image


class Protocol:
    def __init__(self):
        self.xdg = {}
        self.top = None
        self.viewports = {}
        self.fractional = {}
        self.pending = {}
        self.buffers = {}
        self.preferred = {}
        self.acks = 0
        self.commits = 0
        self.last = None

    def line(self, text):
        if m := re.search(
            r"get_xdg_surface\(new id xdg_surface#(\d+), wl_surface#(\d+)", text
        ):
            self.xdg[m[1]] = m[2]
        elif m := re.search(r"xdg_surface#(\d+)\.get_toplevel\(", text):
            if self.top is not None:
                raise ValueError("ambiguous top-level")
            self.top = self.xdg[m[1]]
        elif m := re.search(r"xdg_surface#(\d+)\.ack_configure\(", text):
            if self.xdg[m[1]] == self.top:
                self.acks += 1
        elif m := re.search(
            r"get_viewport\(new id wp_viewport#(\d+), wl_surface#(\d+)", text
        ):
            self.viewports[m[1]] = m[2]
        elif m := re.search(
            r"get_fractional_scale\(new id wp_fractional_scale_v1#(\d+), wl_surface#(\d+)",
            text,
        ):
            self.fractional[m[1]] = m[2]
        elif m := re.search(
            r"wp_fractional_scale_v1#(\d+)\.preferred_scale\((\d+)", text
        ):
            self.preferred[self.fractional[m[1]]] = int(m[2])
        elif m := re.search(
            r"create_immed\(new id wl_buffer#(\d+), (\d+), (\d+)", text
        ):
            self.buffers[m[1]] = ("dma-buf", [int(m[2]), int(m[3])])
        elif m := re.search(
            r"create_buffer\(new id wl_buffer#(\d+), \d+, (\d+), (\d+)", text
        ):
            self.buffers[m[1]] = ("shm", [int(m[2]), int(m[3])])
        elif m := re.search(
            r"wp_viewport#(\d+)\.set_(destination|source)\(([^)]+)\)", text
        ):
            values = [float(n) for n in m[3].split(", ")][-2:]
            self.pending.setdefault(self.viewports[m[1]], {})[m[2]] = (
                values if values[0] > 0 else None
            )
        elif m := re.search(r"wl_surface#(\d+)\.set_buffer_scale\((\d+)", text):
            self.pending.setdefault(m[1], {})["scale"] = int(m[2])
        elif m := re.search(r"wl_surface#(\d+)\.attach\(wl_buffer#(\d+)", text):
            if m[1] == self.top:
                self.pending.setdefault(self.top, {})["attach"] = self.buffers[m[2]]
        elif (m := re.search(r"wl_surface#(\d+)\.commit\(", text)) and m[1] == self.top:
            self.commit()

    def commit(self):
        state = self.pending.get(self.top, {})
        if "attach" not in state:
            return
        self.commits += 1
        transport, size = state.pop("attach")
        scale = state.get("scale", 1)
        source = [v * scale for v in state["source"]] if state.get("source") else size
        destination = state.get("destination") or [v / scale for v in source]
        self.last = {
            "transport": transport,
            "buffer": size,
            "scale": scale,
            "source_px": source,
            "destination": destination,
            "density": [round(s / d, 5) for s, d in zip(source, destination)],
            "preferred_120": self.preferred.get(self.top),
        }


def capture_buffers(lines):
    # Server debug IDs are per connection. Grim never attaches a surface, but
    # its own shm allocation can reuse a desk buffer number. Exclude it by
    # matching the allocation to the capture-frame request, not by geometry.
    allocated = {}
    for index, line in enumerate(lines):
        if m := re.search(rb"create_buffer\(new id wl_buffer#(\d+)", line):
            allocated[m[1]] = index
        elif m := re.search(
            rb"ext_image_copy_capture_frame_v1#\d+.attach_buffer\(wl_buffer#(\d+)", line
        ):
            yield allocated.pop(m[1])


def collect(work, row):
    lines = (work / "server.log").read_bytes().splitlines(keepends=True)
    skip = set(capture_buffers(lines))
    protocol = Protocol()
    index = cursor = 0

    def advance(end):
        nonlocal index, cursor
        while index < len(lines) and cursor < end:
            line = lines[index]
            if index not in skip and b"wl_registry#" not in line:
                protocol.line(line.decode(errors="replace"))
            cursor += len(line)
            index += 1

    for state in row["states"]:
        samples = state["surfaces"] = []
        for frame in state["frames"]:
            advance(frame.pop("offset"))
            if not protocol.last:
                if frame["matched"]:
                    raise ValueError(f"{work.name}: pixels without a top-level commit")
                # A slow launch can miss the first capture and still paint later.
                frame["surface"] = None
            else:
                if protocol.last not in samples:
                    samples.append(protocol.last)
                frame["surface"] = samples.index(protocol.last)
            frame["commits"] = protocol.commits
            frame["announced_120"] = protocol.preferred.get(protocol.top)
    advance(float("inf"))
    row.update(
        toplevel=protocol.top is not None, acks=protocol.acks, commits=protocol.commits
    )
    log = (work / "app.log").read_text(errors="replace")
    for diagnostic in (
        "enable the `winit/wayland` feature",
        "provided native window is not supported",
        "no display name and no $DISPLAY",
        "java.awt.HeadlessException",
    ):
        if diagnostic in log:
            row["diagnostic"] = diagnostic
            break


def pictures(out):
    for label, step in (("cold", 0), ("live", 1)):
        for name, phase in (
            ("floem", "resized"),
            ("imgui", "settled" if label == "cold" else "structured"),
        ):
            path = out / f"{name}-{label}" / f"{step}-{phase}.png"
            if not path.exists():
                continue
            with Image.open(path) as image:
                if name == "imgui":
                    view = image.crop((270, 70, 870, 350))
                else:
                    view = image.resize((672, 450), Image.Resampling.BOX)
                view.save(out / f"{name}-{label}.webp", lossless=True)


def main(out):
    data = json.loads((out / "checkpoints.json").read_text())
    for name, routes in data["clients"].items():
        for label, row in routes.items():
            collect(out / f"{name}-{label}", row)
    (out / "results.json").write_text(json.dumps(data, indent=2) + "\n")
    pictures(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
