"""Lose real desktop processes. The driver never supplies a request ID to the UI."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
from signal import SIGKILL
from time import monotonic, sleep

from allocation import stop
from demand import inventory
from desktop import desktop


@contextmanager
def cut_window(stage, root, out, point):
    os.environ["GENTRIX_CLIENT_CUT"] = point
    try:
        with desktop(stage, root, out) as ui:
            yield ui
    finally:
        del os.environ["GENTRIX_CLIENT_CUT"]


def exercise(stage, root, out, proc, start, call, do, cut_process):
    journal = Path("desktop.sock.beta.pending")
    cases, shots = [], []
    baseline = call("beta")
    original = baseline["tabs"][0]["panes"][0]["shell"]
    do(baseline, "run", tab=1, pane=0, text="retained=345")

    def visit(ui, **fields):
        ui.key("Alt_L+2")
        return ui.view("beta", **fields)["state"]

    def capture(ui, name, text):
        # X publishes the observer property before some layout changes paint.
        # Wait for both the tab strip and the amber notice, not the old frame.
        deadline = monotonic() + 3
        while monotonic() < deadline:
            strip = ui.win.get_image(256, 68, 250, 48, 2, 0xFFFFFFFF).data
            foot = ui.win.get_image(450, 845, 930, 44, 2, 0xFFFFFFFF).data
            if (
                max(strip[1::4]) > 175
                and sum(r > 205 and r > b + 65 for r, b in zip(foot[2::4], foot[0::4]))
                > 90
            ):
                break
            sleep(0.015)
        else:
            raise AssertionError("recovery notice or tabs not visible")
        ui.capture("return-" + name, text)
        shots.append(ui.shots[-1])

    for point in ("saved", "staged", "catalog", "grown", "committed", "received"):
        for op in ("new", "split"):
            before = inventory()
            state = call("beta")
            old = state["active"]
            runtime_cut = point not in ("saved", "received")
            if runtime_cut:
                stop(proc)
                proc = start("serve", point)
            with cut_window(stage, root, out, point) as ui:
                visit(ui, active=old)
                ui.key("Control_L+t" if op == "new" else "Control_L+s")
                if runtime_cut:
                    assert proc.wait(6) == -SIGKILL
                    stop(ui.app)
                else:
                    assert ui.app.wait(6) == -SIGKILL
            assert journal.stat().st_mode & 0o077 == 0
            saved = json.loads(journal.read_bytes())
            assert saved["op"] == op and saved["space"] == "beta"
            assert saved["epoch"] == state["epoch"]
            assert saved.get("tab", 0) == (old if op == "split" else 0)
            if runtime_cut:
                proc = start("serve")
            absent = point in ("saved", "staged")
            after = inventory()
            assert before <= after and len(after) - len(before) == int(not absent)
            # Select another tab before returning. Receipt lookup must not
            # steal focus, nor move the split to the current tab.
            if not absent:
                do(state, "select", tab=1)
            t = monotonic()
            with desktop(stage, root, out) as ui:
                if absent:
                    visit(ui, active=old, retry=True)
                    assert (
                        inventory() == before
                        and json.loads(journal.read_bytes()) == saved
                    )
                    if point == "saved" and op == "split":
                        capture(
                            ui,
                            "absent",
                            "The request was saved before the desktop died. No split was found. Only Finish request may send it.",
                        )
                    ui.key("Control_L+Return", "beta")
                    expected = old if op == "split" else len(state["tabs"]) + 1
                    visit_state = ui.view("beta", active=expected, retry=False)["state"]
                else:
                    visit_state = visit(
                        ui, notice="Terminal found · No request repeated.", retry=False
                    )
                    assert inventory() == after
                    if point == "grown" and op == "new":
                        capture(
                            ui,
                            "found",
                            "A new terminal was already running. The replacement checked its ticket and left the chosen tab selected.",
                        )
                elapsed = round((monotonic() - t) * 1000, 2)
                assert not journal.exists()
                tab = visit_state["tabs"][-1]
                added = tab["panes"][-1]
                assert len(tab["panes"]) == 1 + (op == "split")
                assert added["shell"] not in before and inventory() == before | {
                    added["shell"]
                }
                ticket = dict(allocation=saved["allocation"], tab=saved.get("tab", 0))
                result = do(state, "inspect", "present", **ticket)
                assert result["detail"]["slot"] == added["id"]
                do(
                    state,
                    "inspect",
                    "conflict",
                    allocation=ticket["allocation"],
                    tab=int(op == "new"),
                )
                if not absent:
                    assert result["active"] == 1
                # Return to the newly created tab for the next split.
                do(state, "select", tab=tab["id"])
                cases.append(
                    dict(
                        point=point,
                        op=op,
                        shell=added["shell"],
                        manual=absent,
                        process_to_check_or_retry_ms=elapsed,
                    )
                )
    do(baseline, "select", tab=1)
    with desktop(stage, root, out) as ui:
        visit(ui)
        ui.key("Control_L+l")
        ui.run("beta", 0, "echo live-$$-$retained", f"live-{original}-345")
    with cut_window(stage, root, out, "saved") as ui:
        visit(ui)
        ui.key("Control_L+t")
        assert ui.app.wait(6) == -SIGKILL
    stop(proc)
    cut_process(Path("beta/keeper.pid"))
    start("serve")
    assert call("beta")["result"] == "offline"
    fresh = do(baseline, "restart")
    assert fresh["epoch"] != baseline["epoch"]
    with desktop(stage, root, out) as ui:
        visit(ui, notice="Keeper changed. Nothing resent.", retry=False)
        assert journal.exists() and len(inventory()) == 15
        capture(
            ui,
            "changed",
            "Different keeper: the old request cannot start a shell. Dismiss forgets the request only.",
        )
    # An unreadable journal must not become an arbitrary command or silently
    # turn into a new request on an otherwise healthy space.
    journal.write_bytes(b'{"op":"run","text":"exit"}')
    with desktop(stage, root, out) as ui:
        visit(
            ui,
            notice="New panes paused · Check the desktop request file or other window.",
            retry=False,
        )
        ui.key("Control_L+t")
        ui.key("Control_L+l")
        ui.run("beta", 0, "echo isolated-$((6*6))", "isolated-36")
        assert len(inventory()) == 15 and journal.exists()
    return dict(
        cases=cases,
        retained=original,
        stale="dismiss only",
        invalid="new panes paused",
        shots=shots,
    )
