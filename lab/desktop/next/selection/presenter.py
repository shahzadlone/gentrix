"""Shared XTEST driver for bounded-viewport clients. Private displays only."""

import os
import selectors
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from time import sleep

from Xlib import XK, X, Xutil, protocol
from Xlib.error import BadDrawable, BadWindow
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from trial import MINT, until

# The original five remain the default for historical reproduction.
CLIENTS = tuple(os.environ.get("GENTRIX_PRESENTERS", "electron gpui gtk qt rune").split())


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


class CommandTimeout(TimeoutError):
    """No keyboard command arrived from the selected client."""


class Viewer:
    def __init__(self, screen, proc, poll, x):
        self.screen = screen
        self.x = x
        self.proc = proc
        self.poll = poll
        self.window = None
        poll.register(proc.stdout, selectors.EVENT_READ)

    def request_focus(self):
        self.window.configure(x=self.x, y=0, border_width=0, stack_mode=X.Above)
        conn = self.screen.conn
        hints = self.window.get_wm_hints()
        # Globally active clients (e.g. AWT) choose their own focus proxy.
        if hints and hints.flags & Xutil.InputHint and not hints.input:
            take = conn.intern_atom("WM_TAKE_FOCUS")
            # AWT publishes the hint and the matching protocol separately.
            until(lambda: take in (self.window.get_wm_protocols() or ()), "WM_TAKE_FOCUS")
            self.window.send_event(
                protocol.event.ClientMessage(
                    window=self.window,
                    client_type=conn.intern_atom("WM_PROTOCOLS"),
                    data=(32, [take, X.CurrentTime, 0, 0, 0]),
                )
            )
        else:
            self.window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        conn.sync()

    def focus(self):
        self.request_focus()
        # A server round-trip alone doesn't mean a focus proxy has taken input.
        # Never send a key while the preceding document is still the recipient.
        until(self.owns_focus, "presenter focus")

    def owns_focus(self):
        focused = self.screen.conn.get_input_focus().focus
        try:
            while focused not in (X.NONE, X.PointerRoot, self.screen.root):
                if focused == self.window:
                    return True
                focused = focused.query_tree().parent
        except BadWindow:
            return False
        return False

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
        xtest.fake_input(conn, X.KeyPress, code)
        if hold := os.getenv("GENTRIX_KEY_HOLD_MS"):
            conn.flush()
            sleep(int(hold) / 1000)
        xtest.fake_input(conn, X.KeyRelease, code)
        conn.sync()
        if not self.poll.select(3):
            raise CommandTimeout(key)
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
