"""Drive independent native UI trees from a private X server. No controller-supplied frames."""

import argparse
import json
import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
import signal
import subprocess as sp
import sys
from time import monotonic, sleep
import traceback

from PIL import ImageChops, ImageStat
from Xlib import X, XK
from Xlib.error import BadDrawable, BadWindow
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parents[1]
sys.path.insert(0, str(DESKTOP))
from effects.replay import Host, Surface, CLIENTS, wait_for
from measure import cpu_sample
from motion import gpu_ticks
from trial import resources
from input.probe import accessibility, service_process
from semantics import inspect_controls, scan, actions, activate, difference

NAMES = (*CLIENTS, "quick")
SOURCE = (69, 229, 148)
IRIS = (188, 146, 255)
DIM = (82, 97, 91)
POSITIONS = {
    "inbox": (165, 320),
    "theme": (901, 36),
    "split": (310, 593),
    "park": (520, 593),
}


def ms(start):
    return round((monotonic() - start) * 1000, 3)


def near(actual, expected):
    return max(abs(a - b) for a, b in zip(actual, expected)) <= 8


def changed(a, b, rect):
    # Ignore subpixel dithering. Count visible contrast, not identical bounding boxes.
    diff = ImageChops.difference(a.crop(rect), b.crop(rect))
    channels = diff.split()
    return sum(
        ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2]).histogram()[
            24:
        ]
    )


@contextmanager
def child(binary, log, name):
    env = os.environ.copy()
    if name == "floem" and env["GENTRIX_BACKEND"] == "xvfb":
        env["FLOEM_FORCE_TINY_SKIA"] = "1"
    with sp.Popen(
        [binary],
        cwd=Path.home(),
        env=env,
        stdout=log,
        stderr=log,
        stdin=sp.DEVNULL,
        start_new_session=True,
    ) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=3)
                except sp.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()


@contextmanager
def usage(pid, record):
    before, miss = gpu_ticks(pid)
    ticks = cpu_sample(pid)
    t = monotonic()
    yield
    duration = ms(t)
    end = cpu_sample(pid)
    after, denied = gpu_ticks(pid)
    clients = before.keys() & after.keys()
    elapsed = sum(end[k] - ticks[k] for k in ticks.keys() & end.keys())
    record.update(
        duration_ms=duration,
        cpu_ms=round(1000 * elapsed / os.sysconf("SC_CLK_TCK"), 2),
        churn=ticks.keys() != end.keys(),
        drm_clients=len(clients),
        missed=miss + denied,
        gpu_ms=round(sum(after[k] - before[k] for k in clients) / 1e6, 3)
        if clients
        else None,
    )


