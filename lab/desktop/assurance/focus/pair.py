"""Two actual windows. Validate native recipient and lease again at the point of effect."""

import json
import os
import traceback
from pathlib import Path
from select import select
from time import monotonic

from presenter import presenter
from soak import viewport
from trial import elapsed, until
from Xlib import XK, X
from Xlib.ext import xtest


def test(screen, app, views, row, out):
    conn = screen.conn
    code = conn.keysym_to_keycode(XK.string_to_keysym("Down"))
    names = ["Ridge", "Review"]
    pipes = [v.proc.stdout for v in views]
    for source in (0, 1):
        for case in ("steady", "divert", "return", "renew"):
            for policy in ("preflight", "receipt"):
                row["phase"] = case
                positions = [1, 6]
                for i, v in enumerate(views):
                    v.send(viewport(names[i], 0, positions[i]))
                    v.wait(positions[i])
                view = views[source]
                view.focus()
                assert view.owns_focus()
                writer = (source, 0)
                active = writer
                if case in ("divert", "return"):
                    views[1 - source].focus()
                    active = (1 - source, 1)
                    if case == "return":
                        view.focus()
                        active = (source, 2)
                if case == "renew":
                    active = (source, 1)
                # The click-free shortcut should never be replayed in the new view.
                tick = monotonic()
                xtest.fake_input(conn, X.KeyPress, code)
                xtest.fake_input(conn, X.KeyRelease, code)
                conn.sync()
                events = select(pipes, [], [], 3)[0]
                assert len(events) == 1, "wrong receipt count"
                target = pipes.index(events[0])
                assert events[0].readline().strip() == "down"
                ms = elapsed(tick)
                apply = policy == "preflight" or (
                    target == writer[0] and active == writer
                )
                if apply:
                    positions[target] += 1
                for i, v in enumerate(views):
                    v.send(viewport(names[i], 1, positions[i]))
                    v.wait(positions[i])
                assert not select(pipes, [], [], 0)[0]
                row["events"].append(
                    [source, case, policy, target, active[1], ms, positions]
                )
                if app == "qt" and case == "divert" and source == 0:
                    screen.grab(0, 0, 1960, 644).save(
                        out / f"{policy}.webp", lossless=True
                    )
    for view in views:
        view.focus()
        view.key("Up")


def compare(screen, out, clients):
    home = Path.home()
    other = home / "second"
    other.mkdir()
    with (out / "records.jsonl").open("x", buffering=1) as f:
        for app in clients:
            row = {"name": app, "events": [], "phase": "attach"}
            try:
                with presenter(screen, app, viewport("Ridge", 0, 1)) as left:
                    left.window.unmap()
                    screen.conn.sync()
                    os.environ["HOME"] = str(other)
                    with presenter(
                        screen, app, viewport("Review", 0, 6), x=1000
                    ) as right:
                        assert left.window != right.window
                        left.window.map()
                        until(
                            lambda: (
                                left.window.get_attributes().map_state == X.IsViewable
                            ),
                            "left view",
                        )
                        test(screen, app, [left, right], row, out)
                row["phase"] = "complete"
            except (OSError, RuntimeError, AssertionError, ValueError) as exc:
                row["error"] = type(exc).__name__
                traceback.print_exc()
            finally:
                os.environ["HOME"] = str(home)
            print(json.dumps(row, separators=(",", ":")), file=f)
            print(app, row["phase"], len(row["events"]), flush=True)
