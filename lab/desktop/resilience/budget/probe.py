"""One fresh controller and presenter per pair of drafts. Run via run.sh."""

import argparse
import json
import mmap
import os
import subprocess
import sys
import traceback
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import monotonic, sleep
from zlib import crc32

import psutil
from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
MATRIX = HERE.parents[1] / "matrix"
sys.path.insert(0, str(MATRIX))
from study import CLIENTS, Guests, Host, Surface, command, process

ORDER = [
    "egui",
    "iced",
    "slint",
    "gpui",
    "dioxus",
    "freya",
    "floem",
    "vizia",
    "rune",
    "electron",
    "qt",
    "gtk",
    "swing",
    "imgui",
    "tk",
]
WIDTHS = (432, 688, 496, 560)
SLOTS = 4
PAIR = 1120 * 448 * 4
CYCLES = 3
WITNESS = os.environ.get("BUDGET_WITNESS") == "1"


def ms(start):
    return round(1000 * (monotonic() - start), 2)


def memory(procs):
    """Point sample. Keep failures distinct from processes that have exited."""
    pss = uss = rss = swap = sampled = denied = 0
    for proc in procs:
        try:
            if not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE:
                continue
            path = Path(f"/proc/{proc.pid}/smaps_rollup")
            values = {
                row.split(":")[0]: int(row.split()[1])
                for row in path.read_text().splitlines()[1:]
            }
            pss += values["Pss"]
            uss += values["Private_Clean"] + values["Private_Dirty"]
            rss += values["Rss"]
            swap += values["SwapPss"]
            sampled += 1
        except PermissionError:
            denied += 1
        except (FileNotFoundError, ProcessLookupError, psutil.NoSuchProcess):
            continue
    return [pss, uss, rss, swap, sampled, denied]


