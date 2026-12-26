"""Replay the observed park/return views. Distinguish offered, submitted and visible frames."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from select import select
import subprocess as sp
from time import monotonic, sleep
import traceback

from PIL import Image, ImageChops, ImageStat
from Xlib import X, XK
from Xlib.ext import xtest

from launch import HOSTS, command, process
from probe import Host, Surface, wait_for, clock, ms, gpu_ticks, resources


def pictures(folder):
    loop = [
        f"{phase}{suffix}"
        for phase in ("park", "recover")
        for suffix in [*(f"-{i}" for i in range(1, 10)), ""]
    ]
    for label in loop:
        with Image.open(folder / (label + ".png")) as picture:
            assert picture.size == (1344, 900)
            yield picture.convert("RGB")


def tagged(pix, i):
    # Spread six index bits across three channels. Tolerate one level of dither.
    col = tuple(32 + 64 * ((i >> shift) & 3) for shift in (0, 2, 4))
    frame = pix.convert("RGBA")
    frame.paste(col, (1316, 878, 1326, 888))
    return frame.tobytes()


def visible(surface):
    c = surface.grab(1320, 882, 1, 1).getpixel((0, 0))
    if any(abs(x % 64 - 32) > 4 for x in c):
        return -1
    return sum((x // 64) << shift for x, shift in zip(c, (0, 2, 4)))


def eligible(out, rate, frames, start, mode, proc):
    idx = 0
    while idx < len(frames):
        deadline = start + idx / rate
        delay = deadline - monotonic()
        if delay > 0:
            sleep(delay)
        if mode == "latest":
            idx = min(len(frames) - 1, max(idx, int((monotonic() - start) * rate)))
        tick = ms(start)
        proc.stdin.write(frames[idx])
        proc.stdin.flush()
        out.append([idx, tick, ms(start)])
        idx += 1


def race(h, rate, mode, frames, final, pool):
    s = h.screen
    p = h.proc
    p.stdin.write(tagged(final, 63))
    p.stdin.flush()
    wait_for(lambda: visible(s) == 63, "ready", 5)
    h.focus()
    assert h.owns_focus()
    sent = []
    seen = []
    keys = []
    cpu = clock(p.pid)
    gpu, no_access = gpu_ticks(p.pid)
    start = monotonic() + 0.02
    writer = pool.submit(eligible, sent, rate, frames, start, mode, p)
    pending = None
    while monotonic() < start + 4:
        if writer.done():
            writer.result()
        i = visible(s)
        t = ms(start)
        if 0 <= i < len(frames) and (not seen or seen[-1][0] != i):
            seen.append([i, t])
        if pending is None and len(keys) < 3 and t >= [100, 225, 345][len(keys)]:
            if not h.owns_focus():
                raise AssertionError("focus")
            pending = "abc"[len(keys)]
            code = s.conn.keysym_to_keycode(XK.string_to_keysym(pending))
            key_start = monotonic()
            xtest.fake_input(s.conn, X.KeyPress, code)
            xtest.fake_input(s.conn, X.KeyRelease, code)
            s.conn.sync()
        if select([p.stdout], [], [], 0)[0]:
            msg = p.stdout.readline().decode().strip()
            if msg != "text " + str(pending):
                raise AssertionError(("unexpected key", msg, pending))
            keys.append(ms(key_start))
            pending = None
        if i == len(frames) - 1 and len(keys) == 3:
            break
        sleep(0.001)
    writer.result(timeout=3)
    if not seen or seen[-1][0] != len(frames) - 1 or len(keys) != 3:
        raise TimeoutError((seen[-2:], keys))
    end, denied = gpu_ticks(p.pid)
    common = set(gpu) & set(end)
    gfx = round(sum(end[i] - gpu[i] for i in common) / 1e6, 2) if common else None
    delta = ImageChops.difference(
        s.grab(0, 0, 1344, 870), final.crop((0, 0, 1344, 870))
    )
    error = max(ImageStat.Stat(delta).mean)
    assert error < 1.5
    return dict(
        submitted=sent,
        visible=seen,
        keys=keys,
        cpu_s=round(clock(p.pid) - cpu, 3),
        gpu_ms=gfx,
        unreadable=no_access + denied,
        final_mae=round(error, 6),
    )


def main(out, release, folder, names):
    if not os.environ["DISPLAY"] == os.environ["GENTRIX_PRIVATE_DISPLAY"] or os.environ[
        "DISPLAY"
    ] not in (":754", ":842"):
        raise RuntimeError("private stage required")
    images = list(pictures(folder))
    frames = [tagged(images[i % 20], i) for i in range(60)]
    results = {}
    with (
        (out / "private.log").open("w") as log,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        s = Surface()
        for ix, name in enumerate(names or HOSTS):
            if name not in HOSTS:
                raise ValueError(name)
            if name == "floem":
                os.environ["FLOEM_FORCE_TINY_SKIA"] = "1"
            else:
                os.environ.pop("FLOEM_FORCE_TINY_SKIA", None)
            row = results[name] = {"phase": "attach", "trials": []}
            try:
                with process(command(name, release), log) as proc:
                    h = Host(s, proc)
                    proc.stdin.write(frames[4])
                    proc.stdin.flush()
                    wait_for(h.locate, "attach", 20)
                    wait_for(lambda: visible(s) == 4, "warm", 5)
                    row["before"] = resources(proc.pid)
                    order = [
                        (r, mode) for r in (60, 120) for mode in ("fifo", "latest")
                    ]
                    if ix % 2:
                        order.reverse()
                    for rate, mode in order + order[::-1]:
                        row["phase"] = mode + str(rate)
                        data = race(h, rate, mode, frames, images[-1], pool)
                        row["trials"].append(dict(rate=rate, mode=mode, **data))
                    row["after"] = resources(proc.pid)
                row["phase"] = "complete"
            except (
                RuntimeError,
                AssertionError,
                OSError,
                sp.SubprocessError,
                ValueError,
            ) as exc:
                traceback.print_exc(file=log)
                log.flush()
                row["error"] = type(exc).__name__
                print(name, exc, flush=True)
            print(
                name,
                row["phase"],
                [len(r["visible"]) for r in row["trials"]],
                flush=True,
            )
            (out / "results.json").write_text(
                json.dumps(results, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("out", "release", "folder"):
        p.add_argument(key, type=Path)
    p.add_argument("names", nargs="*")
    main(**vars(p.parse_args()))
