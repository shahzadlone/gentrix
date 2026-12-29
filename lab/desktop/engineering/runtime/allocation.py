"""Kill the coordinator on either side of each durable/PTY boundary."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from signal import SIGKILL
import socket
from time import monotonic
from uuid import uuid4

from demand import inventory


def stop(proc):
    proc.kill()
    assert proc.wait(5) == -SIGKILL


def lose_reply(proc, state, op, packet, call):
    try:
        call(state["space"], op, epoch=state["epoch"], **packet)
    except EOFError:
        assert proc.wait(5) == -SIGKILL
    else:
        raise AssertionError("reply escaped the cut")


def measure(proc, start, call, do, output, cut_process):
    state = call("gamma")
    original = state["tabs"][0]["panes"][0]["shell"]
    do(state, "run", tab=1, pane=0, text="keep=812; echo origin-$$-$keep")
    state = output("gamma", f"origin-{original}-812")
    assert call("gamma", "new", epoch=state["epoch"])["result"] == "blocked"
    do(state, "new", "blocked", allocation="?" * 32)
    assert len(inventory()) == 3
    cuts = []
    history = []
    for phase in ("staged", "catalog", "intent", "grown", "committed"):
        for op in ("new", "split"):
            before = inventory()
            stop(proc)
            proc = start("serve", phase)
            packet = dict(allocation=uuid4().hex)
            if op == "split":
                packet["tab"] = state["active"]
            lose_reply(proc, state, op, packet, call)
            at_cut = inventory()
            assert before <= at_cut and len(at_cut) - len(before) == int(
                phase in ("grown", "committed")
            )
            if phase == "grown":
                cut_process(Path("gamma/node.pid"))
            t = monotonic()
            proc = start("serve")
            recovered = call("gamma")
            elapsed = round(1000 * (monotonic() - t), 2)
            assert recovered["epoch"] == state["epoch"] and recovered["result"] == "ok"
            after_boot = inventory()
            assert at_cut <= after_boot and len(after_boot) - len(before) == int(
                phase != "staged"
            )
            if phase == "staged":
                assert recovered["tabs"] == state["tabs"]
            # The same caller can retry the same ticket, including if no
            # durable record existed yet. New tickets are different actions.
            state = do(state, op, **packet)
            if phase != "staged":
                assert state["tabs"] == recovered["tabs"]
            tab = state["tabs"][-1]
            added = tab["panes"][-1]
            assert state["active"] == tab["id"] and len(tab["panes"]) == 1 + (
                op == "split"
            )
            assert added["id"] == len(history) + 1 and added["shell"] not in before
            assert inventory() == before | {added["shell"]}
            history.append((op, packet))
            do(state, "run", tab=tab["id"], pane=added["id"], text="echo checked-$$")
            state = output(
                "gamma", f"checked-{added['shell']}", tab["id"], len(tab["panes"]) - 1
            )
            cuts.append(
                dict(
                    point=phase,
                    op=op,
                    at_cut=len(at_cut),
                    boot=len(after_boot),
                    final=len(inventory()),
                    slot=added["id"],
                    pid=added["shell"],
                    reopen_ms=elapsed,
                )
            )
    kept = inventory()
    assert len(kept) == 13
    # Submit one ID concurrently to the ordered space queue, then replay
    # every older ticket with a different tab selected.
    token = uuid4().hex
    with ThreadPoolExecutor(6) as workers:
        answers = list(
            workers.map(lambda _: do(state, "new", allocation=token), range(6))
        )
    new_pid = answers[0]["tabs"][-1]["panes"][0]["shell"]
    assert new_pid not in kept and all(a["tabs"] == answers[0]["tabs"] for a in answers)
    assert inventory() == kept | {new_pid}
    state = do(state, "select", tab=1)
    for op, packet in history:
        replay = do(state, op, **packet)
        assert replay["active"] == 1 and replay["tabs"] == state["tabs"]
    do(state, "split", "conflict", tab=1, allocation=token)
    do(state, "split", "conflict", tab=1, allocation=history[1][1]["allocation"])
    do(state, "run", tab=1, pane=0, text="echo retained-$$-$keep")
    output("gamma", f"retained-{original}-812")
    # An unrelated append with the *right* count must never satisfy intent.
    beta = call("beta")
    stop(proc)
    proc = start("serve", "intent")
    lose_reply(proc, beta, "new", dict(allocation=uuid4().hex), call)
    with socket.socket(socket.AF_UNIX) as link:
        link.settimeout(3)
        link.connect("beta/control")
        link.sendall(f"grow-v2 {beta['epoch']} 1 {uuid4().hex}\n".encode())
        assert link.recv(128).decode().strip() == f"grown {beta['epoch']} 1"
    wrong = inventory()
    proc = start("serve")
    assert call("beta")["result"] == "offline"
    do(beta, "run", "offline", tab=1, pane=0, text="exit")
    assert inventory() == wrong and call("gamma")["result"] == "ok"
    # No surviving keeper: a committed intent is not authority to spawn a
    # replacement workspace after a reboot. Explicit restart uses a new epoch.
    alpha = call("alpha")
    stop(proc)
    proc = start("serve", "intent")
    lose_reply(proc, alpha, "split", dict(tab=1, allocation=uuid4().hex), call)
    cut_process(Path("alpha/keeper.pid"))
    start("serve")
    assert call("alpha")["result"] == "offline" and call("beta")["result"] == "offline"
    fresh = do(alpha, "restart")
    assert fresh["epoch"] != alpha["epoch"] and len(fresh["tabs"][0]["panes"]) == 1
    do(alpha, "new", "stale")
    assert call("gamma")["tabs"][0]["panes"][0]["shell"] == original
    return dict(
        cuts=cuts,
        concurrent_replies=len(answers),
        concurrent_shells=1,
        replayed=len(history),
        retained=original,
        wrong_ticket="offline",
        lost_keeper="offline until explicit restart",
        old_epoch="stale",
    )
