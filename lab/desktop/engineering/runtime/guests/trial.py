"""Drive the guest-enabled runtime client on a disposable Xvfb seat.

The test controls only the outer display. It reads the nested X server to
check containment, focus and geometry, never to arrange or type into the GUI.
"""

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
from secrets import randbelow
from select import select
import signal
import subprocess as sp
import sys
from time import monotonic, sleep

from PIL import Image
from Xlib import X
from Xlib.ext import xtest

from desktop import Window, milliseconds, pane, tab, wait_for
from frontier.gents.trial import GUI, mapped, processes, screen, size
from .page import guide

HERE = Path(__file__).resolve().parent
VENDOR = "eed56fcd57f276c18a81912098f66f490f62bc597a6e403d5079a4ced617af10"
FULL, SMALL = (2240, 1120), (2040, 1060)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def cut(pid):
    fd = os.pidfd_open(pid)
    try:
        signal.pidfd_send_signal(fd, signal.SIGKILL)
        assert select([fd], [], [], 5)[0]
    finally:
        os.close(fd)


def sandbox(pid):
    proc = Path(f"/proc/{pid}")
    status = dict(line.split(":", 1) for line in (proc / "status").read_text().splitlines())
    # Chromium rewrites argv[0] after forking from the zygote.
    args = (proc / "cmdline").read_bytes()
    assert b"--type=renderer" in args and b"--no-sandbox" not in args, args[:450]
    depth = len(status["NSpid"].split())
    assert depth > 1 and int(status["NoNewPrivs"]) == 1 and int(status["Seccomp"]) == 2
    return dict(pid=pid, pid_levels=depth, filters=int(status["Seccomp_filters"]))


def native(manager, name, workspace):
    procs = processes(manager)
    (pid,) = [p for p, exe in procs.items() if exe == GUI]
    assert "WebKitWebProcess" in procs.values(), procs
    guest = Path(f"/proc/{pid}")
    namespaces = ["user", "pid", "net", "mnt", "ipc"]
    for ns in namespaces:
        assert (guest / "ns" / ns).readlink() != (Path("/proc/self/ns") / ns).readlink()
    assert [s.name for s in (guest / "root/tmp/.X11-unix").iterdir()] == ["X" + name[1:]]
    assert not (guest / "root" / str(workspace).lstrip("/") / "desktop.sock").exists()
    return dict(pid=pid, webkit=True, namespaces=namespaces, x_sockets=1)


