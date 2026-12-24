"""Keep the same presenters alive overnight. Never launch agent or account sessions."""

import json
import os
from contextlib import ExitStack
from pathlib import Path
from subprocess import TimeoutExpired
from time import monotonic, sleep, time

from measure import cpu_sample
from presenter import presenter
from trial import elapsed, resources, until
from Xlib import X
from Xlib.error import BadWindow


def viewport(app, epoch, row):
    return (
        "\t".join(
            [
                str(row),
                f"Gentrix   /   {app}   /   resident view",
                f"Window {epoch}     ·     12 visible rows",
                "Local sample   /   no agents or network",
                *(
                    f"{i + 1:2}      Trail {epoch * 12 + i:07}        {1230 + i * 41} m"
                    for i in range(12)
                ),
            ]
        )
        + "\n"
    )


def monitor(screen, out, clients, seconds, interval):
    if seconds < 1 or interval < 1 or not clients or len(set(clients)) != len(clients):
        raise ValueError("positive durations and unique clients required")
    active = {}
    failures = []
    start = monotonic()
    with (out / "samples.jsonl").open("x", buffering=1) as log:

        def record(app, event, **values):
            line = dict(
                client=app, event=event, seconds=round(monotonic() - start, 3), **values
            )
            print(json.dumps(line, separators=(",", ":")), file=log)

        def fail(app, phase, exc):
            failures.append(app)
            record(app, "failure", phase=phase, error=type(exc).__name__)
            print(app, phase, repr(exc), flush=True)

        def hide(view):
            view.window.unmap()
            screen.conn.sync()

        def sample(app, view, epoch):
            pid = view.proc.pid
            if view.proc.poll() is not None:
                raise RuntimeError("client exited")
            tick = monotonic()
            view.window.map()
            until(
                lambda: view.window.get_attributes().map_state == X.IsViewable, "remap"
            )
            view.focus()
            # Two different selections prevent a retained highlight from passing.
            index = 1 + epoch % 9
            view.send(viewport(app, epoch, index))
            view.wait(index)
            resumed = elapsed(tick)
            tick = monotonic()
            view.key("Down")
            view.send(viewport(app, epoch, index + 1))
            view.wait(index + 1)
            key = elapsed(tick)
            hide(view)
            ticks = cpu_sample(pid)
            record(
                app,
                "sample",
                epoch=epoch,
                remap_ms=resumed,
                key_ms=key,
                cpu_seconds=round(sum(ticks.values()) / os.sysconf("SC_CLK_TCK"), 3),
                fds=len(list(Path(f"/proc/{pid}/fd").iterdir())),
                **resources(pid),
            )

        def close(app, scope):
            try:
                scope.close()
            except (TimeoutError, TimeoutExpired, OSError, RuntimeError) as exc:
                fail(app, "close", exc)

        record(
            "host",
            "start",
            utc=time(),
            requested_seconds=seconds,
            interval=interval,
            clients=list(clients),
        )
        try:
            for app in clients:
                scope = ExitStack()
                try:
                    view = scope.enter_context(
                        presenter(screen, app, viewport(app, 0, 0))
                    )
                    hide(view)
                    active[app] = (scope, view)
                    record(app, "attached")
                except (
                    TimeoutError,
                    TimeoutExpired,
                    OSError,
                    RuntimeError,
                    AssertionError,
                    BadWindow,
                ) as exc:
                    fail(app, "attach", exc)
                    close(app, scope)
            epoch = 0
            began = monotonic()
            while active:
                for app, (scope, view) in list(active.items()):
                    try:
                        sample(app, view, epoch)
                    except (
                        TimeoutError,
                        TimeoutExpired,
                        OSError,
                        RuntimeError,
                        AssertionError,
                        BadWindow,
                    ) as exc:
                        fail(app, "sample", exc)
                        close(app, scope)
                        del active[app]
                epoch += 1
                due = began + min(epoch * interval, seconds)
                if monotonic() >= began + seconds:
                    break
                sleep(max(0, due - monotonic()))
        finally:
            for app, (scope, _) in active.items():
                close(app, scope)
        record("host", "finish", epochs=epoch, failed=sorted(set(failures)))
        if failures:
            raise RuntimeError(f"failed: {sorted(set(failures))}")
