"""Replay the packaged matrix on a private headless GL seat (run.sh only)."""

import argparse
import json
import os
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from statistics import median

from PIL import Image, ImageChops, ImageStat

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "matrix"))
from study import CLIENTS, Host, Surface, Workspace, command, process, under_load, workspace


class Relay:
    def __init__(self, child):
        self.child = child
        self.meta = self.reply()
        self.width = None

    def reply(self):
        line = self.child.stdout.readline()
        if not line:
            raise RuntimeError("texture relay stopped; see private.log")
        return json.loads(line)

    def send(self, action, width=0):
        self.child.stdin.write(f"{action} {width}\n".encode())
        self.child.stdin.flush()
        if action == "q":
            return
        if action == "v":
            size = (self.width + 16, 464)
            data = self.child.stdout.read(size[0] * size[1] * 4)
            return Image.frombytes("RGBA", size, data).convert("RGB")
        row = self.reply()
        assert row["rejected"] == (action == "l"), (action, row)
        if action in ("g", "c"):
            self.width = width
        return row

    def verify(self, reference=None, *, parked=False):
        # Independent XGetImage reference. Compare the entire composited RGB
        # canvas, including the border and any area vacated by a parked pane.
        frame = self.send("v")
        expected = Image.new("RGB", frame.size)
        if reference:
            if parked:
                reference = reference.transform(
                    (self.width // 4, 112), Image.Transform.AFFINE,
                    (4, 0, 0, 0, 4, 0), Image.Resampling.BILINEAR,
                )
            expected.paste(reference, (8, 8))
        diff = ImageChops.difference(frame, expected)
        error = max(high for _, high in diff.getextrema())
        assert error <= int(parked), (error, diff.getbbox(), ImageStat.Stat(diff).mean)
        return error

    def descriptors(self):
        broker = self.child.pid
        children = Path(f"/proc/{broker}/task/{broker}/children")
        (compositor,) = children.read_text().split()
        return [len(list(Path(f"/proc/{pid}/fd").iterdir())) for pid in (broker, compositor)]


class Pressure:
    """One route per PTY run, so the CPU control can't serialize the GPU run."""

    def __init__(self, desk, relay, route):
        self.desk, self.relay, self.route = desk, relay, route
        self.timings = []
        self.layouts = {}

    def resize(self, width):
        self.desk.drafts[0] = f"Ridgeline / {len(self.timings):02d}"
        wire_bytes = self.desk.resize(width)
        row = self.relay.send(self.route, width)
        if self.route == "g":
            self.layouts[width] = row["pane"]
        self.timings.append([row["broker_ms"], row["total_ms"]])
        return wire_bytes

    def record(self, widths, log):
        load = under_load(self, widths, log)
        return {
            "ms": self.timings,
            "median_ms": round(median(t for _, t in self.timings), 5),
            "cycle_ms": load["ms"],
            "pty_lines": load["drained"],
            "pixel_bytes": 0 if self.route == "g" else sum(widths) * 448 * 4,
        }


def trial(screen, jobs, app, args, log):
    with ExitStack() as stack:
        with process(command(app, args.packages), log) as proc:
            host = Host(screen, proc)
            desk = Workspace(host, jobs, None)
            desk.draw()
            child = stack.enter_context(process([str(args.out / "relay"), str(host.window.id)], log))
            relay = Relay(child)
            errors = []
            prior = None
            for step, width in enumerate((560, 432, 688, 560)):
                desk.drafts[0] = f"Trail {step}"
                desk.resize(width)
                # A header marker isn't a fence for the whole pane. Present
                # the same draft again before independent RGB reference grabs.
                desk.draw()
                gpu = relay.send("g", width)
                reference = screen.grab(224, 60, width, 448)
                errors.append(relay.verify(reference))
                if prior is not None and prior.size == reference.size:
                    assert ImageChops.difference(prior, reference).getbbox(), "draft unchanged"
                if prior is None:
                    prior = reference
                relay.send("c", width)
                errors.append(relay.verify(reference))
            assert relay.meta["broker"] == gpu["renderer"]
            assert "llvmpipe" not in gpu["renderer"].lower()
            relay.send("g", width)
            initial_fds = relay.descriptors()
            widths = [624, 688, 624, 560, 496, 432, 496, 560] * 3
            routes = "gc" if CLIENTS.index(app) % 2 == 0 else "cg"
            records = {}
            for route in routes:
                pressure = Pressure(desk, relay, route)
                records[route] = pressure.record(widths, log)
                if route == "g":
                    layouts = pressure.layouts
                reference = screen.grab(224, 60, width, 448)
                errors.append(relay.verify(reference))
            relay.send("g", width)
            final_fds = relay.descriptors()
            assert final_fds == initial_fds, (initial_fds, final_fds)
            park = relay.send("p")
            park_error = relay.verify(reference, parked=True)
            relay.send("x")
            errors.append(relay.verify())
            rejected = relay.send("l")
            errors.append(relay.verify())
            desk.press("s")
            resumed = relay.send("g", width)
            assert resumed["epoch"] == gpu["epoch"] + 1
            restored = screen.grab(224, 60, width, 448)
            assert ImageChops.difference(reference, restored).getbbox()
            errors.append(relay.verify(restored))
            relay.send("p")
        # Host has exited normally. Its independent snapshot can be replayed
        # until the consumer drops it; revocation isn't a kernel kill switch.
        assert proc.returncode == 0
        after_exit = relay.send("r")
        errors.append(relay.verify(restored))
        relay.send("x")
        errors.append(relay.verify())
        late = relay.send("l")
        errors.append(relay.verify())
        relay.send("q")
        return {
            "client": app, "window": gpu["source"], "panes": layouts,
            "order": routes, "gpu": records["g"], "cpu": records["c"],
            "fd_before": initial_fds, "fd_after": final_fds,
            "checks": len(errors), "max_rgb_error": max(errors), "park_max_rgb_error": park_error,
            "park_ms": park["total_ms"], "new_epoch_ms": resumed["total_ms"],
            "rejected_epochs": [r["epoch"] - 1 for r in (rejected, late) if r["rejected"]],
            "exit_code": proc.returncode, "restore_after_exit_ms": after_exit["total_ms"],
        }, relay.meta, widths


def main(args):
    rows = []
    screen = Surface()
    with ExitStack() as stack:
        stack.callback(screen.conn.close)
        log = stack.enter_context((args.out / "private.log").open("w"))
        jobs = [stack.enter_context(workspace(None, log)) for _ in range(4)]
        for app in args.clients or CLIENTS:
            print(app, flush=True)
            row, gpu, widths = trial(screen, jobs, app, args, log)
            print(row["gpu"]["median_ms"], row["cpu"]["median_ms"], row["max_rgb_error"], flush=True)
            rows.append(row)
            (args.out / f"{app}.json").write_text(json.dumps(row) + "\n")
    data = {
        "platform": "Headless Weston GL / Xwayland glamor / private X11; unpacked release matrix",
        "renderer": gpu, "widths": widths, "height": 448,
        "path": "XComposite window -> DRI3 DMA-BUF -> broker EGL GPU crop -> Mesa DMA-BUF + sync_file over SCM_RIGHTS -> independent EGL compositor FBO",
        "control": "XGetImage pane -> same Unix socket (BGRA pixels) -> same compositor texture upload and blit",
        "limits": "Window handoff uses implicit sync after matrix marker. Explicit fence and glFinish ACK on broker hop; one outstanding frame. Cooperative epoch rejection, not invalidation of existing FDs. Fixed host window; pane and FBO resize. No toolkit-native importer, scanout, or guarantee of acceleration inside hosts or drivers.",
        "timing": "gpu.ms and cpu.ms: [broker submit, total through consumer glFinish] from capture request in ms. Excludes toolkit paint and verification. Independent runs in recorded order (g GPU, c CPU). cycle_ms includes toolkit redraw, 1 px marker poll, one transfer and control overhead under two PTYs.",
        "layout": "window and panes: [fourcc, planes, modifier hex, (pane stride)]. ffffffffffffff means implicit modifier, not linear. fd_before/after: [broker, compositor]. Pixel bytes are explicit image payloads over the socket in the pressure cycle only.",
        "validation": "Separate RGB readbacks include all pixels and black margins. Four repeated-draft GPU and CPU comparisons, final frame of each load run, two clears and two rejected late GPU packets, new epoch, and replay after app exit. Quarter-scale park checked separately against bilinear reference.",
        "clients": rows,
    }
    (args.out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    if not __debug__ or os.environ.get("DISPLAY") != os.environ.get("GENTRIX_PRIVATE_DISPLAY") or not os.environ.get("DISPLAY"):
        raise RuntimeError("use run.sh")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("packages", type=Path)
    parser.add_argument("clients", nargs="*")
    opts = parser.parse_args()
    if set(opts.clients) - set(CLIENTS):
        parser.error("unrecognized matrix client")
    main(opts)