class Mixed(Window):
    def __init__(self, app, conn, images, inner, nest):
        super().__init__(app, conn, images)
        self.root, self.seat = conn.screen().root, inner.screen().root
        self.inner, self.nest = inner, nest
        self.observed = {}
        self.win.configure(x=0, y=0, width=FULL[0], height=FULL[1])
        conn.sync()
        wait_for(lambda: size(self.win) == FULL, "initial desktop bounds")

    def guests(self):
        return (self.report(self.win) or {}).get("guests", {})

    def ready(self, field):
        until = monotonic() + 20
        while monotonic() < until:
            guests = self.guests()
            if guests.get(field):
                return guests[field]
            sleep(0.025)
        raise TimeoutError((field, guests))

    def visible(self):
        return self.nest.get_attributes().map_state == X.IsViewable

    def layout(self, document, expected=None):
        def check():
            g = self.guests()
            if not (g.get("browser") and g.get("native") and self.visible()):
                return
            bx, by, bw, bh = g["browser"]
            x, y, w, h = g["native"]
            pos = self.root.translate_coords(self.nest, 0, 0)
            gui = mapped(self.seat, "Gents")
            if (
                g["viewport"] == f"{document} {bw}x{bh}"
                and (pos.x, pos.y) == (x, y)
                and x + w <= size(self.win)[0] and y + h <= size(self.win)[1]
                and gui and size(self.nest) == size(self.seat) == size(gui) == (w, h)
                and self.inner.get_input_focus().focus == gui
            ):
                assert 0 < bx < bx + bw < x and by == y and h == bh
                parent = self.nest.query_tree().parent
                while parent != self.win:
                    assert parent != self.root, "guest escaped the Gentrix window"
                    parent = parent.query_tree().parent
                bounds = dict(browser=g["browser"], native=g["native"], viewport=g["viewport"])
                if expected is None or bounds == expected:
                    return bounds

        return wait_for(check, f"contained, reflowed guests at {document}: {expected}")

    def click(self, field, dx=None, dy=None):
        x, y, w, h = self.ready(field)
        dx = w // 2 if dx is None else dx
        dy = h // 2 if dy is None else dy
        xtest.fake_input(self.conn, X.MotionNotify, x=x + dx, y=y + dy)
        self.conn.sync()
        if field == "native":
            def over_field():
                loc = self.seat.query_pointer()
                return (loc.root_x, loc.root_y) == (dx, dy)
            wait_for(over_field, "outer pointer crossed into the Gents seat")
        xtest.fake_input(self.conn, X.ButtonPress, 1)
        xtest.fake_input(self.conn, X.ButtonRelease, 1)
        self.conn.sync()

    def pixels(self, x, y, w, h):
        raw = self.root.get_image(x, y, w, h, X.ZPixmap, 0xFFFFFFFF)
        return Image.frombytes("RGB", (w, h), raw.data, "raw", "BGRX")

    def capture(self, name, caption):
        stem = f"guests-{name}"
        self.pixels(0, 0, *size(self.win)).save(self.images / f"{stem}.webp", lossless=True)
        self.shots.append([stem, caption])

    def read(self, label, field, expected):
        x, y, width, _ = self.ready(field)
        if field == "browser":
            dx, dy, w, h = 40, 146, 240, 46
        elif expected == "Tool ceiling":
            # The form recentres vertically when the seat becomes shorter.
            dx, dy, w, h = width // 2 - 283, 375, 130, 62
        else:
            dx, dy, w, h = width // 2 - 205, 315, 185, 45
        until = monotonic() + 8
        while monotonic() < until:
            if not self.guests().get(field):
                raise RuntimeError(f"{field} stopped during {label}")
            image = self.pixels(x + dx, y + dy, w, h)
            image = image.resize((2 * w, 2 * h), Image.Resampling.LANCZOS).convert("L")
            result = sp.check_output(
                ["tesseract", "stdin", "stdout", "--psm", "6"],
                input=f"P5\n{2 * w} {2 * h}\n255\n".encode() + image.tobytes(),
            ).decode()
            text = " ".join(result.split())
            if expected in text:
                self.observed[label] = text
                return
            sleep(0.08)
        raise AssertionError((label, expected, text))

    def type_native(self, label, word):
        self.click("focus_native")
        wait_for(lambda: self.conn.get_input_focus().focus == self.nest, "host gave keyboard to Xephyr")
        width = self.ready("native")[2]
        self.click("native", width // 2 - 75, 339)
        sleep(0.18)  # let WebKit deliver the click before the selection shortcut
        self.key("Control_L+a")
        self.type(word)
        self.read(label, "native", word)

    def type_note(self, word):
        self.click("focus_browser")
        self.click("browser", 112, 168)  # ordinary link to the route document
        self.layout("/maple")
        self.click("browser", 110, 169)
        self.type(word)
        self.read(word, "browser", word)

    def shell(self, command, expected):
        self.click("line")
        wait_for(lambda: self.conn.get_input_focus().focus == self.win, "host regained keyboard")
        return self.run("gamma", 0, command, expected)["state"]

    def exercise(self, workspace, name):
        start = monotonic()
        self.key("Alt_L+3")
        initial = self.view("gamma", focus=0, line=True)["state"]
        shell = pane(initial, 0)["shell"]
        self.ready("native")
        self.ready("browser")
        self.layout("/")
        self.read("startup", "native", "Tool ceiling")
        first = self.guests()
        browser = sandbox(first["renderer"])
        desktop = native(first["manager"], name, workspace)
        ready_ms = milliseconds(start)
        self.shell("ridge=37; echo start $((ridge+1))", "start 38")
        self.type_note("alpine")
        self.type_native("typed", "trails")
        full = self.layout("/maple")
        self.capture("mixed", "One Build tab: a live shell, a Chromium route draft and Gents Desktop on its private seat.")
        self.win.configure(width=SMALL[0], height=SMALL[1])
        self.conn.sync()
        wait_for(lambda: size(self.win) == SMALL, "resize the host")
        small = self.layout("/maple")
        for field in ("browser", "native"):
            assert all(a > b for a, b in zip(full[field][2:], small[field][2:]))
        self.read("resized", "native", "trails")
        self.read("resized_web", "browser", "alpine")
        self.shell("echo reflow $((ridge+2))", "reflow 39")
        self.key("Control_L+t", "gamma")
        other = self.view("gamma", active=2, line=True)
        other_shell = pane(other["state"], other["pane"])["shell"]
        self.key("Control_L+1", "gamma")
        self.view("gamma", focus=0, line=True)
        self.key("Control_L+p", "gamma")
        parked = self.view("gamma", active=2, line=True)["state"]
        assert tab(parked, 1)["parked"] and not tab(parked, 1)["panes"][0]["text"]
        wait_for(lambda: not self.visible(), "unmapped nested seat")
        hidden = self.guests()
        assert not hidden["browser"] and not hidden["native"]
        assert hidden["renderer"] == browser["pid"] and hidden["manager"] == first["manager"]
        self.run("gamma", other["pane"], "echo other $((5*7))", "other 35", active=2)
        self.capture("parked", "Parking hides both guests and parks the original terminal. Another shell is still usable.")
        self.key("Control_L+Shift_L+p", "gamma")
        self.view("gamma", focus=0, line=True)
        self.layout("/maple", expected=small)
        self.read("restored", "native", "trails")
        self.read("restored_web", "browser", "alpine")
        assert self.guests()["renderer"] == browser["pid"]
        assert native(self.guests()["manager"], name, workspace) == desktop
        recovered = self.shell("echo recovered $((ridge+3))", "recovered 40")
        self.capture("recovered", "Same processes and both edits after resize and recovery. The shell still has its variable.")

        cut(browser["pid"])
        self.ready("restart_browser")
        no_web = self.shell("echo renderer $((ridge+4))", "renderer 41")
        self.read("survived", "native", "trails")
        assert not self.guests()["browser"] and self.guests()["restart_browser"]
        self.capture("renderer", "Renderer killed. Gents keeps its edit, and only the browser offers Restart.")
        self.click("restart_browser")
        self.ready("browser")
        self.layout("/")
        fresh_browser = sandbox(self.guests()["renderer"])
        assert fresh_browser["pid"] != browser["pid"]
        self.type_note("summit")
        assert native(self.guests()["manager"], name, workspace) == desktop

        cut(desktop["pid"])
        self.ready("restart_native")
        wait_for(lambda: not self.visible(), "unmapped failed guest")
        no_gui = self.shell("echo desktop $((ridge+5))", "desktop 42")
        self.read("web_survived", "browser", "summit")
        assert not self.guests()["native"] and self.guests()["restart_native"]
        self.capture("native", "Gents Desktop killed. The new browser draft and original shell stay live.")
        self.click("restart_native")
        self.ready("native")
        self.layout("/maple")
        self.read("restarted", "native", "Tool ceiling")
        fresh_desktop = native(self.guests()["manager"], name, workspace)
        assert fresh_desktop["pid"] != desktop["pid"]
        self.type_native("new_gui", "forest")
        final = self.shell("echo final $((ridge+6))", "final 43")
        self.read("final_web", "browser", "summit")
        assert self.guests()["renderer"] == fresh_browser["pid"]
        for state in (recovered, no_web, no_gui, final):
            assert state["epoch"] == initial["epoch"] and pane(state, 0)["shell"] == shell
            assert "start 38" in pane(state, 0)["text"]
        self.capture("restarted", "Explicit restarts open fresh guests. Both accept new input; the shell was never restarted.")
        return dict(
            shots=self.shots, ready_ms=ready_ms, elapsed_ms=milliseconds(start),
            webengine=first["engine"], chromium=first["chromium"], gui_sha256=VENDOR,
            renderers=[browser, fresh_browser], desktops=[desktop, fresh_desktop],
            layouts=[full, small], observed=self.observed, commands=self.commands,
            shell=shell, other_shell=other_shell, same_epoch=True, park_hidden=True,
            recovered_drafts=True, explicit_restarts=True,
        )


@contextmanager
def environment(scratch, kit, url):
    # The runner's independent PID namespaces can all have PID 1. Don't derive
    # the filesystem X socket numbers from that PID on a shared /tmp.
    while True:
        n = 1200 + randbelow(28500)
        if all(not Path(f"/tmp/.X11-unix/X{i}").exists() for i in (n, n + 30000)):
            break
    outer, child = f":{n}", f":{n + 30000}"
    directory = scratch / "nested"
    previous = {key: os.environ.get(key) for key in ("DISPLAY", "XAUTHORITY")}
    try:
        with screen(scratch / "outer", outer, ["Xvfb", "-screen", "0", f"{FULL[0]}x{FULL[1]}x24"]) as conn:
            os.environ["DISPLAY"] = outer
            with screen(directory, child, [kit / "deps/usr/bin/Xephyr", "-resizeable", "-no-host-grab", "-screen", "800x880"]) as inner:
                nest = wait_for(lambda: mapped(conn.screen().root, "Xephyr"), "private nested seat")
                env = dict(
                    os.environ, QT_QPA_PLATFORM="xcb", QT_SCALE_FACTOR="1", LIBGL_ALWAYS_SOFTWARE="1",
                    DBUS_SESSION_BUS_ADDRESS="disabled:", HOME=str(scratch), XDG_RUNTIME_DIR=str(scratch),
                    GENTRIX_DESKTOP_OBSERVE="1", GUEST_SEAT=str(directory), GUEST_DISPLAY=child,
                    GUEST_MANAGER=str(HERE / "native.py"), GUEST_PYTHON=sys.executable,
                    GUEST_XID=str(nest.id), GUEST_PAGE=url,
                )
                yield env, conn, inner, nest
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def exercise(stage, root, out):
    if not __debug__ or os.getpid() != 1 or os.getuid() == 0:
        raise RuntimeError("requires the isolated runtime runner")
    kit = Path(os.environ["GENTS_GUI"])
    assert digest(kit / "pkg/usr/bin" / GUI) == VENDOR
    scratch = root / "guests"
    scratch.mkdir(mode=0o700)
    with guide() as url, environment(scratch, kit, url) as (env, conn, inner, nest):
        app = sp.Popen([stage / "guests-window", root / "desktop.sock"], cwd=root, env=env)
        try:
            ui = Mixed(app, conn, out / "images", inner, nest)
            try:
                result = ui.exercise(root, env["GUEST_DISPLAY"])
            except BaseException:
                if app.poll() is None:
                    print("guest state:", ui.guests(), file=sys.stderr)
                    ui.capture("failure", "Last frame before failure")
                raise
            ui.key("Control_L+q")
            assert app.wait(timeout=8) == 0
            return result
        finally:
            if app.poll() is None:
                app.terminate()
                app.wait(timeout=5)
