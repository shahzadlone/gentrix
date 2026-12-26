"""Compare AT-SPI events and fresh object queries against XTest-driven pane state."""

import argparse
import json
import os
import sys
import traceback
from contextlib import ExitStack
from pathlib import Path
from select import select
from subprocess import SubprocessError
from time import sleep

import dbus
from PIL import ImageChops
from Xlib import X

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
sys.path[:0] = [str(LAB / "matrix"), str(LAB / "integrated"), str(LAB)]
from input.probe import type_keys
from observer import Signals, prop, retained, scan, tally
from study import (
    CLIENTS,
    Host,
    Surface,
    Workspace,
    accessibility,
    command,
    process,
    service_process,
    wait_for,
    workspace,
)

PANES = ("Ridgeline", "Review")
TOKENS = ("plum", "quay", "plumx", "quayz", "pjmx", "wren", "wrenk")


class Projection(Host):
    cover = False

    def paint(self, fields, pixels):
        if self.cover:
            # Seven workspace fields precede the two eleven-line panes.
            for index in (17, 28):
                assert fields[index].startswith("Draft    ")
                fields[index] = ""
        return super().paint(fields, pixels)


def reply(proc):
    if not select([proc.stdout], [], [], 4)[0]:
        raise TimeoutError("field response")
    return json.loads(proc.stdout.readline())


def matches(nodes, text):
    return {address for address, node in nodes.items() if node.contains(text)}


def observe(bus, listener, row, stage, operation):
    row["stage"] = stage
    listener.drain()
    operation()
    sleep(0.24)
    events = listener.drain()
    nodes, missing = scan(bus)
    sample = row["steps"][stage] = {
        "nodes": len(nodes),
        "missing": missing,
        "events": tally(events),
        "focus": sorted(n.role for n in nodes.values() if n.focused),
        "tokens": {
            token: len(found) for token in TOKENS if (found := matches(nodes, token))
        },
        "editing": [
            i
            for i, title in enumerate(PANES)
            if matches(nodes, f"Gents / {title} · Editing")
        ],
        "status": [
            i
            for i, title in enumerate(PANES)
            if matches(nodes, "Structured / " + title)
        ],
    }
    return sample, events, nodes


def host_trial(bus, listener, desk, row):
    screen = desk.host.screen
    desk.drafts[:] = ["plum", "quay"]
    for stage, key, pane, drafts in (
        ("open", None, 0, ["plum", "quay"]),
        ("right", "2", 1, ["plum", "quay"]),
        ("repeat", "2", 1, ["plum", "quay"]),
        ("append_right", "z", 1, ["plum", "quayz"]),
        ("left", "1", 0, ["plum", "quayz"]),
        ("append_left", "x", 0, ["plumx", "quayz"]),
    ):
        area = (224 + 560 * pane, 428 if key in ("x", "z") else 60, 560, 80)
        before = screen.grab(*area)
        sample, events, nodes = observe(
            bus,
            listener,
            row,
            stage,
            (lambda key=key: desk.press(key)) if key else desk.draw,
        )
        assert desk.active == pane and desk.drafts == drafts and desk.host.owns_focus()
        sample["paint"] = (
            ImageChops.difference(before, screen.grab(*area)).getbbox() is not None
        )
        targets = matches(nodes, drafts[pane])
        if key not in ("x", "z"):
            targets = matches(nodes, f"Gents / {PANES[pane]} · Editing") | matches(
                nodes, "Structured / " + PANES[pane]
            )
        sample["target_events"] = tally(events, targets)
        related = targets | matches(nodes, drafts[pane])
        sample["marked"] = sorted(
            nodes[a].role for a in related if nodes[a].focused or nodes[a].selected
        )
    address = next((a for a, n in nodes.items() if n.text and "plumx" in n.text), None)
    if address:
        outcome = {}
        sample, events, after = observe(
            bus,
            listener,
            row,
            "native_range",
            lambda: outcome.update(nodes[address].select("plumx", 1, 3)),
        )
        offset = nodes[address].text.index("plumx")
        try:
            outcome["settled"] = (
                address in after
                and after[address].selection() == [offset + 1, offset + 3]
                and after[address].reader.GetText(offset + 1, offset + 3, timeout=1)
                == "lu"
            )
        except dbus.DBusException as exc:
            outcome["settled_error"] = exc.get_dbus_name().split(".")[-1]
        sample["attempt"] = outcome
        sample["target_events"] = tally(events, {address})
    return matches(nodes, "plumx") | matches(nodes, "quayz")