class Native(Host):
    def locate(self, existing=()):
        if self.proc.poll() is not None:
            raise RuntimeError(f"client exited: {self.proc.returncode}")
        for v in reversed(self.screen.root.query_tree().children):
            try:
                if v.id in existing or v.get_attributes().map_state != X.IsViewable:
                    continue
                g = v.get_geometry()
                if (g.width, g.height) != (1000, 640):
                    continue
                self.window = v
                self.focus()
                return True
            except (BadDrawable, BadWindow):
                continue
        return False

    def capture(self):
        return self.screen.grab(0, 0, 1000, 640)

    def marker(self):
        return self.screen.grab(915, 592, 1, 1).getpixel((0, 0))

    def tap(self, key):
        c = self.screen.conn
        code = c.keysym_to_keycode(XK.string_to_keysym(key))
        assert code
        for event in (X.KeyPress, X.KeyRelease):
            xtest.fake_input(c, event, code)
        c.flush()

    def action(self, which):
        self.screen.click(*POSITIONS[which])
        self.screen.move(1115, 721)
        sleep(0.15)
        return self.capture()

    def layout(self, row, folder):
        base = self.capture()
        inbox = self.action("inbox")
        iris = self.action("theme")
        wide = self.action("split")
        parked = self.action("park")
        recovered = self.action("park")
        self.action("split")
        self.action("theme")
        last = self.action("inbox")
        if folder:
            folder.mkdir()
            for key, pic in [
                ("start", base),
                ("inbox", inbox),
                ("wide", wide),
                ("park", parked),
                ("return", recovered),
            ]:
                pic.save(folder / (key + ".webp"), lossless=True, method=3)
        body = (220, 72, 1000, 540)
        row["changes"] = {
            "inbox": changed(base, inbox, (0, 280, 220, 640)),
            "theme": changed(inbox, iris, (0, 0, 1000, 550)),
            "split": changed(iris, wide, body),
            "park": changed(wide, parked, body),
            "return": changed(wide, recovered, body),
            "roundtrip": changed(base, last, (0, 0, 1000, 545)),
        }
        row["colors"] = [list(im.getpixel((915, 592))) for im in (base, iris, last)]
        row["iris"] = near(row["colors"][1], IRIS)
        row["error_px"] = round(
            max(ImageStat.Stat(ImageChops.difference(wide, recovered).crop(body)).mean),
            3,
        )
        return last

    def sample(self):
        # Read both witnesses in one server reply. A burst never wraps, so position
        # unambiguously identifies the last input that made it to this image.
        line = self.screen.grab(620, 592, 296, 1)
        positions = [i for i in range(16) if near(line.getpixel((i * 14, 0)), SOURCE)]
        return positions[0] if len(positions) == 1 else None, line.getpixel((295, 0))

    def burst(self, rate):
        assert (
            self.owns_focus() and self.sample()[0] == 0 and near(self.marker(), SOURCE)
        )
        sent, seen, interactive, receipt = [], [], [], []
        t = monotonic()
        until = t + 15 / rate + 1.5
        while monotonic() < until:
            if len(sent) < 15 and monotonic() >= t + len(sent) / rate:
                sent.append(ms(t))
                self.tap("k")
                if len(sent) in (4, 12):
                    interactive.append(ms(t))
                    self.tap("j")
            position, color = self.sample()
            stamp = ms(t)
            if position and (not seen or position != seen[-1][0]):
                seen.append([position, stamp])
            if len(receipt) < len(interactive) and near(
                color, (DIM, SOURCE)[len(receipt)]
            ):
                receipt.append(stamp)
            if position == 15 and len(sent) == 15 and near(color, SOURCE):
                break
            sleep(0.0007)
        assert len(sent) == 15 and seen and seen[-1][0] == 15, ("endpoint", seen)
        self.tap("k")
        wait_for(lambda: self.sample()[0] == 0, "wrap", 1)
        return dict(rate=rate, sent=sent, seen=seen, keys=interactive, observed=receipt)

    def interrupt(self, row, bus, assist_first):
        """Change the entire workspace during repeated cursor input, not after it."""
        initial = self.action("split")
        self.screen.move(*POSITIONS["park"])
        sleep(0.12)
        events = row["interrupt"] = []
        order = ("assistive", "pointer") if assist_first else ("pointer", "assistive")
        for mode in order:
            for i in range(4):
                label = "recover" if i % 2 else "park"
                nodes, _ = scan(bus)
                event = {
                    "mode": mode,
                    "action": label,
                    "addressable": len(actions(nodes, label)) == 1,
                }
                events.append(event)
                if mode == "assistive" and not event["addressable"]:
                    if i:
                        return
                    break
                assert self.owns_focus()
                sent = event["sent"] = []
                observed = event["seen"] = []
                begin = monotonic()
                initial_pos = self.sample()[0]
                assert initial_pos is not None
                release_at = None
                while monotonic() - begin < 1.2:
                    if len(sent) < 15 and monotonic() - begin >= len(sent) / 60:
                        sent.append(ms(begin))
                        self.tap("k")
                        if len(sent) == 4:
                            event["start"] = ms(begin)
                            if mode == "pointer":
                                xtest.fake_input(self.screen.conn, X.ButtonPress, 1)
                                self.screen.conn.flush()
                                release_at = monotonic() + 0.025
                            else:
                                event["result"] = activate(nodes, label)
                                event["dispatch"] = ms(begin)
                    if release_at is not None and monotonic() >= release_at:
                        xtest.fake_input(self.screen.conn, X.ButtonRelease, 1)
                        self.screen.conn.flush()
                        event["dispatch"] = ms(begin)
                        release_at = None
                    pos = self.sample()[0]
                    if pos is not None:
                        offset = (pos - initial_pos) % 16
                        if offset and (not observed or observed[-1][0] != offset):
                            observed.append([offset, ms(begin)])
                    if "dispatch" in event and "visible" not in event:
                        delta = difference(initial, self.capture())
                        if delta < 0.10 if i % 2 else delta > 1:
                            event["visible"] = ms(begin)
                    if (
                        len(sent) == 15
                        and observed
                        and observed[-1][0] == 15
                        and "visible" in event
                    ):
                        break
                    sleep(0.0007)
                event["complete"] = bool(
                    observed and observed[-1][0] == 15 and "visible" in event
                )
                if not event["complete"]:
                    return
                sleep(0.10)
                event["delta"] = difference(initial, self.capture())
                if event["delta"] >= 0.10 if i % 2 else event["delta"] <= 1:
                    event["complete"] = False
                    return

    def key_latency(self, target, dwell=0):
        if not self.owns_focus():
            raise AssertionError("lost focus")
        c = self.screen.conn
        code = c.keysym_to_keycode(XK.string_to_keysym("j"))
        t = monotonic()
        xtest.fake_input(c, X.KeyPress, code)
        if dwell:
            c.flush()
        shown = None
        released = False
        while True:
            if not released and monotonic() >= t + dwell / 1000:
                xtest.fake_input(c, X.KeyRelease, code)
                c.flush()
                released = True
            if shown is None and near(self.marker(), target):
                shown = ms(t)
            if released and (shown is not None or monotonic() - t > 1):
                return shown
            sleep(0.0007)

    def key_dwell(self, row, reverse):
        samples = row["pulses"] = []
        dwell = (20, 0) if reverse else (0, 20)
        for hold in dwell + dwell[::-1]:
            for i in range(32):
                assert near(self.marker(), (SOURCE, DIM)[i % 2]), "selection drift"
                target = (DIM, SOURCE)[i % 2]
                latency = self.key_latency(target, hold)
                sample = [hold, latency, None]
                samples.append(sample)
                if latency is None:
                    # Never replay an unacknowledged command. A non-click mouse
                    # move inside the window tests whether an event was queued.
                    start = monotonic()
                    self.screen.move(350 + len(samples), 210)
                    wait_for(
                        lambda: near(self.marker(), target), "no change after move", 1
                    )
                    sample[2] = ms(start)
                sleep(0.012)

    def measure(self, row, reverse):
        row["resources"] = resources(self.proc.pid)
        row["idle"] = {}
        with usage(self.proc.pid, row["idle"]):
            sleep(1.05)
        row["phase"] = "key"
        row["keys"] = []
        before = self.capture()
        for i in range(24):
            latency = self.key_latency((DIM, SOURCE)[i % 2])
            if latency is None:
                raise TimeoutError("missing j marker")
            row["keys"].append(latency)
            if not i:
                row["key_scene_px"] = changed(before, self.capture(), (0, 0, 1000, 545))
            sleep(0.012)
        row["phase"] = "motion"
        row["bursts"] = []
        row["active"] = {}
        order = [120, 60, 30] if reverse else [30, 60, 120]
        with usage(self.proc.pid, row["active"]):
            for rate in order + order[::-1]:
                row["bursts"].append(self.burst(rate))
        row["after"] = resources(self.proc.pid)


