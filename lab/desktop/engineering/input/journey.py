"""Pair the release's ordinary dispatch with a focus-bound, two-field input lease."""

import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import sleep

import dbus
from adaptation.access.observer import prop, retained, scan, tally
from boundaries.editing.measure_editing import Probe
from effects.study import remote
from input.probe import AT, type_keys
from proof.editor.probe import TITLES, MeteredDesk, exchange
from study import CLIENTS, Workspace, command, process, wait_for, workspace
from Xlib import X


class Projection(Probe):
    covered = False

    def paint(self, fields, pixels):
        if self.covered and fields[2] != "Parked":
            for index in (17, 28):
                assert fields[index].startswith("Draft    ")
                fields[index] = ""
        return super().paint(fields, pixels)


def baseline(obs, desk):
    row, host = obs.row, desk.host
    desk.drafts[:] = ["moss", "wren"]
    desk.draw()
    sleep(0.55)
    remote("-c")
    initial = sum(j.writes for j in desk.jobs)
    held = set()
    # This host speaks only the matrix command vocabulary. Feed actual replies to the dispatcher.
    for stage, key in (
        ("right", "2"),
        ("left", "1"),
        ("read", "KP_Up"),
        ("letter", "r"),
    ):
        obs.before(stage)
        try:
            desk.press(key)
        except ValueError as exc:
            if key != "KP_Up" or exc.args != (row["keys"][-1][1],):
                raise
        sample, nodes, _ = obs.after(stage)
        sample.update(
            active=desk.active,
            drafts=desk.drafts.copy(),
            agent=desk.agent,
            writes=sum(j.writes for j in desk.jobs) - initial,
            prompt=desk.prompts[desk.agent],
            owned=host.owns_focus(),
        )
        matches = {
            a
            for a, node in nodes.items()
            if node.contains(desk.drafts[desk.active if desk.active < 2 else 0])
        }
        sample["projected"] = len(matches)
        sample["writer"] = any(nodes[a].editable for a in matches)
        if stage in ("right", "left"):
            held.update(matches)
    desk.press("1")
    assert host.owns_focus() and desk.active == 0
    return held


