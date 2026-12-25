"""Bounded diagnostic after a missed Down on the resident Swing presenter."""

import json
from time import monotonic

from presenter import presenter
from soak import viewport
from trial import elapsed, until
from Xlib import X


def compare(screen, out, clients, mode):
    with (out / "results.jsonl").open("x", buffering=1) as f:
        for app in clients:
            row = {
                "client": app,
                "mode": mode,
                "cycles": [],
                "planned": 192 if app == "swing" else 24,
            }
            try:
                row["phase"] = "attach"
                with presenter(screen, app, viewport(app, 0, 0)) as view:
                    for i in range(row["planned"]):
                        row["phase"] = "map"
                        view.window.unmap()
                        screen.conn.sync()
                        tick = monotonic()
                        view.window.map()
                        until(
                            lambda: (
                                view.window.get_attributes().map_state == X.IsViewable
                            ),
                            "map",
                        )
                        row["phase"] = "focus"
                        view.focus()
                        if mode == "marker":
                            row["phase"] = "marker"
                            view.send(viewport(app, i, 11))
                            view.wait(11)
                        index = 1 + i % 9
                        row["phase"] = "highlight"
                        view.send(viewport(app, i, index))
                        view.wait(index)
                        ready = elapsed(tick)
                        focused = view.owns_focus()
                        row["phase"] = "down"
                        view.key("Down")
                        row["phase"] = "echo"
                        view.send(viewport(app, i, index + 1))
                        view.wait(index + 1)
                        row["cycles"].append([ready, elapsed(tick), focused])
                row["phase"] = "complete"
            except (TimeoutError, AssertionError, RuntimeError) as e:
                row["failure"] = type(e).__name__
            print(json.dumps(row, separators=(",", ":")), file=f)
            print(mode, app, len(row["cycles"]), row["phase"], flush=True)
