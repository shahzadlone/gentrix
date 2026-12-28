"""Drive only the native slice window on an authenticated, disposable X server."""

from contextlib import ExitStack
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


class Desktop:
    def __init__(self, binary, sock, out):
        self.binary, self.sock = binary, sock
        self.images = out / "images"
        self.app = None

    def __enter__(self):
        self.images.mkdir(parents=True, exist_ok=True)
        with ExitStack() as stack:
            home = Path(stack.enter_context(TemporaryDirectory(prefix="gentrix-seat-")))
            previous = os.environ.get("XAUTHORITY")
            try:
                display, self.conn = stack.enter_context(seat(home))
                self.env = dict(
                    os.environ,
                    DISPLAY=display,
                    QT_QPA_PLATFORM="xcb",
                    QT_SCALE_FACTOR="1",
                    LIBGL_ALWAYS_SOFTWARE="1",
                    HOME=str(home),
                    XDG_RUNTIME_DIR=str(home),
                    DBUS_SESSION_BUS_ADDRESS="disabled:",
                    GENTRIX_SLICE_OBSERVE="1",
                )
            finally:
                if previous is None:
                    os.environ.pop("XAUTHORITY", None)
                else:
                    os.environ["XAUTHORITY"] = previous
            self.title = self.conn.intern_atom("_NET_WM_NAME")
            stack.callback(self.kill)
            self.open()
            self.stack = stack.pop_all()
        return self

    def __exit__(self, *exc):
        self.stack.close()

    def kill(self):
        if self.app is not None:
            self.app.kill()
            self.app.wait(timeout=4)
            self.app = None

    def _alive(self):
        if self.app is None or self.app.poll() is not None:
            raise RuntimeError("native slice window is not running")

    def _report(self, win):
        prop = win.get_full_property(self.title, X.AnyPropertyType)
        if prop and prop.value.startswith(b"Gentrix {"):
            return json.loads(prop.value.removeprefix(b"Gentrix "))

    def open(self):
        if self.app is not None:
            raise RuntimeError("desktop already open")
        self.app = sp.Popen([self.binary, self.sock], env=self.env)
        self.commands = 0
        root = self.conn.screen().root

        def ready():
            self._alive()
            for win in root.query_tree().children:
                try:
                    if win.get_attributes().map_state == X.IsViewable and self._report(
                        win
                    ):
                        return win
                except error.BadWindow:
                    continue  # Qt may retire a transient between X requests.

        self.win = wait_for(ready, "first rendered desktop state")
        self.win.set_input_focus(X.RevertToParent, X.CurrentTime)
        self.conn.sync()

    def key(self, letter):
        self._alive()
        if letter not in ("r", "d", "p", "h", "l", "v"):
            raise ValueError(letter)
        codes = [
            self.conn.keysym_to_keycode(XK.string_to_keysym(k))
            for k in ("Control_L", letter)
        ]
        if not all(codes):
            raise RuntimeError(f"unavailable shortcut: Ctrl+{letter}")
        self.win.set_input_focus(X.RevertToParent, X.CurrentTime)
        for code in codes:
            xtest.fake_input(self.conn, X.KeyPress, code)
        for code in reversed(codes):
            xtest.fake_input(self.conn, X.KeyRelease, code)
        self.conn.sync()
        self.commands += 1

    def wait(self, phase, records, parked=False, narrow=False, contains=""):
        """Return the painted reply, not a separate observation from the service."""
        wanted = (phase, records, parked, narrow)
        deadline = monotonic() + 90
        observed = None
        while monotonic() < deadline:
            self._alive()
            report = self._report(self.win)
            if report:
                state = report["state"]
                fields = tuple(
                    state[k] for k in ("phase", "records", "parked", "narrow")
                )
                observed = (fields, report["commands"], state["result"])
                if (
                    report["commands"] >= self.commands
                    and fields == wanted
                    and contains in state["terminal"]
                ):
                    return state
            sleep(0.025)
        raise TimeoutError(
            f"expected {wanted}, commands={self.commands}, {contains=}; saw {observed}"
        )

    def shot(self, name):
        self._alive()
        geometry = self.win.get_geometry()
        size = geometry.width, geometry.height
        raw = self.win.get_image(0, 0, *size, X.ZPixmap, 0xFFFFFFFF)
        image = Image.frombytes("RGB", size, raw.data, "raw", "BGRX")
        image.save(self.images / f"{name}.webp", lossless=True)
        return image