def editor_trial(bus, listener, desk, row, log, held):
    host = desk.host
    screen = host.screen
    with process([sys.executable, str(HERE / "fields.py"), *desk.drafts], log) as proc:
        window = screen.conn.create_resource_object("window", reply(proc))
        wait_for(
            lambda: window.get_attributes().map_state == X.IsViewable, "entry window"
        )
        g = window.get_geometry()
        assert (g.x, g.y, g.width, g.height) == (224, 428, 1120, 80)

        def focus():
            window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
            screen.conn.sync()

        def keys(*names):
            assert screen.conn.get_input_focus().focus == window
            type_keys(screen, names)

        def checkpoint(stage, operation, pane, drafts, selection=None):
            sample, events, nodes = observe(bus, listener, row, stage, operation)
            proc.stdin.write(b"?\n")
            proc.stdin.flush()
            state = reply(proc)
            assert [s["text"] for s in state] == drafts and [
                s["focus"] for s in state
            ] == [pane == 0, pane == 1], state
            assert screen.conn.get_input_focus().focus == window
            if selection is not None:
                assert state[pane]["range"] == selection, state
            ids = [
                next(
                    a
                    for a, n in nodes.items()
                    if n.editable and n.name == title + " reply"
                )
                for title in PANES
            ]
            field = nodes[ids[pane]]
            sample["target_events"] = tally(events, {ids[pane]})
            sample["field"] = {
                "focus": field.focused and not nodes[ids[1 - pane]].focused,
                "text": all(nodes[a].text == s["text"] for a, s in zip(ids, state)),
                "range": field.selection() == state[pane]["range"],
                "caret": int(prop(field.obj, "Text", "CaretOffset"))
                == state[pane]["caret"],
            }
            return field

        wait_for(
            lambda: (
                sum(
                    n.editable and n.name.endswith(" reply")
                    for n in scan(bus)[0].values()
                )
                == 2
            ),
            "both entries on AT-SPI",
            3,
        )
        left = checkpoint("overlap", focus, 0, desk.drafts)
        outcome = {}
        checkpoint(
            "at_range",
            lambda: outcome.update(left.select("plumx", 1, 3)),
            0,
            desk.drafts,
            [1, 3],
        )
        row["steps"]["at_range"]["attempt"] = outcome
        checkpoint("replace", lambda: keys("j"), 0, ["pjmx", "quayz"], [])
        checkpoint("tab", lambda: keys("Tab"), 1, ["pjmx", "quayz"])
        checkpoint("collapse", lambda: keys("End"), 1, ["pjmx", "quayz"], [])
        checkpoint("all", lambda: keys("Control_L+a"), 1, ["pjmx", "quayz"], [0, 5])
        checkpoint("rewrite", lambda: keys(*"wren"), 1, ["pjmx", "wren"], [])
        host.cover = True
        desk.active = 1
        checkpoint("clear", desk.draw, 1, ["pjmx", "wren"], [])
        row["cleared_handles"] = retained(bus, held, ("plumx", "quayz"))
        proc.stdin.write(b"?\n")
        proc.stdin.flush()
        desk.drafts[:] = [s["text"] for s in reply(proc)]
    host.cover = False
    host.focus()
    _, _, nodes = observe(bus, listener, row, "commit", desk.draw)
    retained_ids = matches(nodes, "pjmx") | matches(nodes, "wren")

    def toggle():
        # The matrix's built-in F8 handler assumes a guest. There are none here.
        assert host.press("F8") == "f8"
        desk.parked = not desk.parked
        desk.draw()

    sample, _, parked = observe(bus, listener, row, "park", toggle)
    sample["parked"] = bool(matches(parked, "Workspace parked"))
    row["parked_handles"] = retained(bus, retained_ids, ("pjmx", "wren"))
    if held or retained_ids:
        sleep(1)
        row["later_handles"] = retained(bus, retained_ids, ("pjmx", "wren"))
        row["earlier_handles"] = retained(bus, held, ("plumx", "quayz"))
    observe(bus, listener, row, "recover", toggle)
    observe(bus, listener, row, "handoff", lambda: desk.press("k"))
    assert host.owns_focus() and desk.active == 1 and desk.drafts == ["pjmx", "wrenk"]


def run(args):
    if (
        not __debug__
        or os.getenv("DISPLAY") not in (":821", ":822", ":823", ":824")
        or os.getenv("DISPLAY") != os.getenv("GENTRIX_PRIVATE_DISPLAY")
        or Path.cwd() != Path.home()
    ):
        sys.exit("use the private launcher")
    records = {}
    with ExitStack() as stack:
        screen = Surface()
        stack.callback(screen.conn.close)
        log = stack.enter_context((args.out / "private.log").open("w"))
        stack.enter_context(
            service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately")
        )
        bus = stack.enter_context(accessibility())
        listener = Signals()
        stack.callback(listener.bus.close)
        jobs = [stack.enter_context(workspace(None, log)) for _ in range(4)]
        for app in args.clients or CLIENTS:
            row = records[app] = {"stage": "launch", "steps": {}}
            try:
                wait_for(lambda: not scan(bus)[0], "old accessible client", 3)
                with process(command(app, args.packages), log) as client:
                    desk = Workspace(Projection(screen, client), jobs, None)
                    held = host_trial(bus, listener, desk, row)
                    editor_trial(bus, listener, desk, row, log, held)
                row["stage"] = "complete"
            except (
                AssertionError,
                OSError,
                RuntimeError,
                ValueError,
                StopIteration,
                SubprocessError,
                dbus.DBusException,
            ) as exc:
                traceback.print_exc(file=log)
                row["failure"] = type(exc).__name__
            log.flush()
            print(app, row["stage"], row.get("failure", ""), flush=True)
            encoded = json.dumps(records, indent=2)
            assert not any(
                x in encoded for x in ("/home/", "/tmp/", "/run/", "@", "://")
            )
            (args.out / "results.json").write_text(encoded + "\n")
    return int(any(r["stage"] != "complete" for r in records.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("clients", nargs="*")
    args = parser.parse_args()
    if not set(args.clients) <= set(CLIENTS):
        parser.error("matrix client names only")
    sys.exit(run(args))
