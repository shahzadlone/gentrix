"""Desktop, private page, phone and catalog share one live keeper. Linux, lab only."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import socket
import subprocess as sp
import sys
from time import monotonic, sleep

from PIL import Image
from Xlib import X, XK
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "workbench"))
from journey import workspace, wait_for
from window_trial import seat
from phone import phone
from advance.catalog.measure import catalogs, digest, manifest, snapshot, size

CTRL = "Control_L"
SHIFT = "Shift_L"
ALT = "Alt_L"


def elapsed(start):
    return round((monotonic() - start) * 1000, 2)


class Desktop:
    def __init__(self, t, dest, conn, name, gents):
        self.t, self.dest, self.conn = t, dest, conn
        self.xroot = conn.screen().root
        self.log = t.root / "window.log"
        self.lenses = t.root / "extensions"
        self.lenses.mkdir(mode=0o700)
        for filename in ("record.lens", "trail.lens"):
            shutil.copyfile(
                HERE.parent / "advance/sdk" / filename, self.lenses / filename
            )
        home = t.root / "desktop"
        self.env = dict(
            os.environ,
            DISPLAY=name,
            QT_QPA_PLATFORM="xcb",
            LIBGL_ALWAYS_SOFTWARE="1",
            HOME=str(home),
            XDG_RUNTIME_DIR=str(home),
            DBUS_SESSION_BUS_ADDRESS="disabled:",
            GENTRIX_TRACE="1",
            GENTRIX_GENTS=str(gents),
            GENTRIX_LENSES=str(self.lenses),
        )
        self.app = None

    def open(self):
        start = monotonic()
        with self.log.open("w") as f:
            self.app = sp.Popen(
                [self.t.bin / "window", self.t.root / "workspace"],
                env=self.env,
                stderr=f,
            )
        self.pos = 0

        self.win = wait_for(self.mapped, "workspace window")
        self.win.configure(x=0, y=0, width=1400, height=920)
        self.win.set_input_focus(X.RevertToParent, X.CurrentTime)
        self.conn.sync()
        self.expect("layout " + str(self.t.client.state()["revision"]))
        return elapsed(start)

    def mapped(self):
        if self.app.poll() is not None:
            raise RuntimeError("native client exited")
        for w in self.xroot.query_tree().children:
            if (
                w.get_attributes().map_state == X.IsViewable
                and w.get_geometry().width > 700
            ):
                return w

    def stop(self):
        if self.app and self.app.poll() is None:
            self.app.kill()
            self.app.wait(timeout=4)

    def expect(self, action):
        def check():
            if self.app.poll() is not None:
                raise RuntimeError("native window exited")
            lines = self.log.read_text().splitlines()
            for i, line in enumerate(lines[self.pos :], self.pos):
                if line.startswith("workspace: " + action):
                    self.pos = i + 1
                    return line.split("workspace: ", 1)[1]

        return wait_for(check, action)

    def keys(self, *keys):
        codes = [self.conn.keysym_to_keycode(XK.string_to_keysym(s)) for s in keys]
        assert all(codes), keys
        for key in codes:
            xtest.fake_input(self.conn, X.KeyPress, key)
        for key in reversed(codes):
            xtest.fake_input(self.conn, X.KeyRelease, key)
        self.conn.sync()

    def action(self, op, *keys):
        self.keys(*keys)
        self.expect("accepted " + op + " ")

    def mouse(self, x, y, delta=0):
        xtest.fake_input(self.conn, X.MotionNotify, x=x, y=y)
        xtest.fake_input(self.conn, X.ButtonPress, 1)
        for i in range(1, 9):
            if delta:
                xtest.fake_input(self.conn, X.MotionNotify, x=x + delta * i // 8, y=y)
        xtest.fake_input(self.conn, X.ButtonRelease, 1)
        self.conn.sync()

    def capture(self, name):
        sleep(0.22)  # composition after a state assertion, not used for timings
        geometry = wait_for(self.mapped, "mapped workspace").get_geometry()
        w, h = geometry.width, geometry.height
        assert (w, h) == (1400, 920), (w, h)
        raw = self.xroot.get_image(0, 0, w, h, X.ZPixmap, 0xFFFFFFFF)
        image = Image.frombytes("RGB", (w, h), raw.data, "raw", "BGRX")
        assert image.getextrema()[1][1] > 200
        image.save(self.dest / (name + ".webp"), lossless=True)
        return image

    def tools(self, count=3):
        self.keys(CTRL, "j")
        self.keys(CTRL, SHIFT, "e")
        self.expect("choices " + str(count))

    def dismiss(self):
        self.keys(CTRL, SHIFT, "e")
        self.expect("tools-closed")

    def choose(self, number, result):
        start = monotonic()
        self.keys(ALT, str(number))
        line = self.expect(result)
        return elapsed(start), line

    def shell(self, word):
        start = monotonic()
        self.keys(CTRL, "l")
        for ch in "echo " + word:
            self.keys("space" if ch == " " else ch)
        self.action("send", "Return")
        wait_for(
            lambda: "\n" + word + "\n" in self.t.client.state()["panes"][0]["text"],
            "shell output after " + word,
        )
        return elapsed(start)

    def guest(self):
        self.tools()
        ms, line = self.choose(1, "review ready ")
        pid, x, y, w, h = map(int, line.split()[2:])
        assert pid > 1 and w >= 315 and h > 250, line
        current = wait_for(self.mapped, "browser workspace")
        assert current.id == self.win.id, "WebEngine replaced the top-level window"
        self.browser = (x, y, w)
        return pid, ms

    def validate(self, old=False):
        x, y, w = self.browser
        start = monotonic()
        self.mouse(x + w * (3 if old else 1) // 4, y + 224)
        self.expect("review running ")
        self.expect("review " + ("invalid" if old else "valid") + " ")
        return elapsed(start)


@contextmanager
def window(t, dest, gents):
    home = t.root / "desktop"
    home.mkdir(mode=0o700)
    with seat(home) as (name, conn):
        view = Desktop(t, dest, conn, name, gents)
        try:
            yield view
        except BaseException:
            if view.app and view.app.poll() is None and hasattr(view, "win"):
                view.capture("failure")
            if view.log.exists():
                print(view.log.read_text()[-3500:], file=sys.stderr)
            raise
        finally:
            view.stop()


def reader_grant(t):
    state = t.client.state()
    check = t.link("inspect").ask("selected", pane="p3", revision=state["revision"])
    return check["shared"]


def confirm_layout(t, expected):
    state = t.client.state()
    assert state["owner"] == t.epoch and not state["writer"] and not state["grant"]
    assert state["panes"][1:] == expected["panes"][1:]
    assert (
        state["ratio"] == expected["ratio"]
        and state["revision"] == expected["revision"]
    )
    assert not reader_grant(t) and t.inventory()[0].split()[4] == "free"
    return state


def check_catalog(t, result, binding):
    # Copy only after shutdown. Never use live file copies as a backup.
    store = t.root / "catalog"
    archive = t.root / "archive"
    t.disconnect()
    shutil.copytree(store, archive)
    saved = manifest(archive)
    probe = t.root / "probe"
    shutil.copytree(archive, probe)
    head, chain = snapshot(probe, binding)
    durable = json.loads(head["payload"])
    assert head["revision"] == result["revision"] and durable["owner"] == t.epoch
    assert durable["panes"][1]["selected"] == 2 and durable["ratio"] == result["ratio"]
    assert not any(
        word in head["payload"]
        for word in (
            "Cascade Pass",
            "Maple Pass",
            "independent",
            "recipient",
            "writer",
            "grant",
            "Gents",
        )
    )
    # Advance the disposable copy one more step. Prove rollback rather than
    # merely reopening the same files and observing the same values.
    expected = t.start().state()
    newer = t.client.act("ratio", ratio=60)
    assert newer["revision"] == head["revision"] + 1 and expected["ratio"] != 60
    t.disconnect()
    store.rename(t.root / "ahead")
    shutil.copytree(archive, store)
    assert manifest(store) == saved
    start = monotonic()
    t.start()
    confirm_layout(t, expected)
    result["rollback_ms"] = elapsed(start)
    t.disconnect()
    assert snapshot(store, binding) == (head, chain) and manifest(archive) == saved
    result.update(
        commits=len(chain),
        catalog_bytes=size(archive)["bytes"],
        advanced=newer["revision"],
    )


def run(t, ui, dest):
    result = {}
    c = t.start()
    original = t.inventory()[0].split()[10]

    def same_shell():
        current = t.inventory()
        assert len(current) == 1 and current[0].split()[10] == original

    grant = c.act("take")["grant"]
    c.act(
        "send",
        grant=grant,
        text=r"printf '\033[48;2;23;109;72m\033[1m READY \033[0m  Café  /  𝕏  /  界\n'",
    )
    wait_for(lambda: "READY " in c.state()["panes"][0]["text"], "Unicode prompt")
    c.act("release")
    result["open_ms"] = ui.open()
    ui.action("launch", ALT, "n")
    ui.keys(CTRL, "j")
    ui.action("open", "Return")
    ui.action("select", "Down")
    data = c.state()["panes"][2]
    assert data["rows"][data["selected"]][0] == "Maple Pass"
    ui.action("take", CTRL, SHIFT, "t")
    result["shell_ms"] = ui.shell("independent")
    image = ui.capture("workspace")
    colors = image.crop((210, 655, 1390, 860)).getcolors(300000)
    result["color_pixels"] = sum(
        count for count, color in colors if color == (23, 109, 72)
    )
    assert result["color_pixels"] > 50, "styled terminal background not visible"
    # Drag the actual splitter. One layout decision, not one per motion event.
    initial = c.state()
    gutter = 212 + round(1168 * initial["ratio"] / 100) + 5
    ui.mouse(gutter, 355, -68)
    ui.expect("accepted ratio ")
    state = c.state()
    assert (
        state["revision"] == initial["revision"] + 1
        and state["ratio"] < initial["ratio"]
    )
    result["ratio"] = state["ratio"]
    with phone(t, dest) as device:
        ui.tools()
        ui.capture("choices")
        result["trail_ms"], _ = ui.choose(3, "card trail")
        device.refresh(False)
        assert not reader_grant(t)
        ui.capture("card")
        ui.dismiss()
        ui.tools()
        result["record_ms"], _ = ui.choose(2, "card record")
        ui.capture("record")
        ui.dismiss()
        ui.tools()
        withdrawn = ui.lenses / "trail.lens"
        recipient = "trail:" + digest(withdrawn)
        withdrawn.unlink()
        ui.choose(3, "row-failed")
        assert not reader_grant(t)
        inspector = t.link("inspect")
        target = dict(pane="p3", revision=state["revision"], recipient=recipient)
        wait_for(
            lambda: not inspector.ask("selected", **target)["shared"],
            "failed tool released its named approval",
        )
        ui.dismiss()
        ui.tools(2)
        ui.dismiss()
        shutil.copyfile(
            HERE.parent / "advance/sdk/trail.lens", ui.lenses / "trail.lens"
        )
        assert "error" in inspector.ask("read", **target, pin=data["pin"])
        # Failure before a tool has started is also a cancellation boundary.
        pending = t.link()
        assert pending.ask("borrow", **target, pin=data["pin"])["approved"]
        assert inspector.ask("selected", **target)["shared"]
        pending.close()
        wait_for(
            lambda: not inspector.ask("selected", **target)["shared"],
            "abandoned tool permission",
        )
        assert c.state()["revision"] == state["revision"], (
            "ephemeral lenses changed the layout"
        )
        pid, result["guest_ms"] = ui.guest()
        result["legacy_ms"] = ui.validate(True)
        ui.capture("invalid")
        result["valid_ms"] = ui.validate()
        ui.capture("review")
        device.refresh(False)
        assert not reader_grant(t)
        result["writer_retained"] = t.inventory()[0].split()[4] == "held"
        assert result["writer_retained"], "embedding unexpectedly revoked shell control"
        # Kill only the renderer belonging to this disposable window.
        owner = Path("/proc") / str(pid)
        assert b"--type=renderer" in (owner / "cmdline").read_bytes()
        ancestors = []
        while owner.name not in ("0", "1") and len(ancestors) < 8:
            parent = int((owner / "status").read_text().split("PPid:")[1].split()[0])
            ancestors.append(parent)
            if parent == ui.app.pid:
                break
            owner = owner.parent / str(parent)
        assert ui.app.pid in ancestors
        start = monotonic()
        os.kill(pid, signal.SIGKILL)
        ui.expect("review lost ")
        ui.shell("survived")
        result["kill_to_shell_ms"] = elapsed(start)
        same_shell()
        ui.capture("lost")
        ui.dismiss()
        again, result["reopen_guest_ms"] = ui.guest()
        assert again != pid
        ui.validate()
        ui.keys(CTRL, "j")
        ui.keys("Down")
        ui.expect("tools-closed")
        ui.expect("accepted select ")
        assert c.state()["panes"][2]["selected"] == 2
        device.refresh(False)
        ui.action("share", CTRL, SHIFT, "s")
        device.refresh(True)
        device.drop()
        device.capture("interrupted")
        device.refresh(False)
        assert not reader_grant(t)
        ui.action("share", CTRL, SHIFT, "s")
        device.refresh(True)
        assert t.inventory()[0].split()[4] == "held"
        ui.stop()
        wait_for(
            lambda: t.inventory()[0].split()[4] == "free",
            "window crash releases writer",
        )
        device.read("Cascade Pass")
        device.capture("delivered")
        same_shell()
        result["new_window_ms"] = ui.open()
        ui.keys(CTRL, "j")
        ui.action("share", CTRL, SHIFT, "s")
        assert reader_grant(t)
        provider = c.state()["provider"]
        os.kill(provider, signal.SIGKILL)
        ui.expect("offline")
        assert not c.state()["provider"]
        ui.action("take", CTRL, SHIFT, "t")
        result["offline_shell_ms"] = ui.shell("alive")
        ui.action("register", CTRL, SHIFT, "r")
        assert c.state()["provider"] != provider and not reader_grant(t)
        ui.keys(CTRL, "j")
        ui.action("view", CTRL, "g")
        ui.tools()
        ui.choose(2, "card record")
        ui.keys(CTRL, "p")
        ui.expect("tools-closed")
        ui.expect("accepted park ")
        assert c.state()["parked"] and t.inventory()[0].split()[4] == "free"
        assert "error" in t.link("inspect").ask("list")
        ui.capture("parked")
        ui.action("recover", CTRL, "p")
        ui.keys(CTRL, "j")
        ui.action("take", CTRL, SHIFT, "t")
        ui.keys(CTRL, "j")
        ui.action("share", CTRL, SHIFT, "s")
        expected = c.state()
        assert reader_grant(t) and t.inventory()[0].split()[4] == "held"
        result["revision"] = expected["revision"]
        t.disconnect(crash=True)
        ui.expect("disconnected")
        ui.stop()
        start = monotonic()
        t.start()
        state = confirm_layout(t, expected)
        result["coordinator_ms"] = elapsed(start)
        assert (
            state["panes"][2]["view"] == "grid"
            and "survived" in state["panes"][0]["text"]
        )
        device.refresh(False)
        result["restored_window_ms"] = ui.open()
        ui.capture("restored")
        ui.keys(CTRL, "j")
        ui.action("share", CTRL, SHIFT, "s")
        device.refresh(True)
        device.read("Cascade Pass")
        result["requests"] = device.receipt()
        ui.stop()
        same_shell()
    check_catalog(t, result, catalogs.load_defra(Path(os.environ["DEFRA_KIT"])))
    same_shell()
    return result


def main():
    if not __debug__ or os.getuid() == 0 or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("Use run.sh as an unprivileged user with assertions enabled")
    binaries, scratch, gents, dest = map(lambda s: Path(s).resolve(), sys.argv[1:])
    dest.mkdir(parents=True, exist_ok=True)
    with workspace(binaries, scratch, 5) as t, window(t, dest, gents) as ui:
        result = run(t, ui, dest)
    result.update(
        kernel=platform.release(),
        python=platform.python_version(),
        hashes={
            p.name: digest(p)
            for p in [gents]
            + [
                binaries / name
                for name in (
                    "window",
                    "gentrix-workbench",
                    "gentrix-keeper-lab",
                    "panes",
                    "lens",
                )
            ]
        },
    )
    (dest / "results.json").write_text(json.dumps(result, indent=2) + "\n")
    print(
        json.dumps({k: v for k, v in result.items() if k not in ("requests", "hashes")})
    )


if __name__ == "__main__":
    main()
