"""Compare projected draft labels to a common leased editor over live release desks."""

import argparse
import json
import os
import sys
import traceback
from contextlib import ExitStack, contextmanager
from pathlib import Path
from select import select
from subprocess import SubprocessError
from time import sleep

import dbus
from PIL import ImageChops
from Xlib import X
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
sys.path[:0] = [str(LAB / "matrix"), str(LAB / "integrated"), str(LAB)]
from access import Text, inventory, invoke
from input.probe import type_keys
from study import (
    CLIENTS,
    Desk,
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

UNICODE = "Cafe\u0301 שלום 中文 𝄞 trail"
SECRET = "pebble"
TITLES = ("Ridgeline reply", "Review reply")


class MeteredDesk(Desk):
    """Separate actual PTY input from unsolicited terminal output."""

    writes = 0

    def write(self, index, text):
        self.writes += 1
        super().write(index, text)


class Projection(Host):
    covered = None

    def paint(self, fields, pixels):
        if self.covered is not None:
            # The structured wire has seven header fields then two 11-line panes.
            # Hide the superseded label from both the pixels and the host AT tree.
            index = 7 + 11 * self.covered + 10
            assert fields[index].startswith("Draft    ")
            fields[index] = ""
        return super().paint(fields, pixels)


def exchange(proc, request):
    proc.stdin.write((json.dumps(request) + "\n").encode())
    proc.stdin.flush()
    if not select([proc.stdout], [], [], 4)[0]:
        raise TimeoutError("field response")
    return json.loads(proc.stdout.readline())


class Composer:
    def __init__(self, desk, bus, log):
        self.desk = desk
        self.screen = desk.host.screen
        self.bus = bus
        self.log = log
        self.epoch = 0
        self.active = None
        self.selection = {}

    def rect(self):
        split = self.desk.split
        return [
            224 + (split if self.desk.active else 0),
            440,
            1120 - split if self.desk.active else split,
            68,
        ]

    def geometry(self):
        g = self.window.get_geometry()
        return [g.x, g.y, g.width, g.height]

    def focus(self):
        self.window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        self.screen.conn.sync()
        wait_for(self.focused, "editor keyboard focus", 2)

    def focused(self):
        return self.screen.conn.get_input_focus().focus == self.window

    def snapshot(self, **request):
        return exchange(self.proc, request)

    @contextmanager
    def open(self, password=False):
        assert self.active is None and not self.desk.parked and self.desk.active < 2
        pane = None if password else self.desk.active
        title = "Private control" if password else TITLES[pane]
        draft = "" if password else self.desk.drafts[pane]
        anchor, caret = self.selection.get(pane, (len(draft), len(draft)))
        self.epoch += 1
        self.desk.host.covered = pane
        self.desk.draw()
        with process([sys.executable, str(HERE / "field.py")], self.log) as proc:
            self.proc = proc
            xid = exchange(
                proc,
                {
                    "name": title,
                    "epoch": self.epoch,
                    "pane": pane,
                    "text": draft,
                    "anchor": anchor,
                    "caret": caret,
                    "rect": self.rect(),
                },
            )
            self.window = self.screen.conn.create_resource_object("window", xid)
            wait_for(
                lambda: (
                    self.geometry() == self.rect()
                    and self.window.get_attributes().map_state == X.IsViewable
                ),
                "overlay placement",
                3,
            )
            self.focus()
            self.at = wait_for(
                lambda: Text.find(self.bus, title), "named, focused AT field", 4
            )
            self.active = pane
            try:
                yield self.at
            finally:
                self.active = None
                self.desk.host.covered = None
        self.desk.host.focus()

    def accept(self, message):
        if self.active is None or self.desk.parked:
            return "closed"
        if message["epoch"] != self.epoch:
            return "stale"
        if message["pane"] != self.active or self.desk.active != self.active:
            return "recipient"
        if not self.focused():
            return "focus"
        if any(c in message["text"] for c in "\r\n\t"):
            return "wire"
        self.selection[self.active] = message["anchor"], message["caret"]
        self.desk.drafts[self.active] = message["text"]
        return "accepted"

    def keys(self, *keys):
        assert self.focused()
        type_keys(self.screen, keys)

    def check(self, expected, anchor=None, caret=None):
        snapshot = self.snapshot()
        state = self.at.state(expected)
        if anchor is None:
            anchor = caret = len(expected)
        selection = sorted((anchor, caret)) if anchor != caret else []
        state["field"] = snapshot["text"] == expected and (
            snapshot["anchor"],
            snapshot["caret"],
        ) == (anchor, caret)
        state["ok"] = (
            state["field"]
            and state["matches"]
            and state["count"] == len(expected)
            and state["caret"] == caret
            and state["range"] == selection
        )
        return state


def hit_test(row, desk, bus, _out, log):
    """Separate pointer control: discover targets through AT, observe the X root."""
    host = desk.host
    screen = host.screen
    edit = Composer(desk, bus, log)
    desk.drafts[:] = ["maple", "bay"]
    desk.draw()

    def pixels():
        image = screen.grab(*edit.rect())
        colors = {rgb: count for count, rgb in image.getcolors(65536)}
        return [colors.get(rgb, 0) for rgb in ((103, 223, 170), (113, 230, 182))]

    row["baseline"] = pixels()
    for pane, text in enumerate(("maple", "bay")):
        row["stage"] = title = ("left", "right")[pane]
        if pane:
            desk.press("2")
        with edit.open() as at:
            if not pane:
                desk.resize(688)
                edit.snapshot(rect=edit.rect())
                wait_for(lambda: edit.geometry() == edit.rect(), "hit target resize", 2)
            edit.keys("Control_L+a")
            sleep(0.1)
            sample = row[title] = {"selected": pixels()}
            # Screen coordinates, not the field's internal character metrics.
            rect = at.read.GetCharacterExtents(1, dbus.UInt32(0), timeout=1)
            x, y, w, h = sample["character"] = list(map(int, rect))
            left, top, width, height = edit.rect()
            sample["inside"] = (
                w > 0
                and h > 0
                and left <= x < x + w <= left + width
                and top <= y < y + h <= top + height
            )
            if sample["inside"]:
                screen.move(x + w // 4, y + h // 2)
                xtest.fake_input(screen.conn, X.ButtonPress, 1)
                xtest.fake_input(screen.conn, X.ButtonRelease, 1)
                screen.conn.sync()
                sleep(0.06)
                sample["caret"] = edit.check(text, 1, 1)
                edit.keys("x")
                sample["typed"] = edit.check(text[:1] + "x" + text[1:], 2, 2)
                sample["after_click"] = pixels()
                sample["accepted"] = edit.accept(edit.snapshot())
        desk.draw()
        row[title]["withdrawn"] = pixels()
    row["projection"] = desk.drafts == ["mxaple", "bxay"]


def journey(row, desk, bus, out, log):
    host, screen = desk.host, desk.host.screen
    edit = Composer(desk, bus, log)
    states = row["states"] = {}
    guards = row["guards"] = {}
    desk.draw()
    job = desk.jobs[0]
    before = [d.output.copy() for d in desk.jobs]
    writes = sum(d.writes for d in desk.jobs)
    row["stage"] = "label"
    blank = screen.grab(230, 442, 450, 58)
    for key in [*"maple", "2", *"bay", "1"]:
        desk.press(key)
    sleep(0.15)
    label = screen.grab(230, 442, 450, 58)
    row["painted"] = bool(ImageChops.difference(blank, label).getbbox())
    row["label"] = inventory(bus, "maple")
    row["stage"] = "open"
    with edit.open() as at:
        row["entry"] = at.info
        row["initial_rect"] = edit.geometry()
        states["open"] = edit.check("maple")
        edit.keys("Shift_L+Left")
        states["select"] = edit.check("maple", 5, 4)
        edit.keys("y")
        states["replace"] = edit.check("maply")
        row["covered"] = inventory(bus, "maple")
        row["stage"] = "assistive"
        row["assist"] = {
            "write": invoke(at.write, "SetTextContents", "riverbend"),
            "caret": invoke(at.read, "SetCaretOffset", 5),
        }
        states["caret"] = edit.check("riverbend", 5, 5)
        row["assist"]["select"] = invoke(at.read, "AddSelection", 5, 9)
        states["assist"] = edit.check("riverbend", 5, 9)
        edit.keys("s")
        states["assisted_edit"] = edit.check("rivers")
        row["stage"] = "keyboard"
        edit.keys("Control_L+a")
        edit.snapshot(clipboard=UNICODE)
        edit.keys("Control_L+v")
        states["paste"] = edit.check(UNICODE)
        edit.keys("KP_Up", "End", "4", "r")
        expected = UNICODE + "4r"
        states["route"] = edit.check(expected)
        edit.keys(*(["Shift_L+Left"] * 7))
        start, end = len(expected), len(expected) - 7
        states["backward"] = edit.check(expected, start, end)
        row["stage"] = "resize"
        desk.resize(688)
        edit.snapshot(rect=edit.rect())
        wait_for(lambda: edit.geometry() == edit.rect(), "resized editor", 2)
        row["resized_rect"] = edit.geometry()
        states["resize"] = edit.check(expected, start, end)
        if row["client"] == "qt":
            screen.capture(out / "selected.webp")
        delayed = edit.snapshot()
        host.focus()
        guards["blur"] = edit.accept(delayed)
        guards["unchanged"] = desk.drafts == ["maple", "bay"]
        edit.focus()
        edit.keys("F8")
        saved = edit.snapshot()
        assert saved["action"] == "park" and edit.accept(saved) == "accepted"
    row["stage"] = "park"
    desk.parked = True
    desk.draw()
    desk.press("z")
    guards["parked"] = edit.accept(delayed)
    row["park"] = inventory(bus, "trail4r")
    guards["dead_at"] = invoke(at.write, "SetTextContents", "late")
    guards["park_focus"] = host.owns_focus() and desk.drafts == [expected, "bay"]
    assert host.press("F8") == "f8"
    desk.parked = False
    desk.draw()
    sleep(0.08)
    row["return_label"] = inventory(bus, "trail4r")
    row["return_painted"] = bool(
        ImageChops.difference(label, screen.grab(230, 442, 450, 58)).getbbox()
    )
    row["stage"] = "return"
    with edit.open():
        states["restore"] = edit.check(expected, start, end)
        edit.keys("h", "i")
        revised = UNICODE[:-5] + "hi"
        states["restored_replace"] = edit.check(revised)
        assert edit.accept(edit.snapshot()) == "accepted"
        guards["reopen"] = edit.accept(delayed)
        guards["preserved"] = desk.drafts == [revised, "bay"]
        edit.keys("Escape")
        assert edit.snapshot()["action"] == "dismiss"
    desk.draw()
    guards["dismissed"] = host.owns_focus() and not inventory(bus, TITLES[0])["matches"]
    desk.press("2")
    row["stage"] = "sibling"
    with edit.open():
        row["right_rect"] = edit.geometry()
        states["sibling"] = edit.check("bay")
        edit.keys("Control_L+a", *"shore", "Escape")
        states["right_edit"] = edit.check("shore")
        msg = edit.snapshot()
        guards["wrong_pane"] = edit.accept({**msg, "pane": 0})
        guards["old_pane"] = edit.accept(saved)
        guards["wire"] = edit.accept({**msg, "text": "two\tfields"})
        guards["separate"] = desk.drafts == [revised, "bay"]
        assert msg["action"] == "dismiss" and edit.accept(msg) == "accepted"
    desk.draw()
    row["stage"] = "password"
    with edit.open(password=True) as private:
        edit.snapshot(clipboard="sentinel")
        edit.keys(*SECRET, "Control_L+a", "Control_L+c")
        snapshot = edit.snapshot(expected=SECRET)
        row["password"] = {
            **private.password(SECRET, bus),
            "entered": snapshot["entered"],
            "copy_blocked": snapshot["copy_blocked"],
        }
        guards["password"] = edit.accept(snapshot)
    desk.draw()
    row["changed_grids"] = [
        sum(old[i] != d.output[i] for old, d in zip(before, desk.jobs)) for i in (0, 1)
    ]
    row["pty_writes"] = sum(d.writes for d in desk.jobs) - writes
    guards["targets"] = (
        desk.active == 1
        and desk.drafts == [revised, "shore"]
        and not any(desk.prompts)
        and not row["pty_writes"]
    )
    guards["quiet"] = not select([host.proc.stdout], [], [], 0.08)[0]
    row["stage"] = "vim"
    desk.press("3")
    desk.press("x")
    guards["intentional"] = (
        "x# Ridgeline" in job.output[0]
        and desk.drafts == [revised, "shore"]
        and sum(d.writes for d in desk.jobs) == writes + 1
    )
    job.write(0, "\x08")
    wait_for(
        lambda: job.output[0].startswith("# Ridgeline") and "INSERT" in job.output[0],
        "Vim reset",
        3,
    )


def run(args):
    experiment = hit_test if args.hit else journey
    if (
        not __debug__
        or os.getenv("DISPLAY") not in (":771", ":772")
        or os.getenv("DISPLAY") != os.getenv("GENTRIX_PRIVATE_DISPLAY")
        or Path.cwd() != Path.home()
    ):
        sys.exit("use the private launcher")
    screen = Surface()
    records = {}
    with ExitStack() as stack:
        stack.callback(screen.conn.close)
        log = stack.enter_context((args.out / "private.log").open("w"))
        stack.enter_context(
            service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately")
        )
        bus = stack.enter_context(accessibility())
        jobs = [
            stack.enter_context(workspace(None, log, MeteredDesk)) for _ in range(4)
        ]
        jobs[0].write(0, "i")
        wait_for(lambda: "INSERT" in jobs[0].output[0], "Vim insert")
        for name in args.clients or CLIENTS:
            row = records[name] = {"client": name, "stage": "launch"}
            try:
                with process(command(name, args.packages), log) as client:
                    experiment(
                        row,
                        Workspace(Projection(screen, client), jobs, None),
                        bus,
                        args.out,
                        log,
                    )
                row["stage"] = "complete"
            except (
                AssertionError,
                OSError,
                RuntimeError,
                ValueError,
                SubprocessError,
                dbus.DBusException,
            ) as exc:
                traceback.print_exc(file=log)
                row["failure"] = type(exc).__name__
            log.flush()
            print(
                name,
                row["stage"],
                row.get("failure", ""),
                [k for k, v in row.get("states", {}).items() if not v["ok"]],
                flush=True,
            )
            encoded = json.dumps(records, indent=2)
            assert not any(
                x in encoded for x in (SECRET, "/home/", "/tmp/", "/run/", "@", "://")
            )
            (args.out / "results.json").write_text(encoded + "\n")
    return int(any(row["stage"] != "complete" for row in records.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("clients", nargs="*")
    parser.add_argument("--hit", action="store_true")
    args = parser.parse_args()
    if not set(args.clients) <= set(CLIENTS):
        parser.error("expected matrix client names")
    sys.exit(run(args))
