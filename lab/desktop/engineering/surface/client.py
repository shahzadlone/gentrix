"""Private X11 client driving: type through the window, inspect the real PTY and pixels."""

from contextlib import ExitStack, contextmanager
from pathlib import Path
from queue import Empty, Queue
import os
import subprocess as sp
import sys
from threading import Thread
from time import monotonic, sleep

from PIL import ImageChops

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "workspace"), str(HERE.parents[2])]
from acceptance import Host, Shells, Surface, button, click, wait_for
from launch import process
from input.probe import type_keys

NAMES = ("qt", "egui", "gpui")


def require_seat():
    d = os.environ.get("DISPLAY")
    if (
        not __debug__
        or d != os.environ.get("GENTRIX_PRIVATE_DISPLAY")
        or d not in (":754", ":842", ":883", ":884")
    ):
        raise ValueError("use a private measurement seat")


def clipboard():
    # An external reader on the disposable display. No writes or application hooks.
    return sp.check_output(
        [
            sys.executable,
            "-B",
            "-c",
            'import gi; gi.require_version("Gtk","3.0"); from gi.repository import Gtk,Gdk; '
            'print(Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text() or "",end="")',
        ],
        timeout=4,
    ).decode()


def near(a, b):
    return max(abs(x - y) for x, y in zip(a, b, strict=True)) <= 3


def changes(a, b):
    return sum(ImageChops.difference(a, b).convert("L").histogram()[20:])


