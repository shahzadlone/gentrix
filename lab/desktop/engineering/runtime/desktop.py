"""exercise(stage, root, out): drive the real window with XTest on private Xvfb.

Start with a fresh runtime and Gents ready. No direct connection to either
service socket: all commands, text and selection changes go through Qt. Replies
and focus are observed through opt-in window metadata; shots are X pixels.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from PIL import Image
from Xlib import X, XK, error
from Xlib.ext import xtest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "workbench"))
from window_trial import seat, wait_for

sys.path.pop(0)


def milliseconds(start):
    return round((monotonic() - start) * 1000, 1)


@contextmanager
def desktop(stage, root, out):
    with TemporaryDirectory(prefix="gentrix-seat-") as scratch:
        previous = os.environ.get("XAUTHORITY")
        try:
            with seat(Path(scratch)) as (display, conn):
                env = dict(
                    os.environ,
                    DISPLAY=display,
                    QT_QPA_PLATFORM="xcb",
                    QT_SCALE_FACTOR="1",
                    LIBGL_ALWAYS_SOFTWARE="1",
                    HOME=scratch,
                    XDG_RUNTIME_DIR=scratch,
                    DBUS_SESSION_BUS_ADDRESS="disabled:",
                    GENTRIX_DESKTOP_OBSERVE="1",
                )
                app = sp.Popen(
                    [stage / "window", root / "desktop.sock"], cwd=root, env=env
                )
                try:
                    yield Window(app, conn, out / "images")
                finally:
                    app.terminate()
                    app.wait(timeout=4)
        finally:
            if previous is None:
                os.environ.pop("XAUTHORITY", None)
            else:
                os.environ["XAUTHORITY"] = previous


def tab(state, number=None):
    target = state["active"] if number is None else number
    return next(t for t in state["tabs"] if t["id"] == target)


def pane(state, number):
    return next(p for p in tab(state)["panes"] if p["id"] == number)


class Window:
    def __init__(self, app, conn, images):
        self.app, self.conn, self.images = app, conn, images
        images.mkdir(parents=True, exist_ok=True)
        self.shots = []
        self.title = conn.intern_atom("_NET_WM_NAME")

        def attached():
            for win in conn.screen().root.query_tree().children:
                try:
                    if win.get_attributes().map_state == X.IsViewable and self.report(
                        win
                    ):
                        return win
                except error.BadWindow:
                    continue  # Qt transient retired between X requests.

        self.win = wait_for(attached, "native Gentrix desktop window")
        self.win.set_input_focus(X.RevertToParent, X.CurrentTime)
        conn.sync()
        self.commands = {"alpha": 0, "beta": 0, "gamma": 0}

    def report(self, win):
        if self.app.poll() is not None:
            raise RuntimeError(f"Gentrix window exited: {self.app.returncode}")
        # Read one atomic property snapshot. A polling reply can shrink the
        # title between get_full_property's length probe and second request.
        prop = win.get_property(self.title, X.AnyPropertyType, 0, 1 << 20)
        if prop and prop.value.startswith(b"Gentrix {"):
            return json.loads(prop.value.removeprefix(b"Gentrix "))

    def view(self, space, *, timeout=10, active=1, focus=None, contains="", **fields):
        expected = self.commands[space]
        deadline = monotonic() + timeout
        observed = None
        while monotonic() < deadline:
            report = self.report(self.win)
            if report:
                state = report["state"]
                observed = (
                    state.get("space"),
                    state.get("active"),
                    state.get("result"),
                    report["online"],
                    report["commands"],
                    report["pane"],
                    report["line"],
                    report["gents"],
                    report["gents_op"],
                )
                if (
                    state.get("space") == space
                    and state["active"] == active
                    and report["online"]
                    and not report["busy"]
                    and report["commands"] == expected
                    and all(report[k] == value for k, value in fields.items())
                    and (focus is None or report["pane"] == focus)
                    and (not contains or contains in pane(state, focus)["text"])
                ):
                    return report
            sleep(0.015)
        raise TimeoutError(
            f"{space=} {active=} {focus=} {expected=} {fields=} {contains=}; saw {observed}"
        )

    def chord(self, *keys):
        codes = [self.conn.keysym_to_keycode(key) for key in keys]
        if not all(codes):
            raise RuntimeError(f"unavailable key combination: {keys}")
        for code in codes:
            xtest.fake_input(self.conn, X.KeyPress, code)
        for code in reversed(codes):
            xtest.fake_input(self.conn, X.KeyRelease, code)

    def key(self, names, command=None):
        self.chord(*(XK.string_to_keysym(k) for k in names.split("+")))
        self.conn.sync()
        if command:
            self.commands[command] += 1

    def type(self, text):
        for character in text:
            key = ord(character)
            code = self.conn.keysym_to_keycode(key)
            if self.conn.keycode_to_keysym(code, 0) == key:
                self.chord(key)
            elif self.conn.keycode_to_keysym(code, 1) == key:
                self.chord(XK.XK_Shift_L, key)
            else:
                raise ValueError(f"not on private keyboard: {character!r}")
        self.conn.sync()

    def run(self, space, focus, command, output, active=1):
        self.view(space, active=active, focus=focus, line=True)
        self.type(command)
        self.key("Return", space)
        return self.view(space, active=active, focus=focus, contains=output)

    def capture(self, name, caption):
        geometry = self.win.get_geometry()
        size = geometry.width, geometry.height
        raw = self.win.get_image(0, 0, *size, X.ZPixmap, 0xFFFFFFFF)
        image = Image.frombytes("RGB", size, raw.data, "raw", "BGRX")
        stem = f"ui-{name}"
        image.save(self.images / f"{stem}.webp", lossless=True)
        self.shots.append([stem, caption])


def exercise(stage, root, out):
    if not __debug__:
        raise RuntimeError("desktop evidence requires Python assertions")
    start = monotonic()
    with desktop(stage, root, out) as ui:
        first = ui.view("alpha", gents="ready")["state"]
        assert first["phase"] == "ready" and len(first["tabs"]) == 1
        alpha_pid = pane(first, 0)["shell"]
        ui.key("Control_L+r", "alpha")
        ui.key("Control_L+l")
        same_start = monotonic()
        live = ui.run("alpha", 0, "echo live $((7*9))", "live 63")
        same_ms = milliseconds(same_start)
        assert live["state"]["operation"] == live["gents_op"] == "review"
        assert pane(live["state"], 0)["shell"] == alpha_pid
        ui.capture(
            "same",
            "Ridgeline evaluates 7 × 9 while Gents prepares a proposal in the very same tab.",
        )
        switch = monotonic()
        ui.key("Alt_L+2")
        beta = ui.run("beta", 0, "echo notes $((12*7))", "notes 84")
        beta_ms = milliseconds(switch)
        beta_pid = pane(beta["state"], 0)["shell"]
        ui.view("beta", gents="pending", gents_op="", timeout=90)

        # Leave half a command unsent. Returning from the agent should re-focus
        # the exact editor and finish that line, not start a second command.
        ui.type("echo backlog ")
        ui.key("Control_L+g")
        review = ui.view("alpha", focus=-1, gents="pending")["state"]
        question, fingerprint = review["question"], review["fingerprint"]
        assert question and fingerprint and review["word"]
        assert (
            review["session"] == first["session"]
            and pane(review, 0)["shell"] == alpha_pid
        )
        ui.capture(
            "review",
            "Agents opens the original Gents request beside the Ridgeline shell.",
        )
        ui.key("Alt_L+Left")
        returned = ui.run("beta", 0, "$((6*6))", "backlog 36")
        assert (
            returned["gents"] == "pending"
            and pane(returned["state"], 0)["shell"] == beta_pid
        )
        ui.capture(
            "notes",
            "Back restores the Notes draft. The shell evaluates it while Gents still awaits a decision.",
        )
        ui.key("Control_L+g")
        same = ui.view("alpha", focus=-1, gents="pending")["state"]
        assert (same["question"], same["fingerprint"]) == (question, fingerprint)
        ui.key("Control_L+d", "alpha")
        denied = ui.view("alpha", gents="denied", timeout=90)["state"]
        assert denied["phase"] == "denied" and denied["session"] == review["session"]
        ui.capture(
            "denied",
            "A single desktop denial resolves the question without granting a write.",
        )

        ui.key("Alt_L+3")
        left = ui.run(
            "gamma",
            0,
            "for n in 2 4 8 16 32; do echo $n squared is $((n*n)); done",
            "32 squared is 1024",
        )
        ui.key("Control_L+s", "gamma")
        split = ui.view("gamma", line=True)
        right = split["pane"]
        assert right != 0 and len(tab(split["state"])["panes"]) == 2
        both = ui.run(
            "gamma",
            right,
            "for n in 2 4 8 16 32; do echo $n cubed is $((n*n*n)); done",
            "32 cubed is 32768",
        )["state"]
        pids = {p["id"]: p["shell"] for p in tab(both)["panes"]}
        assert pids[0] == pane(left["state"], 0)["shell"] and pids[0] != pids[right]
        ui.key("Control_L+t", "gamma")
        other = ui.view("gamma", active=2, line=True)
        assert len(other["state"]["tabs"]) == 2
        other_id = other["pane"]
        extra = ui.run(
            "gamma", other_id, "echo total $((1024+32768))", "total 33792", active=2
        )
        other_pid = pane(extra["state"], other_id)["shell"]
        assert other_pid not in pids.values()
        ui.key("Control_L+1", "gamma")
        ui.view("gamma", focus=right, line=True)
        ui.capture(
            "split",
            "Two shells share the first Build tab. The filled cell follows the selected terminal.",
        )
        ui.key("Control_L+p", "gamma")
        parked = ui.view("gamma", active=2)["state"]
        assert tab(parked, 1)["parked"] and pane(parked, other_id)["shell"] == other_pid
        ui.capture(
            "parked",
            "Parking the pair reveals the other tab. The recovery button keeps the split map.",
        )
        ui.key("Control_L+Shift_L+p", "gamma")
        restored = ui.view("gamma", focus=right, line=True)["state"]
        assert not tab(restored)["parked"] and restored["epoch"] == both["epoch"]
        assert {p["id"]: p["shell"] for p in tab(restored)["panes"]} == pids
        assert "32 cubed is 32768" in pane(restored, right)["text"]
        ui.key("Control_L+Tab")
        resumed = ui.run("gamma", 0, "echo last $n", "last 32")["state"]
        assert "32 squared is 1024" in pane(resumed, 0)["text"]
        ui.capture(
            "recovered",
            "Both shell identities return. Switching panes and reading the loop variable confirms live shell state.",
        )
        ui.key("Alt_L+1")
        final = ui.view("alpha", gents="denied")["state"]
        assert final["epoch"] == first["epoch"] and pane(final, 0)["shell"] == alpha_pid
        assert (
            len(final["tabs"]) == len(tab(final)["panes"]) == 1
            and not tab(final)["parked"]
        )
        return {
            "shots": ui.shots,
            "elapsed_ms": milliseconds(start),
            "beta_ms": beta_ms,
            "same_ms": same_ms,
            "review_in_flight_at_first_output": beta["gents_op"] == "review",
            "question": question,
            "fingerprint": fingerprint,
            "session": review["session"],
            "records": denied["records"],
            "commands": ui.commands,
            "alpha_pid": alpha_pid,
            "beta_pid": beta_pid,
            "gamma_pair": [[key, value] for key, value in pids.items()],
            "gamma_other": [other_id, other_pid],
        }
