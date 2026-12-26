"""Cycle real matrix windows on one private display, never an interactive seat."""

import argparse
import json
import os
import subprocess
import sys
import traceback
from contextlib import ExitStack
from pathlib import Path
from time import monotonic, sleep

from Xlib import X
from Xlib.error import BadWindow, BadDrawable

LAB = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LAB))
from effects.replay import CLIENTS, Host, Surface, command, process, wait_for
from engineering.shells import Shells
from trial import resources
from measure import cpu_sample


def fields(label, split, state, content):
    lines = content.strip().splitlines()[-10:]
    lines += [""] * (10 - len(lines))
    return [
        str(split),
        "Gentrix · " + label,
        state,
        "Build",
        "Review",
        "Checks",
        "History",
        "Terminal",
        *lines,
        "Review",
        *lines[::-1],
        "Session",
        *lines,
        *[""] * 4,
    ]


def hidden(desk):
    desk.window.unmap()
    desk.screen.conn.sync()


def elapsed(t):
    return round((monotonic() - t) * 1000, 2)


def run(args, screen, log, samples, scope):
    seat = ":845" if args.after_paint else ":843"
    if (
        os.environ.get("GENTRIX_PRIVATE_DISPLAY") != seat
        or os.environ.get("DISPLAY") != seat
    ):
        raise ValueError(f"private seat {seat} required")
    clients = args.clients or CLIENTS
    runtime = Shells.start(args.root / "owner", args.keeper, len(clients), args.root)
    scope.callback(runtime.request, "stop")
    start = monotonic()
    active = {}

    def record(client, event, **values):
        print(
            json.dumps(
                dict(
                    client=client,
                    event=event,
                    seconds=round(monotonic() - start, 3),
                    **values,
                ),
                separators=(",", ":"),
            ),
            file=samples,
            flush=True,
        )

    def failed(client, stage, error):
        record(client, "failure", stage=stage, reason=type(error).__name__)
        traceback.print_exc(file=log)
        log.flush()
        print(client, stage, error, flush=True)

    errors = (
        OSError,
        RuntimeError,
        AssertionError,
        subprocess.SubprocessError,
        ValueError,
        BadWindow,
        BadDrawable,
    )
    record(
        "host",
        "start",
        clients=clients,
        requested=args.seconds,
        interval=args.interval,
        focus="after-paint" if args.after_paint else "map",
    )
    for i, name in enumerate(clients):
        group = ExitStack()
        try:
            runtime.request("resize", i, 68, 16)
            runtime.request(
                "send",
                i,
                data=f"export LABEL={name}; counter=0; echo $LABEL:$$\r".encode(),
            )
            initial = runtime.wait_for(i, name + ":")
            identity = next(
                s.strip()
                for s in initial.splitlines()
                if s.strip().startswith(name + ":")
            )
            proc = group.enter_context(process(command(name, args.release), log))
            desk = Host(screen, proc)
            desk.paint(fields(name, 560, "Attached", initial), (b"", b""))
            hidden(desk)
            active[name] = (group, i, desk, identity)
        except errors as exc:
            failed(name, "attach", exc)
            try:
                group.close()
            except errors as e:
                failed(name, "close", e)

    def remove(name):
        group, *_ = active.pop(name)
        try:
            group.close()
        except errors as e:
            failed(name, "close", e)

    def finish():
        for name in list(active):
            remove(name)

    scope.callback(finish)
    print("Running", len(active), "clients", flush=True)
    began = monotonic()
    epoch = 0
    while active:
        for name, (group, i, desk, identity) in list(active.items()):
            stage = "focus"
            try:
                tick = monotonic()
                desk.window.map()
                wait_for(
                    lambda: desk.window.get_attributes().map_state == X.IsViewable,
                    "mapped",
                    5,
                )
                if not args.after_paint:
                    desk.focus()
                stage = "send"
                runtime.request(
                    "send", i, data=b"((counter+=1)); echo $LABEL:$$:$counter\r"
                )
                value = f"{identity}:{epoch + 1}"
                text = runtime.wait_for(i, value + "\n")
                split = 448 if (i + epoch) % 2 else 672
                stage = "scene"
                desk.paint(fields(name, split, "Active", text), (b"", b""))
                before = screen.grab(245, 78, 390, 390).tobytes()
                had_focus = desk.owns_focus()
                if args.after_paint:
                    stage = "focus after paint"
                    desk.focus()
                restore_ms = elapsed(tick)
                stage = "park"
                tick = monotonic()
                desk.press("F8")
                key_ms = elapsed(tick)
                runtime.request("park", i)
                desk.paint(fields(name, 560, "Parked", "Parked"), (b"", b""))
                covered = screen.grab(245, 78, 390, 390).tobytes()
                assert covered != before, "covered view still matches"
                stage = "resume"
                desk.press("F9")
                runtime.request("resume", i)
                restored = runtime.request("capture", i)
                assert text == restored, "changed while parked"
                desk.paint(fields(name, split, "Active", restored), (b"", b""))
                wait_for(
                    lambda: screen.grab(245, 78, 390, 390).tobytes() == before,
                    "same pane interior",
                    3,
                )
                hidden(desk)
                pid = desk.proc.pid
                record(
                    name,
                    "sample",
                    epoch=epoch,
                    focused_at_paint=had_focus,
                    restore_ms=restore_ms,
                    key_ms=key_ms,
                    park_return_ms=elapsed(tick),
                    cpu=round(
                        sum(cpu_sample(pid).values()) / os.sysconf("SC_CLK_TCK"), 2
                    ),
                    fds=len(list(Path(f"/proc/{pid}/fd").iterdir())),
                    **resources(pid),
                )
            except errors as exc:
                failed(name, stage, exc)
                remove(name)
        epoch += 1
        if monotonic() - began >= args.seconds or not active:
            break
        sleep(max(0, began + min(epoch * args.interval, args.seconds) - monotonic()))
    survivors = list(active)
    finish()
    record("host", "finish", epochs=epoch, survivors=survivors)
    print("Complete", epoch, "epochs", survivors, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for a in ("root", "release", "keeper"):
        p.add_argument(a, type=Path)
    p.add_argument("clients", nargs="*")
    p.add_argument("--seconds", type=int, default=9 * 3600)
    p.add_argument("--interval", type=int, default=120)
    p.add_argument("--after-paint", action="store_true")
    args = p.parse_args()
    assert (
        set(args.clients) <= set(CLIENTS)
        and len(set(args.clients)) == len(args.clients)
        and args.interval > 0
        and args.seconds >= 0
    )
    with (
        (args.root / "private.log").open("w") as log,
        (args.root / "samples.jsonl").open("x") as out,
        ExitStack() as scope,
    ):
        screen = Surface()
        scope.callback(screen.conn.close)
        run(args, screen, log, out, scope)
