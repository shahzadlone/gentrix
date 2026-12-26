"""Separate the X focus request, the visible selection and the app reply."""

import json
import os
import signal
import traceback
from contextlib import contextmanager
from time import monotonic, sleep

from presenter import presenter
from soak import viewport
from trial import elapsed, until
from Xlib import XK, X
from Xlib.ext import xtest


@contextmanager
def pause(proc, active):
    if not active:
        yield
        return
    proc.send_signal(signal.SIGSTOP)
    try:
        _, status = os.waitpid(proc.pid, os.WUNTRACED)
        assert os.WIFSTOPPED(status)
        yield
    finally:
        proc.send_signal(signal.SIGCONT)


def pulse(view, sink, epoch, case, guarded):
    screen = view.screen
    conn = screen.conn
    index = 1 + epoch % 9
    # Move input away *before* hiding. An unmanaged toolkit can reassign it
    # while it handles UnmapNotify. Record the actual owner, never assume.
    sink.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    conn.sync()
    view.window.unmap()
    until(
        lambda: view.window.get_attributes().map_state == X.IsUnmapped, "hide presenter"
    )
    parked = conn.get_input_focus().focus == sink
    start = monotonic()
    view.window.map()
    until(lambda: view.window.get_attributes().map_state == X.IsViewable, "remap")
    view.request_focus()
    first = view.owns_focus()
    if guarded:
        until(view.owns_focus, "owner")
    if case != "early":
        view.send(viewport("Ridge", epoch, index))
        view.wait(index)
    if case == "divert":
        sink.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        conn.sync()
    issued = elapsed(start)
    before = view.owns_focus()
    key = conn.keysym_to_keycode(XK.string_to_keysym("Down"))
    sent = before or not guarded
    if case == "after":
        # Deterministic last-instant handoff: a preflight query is not atomic.
        sink.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        conn.sync()
    token = epoch
    began = monotonic()
    with pause(view.proc, case == "stall"):
        if sent:
            xtest.fake_input(conn, X.KeyPress, key)
            xtest.fake_input(conn, X.KeyRelease, key)
            conn.sync()
        if case == "stall":
            sleep(0.08)
            # The model replaces a writer before consuming the old reply.
            token += 1
    diverted = 0
    while conn.pending_events():
        event = conn.next_event()
        if event.type == X.KeyPress and event.window == sink and event.detail == key:
            diverted += 1
    response = "withheld"
    if diverted:
        response = "sink"
    elif sent:
        response = (
            view.proc.stdout.readline().strip() if view.poll.select(3) else "absent"
        )
    wait = elapsed(began)
    accepted = response == "down" and (not guarded or token == epoch)
    if not view.owns_focus():
        view.focus()
    target = index + int(accepted)
    view.send(viewport("Ridge", epoch, target))
    view.wait(target)
    return [case, first, before, issued, response, wait, accepted, parked]


def compare(screen, out, clients, mode):
    sink = screen.root.create_window(
        1120,
        100,
        48,
        48,
        0,
        X.CopyFromParent,
        X.InputOutput,
        X.CopyFromParent,
        event_mask=X.KeyPressMask,
    )
    sink.map()
    screen.conn.sync()
    try:
        with (out / "records.jsonl").open("x", buffering=1) as f:
            for app in clients:
                r = {"name": app, "mode": mode, "phase": "start", "events": []}
                try:
                    with presenter(screen, app, viewport("Ridge", 0, 0)) as view:
                        repeats = 80 if app == "swing" else 10
                        cases = ["paint", "early"] * repeats + [
                            "divert",
                            "stall",
                            "after",
                        ] * 3
                        for epoch, case in enumerate(cases):
                            r["phase"] = case
                            event = pulse(view, sink, epoch, case, mode == "verified")
                            r["events"].append(event)
                            if event[4] == "absent":
                                break
                        r["phase"] = "sentinel"
                        view.key("Up")
                        r["sentinel"] = True
                    r["phase"] = "complete"
                except (OSError, RuntimeError, AssertionError, ValueError) as exc:
                    r["error"] = type(exc).__name__
                    traceback.print_exc()
                print(json.dumps(r, separators=(",", ":")), file=f)
                print(
                    app,
                    r["phase"],
                    len(r["events"]),
                    sum(e[4] == "sink" for e in r["events"]),
                    flush=True,
                )
    finally:
        sink.destroy()