class Lease:
    """The desk owns committed text and directed ranges. The IM owns pending symbols."""

    def __init__(self, obs, desk, log):
        self.obs, self.desk, self.log = obs, desk, log
        self.screen = obs.screen
        self.epoch = 0
        self.ranges = [[len(t), len(t)] for t in desk.drafts]
        self.pending_width = None

    def focused(self):
        return self.screen.conn.get_input_focus().focus == self.window

    @contextmanager
    def open(self, registered=False):
        desk = self.desk
        assert not desk.parked and desk.active in (0, 1)
        self.epoch += 1
        self.sequence = 0
        fields = [
            {"name": n, "text": t, "range": r}
            for n, t, r in zip(TITLES, desk.drafts, self.ranges)
        ]
        with process(
            [sys.executable, str(Path(__file__).with_name("fields.py"))], self.log
        ) as self.proc:
            xid = exchange(
                self.proc,
                {
                    "epoch": self.epoch,
                    "active": desk.active,
                    "split": desk.split,
                    "fields": fields,
                    "registered": registered,
                },
            )
            conn = self.screen.conn
            self.window = conn.create_resource_object("window", xid)
            wait_for(
                lambda: self.window.get_attributes().map_state == X.IsViewable,
                "pair visible",
            )
            g = self.window.get_geometry()
            assert (g.x, g.y, g.width, g.height) == (224, 428, 1120, 80), (
                g.x,
                g.y,
                g.width,
                g.height,
            )
            if registered:

                def ready():
                    nodes, _ = scan(self.obs.bus)
                    return {
                        n.name
                        for n in nodes.values()
                        if n.editable and n.showing and n.name in TITLES
                    } == set(TITLES)

                wait_for(ready, "both entries exposed before activation", 4)
            self.window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
            conn.sync()
            wait_for(self.focused, "entry window focused")
            if registered:
                exchange(self.proc, {"focus": [desk.active, *self.ranges[desk.active]]})
                wait_for(
                    lambda: any(
                        n.focused and n.name == TITLES[desk.active]
                        for n in scan(self.obs.bus)[0].values()
                    ),
                    "focused AT recipient",
                    4,
                )
            yield
        desk.host.focus()

    def accept(self, message):
        desk = self.desk
        if desk.parked:
            return "parked"
        if message["epoch"] != self.epoch:
            return "expired"
        pane = desk.active
        if message["pane"] != pane:
            return "pane"
        if message["seq"] <= self.sequence:
            return "old"
        if not self.focused() or message["focus"] != [pane == 0, pane == 1]:
            return "focus"
        if message["preedit"]:
            return "composing"
        value = message["texts"][pane]
        if any(c in value for c in "\r\n\t"):
            return "wire"
        self.sequence = message["seq"]
        desk.drafts[pane] = value
        self.ranges[pane] = [message["anchor"], message["caret"]]
        return "save"

    def take(self, stage, *keys, action=None, started=False, delay=0.27):
        if not started:
            self.obs.before(stage)
        assert self.focused()
        if keys:
            type_keys(self.screen, keys)
        if action:
            action()
        sample, nodes, events = self.obs.after(stage, delay)
        msg = exchange(self.proc, {})
        sample.update(msg)
        sample["result"] = self.accept(msg)
        sample["split"] = self.desk.split
        pane = self.desk.active
        names = {n.name: a for a, n in nodes.items() if n.name in TITLES and n.editable}
        self.ids = set(names.values())
        sample["count"] = len(names)
        if len(names) == 2:
            self.node = field = nodes[names[TITLES[pane]]]
            sample["signals"] = tally(events, {names[TITLES[pane]]})
            sample["at"] = {
                "text": all(
                    nodes[names[title]].text == text
                    for title, text in zip(TITLES, msg["texts"])
                ),
                "focus": field.focused and not nodes[names[TITLES[1 - pane]]].focused,
                "range": field.selection(),
                "caret": int(prop(field.obj, "Text", "CaretOffset")),
                "copies": [
                    sum(node.contains(text) for node in nodes.values())
                    for text in msg["texts"]
                ],
                "sibling": nodes[names[TITLES[1 - pane]]].role,
            }
        print(msg, sample.get("at"), flush=True)
        return msg

    def switch(self, stage):
        command = self.take(stage + "_key", "F6")
        assert command["commands"] == ["switch"] and not command["preedit"]
        pane = 1 - self.desk.active

        def change():
            self.desk.active = pane
            self.desk.draw()
            exchange(self.proc, {"focus": [pane, *self.ranges[pane]]})

        return self.take(stage, action=change, delay=0.42)

    def resize(self, width, sample):
        # The workspace moves now. Keep the editor and its candidate anchor together.
        self.desk.resize(width)
        self.pending_width = width
        self.flush(sample)

    def flush(self, sample):
        if self.pending_width is not None and not sample["preedit"]:
            exchange(self.proc, {"split": self.pending_width})
            self.pending_width = None


def mode(on):
    remote("-s", "pinyin") if on else remote("-c")
    sleep(0.16)
    return remote("-n")


