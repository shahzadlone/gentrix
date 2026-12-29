"""Observe the disposable namespace, not just the runtime's layout model."""

from pathlib import Path
import socket
from time import monotonic


def inventory():
    shells = {}
    for entry in Path("/proc").glob("[0-9]*/exe"):
        try:
            if entry.samefile("/bin/bash"):
                tty = (entry.parent / "fd/0").readlink()
                assert str(tty).startswith("/dev/pts/") and tty not in shells.values()
                shells[int(entry.parent.name)] = tty
        except FileNotFoundError:
            continue
    return set(shells)


def grow(port, epoch, count):
    with socket.socket(socket.AF_UNIX) as link:
        link.settimeout(3)
        link.connect("gamma/" + port)
        link.sendall(f"grow-v2 {epoch} {count} {'a' * 32}\n".encode())
        return link.recv(128).decode().strip()


def measure(proc, start, call, do, output, cut_process):
    state = call("gamma")
    epoch = state["epoch"]
    initial = inventory()
    assert initial == {
        call(k)["tabs"][0]["panes"][0]["shell"] for k in ("alpha", "beta", "gamma")
    }
    assert len(initial) == 3
    assert grow("view", epoch, 1) == "observer"
    assert grow("control", call("beta")["epoch"], 1) == "wrong-owner"
    assert grow("control", epoch, 0) == "stale"
    do(state, "split", "blocked", tab=9)
    assert call("gamma", "new", epoch="other")["result"] == "stale"
    assert inventory() == initial
    held = initial.copy()
    times = []
    for idx in range(1, 16):
        if idx % 4 == 0:
            do(state, "split", "blocked", tab=idx // 4)
            assert inventory() == held
        t = monotonic()
        tab = 1 + idx // 4
        state = do(state, "split", tab=tab) if idx % 4 else do(state, "new")
        times.append(round((monotonic() - t) * 1000, 3))
        last = state["tabs"][-1]["panes"][-1]
        assert (
            last["id"] == idx and state["epoch"] == epoch and last["shell"] not in held
        )
        held.add(last["shell"])
        assert inventory() == held
    do(state, "new", "blocked")
    do(state, "split", "blocked", tab=4)
    assert grow("control", epoch, 16) == "limit" and inventory() == held
    do(state, "run", tab=4, pane=15, text="export keep=847; echo slot-$$-$keep")
    output("gamma", f"slot-{last['shell']}-847", 4, 3)
    parked = do(state, "park", tab=4)
    do(parked, "run", "blocked", tab=4, pane=15, text="unset keep")
    cut_process(Path("gamma/node.pid"))
    rebound = call("gamma")
    assert rebound["result"] == "ok" and rebound["epoch"] == epoch, rebound["result"]
    # Node loss revokes every grant, even for panes without a current writer.
    for layout in parked["tabs"]:
        for item in layout["panes"]:
            item["writer"] += 1
    assert rebound["tabs"] == parked["tabs"]
    proc.kill()
    proc.wait(5)
    proc = start("serve")
    recovered = do(state, "recover", tab=4)
    assert recovered["epoch"] == epoch and inventory() == held
    do(state, "run", tab=4, pane=15, text="echo still-$$-$keep")
    output("gamma", f"still-{last['shell']}-847", 4, 3)
    # Exercise the allocation/catalog boundary with an unassigned PTY in beta.
    # No synthetic catalog edit: stop the service, use the actual keeper, then
    # start a new reader without telling it the new pane exists.
    beta = call("beta")
    proc.kill()
    proc.wait(5)
    with socket.socket(socket.AF_UNIX) as link:
        link.settimeout(3)
        link.connect("beta/control")
        link.sendall(f"grow-v2 {beta['epoch']} 1 {'b' * 32}\n".encode())
        assert link.recv(128).decode().strip() == f"grown {beta['epoch']} 1"
    start("serve")
    assert call("beta")["result"] == "offline"
    do(beta, "run", "offline", tab=1, pane=0, text="exit")
    assert len(inventory()) == 19 and call("gamma")["epoch"] == epoch
    return dict(
        initial=len(initial),
        full=len(held),
        grow_ms=times,
        retained=last["shell"],
        epoch=epoch,
        unassigned="offline",
        refusals=["observer", "wrong-owner", "stale", "limit"],
    )