class Client:
    def __init__(self, screen, proc, core, owner):
        self.screen = screen
        self.proc = proc
        self.host = Host(screen, proc)
        self.core = core
        self.owner = owner
        self.events = Queue()
        self.text = ["", ""]
        self.packets = [None, None]

        def listen():
            for msg in proc.stdout:
                self.events.put(msg.decode().rstrip("\r\n"))

        Thread(target=listen, daemon=True).start()

    def receive(self, kind, timeout=1):
        end = monotonic() + timeout
        while True:
            try:
                msg = self.events.get(timeout=max(0, end - monotonic()))
            except Empty:
                return None
            print("event", repr(msg), flush=True)
            if msg.split(" ", 1)[0] == kind:
                return msg
            if not msg.startswith("edit "):
                raise AssertionError(("unexpected", msg, kind))

    def keys(self, *names):
        type_keys(self.screen, names)

    def editor(self, side):
        click(self.screen, 282 + 560 * side, 331)
        sleep(0.10)

    def focus(self):
        wait_for(self.host.locate, "native window", 20)
        self.editor(0)
        wait_for(self.host.owns_focus, "native ownership", 3)

    def marker(self, side):
        return self.screen.grab(628 + 560 * side, 74, 1, 1).getpixel((0, 0))

    def project(self, cmd):
        self.core.stdin.write((cmd + "\n").encode())
        self.core.stdin.flush()
        packet = [self.core.stdout.readline() for _ in range(11)]
        assert all(packet)
        _, side, r, g, b, status = packet[0].decode().strip().split(" ", 5)
        side = int(side)
        self.text[side] = b"".join(packet[1:]).decode().rstrip("\n")
        self.packets[side] = b"".join(packet)
        return side, (int(r), int(g), int(b)), status

    def post(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def command(self, cmd):
        side, token, status = self.project(cmd)
        self.post(self.packets[side])
        wait_for(lambda: near(self.marker(side), token), "visible " + cmd.split()[0], 4)
        return status

    def load(self, side):
        lines = self.owner.request("capture", side).rstrip().splitlines()
        assert lines
        self.command(f"load {side} {len(lines)}\n" + "\n".join(lines))

    def transcript(self, i):
        return self.screen.grab(123 + 560 * i, 100, 530, 195)

    def render(self, path):
        self.screen.grab(0, 0, 1344, 900).save(path, lossless=True)

    def prepare(self):
        # Hide setup noise. The text in the viewport must come back through the PTY parser.
        self.owner.request(
            "send",
            0,
            data=(
                'clear; for i in {01..22}; do echo "Trail $i    ridge elevation"; done; '
                'echo "cedar map    界    café    e\u0301"; echo "Ready for review"\r'
            ).encode(),
        )
        self.owner.request(
            "send",
            1,
            data=b'clear; echo "Ridgeline / build monitor"; echo "Build complete"\r',
        )
        for i, witness in enumerate(
            ("Ready for review\nlab $", "Build complete\nlab $")
        ):
            self.owner.wait_for(i, witness)
            self.load(i)
        assert "cedar map" in self.text[0] and "Build complete" in self.text[1]

    def navigation(self, row, original):
        self.editor(0)
        self.keys(*"draft")
        # Page replacement clears native selection. Compare to the original
        # unselected glyphs, and retain the separate highlight measurement.
        row["highlight_px"] = changes(original, self.transcript(0))
        sibling = self.transcript(1)
        for key, sign in [("Page_Up", -1), ("Page_Down", 1)]:
            self.keys(key)
            action = self.receive("page")
            row[key] = action == f"page 0 {sign}"
            if row[key]:
                self.command(action)
                n = changes(original, self.transcript(0))
                row[key + "_px"] = n
                row[key] = n > 100 if sign < 0 else n < 20
        self.keys("Control_L+f", *"ridge", "Return")
        for iteration in range(2):
            if iteration:
                self.keys("Return")
            action = self.receive("find")
            if action == "find 0 ridge":
                row.setdefault("find", []).append(self.command(action))
        self.keys("Escape")
        sleep(0.12)
        self.keys("Control_L+a", "Control_L+c")
        row["draft"] = clipboard() == "draft"
        row["peer_px"] = changes(sibling, self.transcript(1))
        self.keys("Control_L+a", *"echo", "space", *"cedar", "Return")
        reply = self.receive("send")
        row["submit"] = reply == "send 0 echo cedar"
        if row["submit"]:
            self.owner.request("send", 0, data=b"echo cedar\r")
            self.owner.wait_for(0, "\ncedar\nlab $")
        self.load(0)
        row["pty_result"] = "\ncedar\nlab $" in self.text[0]

    def copy(self, row):
        # Drag across real glyphs, then use a fresh external clipboard request.
        self.screen.move(129, 111)
        sleep(0.04)
        button(self.screen, True)
        try:
            for x in range(130, 380, 10):
                self.screen.move(x, 111)
                sleep(0.009)
        finally:
            button(self.screen, False)
        self.keys("Control_L+c")
        line = clipboard()
        row["pointer_copy"] = (
            len(line.strip()) > 4 and line in self.text[0] and "ridge" in line
        )
        self.keys("Control_L+a", "Control_L+c")
        output = clipboard()
        row["all_copy"] = output.rstrip() == self.text[0].rstrip()
        row["wide"] = "界" in output
        row["precomposed"] = "café" in output
        row["combining"] = "e\u0301" in output
        row["source_combining"] = "e\u0301" in self.text[0]
        print("clipboard", repr(line), repr(output), repr(self.text[0]), flush=True)
        self.editor(0)


@contextmanager
def running(root, build, keeper, name, log, screen=None, *, client_type=Client):
    require_seat()
    assert name in NAMES
    with ExitStack() as stack:
        if screen is None:
            screen = Surface()
            stack.callback(screen.conn.close)
        owner = Shells.start(root / "pty", keeper, 2, root)
        stack.callback(owner.request, "stop")
        for side in range(2):
            owner.wait_for(side, "lab $")
            owner.request("resize", side, 64, 29)
        core = stack.enter_context(process([build / "view"], log))
        proc = stack.enter_context(process([build / "release" / name / "desk"], log))
        client = client_type(screen, proc, core, owner)
        client.focus()
        client.prepare()
        yield client
