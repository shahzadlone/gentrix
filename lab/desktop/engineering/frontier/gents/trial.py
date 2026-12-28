"""One tiled X11 frame; an unmodified Gentrix window and an independent nested seat."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess as sp
import sys
from time import monotonic, sleep

from PIL import Image
from Xlib import X, XK, display
from Xlib.error import BadWindow
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "workbench"))
from journey import wait_for, workspace

WIDTH, HEIGHT, GAP = 2080, 920, 8
INITIAL, NARROW = 896, 728
GUI = "gents-desktop-tauri"


def ms(start):
    return round((monotonic() - start) * 1000, 1)


@contextmanager
def running(args, **kwargs):
    p = sp.Popen(args, stdin=sp.DEVNULL, **kwargs)
    try:
        yield p
    finally:
        if p.poll() is None:
            # X servers remove their private Unix sockets and locks on SIGTERM.
            p.terminate()
            p.wait(timeout=5)


@contextmanager
def screen(seat, name, command):
    seat.mkdir(mode=0o700)
    auth = str(seat / "auth")
    Path(auth).touch(mode=0o600)
    key = sp.check_output(["mcookie"], text=True).strip()
    sp.run(["xauth", "-f", auth, "add", name, ".", key], check=True)
    # Match extension lists for python-xlib; the guest has no access to host SHM.
    with running(
        [
            *command,
            name,
            "-auth",
            auth,
            "-nolisten",
            "tcp",
            "-noreset",
            "-extension",
            "MIT-SHM",
        ]
    ):
        previous = os.environ.get("XAUTHORITY")
        os.environ["XAUTHORITY"] = auth
        wait_for(
            lambda: (
                sp.run(
                    ["xdpyinfo", "-display", name], stdout=sp.DEVNULL, stderr=sp.DEVNULL
                ).returncode
                == 0
            ),
            "private X server",
        )
        connection = display.Display(name)
        if previous:
            os.environ["XAUTHORITY"] = previous
        try:
            yield connection
        finally:
            connection.close()
            if not previous:
                os.environ.pop("XAUTHORITY", None)


def mapped(root, title):
    for w in root.query_tree().children:
        try:
            if (
                w.get_attributes().map_state == X.IsViewable
                and w.get_geometry().width >= 640
                and title in (w.get_wm_name() or "")
            ):
                return w
        except BadWindow:
            # A transient child was destroyed after QueryTree.
            continue
    return None


def focus(win, connection):
    win.set_input_focus(X.RevertToParent, X.CurrentTime)
    connection.sync()
    assert connection.get_input_focus().focus.id == win.id


def size(win):
    g = win.get_geometry()
    return (g.width, g.height)


def descendants(pid):
    # Walk only children of our sandbox, not other applications on the machine.
    path = Path(f"/proc/{pid}")
    try:
        for tid in (path / "task").iterdir():
            for child in (tid / "children").read_text().split():
                yield int(child)
                yield from descendants(child)
    except FileNotFoundError:
        return


def executable(pid):
    return Path(f"/proc/{pid}/exe").readlink().name


def processes(pid):
    names = {}
    for child in descendants(pid):
        try:
            names[child] = executable(child)
        except FileNotFoundError:
            pass
    return names


class Frame:
    def __init__(self, outer, trial, out):
        self.host = outer
        self.root = outer.screen().root
        self.t, self.out = trial, out
        self.frame = self.root.create_window(
            0, 0, WIDTH, HEIGHT, 0, X.CopyFromParent, background_pixel=0x538379
        )
        self.frame.set_wm_name("Isolated split")
        self.frame.map()
        self.origin, self.width = WIDTH - INITIAL, INITIAL
        self.gui = self.qt = None
        self.results = {"positions": [], "observed": {}, "shell_ms": {}}

    @contextmanager
    def nested(self, stage, directory, name):
        with screen(
            directory,
            name,
            [
                stage / "deps/usr/bin/Xephyr",
                "-resizeable",
                "-no-host-grab",
                "-screen",
                f"{self.width}x{HEIGHT}",
            ],
        ) as self.inner:
            self.seat = self.inner.screen().root
            self.nest = wait_for(lambda: mapped(self.root, "Xephyr"), "nested server")
            self.nest.reparent(self.frame, self.origin, 0)
            self.nest.map()
            self.host.sync()
            yield
        wait_for(
            lambda: self.nest not in self.frame.query_tree().children,
            "nested server shutdown",
        )

    def arrange(self, width, left):
        self.origin, self.width = (0 if left else WIDTH - width), width
        self.nest.configure(x=self.origin, y=0, width=width, height=HEIGHT)
        self.qt.configure(
            x=width + GAP if left else 0, y=0, width=WIDTH - width - GAP, height=HEIGHT
        )
        self.host.sync()
        wait_for(lambda: size(self.seat) == (width, HEIGHT), "nested screen reflow")
        if self.gui:
            self.gui.configure(x=0, y=0, width=width, height=HEIGHT)
            self.inner.sync()
            wait_for(lambda: size(self.gui) == (width, HEIGHT), "desktop reflow")
        assert (
            self.nest.query_tree().parent == self.qt.query_tree().parent == self.frame
        )
        positions = {}
        for name, win in [("Gents", self.nest), ("Gentrix", self.qt)]:
            g = win.get_geometry()
            positions[name] = [g.x, g.width]
        a, b = sorted(positions.values())
        assert a[0] == 0 and a[1] + GAP == b[0] and sum(b) == WIDTH
        self.results["positions"].append(positions)

    def keys(self, *names):
        codes = [self.host.keysym_to_keycode(XK.string_to_keysym(s)) for s in names]
        assert all(codes)
        for key in codes:
            xtest.fake_input(self.host, X.KeyPress, key)
        for key in reversed(codes):
            xtest.fake_input(self.host, X.KeyRelease, key)
        self.host.sync()

    def click(self, dx, y):
        # All clicks and keys enter at the OUTER display, never via the guest connection.
        focus(self.nest, self.host)
        x = self.width // 2 + dx
        xtest.fake_input(self.host, X.MotionNotify, x=self.origin + x, y=y)
        self.host.sync()

        def pointed():
            pointer = self.seat.query_pointer()
            return (pointer.root_x, pointer.root_y) == (x, y)

        wait_for(pointed, "pointer across Xephyr")
        assert self.inner.get_input_focus().focus == self.gui
        xtest.fake_input(self.host, X.ButtonPress, 1)
        xtest.fake_input(self.host, X.ButtonRelease, 1)
        self.host.sync()
        sleep(0.18)

    def capture(self, label):
        sleep(0.2)
        raw = self.root.get_image(0, 0, WIDTH, HEIGHT, X.ZPixmap, 0xFFFFFFFF)
        im = Image.frombytes("RGB", (WIDTH, HEIGHT), raw.data, "raw", "BGRX")
        im.save(self.out / "images" / (label + ".webp"), lossless=True)
        return im

    def observe(self, label, y, h, needle, x=-290, w=580):
        # Read what reached the outer X server rather than querying a browser DOM.
        left = self.origin + self.width // 2 + x
        deadline = monotonic() + (8 if label.endswith("_ready") else 3)
        while monotonic() < deadline:
            raw = self.root.get_image(left, y, w, h, X.ZPixmap, 0xFFFFFFFF)
            im = Image.frombytes("RGB", (w, h), raw.data, "raw", "BGRX")
            im = im.resize((2 * w, 2 * h), Image.Resampling.LANCZOS).convert("L")
            result = sp.check_output(
                ["tesseract", "stdin", "stdout", "--psm", "6"],
                input=f"P5\n{2 * w} {2 * h}\n255\n".encode() + im.tobytes(),
            ).decode()
            text = " ".join(result.split())
            if needle in text:
                self.results["observed"][label] = text
                return
            sleep(0.1)
        self.capture("failure")
        raw = self.seat.get_image(0, 0, self.width, HEIGHT, X.ZPixmap, 0xFFFFFFFF)
        Image.frombytes("RGB", (self.width, HEIGHT), raw.data, "raw", "BGRX").save(
            self.out / "inner.png"
        )
        raise AssertionError((label, needle, text))

    @contextmanager
    def workbench(self):
        env = dict(
            os.environ,
            QT_QPA_PLATFORM="xcb",
            LIBGL_ALWAYS_SOFTWARE="1",
            DBUS_SESSION_BUS_ADDRESS="disabled:",
            XDG_RUNTIME_DIR=os.environ["HOME"],
        )
        with running([self.t.bin / "window", self.t.root / "workspace"], env=env) as p:
            self.qt = wait_for(lambda: mapped(self.root, "Gentrix"), "native workbench")
            self.qt.reparent(self.frame, 0, 0)
            self.qt.map()
            self.qt.configure(
                x=self.width + GAP if self.origin == 0 else 0,
                y=0,
                width=WIDTH - self.width - GAP,
                height=HEIGHT,
            )
            focus(self.qt, self.host)
            sleep(0.3)
            self.keys("Control_L", "Shift_L", "t")
            wait_for(lambda: self.writer() == "held", "native writer")
            yield p

    def writer(self):
        (line,) = self.t.inventory()
        fields = line.split()
        assert fields[10] == self.shell_pid
        return fields[4]

    def echo(self, word):
        start = monotonic()
        held = self.writer() == "held"
        focus(self.qt, self.host)
        if not held:
            self.keys("Control_L", "Shift_L", "t")
            wait_for(lambda: self.writer() == "held", "reacquire after focus change")
            self.results.setdefault("retakes", []).append(word)
        self.keys("Control_L", "l")
        for key in "echo " + word:
            self.keys("space" if key == " " else key)
        self.keys("Return")
        wait_for(
            lambda: "\n" + word + "\n" in self.t.client.state()["panes"][0]["text"],
            word,
        )
        self.results["shell_ms"][word] = ms(start)

    @contextmanager
    def desktop(self, stage, seat, name, mode):
        start = monotonic()
        with (
            (self.out / (mode + ".log")).open("w") as log,
            running(
                ["bash", HERE / "desktop.sh", stage, seat, name, mode],
                stdout=log,
                stderr=log,
            ) as p,
        ):

            def locate():
                if p.poll() is not None:
                    raise RuntimeError("guest exited: inspect private " + mode + ".log")
                return mapped(self.seat, "Gents")

            while not (gui := locate()):
                if monotonic() - start > 18:
                    raise TimeoutError("Gents Desktop")
                sleep(0.05)
            self.gui = gui
            self.gui.configure(x=0, y=0, width=self.width, height=size(self.seat)[1])
            focus(self.gui, self.inner)
            self.observe(mode + "_ready", 391, 31, "Tool ceiling", -283, 125)
            procs = processes(p.pid)
            (app,) = [pid for pid, name in procs.items() if name == GUI]
            assert "WebKitWebProcess" in procs.values(), procs
            guest = Path(f"/proc/{app}")
            isolated = [
                ns
                for ns in ("pid", "net", "mnt", "ipc", "user")
                if (guest / "ns" / ns).readlink()
                != (Path("/proc/self/ns") / ns).readlink()
            ]
            assert len(isolated) == 5
            sockets = [s.name for s in (guest / "root/tmp/.X11-unix").iterdir()]
            assert sockets == ["X" + name[1:]]
            assert not (
                guest / "root" / str(self.t.root / "workspace").lstrip("/")
            ).exists()
            tcp = [
                row.split()[1]
                for row in (guest / "net/tcp").read_text().splitlines()[1:]
                if row.split()[3] == "0A"
            ]
            assert tcp == (["0100007F:270F"] if mode == "foreground" else [])
            self.results[mode] = {
                "ready_ms": ms(start),
                "webkit": True,
                "namespaces": isolated,
                "x_sockets": len(sockets),
                "tcp4_listen": tcp,
            }
            yield p, app, procs
        self.gui = None
        wait_for(lambda: not mapped(self.seat, "Gents"), "unmapped guest")

    def local(self, stage, seat, name):
        with self.desktop(stage, seat, name, "local") as (p, app, _):
            self.click(245, 433)
            wait_for(lambda: self.writer() != "held", "focus released writer")
            self.click(-224, 498)
            self.observe("ceiling", 419, 32, "Metatools only", -266, 180)
            self.click(-75, 339)
            self.keys("End")
            for _ in range(5):
                self.keys("BackSpace")
            for key in "trails":
                self.keys(key)
            self.observe("name", 321, 33, "trails", -193, 144)
            self.capture("local")
            self.arrange(NARROW, True)
            self.observe("moved", 321, 33, "trails", -193, 144)
            self.echo("moved")
            self.capture("moved")
            self.click(240, 689)
            self.observe("manager", 287, 70, "systemctl", -251, 519)
            self.capture("manager")
            start = monotonic()
            os.kill(app, signal.SIGKILL)
            self.results["local"]["exit"] = p.wait(timeout=5)
            self.echo("survived")
            self.results["local"]["kill_to_reply_ms"] = ms(start)

    def remote(self, stage, seat, name, qt):
        with self.desktop(stage, seat, name, "foreground") as (_, app, procs):
            (server,) = [pid for pid, cmd in procs.items() if cmd == "gents"]
            self.click(-240, 633)
            self.observe("address", 380, 30, "Server address", -280, 190)
            self.click(-200, 416)
            for ch in "http://localhost:9999":
                if ch == ":":
                    self.keys("Shift_L", "semicolon")
                else:
                    self.keys("slash" if ch == "/" else ch)
            self.observe("target", 399, 33, "localhost:9999", -268, 285)
            self.click(220, 540)
            self.observe("approval", 90, 76, "Waiting for access")
            self.observe("node", 168, 37, "ridges", -290, 185)
            self.echo("pending")
            self.capture("request")
            start = monotonic()
            qt.kill()
            qt.wait(timeout=3)
            wait_for(lambda: self.writer() != "held", "released writer")
            self.results["qt_kill_to_release_ms"] = ms(start)
            self.observe("after_qt", 90, 76, "Waiting for access")
            self.click(-240, 280)  # Back on the still-live guest.
            self.observe("back", 377, 36, "Server address", -280, 190)
            with self.workbench():
                self.echo("rejoined")
                assert executable(app) == GUI
                os.kill(server, signal.SIGKILL)
                wait_for(
                    lambda: not Path(f"/proc/{server}").exists(), "foreground node exit"
                )
                self.click(220, 540)
                self.observe("offline", 493, 41, "Something went wrong")
                self.echo("offline")
                self.capture("offline")
                assert executable(app) == GUI

    def run(self, stage, scratch, number):
        c = self.t.start()
        self.shell_pid = self.t.inventory()[0].split()[10]
        files = c.act("launch", host="home", tool="files")["panes"][1]
        table = c.act("open", pane=files["id"], pin=files["pin"])["panes"][2]
        state = c.act("select", row=1, pane=table["id"])
        # Renew the whole display with the guest. X11 root properties can outlive a client.
        local = scratch / "local", f":{number + 30000}"
        remote = scratch / "remote", f":{number + 30001}"
        with self.workbench() as qt:
            self.echo("before")
            with self.nested(stage, *local):
                self.arrange(INITIAL, False)
                self.local(stage, *local)
            with self.nested(stage, *remote):
                self.arrange(INITIAL, False)
                self.remote(stage, *remote, qt)
        final = c.state()
        assert (
            state["revision"] == final["revision"]
            and state["panes"][2] == final["panes"][2]
        )
        self.results.update(
            same_shell=True, revision=final["revision"], row=table["rows"][1][0]
        )
        return self.results


class Dock(Frame):
    """Put the nested server inside the real client's QSplitter and park stack."""

    def observe(self, label, y, h, needle, x=-290, w=580):
        super().observe(label, self.top + y, h, needle, x, w)

    def capture(self, label):
        sleep(0.2)
        w, h = size(self.qt)
        raw = self.root.get_image(0, 0, w, h, X.ZPixmap, 0xFFFFFFFF)
        im = Image.frombytes("RGB", (w, h), raw.data, "raw", "BGRX")
        im.save(self.out / "images" / (label + ".webp"), lossless=True)

    def geometry(self):
        parent = self.nest.query_tree().parent
        while parent != self.qt:
            assert parent != self.root, "guest escaped the workbench"
            parent = parent.query_tree().parent
        pt = self.root.translate_coords(self.nest, 0, 0)
        self.origin, self.top = pt.x, pt.y
        self.width, height = size(self.nest)
        assert self.width >= 640 and self.top > 0 and self.origin + self.width <= WIDTH
        wait_for(lambda: size(self.seat) == (self.width, height), "screen resize")
        self.results["positions"].append([self.origin, self.top, self.width, height])
        return height

    def drag(self, delta):
        start = self.origin - 6
        y = self.top + 225
        xtest.fake_input(self.host, X.MotionNotify, x=start, y=y)
        xtest.fake_input(self.host, X.ButtonPress, 1)
        for i in range(1, 9):
            xtest.fake_input(self.host, X.MotionNotify, x=start + i * delta // 8, y=y)
            self.host.sync()
            sleep(0.025)
        xtest.fake_input(self.host, X.ButtonRelease, 1)
        self.host.sync()
        wait_for(lambda: size(self.nest)[0] == self.width - delta, "splitter release")
        height = self.geometry()
        # The private seat has no WM. Fit the guest to the new root as a WM would.
        self.gui.configure(width=self.width, height=height)
        self.inner.sync()
        wait_for(lambda: size(self.gui) == size(self.seat), "guest reflow")

    def run(self, stage, scratch, number):
        c = self.t.start()
        self.shell_pid = self.t.inventory()[0].split()[10]
        files = c.act("launch", host="home", tool="files")["panes"][1]
        data = c.act("open", pane=files["id"], pin=files["pin"])["panes"][2]
        original = c.act("select", row=1, pane=data["id"])
        seat, name = scratch / "inside", f":{number + 30002}"
        self.frame.configure(height=HEIGHT + 112)
        with self.nested(stage, seat, name):
            env = dict(
                os.environ,
                QT_QPA_PLATFORM="xcb",
                LIBGL_ALWAYS_SOFTWARE="1",
                DBUS_SESSION_BUS_ADDRESS="disabled:",
                XDG_RUNTIME_DIR=os.environ["HOME"],
                TEST_SEAT=str(self.nest.id),
            )
            with running([scratch / "dock", self.t.root / "workspace"], env=env):
                self.qt = wait_for(lambda: mapped(self.root, "Gentrix"), "dock window")
                self.qt.configure(x=0, y=0, width=WIDTH, height=HEIGHT + 112)
                focus(self.qt, self.host)
                wait_for(
                    lambda: size(self.qt) == (WIDTH, HEIGHT + 112), "client bounds"
                )
                sleep(0.35)
                self.geometry()
                self.echo("docked")
                with self.desktop(stage, seat, name, "local") as (_, app, _):
                    assert self.writer() == "held"
                    focus(self.nest, self.host)
                    wait_for(lambda: self.writer() == "free", "release on guest focus")
                    self.results["writer_after_move"] = self.writer()
                    x = self.origin + self.width // 2 - 75
                    xtest.fake_input(self.host, X.MotionNotify, x=x, y=self.top + 339)
                    xtest.fake_input(self.host, X.ButtonPress, 1)
                    xtest.fake_input(self.host, X.ButtonRelease, 1)
                    self.host.sync()
                    sleep(0.2)
                    self.keys("Control_L", "a")
                    for ch in "trails":
                        self.keys(ch)
                    self.observe("typed", 315, 45, "trails", -205, 185)
                    self.capture("inside")
                    focus(self.qt, self.host)
                    self.drag(135)
                    self.observe("dragged", 315, 45, "trails", -205, 185)
                    self.echo("resized")
                    self.capture("dragged")
                    self.keys("Control_L", "p")

                    def visible():
                        return self.nest.get_attributes().map_state == X.IsViewable

                    wait_for(
                        lambda: (
                            c.state()["parked"]
                            and not visible()
                            and self.writer() == "free"
                        ),
                        "park guest",
                    )
                    self.capture("hidden")
                    self.keys("Control_L", "p")
                    wait_for(
                        lambda: not c.state()["parked"] and visible(), "recover guest"
                    )
                    self.geometry()
                    self.observe("recovered", 315, 45, "trails", -205, 185)
                    assert self.writer() == "free" and executable(app) == GUI
                    assert c.state()["panes"][2] == original["panes"][2]
                    assert self.results["positions"][1] == self.results["positions"][2]
                    self.capture("recovered")
                    self.echo("again")
                    self.results.update(
                        park_hidden=True, recovered_read_only=True, same_gui=True
                    )
        return self.results


def main(binaries, stage, scratch, out):
    out.mkdir()
    (out / "images").mkdir()
    digests = {}
    for exe, expected in [
        (GUI, "eed56fcd57f276c18a81912098f66f490f62bc597a6e403d5079a4ced617af10"),
        ("gents", "d8119723625e41b93239dc7c3fe19f673acc2a69a67de47e3a5f3a4cf1664851"),
    ]:
        with (stage / "pkg/usr/bin" / exe).open("rb") as f:
            digests[exe] = hashlib.file_digest(f, "sha256").hexdigest()
        assert digests[exe] == expected
    number = 1100 + os.getpid() % 25000
    name = f":{number}"
    with (
        workspace(binaries, scratch, 5) as trial,
        screen(
            scratch / "outer", name, ["Xvfb", "-screen", "0", f"{WIDTH}x{HEIGHT}x24"]
        ) as outer,
    ):
        os.environ["DISPLAY"] = name
        results = Frame(outer, trial, out).run(stage, scratch, number)
    name = f":{number + 1}"
    with (
        workspace(binaries, scratch, 5) as trial,
        screen(
            scratch / "dockseat",
            name,
            ["Xvfb", "-screen", "0", f"{WIDTH}x{HEIGHT + 112}x24"],
        ) as outer,
    ):
        os.environ["DISPLAY"] = name
        results["dock"] = Dock(outer, trial, out).run(stage, scratch, number)
    results["sha256"] = digests
    (out / "results.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
