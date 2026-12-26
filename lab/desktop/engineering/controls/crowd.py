"""Fast navigation on a single private display, without sending any off-target keys."""

import json
from contextlib import ExitStack
import argparse
import os
from pathlib import Path
from time import monotonic, sleep

from Xlib import X, XK
from Xlib.ext import xtest


from probe import SOURCE, DIM, Native, child, ms, near, usage, wait_for, NAMES, Surface


def crowded(args, screen, log):
    # Position is a window identity, not solely a color. A compositor may
    # retain the preceding window's image after X has acknowledged focus.
    names = list(NAMES)
    if args.reverse:
        names.reverse()
    data, windows = {}, {}
    with ExitStack() as scope:
        existing = set()
        for number, name in enumerate(names):
            proc = scope.enter_context(child(args.release / name / "run", log, name))
            host = Native(screen, proc)
            wait_for(lambda: host.locate(existing), "new window", 15)
            existing.add(host.window.id)
            wait_for(
                lambda: near(host.marker(), SOURCE) and host.sample()[0] == 0,
                "start",
                6,
            )
            sleep(0.16)
            for pos in range(1, number + 1):
                assert host.owns_focus()
                if args.hold_setup:
                    c = screen.conn
                    code = c.keysym_to_keycode(XK.string_to_keysym("k"))
                    xtest.fake_input(c, X.KeyPress, code)
                    c.flush()
                    sleep(0.020)
                    xtest.fake_input(c, X.KeyRelease, code)
                    c.sync()
                else:
                    host.tap("k")
                wait_for(lambda: host.sample()[0] == pos, f"{name} address {pos}", 1.5)
            data[name] = {"index": number, "visits": [], "covered": {}}
            print("ready", name, number, flush=True)
            windows[name] = host
        screen.move(1115, 721)
        # Put the same cover over every window (no input ownership change).
        cover = screen.root.create_window(
            0,
            0,
            1000,
            640,
            0,
            X.CopyFromParent,
            X.InputOutput,
            X.CopyFromParent,
            background_pixel=0x101412,
        )
        cover.map()
        cover.configure(stack_mode=X.Above)
        screen.conn.sync()
        sleep(0.4)
        with ExitStack() as meters:
            for name, host in windows.items():
                meters.enter_context(usage(host.proc.pid, data[name]["covered"]))
            sleep(2.5)
        cover.destroy()
        screen.conn.sync()
        # Every client is first after a pause once. Alternate down times on
        # crossing the wrap so every client sees each treatment equally.
        for trial in range(len(names)):
            sleep(0.14)
            for name in names[trial:] + names[:trial]:
                host = windows[name]
                row = data[name]
                t = monotonic()
                host.focus()
                focus = ms(t)
                wait_for(lambda: host.sample()[0] == row["index"], "target pixels", 2)
                visible = ms(t)
                assert host.owns_focus(), "no longer focused"
                current = host.marker()
                assert near(current, SOURCE) or near(current, DIM)
                before = near(current, (SOURCE, DIM)[trial % 2])
                dwell = 20 if trial % 2 else 0
                latency = host.key_latency(
                    DIM if near(current, SOURCE) else SOURCE, dwell
                )
                row["visits"].append([focus, visible, dwell, before, latency])
            print("rotation", trial + 1, flush=True)
            (Path(args.out) / "results.json").write_text(
                json.dumps(data, separators=(",", ":")) + "\n"
            )
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("release", type=Path)
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--hold-setup", action="store_true")
    args = p.parse_args()
    if (
        not __debug__
        or os.environ["DISPLAY"] != os.environ["GENTRIX_PRIVATE_DISPLAY"]
        or os.environ["DISPLAY"] not in (":754", ":755", ":845")
    ):
        raise ValueError("run via composition/live/run.sh on a private display")
    with (args.out / "private.log").open("w") as log:
        crowded(args, Surface(), log)