def run(args):
    if (
        not __debug__
        or os.environ["DISPLAY"] != os.environ["GENTRIX_PRIVATE_DISPLAY"]
        or os.environ["DISPLAY"] not in (":754", ":755", ":842", ":843", ":845")
    ):
        raise ValueError("run via composition/live/run.sh on a private display")
    names = args.clients or NAMES
    assert set(names) <= set(NAMES)
    if args.reverse:
        names = list(reversed(names))
    if args.cpu_rune:
        if list(names) != ["rune"]:
            raise ValueError("--cpu-rune requires just the Rune client")
        os.environ["RUNE_CPU_FIRST"] = "only"
    data = {}
    with ExitStack() as scope:
        log = scope.enter_context((args.out / "private.log").open("w"))
        s = Surface()
        scope.callback(s.conn.close)
        if args.access or args.interrupt:
            os.environ["QT_LINUX_ACCESSIBILITY_ALWAYS_ON"] = "1"
            os.environ["TRIAL_PICK_AX"] = "1"
            scope.enter_context(
                service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately")
            )
            bus = scope.enter_context(accessibility())
        for i, name in enumerate(names):
            row = data[name] = {"phase": "launch"}
            s.move(1115, 721)
            print(name, flush=True, file=log)
            try:
                start = monotonic()
                with child(args.release / name / "run", log, name) as p:
                    h = Native(s, p)
                    wait_for(h.locate, "native 1000 x 640 window", 15)
                    row["phase"] = "paint"
                    wait_for(lambda: near(h.marker(), SOURCE), "initial accent", 6)
                    row["first_ms"] = ms(start)
                    sleep(0.30)
                    if args.access:
                        row["phase"] = "semantics"
                        row["tree"] = inspect_controls(bus, h)
                    elif args.interrupt:
                        row["phase"] = "interrupt"
                        h.interrupt(row, bus, args.assist_first)
                    elif args.pulse:
                        row["phase"] = "key dwell"
                        h.key_dwell(row, bool(i % 2))
                    else:
                        row["phase"] = "layout"
                        h.layout(row, args.out / name if args.pictures else None)
                        h.measure(row, bool(i % 2))
                    row["phase"] = "complete"
            except (
                OSError,
                AssertionError,
                ValueError,
                RuntimeError,
                sp.SubprocessError,
            ) as exc:
                row["failure"] = type(exc).__name__
                traceback.print_exc(file=log)
            log.flush()
            print(
                name,
                row["phase"],
                row.get("failure", ""),
                row.get("changes", ""),
                row.get("tree", ""),
                flush=True,
            )
            (args.out / "results.json").write_text(
                json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n"
            )
    return int(any(v["phase"] != "complete" for v in data.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("release", type=Path)
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--pictures", action="store_true")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--access", action="store_true")
    mode.add_argument("--pulse", action="store_true")
    mode.add_argument("--interrupt", action="store_true")
    p.add_argument("--assist-first", action="store_true")
    p.add_argument("--cpu-rune", action="store_true")
    p.add_argument("clients", nargs="*")
    sys.exit(run(p.parse_intermixed_args()))
