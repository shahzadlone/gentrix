"""Navigate without coordinates. The private accessibility bus must identify the target."""

import argparse
import json
import os
from pathlib import Path
from time import sleep, monotonic
from contextlib import ExitStack

from probe import (
    Native,
    NAMES,
    SOURCE,
    Surface,
    child,
    accessibility,
    service_process,
    wait_for,
    near,
    ms,
)
from semantics import scan, difference, activate, actions


def target(bus, host, label):
    for step in range(9):
        nodes, _ = scan(bus)
        if any(n.focused and label in n.name.casefold() for n in nodes.values()):
            return step
        if step == 8 or not nodes:
            return None
        assert host.owns_focus()
        host.tap("Tab")
        sleep(0.08)


def receipt(host, initial, parked):
    start = monotonic()
    while monotonic() - start < 1.5:
        diff = difference(initial, host.capture())
        if diff > 1 if parked else diff < 0.10:
            return ms(start)
        sleep(0.02)
    return None


def journey(bus, host, mode):
    sleep(0.48)
    initial = host.capture()
    nodes, _ = scan(bus)
    row = {"nodes": len(nodes), "steps": []}
    for i in range(2 if mode == "keyboard" else 6):
        park = i % 2 == 0
        label = "park" if park else "recover"
        step = {"label": label}
        row["steps"].append(step)
        if mode == "keyboard":
            step["tabs"] = target(bus, host, label)
            if step["tabs"] is None:
                break
            assert host.owns_focus()
            host.tap("space")
        else:
            nodes, _ = scan(bus)
            step["result"] = activate(nodes, label)
            if step["result"] != "accepted":
                break
        step["visible_ms"] = receipt(host, initial, park)
        if step["visible_ms"] is None:
            break
        # Does the new state also expose an unambiguous way to reverse it?
        sleep(0.12)
        nodes, _ = scan(bus)
        step["reverse"] = len(actions(nodes, "recover" if park else "park")) == 1
    return row


def main(args):
    if (
        not __debug__
        or os.environ["DISPLAY"] != os.environ["GENTRIX_PRIVATE_DISPLAY"]
        or os.environ["DISPLAY"] not in (":842", ":843", ":845")
    ):
        raise ValueError("private display only")
    os.environ.update(QT_LINUX_ACCESSIBILITY_ALWAYS_ON="1", TRIAL_PICK_AX="1")
    rows = {}
    with ExitStack() as scope:
        s = Surface()
        scope.callback(s.conn.close)
        log = scope.enter_context((args.out / "private.log").open("w"))
        scope.enter_context(
            service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately")
        )
        bus = scope.enter_context(accessibility())
        for name in args.clients or NAMES:
            assert name in NAMES
            rows[name] = {}
            for mode in ("keyboard", "action"):
                wait_for(lambda: not scan(bus)[0], "stale applications", 4)
                s.move(1100, 720)
                with child(args.release / name / "run", log, name) as proc:
                    host = Native(s, proc)
                    wait_for(host.locate, "window", 18)
                    wait_for(lambda: near(host.marker(), SOURCE), "paint", 6)
                    rows[name][mode] = journey(bus, host, mode)
            print(
                name,
                [
                    sum(e.get("visible_ms") is not None for e in x["steps"])
                    for x in rows[name].values()
                ],
                flush=True,
            )
            (args.out / "results.json").write_text(
                json.dumps(rows, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("release", type=Path)
    p.add_argument("clients", nargs="*")
    main(p.parse_args())
