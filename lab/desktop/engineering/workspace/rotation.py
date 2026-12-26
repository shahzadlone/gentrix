"""Repeatedly remap resident clients on one server. Never substitute the expected input."""

import json
import os
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from select import select
from time import monotonic, sleep

from Xlib import X, XK
from Xlib.ext import xtest
from Xlib.error import BadWindow, BadDrawable
from launch import Session, HOSTS, command, process
from probe import Surface, Host, Run, wait_for, ms
from endurance.probe import fields, hidden


def issue(desk, symbol, hold):
    assert desk.owns_focus(), "lost focus"
    conn = desk.screen.conn
    key = conn.keysym_to_keycode(XK.string_to_keysym(symbol))
    assert key
    xtest.fake_input(conn, X.KeyPress, key)
    conn.flush()
    if hold:
        sleep(0.020)
    xtest.fake_input(conn, X.KeyRelease, key)
    conn.sync()
    # One synthetic press per command. Only measure extra responses; never replay.
    fd = desk.proc.stdout.fileno()
    if not select([fd], [], [], 3)[0]:
        raise TimeoutError("missing key")
    chunk = os.read(fd, 4096)
    if not chunk.endswith(b"\n"):
        raise RuntimeError("incomplete key")
    while select([fd], [], [], 0.050)[0]:
        extra = os.read(fd, 4096)
        if not extra or len(chunk) > 1024:
            raise RuntimeError("input stream")
        chunk += extra
    return chunk.decode().splitlines()


def attempt(s, d, model, stage, name, hold, record, fenced):
    def interior():
        return s.grab(270, 170, 350, 299).tobytes()

    def render(tag):
        if stage:
            stage.render(check=True)
        else:
            d.paint(
                fields(name, 560, tag, model.lines[0] if tag == "Active" else "Parked"),
                (b"", b""),
            )

    record["step"] = "map"
    start = monotonic()
    d.window.map()
    wait_for(lambda: d.window.get_attributes().map_state == X.IsViewable, "mapped", 5)
    render("Active")
    first = interior()
    record["focused_after_paint"] = d.owns_focus()
    d.focus()
    record["first_ms"] = ms(start)
    if fenced:
        # No fixed delay. Make the renderer handle an entire new scene
        # after selecting the window, before issuing the first key.
        render("Active")
        record["fence_ms"] = ms(start) - record["first_ms"]
    record["step"] = "F8"
    record["f8"] = issue(d, "F8", hold)
    if record["f8"] != ["f8"]:
        raise ValueError("F8 receipt")
    assert model.input("f8") and model.parked
    render("Parked")
    parked = interior()
    record["step"] = "F9"
    record["f9"] = issue(d, "F9", hold)
    if record["f9"] != ["f9"]:
        raise ValueError("F9 receipt")
    assert model.input("f9") and not model.parked
    render("Active")
    restored = interior()
    assert model.shells.request("capture", 0) == model.lines[0]
    record["step"] = "interior"
    record["same_at_marker"] = first == restored
    # Compare again after a quiescent period. It never retroactively passes the first check.
    sleep(0.1)
    quiet = interior()
    record["return_changed_late"] = quiet != restored
    record["same_as_reference"] = quiet == record.pop("reference")
    record["covered"] = quiet != parked
    hidden(d)
    record["step"] = "finished"


def main(root, release, keeper, mode, order):
    assert order in ("immediate", "fenced")
    assert os.environ["DISPLAY"] == os.environ[
        "GENTRIX_PRIVATE_DISPLAY"
    ] == ":842" and mode in ("original", "workspace")
    screen = Surface()
    live = {}
    results = {}
    with ExitStack() as stack:
        log = stack.enter_context((root / "private.log").open("w"))
        for name in HOSTS if mode == "workspace" else HOSTS[:-1]:
            app = root / name
            app.mkdir(mode=0o700)
            model = Session(app, keeper, root)
            stack.callback(model.shells.request, "stop")
            stack.callback(model.close)
            model.shells.request("send", 0, data=b"echo rotation-$$\recho incomplete")
            model.shells.wait_for(0, "echo incomplete")
            model.refresh()
            if name == "floem" and mode == "workspace":
                os.environ["FLOEM_FORCE_TINY_SKIA"] = "1"
            proc = stack.enter_context(process(command(name, release), log))
            stage = None
            if mode == "workspace":
                row = {"frames": [], "checks": [], "phase": "return"}
                stage = Run(screen, model, None, row, proc)
                stage.render(check=True)
                d = stage.host
            else:
                d = Host(screen, proc)
                d.paint(fields(name, 560, "Active", model.lines[0]), (b"", b""))
            sleep(0.1)
            reference = screen.grab(270, 170, 350, 299).tobytes()
            hidden(d)
            live[name] = (d, model, stage, reference)
            results[name] = []
        for i in range(6):
            for name, (d, m, stage, reference) in list(live.items()):
                item = {"reference": reference, "hold_ms": 20 if i % 2 == 0 else 0}
                results[name].append(item)
                try:
                    attempt(
                        screen,
                        d,
                        m,
                        stage,
                        name,
                        item["hold_ms"],
                        item,
                        order == "fenced",
                    )
                except (
                    TimeoutError,
                    RuntimeError,
                    ValueError,
                    AssertionError,
                    BadWindow,
                    BadDrawable,
                    OSError,
                    subprocess.SubprocessError,
                ) as exc:
                    item.pop("reference", None)
                    item["error"] = type(exc).__name__
                    print(name, i, item["step"], exc, flush=True)
                    hidden(d)
                    del live[name]
        print(mode, len(live), "completed six rounds", flush=True)
    (root / "results.json").write_text(
        json.dumps(results, separators=(",", ":")) + "\n"
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), *sys.argv[4:])
