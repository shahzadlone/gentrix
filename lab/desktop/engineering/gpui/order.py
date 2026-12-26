"""Interleave real XTEST key and pointer events on the private controls seat."""

import json
import os
from pathlib import Path
import sys
from time import sleep, monotonic

from Xlib import X
from Xlib.ext import xtest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "controls"))
from probe import (
    Native,
    Surface,
    SOURCE,
    POSITIONS,
    child,
    ms,
    near,
    wait_for,
    changed,
    accessibility,
    service_process,
)
from semantics import scan, activate

# Exercise a consumed key with and without visible motion, and a non-command key.
# Each case has a defined expected action; a miss must not shift later labels.
CASES = {
    "hold": True,
    "key-before": True,
    "key-after": True,
    "unbound": True,
    "marker": True,
    "cursor": True,
    "move-after-key": True,
    "key-after-move": True,
    "drag-out": False,
    "drag-in": False,
    "secondary": False,
    "other-control": False,
}


def witness(h):
    # Selection and caret changes affect the body. Compare only the invariant
    # title strip against both known states, and reject ambiguous captures.
    h.action("split")
    live = h.capture()
    shelf = h.action("park")
    h.action("park")
    area = (230, 82, 980, 147)
    separation = changed(live, shelf, area)
    assert separation > 400

    def parked():
        frame = h.capture()
        a, b = (changed(pic, frame, area) for pic in (live, shelf))
        if min(a, b) > separation * 0.1 or max(a, b) < separation * 0.9:
            raise AssertionError(("ambiguous title", a, b, separation))
        return a > b

    assert not parked()
    return parked


def gesture(h, case, state, parked):
    c = h.screen.conn
    x, y = POSITIONS["park"]
    button = 3 if case == "secondary" else 1

    def send(event):
        xtest.fake_input(c, event, button)
        c.sync()

    def motion():
        h.tap("k")
        c.sync()

    initial = h.sample()[0]
    assert initial is not None and h.owns_focus()
    h.screen.move(x, 522 if case == "drag-in" else y)
    if case == "key-before":
        motion()
    sleep(0.025)
    send(X.ButtonPress)
    try:
        sleep(0.023)
        if case == "key-after-move":
            h.screen.move(x + 2, y)
        if case in (
            "move-after-key",
            "key-after-move",
            "cursor",
            "drag-out",
            "drag-in",
        ):
            motion()
        if case == "marker":
            h.tap("j")
        if case == "unbound":
            h.tap("q")
        if case == "move-after-key":
            h.screen.move(x + 2, y)
        if case == "drag-out":
            h.screen.move(x, 522)
        if case == "drag-in":
            h.screen.move(x, y)
        if case == "other-control":
            h.screen.move(*POSITIONS["split"])
        sleep(0.055)
        before_up = state()
    finally:
        t = monotonic()
        send(X.ButtonRelease)
    if case == "key-after":
        motion()
    sleep(0.15)
    after_up = state()
    end = h.sample()[0]
    moves = int(
        case
        in (
            "key-before",
            "key-after",
            "move-after-key",
            "key-after-move",
            "cursor",
            "drag-out",
            "drag-in",
        )
    )
    return dict(
        case=case,
        was_parked=parked,
        before_up=before_up,
        after_up=after_up,
        elapsed_ms=ms(t),
        cursor_delta=None if end is None else (end - initial) % 16,
        ok=(
            before_up == parked
            and after_up == (parked ^ CASES[case])
            and end == (initial + moves) % 16
        ),
    )


def takeover(h, bus, state):
    # The original gesture must not activate the reverse action created
    # by a second input source while the physical button remains down.
    was = state()
    h.screen.move(*POSITIONS["park"])
    sleep(0.05)
    xtest.fake_input(h.screen.conn, X.ButtonPress, 1)
    h.screen.conn.sync()
    try:
        sleep(0.05)
        nodes, _ = scan(bus)
        outcome = activate(nodes, "recover" if was else "park")
        sleep(0.25)
        interim = state()
    finally:
        xtest.fake_input(h.screen.conn, X.ButtonRelease, 1)
        h.screen.conn.sync()
    sleep(0.2)
    after = state()
    return dict(
        case="takeover",
        was_parked=was,
        before_up=interim,
        after_up=after,
        result=outcome,
        ok=outcome == "accepted" and interim != was and after == interim,
    )


def main(out, release, *names):
    if (
        not __debug__
        or os.environ["DISPLAY"] not in (":754", ":755", ":842")
        or os.environ["DISPLAY"] != os.environ["GENTRIX_PRIVATE_DISPLAY"]
    ):
        raise ValueError("private test seat required")
    s = Surface()
    result = {}
    os.environ.update(QT_LINUX_ACCESSIBILITY_ALWAYS_ON="1", TRIAL_PICK_AX="1")
    with (
        (out / "private.log").open("w") as log,
        service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"),
        accessibility() as bus,
    ):
        for name in names:
            s.move(1120, 730)
            with child(release / name / "run", log, name) as p:
                h = Native(s, p)
                wait_for(h.locate, "window", 15)
                wait_for(lambda: near(h.marker(), SOURCE), "paint", 6)
                sleep(0.32)
                state = witness(h)
                rows = result[name] = []
                for order in (list(CASES), list(reversed(CASES))):
                    for case in order:
                        rows.append(gesture(h, case, state, state()))
                rows.extend(takeover(h, bus, state) for _ in range(2))
                print(
                    name,
                    len(rows),
                    [r["case"] for r in rows if not r["ok"]],
                    flush=True,
                )
                (out / "results.json").write_text(
                    json.dumps(result, separators=(",", ":")) + "\n"
                )
    s.conn.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:])
