"""Shared XTEST driver for the five bounded-viewport clients. Private displays only."""

import os
import selectors
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from Xlib import XK, X
from Xlib.error import BadDrawable, BadWindow
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from trial import MINT, until

CLIENTS = ("electron", "gpui", "gtk", "qt", "rune")


def command(app):
    if app == "electron":
        return [
            os.environ["TRIAL_ELECTRON"],
            "--ozone-platform=x11",
            *(["--force-renderer-accessibility"] if os.getenv("TRIAL_PICK_AX") else []),
            str(HERE / "electron.cjs"),
        ]
    if app == "gtk":
        return [sys.executable, str(HERE / "gtk.py")]
    argv = [os.environ["TRIAL_PICK_" + app.upper()]]
    if app == "qt":
        argv.append(str(HERE / "Pick.qml"))
    return argv


class Viewer:
    def __init__(self, screen, proc, poll, x):
        self.screen = screen
        self.x = x
        self.proc = proc
        self.poll = poll
        self.window = None
        poll.register(proc.stdout, selectors.EVENT_READ)

    def focus(self):
        self.window.configure(x=self.x, y=0, border_width=0, stack_mode=X.Above)
        self.window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        self.screen.conn.sync()

    def setup(self):
        if self.proc.poll() is not None:
            raise RuntimeError(f"presenter exited: {self.proc.returncode}")
        for win in reversed(self.screen.root.query_tree().children):
            # Chromium can destroy a transient between QueryTree and either reply.
            try:
                if win.get_attributes().map_state != X.IsViewable:
                    continue
                geometry = win.get_geometry()
            except (BadWindow, BadDrawable):
                continue
            if (geometry.width, geometry.height) == (960, 644):
                self.window = win
                self.focus()
                return True
        return False

    def send(self, payload):
        self.proc.stdin.write(payload)
        self.proc.stdin.flush()
        return len(payload.encode())

    def selected(self, index):
        return (
            self.screen.grab(self.x + 5, 116 + 36 * index, 1, 1).getpixel((0, 0))
            == MINT
        )

    def wait(self, index):
        until(lambda: self.selected(index), f"row {index} not highlighted")

    def key(self, key):
        conn = self.screen.conn
        code = conn.keysym_to_keycode(XK.string_to_keysym(key))
        for kind in (X.KeyPress, X.KeyRelease):
            xtest.fake_input(conn, kind, code)
        conn.sync()
        assert self.poll.select(3), (key, "no command")
        action = self.proc.stdout.readline().strip()
        assert action == (
            "enter" if key == "Return" else key.lower().replace("_", "")
        ), (key, action)
        return action


@contextmanager
def presenter(screen, app, initial_payload, *, x=0):
    if (
        not __debug__
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != os.environ["DISPLAY"]
    ):
        raise RuntimeError("use integrated/measure.sh")
    with (
        subprocess.Popen(
            command(app), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as proc,
        selectors.DefaultSelector() as poll,
    ):
        view = Viewer(screen, proc, poll, x)
        try:
            view.send(initial_payload)
            until(view.setup, f"{app} presenter")
            view.wait(int(initial_payload.split("\t", 1)[0]))
            yield view
        finally:
            proc.stdin.close()
            try:
                status = proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
            if status:
                raise RuntimeError(f"{app} exit {status}")
