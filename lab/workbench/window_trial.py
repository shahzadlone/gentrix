"""Private Xvfb only: exercise the same shortcuts as an operator and capture real Qt windows."""

import os
from pathlib import Path
import subprocess as sp
import sys
from time import sleep
from contextlib import contextmanager

from PIL import Image, ImageChops
from Xlib import X, XK, display
from Xlib.ext import xtest
from journey import workspace, wait_for


@contextmanager
def seat(temp):
    name = ":" + str(1100 + os.getpid() % 30000)
    auth = str(temp / "authority")
    Path(auth).touch(mode=0o600)
    key = sp.check_output(["mcookie"], text=True).strip()
    sp.run(["xauth", "-f", auth, "add", name, ".", key], check=True)
    os.environ["XAUTHORITY"] = auth
    screen = sp.Popen(
        [
            "Xvfb",
            name,
            "-screen",
            "0",
            "1440x960x24",
            "-auth",
            auth,
            "-nolisten",
            "tcp",
            "-noreset",
        ]
    )
    try:

        def ready():
            if screen.poll() is not None:
                raise RuntimeError("private display unavailable")
            return (
                sp.run(
                    ["xdpyinfo", "-display", name], stdout=sp.DEVNULL, stderr=sp.DEVNULL
                ).returncode
                == 0
            )

        wait_for(ready, "isolated X server")
        conn = display.Display(name)
        try:
            yield name, conn
        finally:
            conn.close()
    finally:
        screen.terminate()
        screen.wait(timeout=4)


def run(t, dest):
    scratch = t.root / "desktop"
    scratch.mkdir(mode=0o700)
    c = t.start(bare=True)
    dest.mkdir(exist_ok=True)
    with seat(scratch) as (name, conn):
        root = conn.screen().root
        env = {
            **os.environ,
            "DISPLAY": name,
            "QT_QPA_PLATFORM": "xcb",
            "LIBGL_ALWAYS_SOFTWARE": "1",
            "HOME": str(scratch),
            "XDG_RUNTIME_DIR": str(scratch),
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + str(scratch / "bus"),
        }
        env.pop("WAYLAND_DISPLAY", None)

        def view():
            proc = sp.Popen([t.bin / "window", t.root / "workspace"], env=env)

            def locate():
                if proc.poll() is not None:
                    raise RuntimeError("Qt exited")
                return next(
                    (
                        w
                        for w in root.query_tree().children
                        if w.get_attributes().map_state == X.IsViewable
                        and w.get_geometry().width > 700
                    ),
                    None,
                )

            win = wait_for(locate, "Qt window")
            win.configure(x=0, y=0, width=1360, height=880)
            win.set_input_focus(X.RevertToParent, X.CurrentTime)
            conn.sync()
            return proc, win

        def keys(*combo):
            codes = [conn.keysym_to_keycode(XK.string_to_keysym(s)) for s in combo]
            assert all(codes)
            for key in codes:
                xtest.fake_input(conn, X.KeyPress, key)
            for key in reversed(codes):
                xtest.fake_input(conn, X.KeyRelease, key)
            conn.sync()

        def capture(label):
            sleep(0.32)  # allow two UI polls after the server-side assertions
            w, h = win.get_geometry().width, win.get_geometry().height
            assert (w, h) == (1360, 880)
            raw = win.get_image(0, 0, w, h, X.ZPixmap, 0xFFFFFFFF)
            image = Image.frombytes("RGB", (w, h), raw.data, "raw", "BGRX")
            assert image.getextrema()[1][1] > 180
            image.save(dest / (label + ".webp"), lossless=True)
            return image

        app, win = view()
        try:
            sleep(0.3)
            before = capture("shell")
            c.act("register")
            sleep(0.32)
            keys("Alt_L", "n")
            wait_for(lambda: len(c.state()["panes"]) == 2, "launch via desktop")
            files = capture("files")
            assert ImageChops.difference(before, files).getbbox()
            keys("Control_L", "j")
            keys("Return")
            wait_for(lambda: len(c.state()["panes"]) == 3, "open sibling")
            sleep(0.32)
            keys("Control_L", "j")
            keys("Down")
            wait_for(
                lambda: c.state()["panes"][2]["selected"] == 1, "select second row"
            )
            keys("Control_L", "Shift_L", "t")
            wait_for(lambda: t.inventory()[0].split()[4] == "held", "writer")
            keys("Control_L", "l")
            for key in "echo ready":
                keys("space" if key == " " else key)
            keys("Return")
            wait_for(
                lambda: "\nready\n" in c.state()["panes"][0]["text"],
                "desktop command reached shell",
            )
            initial = capture("table")
            # Verify the prompt actually paints in the transcript, not just
            # that it reached the keeper behind a screen of empty lines.
            transcript = (224, 668, 438, 770)
            assert initial.crop(transcript).getextrema()[1][1] > 150
            keys("Control_L", "j")
            keys("Control_L", "g")
            wait_for(
                lambda: c.state()["panes"][2]["view"] == "grid",
                "alternate presentation",
            )
            grid = capture("grid")
            keys("Control_L", "Shift_L", "s")
            inspector = t.link("inspect")
            state = c.state()
            data = state["panes"][2]
            target = dict(revision=state["revision"], pane=data["id"])
            wait_for(
                lambda: inspector.ask("selected", **target)["shared"],
                "desktop approval",
            )
            assert (
                inspector.ask("read", pin=data["pin"], **target)["row"][0]
                == "Maple Pass"
            )
            assert ImageChops.difference(initial, grid).getbbox()
            keys("Control_L", "p")
            wait_for(lambda: c.state()["parked"], "park")
            capture("parked")
            assert t.inventory()[0].split()[4] == "free"
            keys("Control_L", "p")
            wait_for(lambda: not c.state()["parked"], "recover")
            app.kill()
            app.wait(timeout=4)
            app, win = view()
            restored = capture("restored")
            assert (
                c.state()["panes"][2]["selected"] == 1
                and t.inventory()[0].split()[4] == "free"
            )
            assert restored.crop(transcript).getextrema()[1][1] > 150
            # The divider must actually return to the saved position after
            # resizing a fresh window, not just display '40 : 60' in the footer.
            for image in (grid, restored):
                gutter = [
                    x
                    for x in range(500, 915)
                    if image.getpixel((x, 350)) == (12, 16, 15)
                ]
                assert (
                    gutter
                    and abs((gutter[0] - 212) / 1128 - state["ratio"] / 100) < 0.01
                ), gutter
            print(
                "Qt: dynamic registration, open, selection, shell delivery, grid, park, recover and reattach passed"
            )
        finally:
            app.terminate()
            app.wait(timeout=4)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with workspace(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), 5) as t:
        run(t, Path(sys.argv[3]))