class Cache:
    """Only full-size guest frames. No host pressure, global trim or dummy ballast."""

    def __init__(self):
        self.ring = []
        self.reused = 0

    def add(self, pixels):
        if len(self.ring) == SLOTS:
            slot = self.ring.pop(0)
            self.reused += 1
        else:
            slot = mmap.mmap(-1, PAIR, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS)
        slot.seek(0)
        for pane in pixels:
            slot.write(pane)
        assert slot.tell() == PAIR
        self.ring.append(slot)

    def clear(self):
        for slot in self.ring:
            slot.close()
        self.ring.clear()

    def last(self):
        # Park always follows a 560/560 layout.
        pair = memoryview(self.ring[-1])
        return pair[: PAIR // 2], pair[PAIR // 2 :]


def model(split, parked):
    return [
        str(split),
        "Ridgeline   /   Budget",
        "Parked" if parked else "Two drafts",
        "01   Planning",
        "02   Review",
        "",
        "",
        "Parked" if parked else "",
        *([""] * 21),
        "",
        *([""] * 14),
    ]


def interiors(screen, split):
    frame = screen.grab(224, 60, 1120, 448)
    return [frame.crop((5, 5, split - 5, 443)), frame.crop((split + 5, 5, 1115, 443))]


def verify(host, split, pixels, parked, result, start, capture):
    if parked is not None:
        refs = parked
    else:
        refs = [
            Image.frombytes("RGBA", (w, 448), buf)
            .crop((5, 5, w - 5, 443))
            .convert("RGB")
            for w, buf in zip((split, 1120 - split), pixels, strict=True)
        ]
    sent = host.paint(model(split, parked is not None), pixels)
    marker = monotonic()
    attempts = 0
    while True:
        observed = interiors(host.screen, split)
        errors = [
            max(high for _, high in ImageChops.difference(a, b).getextrema())
            for a, b in zip(refs, observed, strict=True)
        ]
        attempts += 1
        if attempts == 1:
            first = errors
        if max(errors) <= 3 or monotonic() - marker >= 0.9:
            break
        sleep(0.006)
    result.update(ms=ms(start), bytes=sent, first=first, peak=errors, reads=attempts)
    if (
        max(errors) > 3
        or capture.parent.name == "egui"
        and capture.stem
        in ("1.resize3", "1.park", "1.resume", "1.edit", "1.resize3.b", "1.edit.b")
    ):
        host.screen.capture(capture)
    if parked is None:
        result["crc32"] = [crc32(p) for p in pixels]
        if WITNESS:
            result["rgb_span"] = [
                max(high - low for low, high in img.getextrema()) for img in refs
            ]


@contextmanager
def tracked(argv, log, record):
    """Check for lingering descendants following normal exit, not only the root."""
    with process(argv, log) as child:
        try:
            yield child
        finally:
            known = (
                psutil.Process(child.pid).children(recursive=True)
                if child.poll() is None
                else []
            )
            start = monotonic()
    alive = [p for p in known if p.is_running() and p.status() != psutil.STATUS_ZOMBIE]
    while alive and ms(start) < 1200:
        sleep(0.01)
        alive = [
            p for p in alive if p.is_running() and p.status() != psutil.STATUS_ZOMBIE
        ]
    record.append([len(known), len(alive), ms(start)])
    assert not alive, "descendant survived exit"


def trial(args, screen, log, row):
    cache = Cache()
    start = monotonic()
    controller = psutil.Process()
    x = psutil.Process(args.xserver)
    drafts = ["ridge ", "valley "]
    guest = None
    host = None
    close_pages = args.policy in ("evict", "snapshot")
    replay = args.policy in ("keep", "snapshot")

    def sample(label):
        def tree(proc):
            p = psutil.Process(proc.pid)
            return [p, *p.children(recursive=True)]

        desktop = tree(host.proc) if host else []
        pages = tree(guest.proc) if guest else []
        if pages:
            assert set(guest.pids) <= {p.pid for p in pages}
        row["samples"][label] = [
            ms(start),
            len(cache.ring),
            memory(desktop),
            memory([controller]),
            memory(pages),
            memory([x]),
        ]

    def launch(stack):
        return Guests(
            stack.enter_context(
                tracked(
                    [
                        os.environ["TRIAL_ELECTRON"],
                        "--ozone-platform=x11",
                        str(MATRIX / "guests.cjs"),
                    ],
                    log,
                    row["guest_exits"],
                )
            )
        )

    def capture(label):
        return args.out / args.app / f"{label}.webp"

    def fresh(label, width, key=None, since=None):
        row["stage"] = label
        t = since if since is not None else monotonic()
        guest.update([0, 1], width, drafts, key=key)
        record = row["frames"][label] = {"width": width, "guest_ms": ms(t)}
        verify(host, width, guest.pixels, None, record, t, capture(label))
        cache.add(guest.pixels)
        guest.pixels = [b"", b""]

    def witness(label):
        if WITNESS:
            fresh(label + ".a", 560)
            fresh(label + ".b", 560)

    def park(label):
        row["stage"] = label
        t = monotonic()
        guest.park(True)
        record = row["frames"][label] = {"width": 560}
        verify(host, 560, (b"", b""), blank, record, t, capture(label))

    with ExitStack() as lifetime:
        lifetime.callback(cache.clear)
        proc = lifetime.enter_context(
            tracked(command(args.app, args.release), log, row["desktop_exit"])
        )
        host = Host(screen, proc)
        host.paint(model(560, True), (b"", b""))
        sleep(0.20)
        blank = interiors(screen, 560)
        sample("empty")
        row["stage"] = "launch"
        renderer = lifetime.enter_context(ExitStack())
        t = monotonic()
        guest = launch(renderer)
        fresh("open", 560, since=t)
        sample("open")
        for i in range(1, CYCLES + 1):
            for n, width in enumerate(WIDTHS):
                label = f"{i}.resize{n}"
                fresh(label, width, chr(97 + n + 4 * (i - 1)))
                sample(label)
            witness(f"{i}.resize3")
            checkpoint = drafts.copy()
            old = guest.pids.copy()
            park(f"{i}.park")
            sample(f"{i}.hidden")
            if not replay:
                cache.clear()
            elif args.policy == "snapshot":
                while len(cache.ring) > 1:
                    cache.ring.pop(0).close()
            sample(f"{i}.cache")
            if close_pages:
                renderer.close()
                guest = None
            sleep(0.12)
            sample(f"{i}.settled")
            label = f"{i}.resume"
            row["stage"] = label
            t = monotonic()
            if guest:
                guest.park(False)
            if replay:
                record = row["frames"][label] = {"width": 560, "guest_ms": ms(t)}
                verify(host, 560, cache.last(), None, record, t, capture(label))
            else:
                if not guest:
                    guest = launch(renderer)
                fresh(label, 560, since=t)
            assert drafts == checkpoint
            t = monotonic()
            if not guest:
                guest = launch(renderer)
            fresh(f"{i}.edit", 560, "z", since=t)
            witness(f"{i}.edit")
            assert drafts == [d + "z" for d in checkpoint]
            assert all(
                (a != b) == close_pages for a, b in zip(old, guest.pids, strict=True)
            )
            row["checkpoints"].append([list(map(len, drafts)), old == guest.pids])
            sample(f"{i}.edited")
        park("close")
        sample("hidden")
        cache.clear()
        sample("uncached")
        renderer.close()
        guest = None
        sample("released")
        sleep(0.45)
        sample("rest")
        row["reused"] = cache.reused
    host = None
    sample("exited")
    row["stage"] = "complete"


def run(args):
    out = args.out / args.app
    out.mkdir()
    home = Path(os.environ["HOME"]) / args.app
    home.mkdir()
    os.environ["HOME"] = os.environ["TMPDIR"] = str(home)
    row = {
        "stage": "desktop",
        "frames": {},
        "samples": {},
        "checkpoints": [],
        "guest_exits": [],
        "desktop_exit": [],
    }
    screen = Surface()
    try:
        with (out / "private.log").open("w") as log:
            trial(args, screen, log, row)
    except (
        OSError,
        ValueError,
        RuntimeError,
        AssertionError,
        subprocess.SubprocessError,
        psutil.Error,
    ) as exc:
        row["error"] = type(exc).__name__
        traceback.print_exc()
    finally:
        screen.conn.close()
        (out / "result.json").write_text(json.dumps(row) + "\n")
    print(
        args.app,
        row["stage"],
        [k for k, v in row["frames"].items() if "peak" in v and max(v["peak"]) > 3],
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("release", type=Path)
    p.add_argument("policy", choices=("keep", "evict", "snapshot", "redraw"))
    p.add_argument("out", type=Path)
    p.add_argument("xserver", type=int)
    p.add_argument("clients", nargs="*")
    p.add_argument("--app", choices=CLIENTS)
    args = p.parse_args()
    display = ":783" if args.policy in ("keep", "snapshot") else ":784"
    if (
        not __debug__
        or os.environ.get("DISPLAY") != display
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != display
        or set(args.clients) - set(CLIENTS)
    ):
        p.error("use run.sh with release clients")
    if args.app:
        run(args)
    else:
        order = args.clients or (ORDER if display == ":783" else ORDER[::-1])
        for name in order:
            subprocess.run([sys.executable, *sys.argv[:5], "--app", name], check=True)
        (args.out / "order.json").write_text(json.dumps(order) + "\n")