def guarded(obs, desk, log, held):
    row, host = obs.row, desk.host
    writes = sum(j.writes for j in desk.jobs)
    prompts = desk.prompts.copy()
    desk.drafts[:] = ["cedar", "brook"]
    host.covered = True
    desk.draw()
    editor = Lease(obs, desk, log)
    take = editor.take
    obs.before("open")
    with editor.open():
        take("open", started=True, delay=0.65)
        row["retired"] = retained(obs.bus, held, ("moss", "wren", "mossr"))
        mode(False)
        take("where", "KP_Enter")
        take("review", "KP_Up")
        old = take("literal", "r", "4")
        take("backward", "Shift_L+Left", "Shift_L+Left")
        take("replace", "t")
        row["old"] = editor.accept(old)
        take("line", "KP_Up")
        row["left_engine"] = mode(True)
        take("ni", "n", "i")
        take("busy_switch", "F6")
        take("escape", "Escape")
        take("hao", "h", "a", "o")
        take("space", "space")
        mode(False)
        left = take("left_range", "Shift_L+Left", "Shift_L+Left")
        editor.switch("switch")
        row["pane"] = editor.accept(left)
        mode(False)
        take("right_where", "KP_Enter")
        field = editor.node
        writer = dbus.Interface(field.obj, AT + "EditableText")

        def change():
            row["write"] = bool(writer.SetTextContents("raven", timeout=1))
            row["caret"] = bool(field.reader.SetCaretOffset(5, timeout=1))

        take("assist", action=change)
        field = editor.node
        take("range", action=lambda: row.update(select=field.select("raven", 1, 4)))
        take("assisted_edit", "i")
        take("right_line", "KP_Up")
        row["right_engine"] = mode(True)
        pending = take("second", "n", "i")
        take("narrow", action=lambda: editor.resize(432, pending))
        take("wide", action=lambda: editor.resize(688, pending))
        take("busy_park", "F8")
        chosen = take("digit", "1")
        take("applied", action=lambda: editor.flush(chosen))
        mode(False)
        take("right_range", "Shift_L+Left", "Shift_L+Left")
        last = take("park_key", "F8")
        assert last["commands"] == ["park"]
        addresses = editor.ids
        obs.before("park")
    desk.parked = True
    desk.draw()
    sample, nodes, _ = obs.after("park", 0.42)
    sample.update(
        owned=host.owns_focus(),
        retired=retained(obs.bus, addresses, tuple(desk.drafts)),
        found=sum(any(n.contains(t) for t in desk.drafts) for n in nodes.values()),
        parked=any(n.contains("Workspace parked") for n in nodes.values()),
    )
    row["parked"] = editor.accept(last)
    obs.before("hidden")
    desk.press("z")
    sample, _, _ = obs.after("hidden")
    sample.update(drafts=desk.drafts.copy(), owned=host.owns_focus())
    assert host.press("F8") == "f8"
    desk.parked = False
    desk.draw()
    obs.before("return")
    with editor.open():
        take("return", started=True, delay=0.65)
        row["expired"] = editor.accept(last)
        mode(False)
        take("return_where", "KP_Enter")
        take("resume_edit", "x")
        take("resume_line", "KP_Up")
        editor.switch("back")
        take("back_where", "KP_Enter")
        take("final_edit", "b")
        take("final_line", "KP_Up")
        handles = editor.ids
        take("mask", action=lambda: exchange(editor.proc, {"private": True}))
        row["masked_handles"] = retained(obs.bus, handles, (desk.drafts[1],))
        take("mask_line", "KP_Up")
        editor.switch("reveal")
        row["reveal_handles"] = retained(obs.bus, handles, (desk.drafts[0],))
        take("reveal_line", "KP_Up")
    host.covered = False
    desk.draw()
    row["final"] = {
        "drafts": desk.drafts,
        "writes": sum(j.writes for j in desk.jobs) - writes,
        "no_prompt_change": prompts == desk.prompts,
        "owned": host.owns_focus(),
    }
    # Positive control: return command authority, switch explicitly and observe a live PTY echo.
    desk.press("4")
    desk.press("y")
    row["command"] = {
        "active": desk.active,
        "writes": sum(j.writes for j in desk.jobs) - writes,
        "echo": desk.prompts[desk.agent] == prompts[desk.agent] + "y",
    }


def gate_trial(obs, desk, log):
    """Paired focus transitions into the same restored value, alternating launch order."""
    desk.host.covered = True
    desk.draw()
    desk.press("2")
    mode(False)
    editor = Lease(obs, desk, log)
    order = ["eager", "registered"]
    if CLIENTS.index(obs.row["name"]) % 2:
        order.reverse()
    obs.row["order"] = order
    start = sum(j.writes for j in desk.jobs)
    for arm in order:
        desk.drafts[:] = ["cedart好", "ri你n"]
        editor.ranges = [[7, 5], [3, 1]]
        for parked in (True, False):
            assert desk.host.press("F8") == "f8"
            desk.parked = parked
            desk.draw()
        sleep(0.24)
        obs.before(arm)
        with editor.open(registered=arm == "registered"):
            editor.take(arm, started=True, delay=0.65)
            editor.take(arm + "_where", "KP_Enter")
            editor.take(arm + "_type", "x")
            editor.take(arm + "_line", "KP_Up")
    obs.row["writes"] = sum(j.writes for j in desk.jobs) - start


def workspace_trial(obs, release, log):
    row = obs.row
    row["keys"] = []
    with ExitStack() as stack:
        jobs = [
            stack.enter_context(workspace(None, log, MeteredDesk)) for _ in range(4)
        ]
        proc = stack.enter_context(process(command(row["name"], release), log))
        desk = Workspace(Projection(obs.screen, proc, row), jobs, None)
        if row["arm"] == "gate":
            gate_trial(obs, desk, log)
        else:
            held = baseline(obs, desk)
            guarded(obs, desk, log, held)
