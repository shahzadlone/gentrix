"""Nine hours in one resident native workspace. Real shells, a persistent draft and isolated XTEST."""

import os
import json
import sys
from contextlib import ExitStack
from pathlib import Path
from time import monotonic, sleep

from launch import HOSTS, Session, command, process
from probe import Run, Surface, clock, ms, resources


def run(root, release, keeper, name, seconds, interval, samples, log):
    seat = f":{850 + HOSTS.index(name)}"
    if not os.getenv("GENTRIX_PRIVATE_DISPLAY") == os.environ["DISPLAY"] == seat:
        raise ValueError("wrong seat")
    if name == "floem":
        os.environ["FLOEM_FORCE_TINY_SKIA"] = "1"
    with ExitStack() as scope:
        app = Session(root, keeper, root)
        scope.callback(app.shells.request, "stop")
        scope.callback(app.close)
        # Put one unique, unfinished command on the first TTY. The other is an
        # active job even with every window untouched between sample periods.
        app.shells.request("send", 0, data=f"echo {name}-$BASHPID\recho draft".encode())
        app.shells.wait_for(0, "echo draft")
        app.shells.request(
            "send", 1, data=b"i=0; while true; do echo job-$$-$((++i)); sleep 7; done\r"
        )
        app.shells.wait_for(1, "-1\n")
        app.refresh()
        identity = app.lines[0]
        last = 0
        proc = scope.enter_context(process(command(name, release), log))
        screen = Surface()
        row = {"frames": [], "events": [], "checks": [], "phase": "start"}
        stage = Run(screen, app, None, row, proc)
        stage.render(check=True)
        phase = "starting"
        epoch = 0
        began = monotonic()
        previous = began
        print(
            json.dumps(
                dict(event="start", client=name, requested=seconds, interval=interval)
            ),
            file=samples,
            flush=True,
        )
        try:
            while True:
                phase = "restore"
                tick = monotonic()
                if epoch:
                    stage.key("F9", "f9")
                    assert not app.parked
                    stage.render(check=True)
                assert app.lines[0] == identity
                restore = ms(tick)
                phase = "draft"
                stage.key("a", "text a")
                app.shells.wait_for(0, "drafta")
                stage.key("BackSpace", "backspace")
                app.shells.wait_for(0, "draft\n")
                app.refresh()
                assert app.lines[0] == identity
                job = int(
                    [
                        s.strip().rsplit("-", 1)[1]
                        for s in app.lines[1].splitlines()
                        if s.startswith("job-")
                    ][-1]
                )
                if interval > 8 and epoch and monotonic() - previous > 9:
                    assert job > last
                previous = monotonic()
                last = job
                phase = "theme"
                stage.click(103, 799)
                stage.render(check=True)
                phase = "roster"
                stage.click(178 if app.inbox else 220, 382)
                stage.render(check=True)
                phase = "park"
                stage.key("F8", "f8")
                assert app.parked
                stage.render(check=True)
                stage.key("x", "text x")
                assert app.shells.request("capture", 0) == identity
                stamp = monotonic() - began
                print(
                    json.dumps(
                        dict(
                            event="sample",
                            epoch=epoch,
                            seconds=round(stamp, 2),
                            restore_ms=restore,
                            job=job,
                            cycle_ms=ms(tick),
                            max_mae=max(x[1] for x in row["checks"]),
                            cpu_s=round(clock(proc.pid), 2),
                            fds=len(list(Path(f"/proc/{proc.pid}/fd").iterdir())),
                            **resources(proc.pid),
                        ),
                        separators=(",", ":"),
                    ),
                    file=samples,
                    flush=True,
                )
                if stamp >= seconds:
                    break
                for key in ("frames", "events", "checks"):
                    row[key].clear()
                epoch += 1
                sleep(max(0, began + min(seconds, epoch * interval) - monotonic()))
            phase = "return"
            stage.key("F9", "f9")
            stage.render(check=True)
            assert app.lines[0] == identity
        finally:
            if sys.exc_info()[0]:
                print(
                    json.dumps(
                        dict(
                            event="failure",
                            phase=phase,
                            epoch=epoch,
                            reason=sys.exc_info()[0].__name__,
                            seconds=round(monotonic() - began, 2),
                        )
                    ),
                    file=samples,
                    flush=True,
                )
    print(
        json.dumps(
            dict(
                event="finish", epochs=epoch + 1, seconds=round(monotonic() - began, 2)
            )
        ),
        file=samples,
        flush=True,
    )


if __name__ == "__main__":
    root, release, keeper, name, seconds, period = sys.argv[1:]
    with (
        (Path(root) / "samples.jsonl").open("x") as samples,
        (Path(root) / "private.log").open("w") as log,
    ):
        run(
            Path(root),
            Path(release),
            Path(keeper),
            name,
            int(seconds),
            int(period),
            samples,
            log,
        )
