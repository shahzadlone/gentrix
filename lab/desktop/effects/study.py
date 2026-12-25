"""Use integrated/measure.sh --effects; only inject into its own private seat."""

import argparse
import json
import os
import signal
import subprocess as sp
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep

from PIL import ImageChops
from Xlib import X, error

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "integrated")]
from input.probe import type_keys
from matrix.package import CLIENTS
from measure import Surface
from run import wait_for
from Xlib import XK
from Xlib.ext import xtest

PASTE = "Ridge · e\u0301 / 日本語 / מסלול / 𐐷"


def remote(*args):
    return sp.check_output(["fcitx5-remote", *args], text=True, timeout=4).strip()


@contextmanager
def pinyin(log):
    root = Path(os.environ["ACCESS_PREFIX"]).resolve()
    home = Path.home()
    profile = home / ".config/fcitx5"
    profile.mkdir(parents=True)
    (profile / "profile").write_text("""[Groups/0]
Name=Default
Default Layout=us
DefaultIM=pinyin

[Groups/0/Items/0]
Name=keyboard-us
Layout=

[Groups/0/Items/1]
Name=pinyin
Layout=

[GroupOrder]
0=Default
""")
    mounts = []
    for group in (
        "X11",
        "xkeyboard-config-2",
        "fonts",
        "fontconfig",
        "locale",
        "icons",
        "mime",
        "glib-2.0",
    ):
        path = Path("/usr/share") / group
        if path.exists():
            mounts.extend(["--ro-bind", path, path])
    with sp.Popen(
        [
            "bwrap",
            "--die-with-parent",
            "--ro-bind",
            "/",
            "/",
            "--bind",
            home,
            home,
            "--tmpfs",
            "/usr/share",
            *mounts,
            "--ro-bind",
            root / "share/libime",
            "/usr/share/libime",
            "--ro-bind",
            root / "lib/libime",
            "/usr/share/models",
            "--setenv",
            "LIBIME_MODEL_DIRS",
            "/usr/share/models",
            "fcitx5",
            "-D",
            "--disable",
            "cloudpinyin,clipboard,spell,wayland,waylandim,notifications,notificationitem",
            "-u",
            "classicui",
        ],
        stdout=log,
        stderr=log,
    ) as engine:
        try:
            sp.run(
                ["gdbus", "wait", "--session", "--timeout", "8", "org.fcitx.Fcitx5"],
                check=True,
            )
            yield
        finally:
            engine.terminate()


@contextmanager
def client(exe, reduced, log):
    with sp.Popen(
        [exe],
        env=dict(os.environ, GENTRIX_REDUCE=str(int(reduced))),
        stdin=sp.DEVNULL,
        stdout=sp.PIPE,
        stderr=log,
        start_new_session=True,
    ) as proc:
        edits = [""]

        def observe():
            for line in proc.stdout:
                if line.startswith(b"EDIT:"):
                    edits.append(line[5:].rstrip(b"\r\n").decode())

        reader = threading.Thread(target=observe, daemon=True)
        reader.start()
        try:
            yield proc, edits
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except sp.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
            reader.join(2)


def windows(screen):
    for window in reversed(screen.root.query_tree().children):
        try:
            attr = window.get_attributes()
            if attr.map_state == X.IsViewable and attr.win_class == X.InputOutput:
                yield window, window.get_geometry()
        except error.BadWindow:
            continue


def focus(screen, proc):
    def locate():
        if proc.poll() is not None:
            raise RuntimeError(f"early exit {proc.returncode}")
        return next(
            (w for w, g in windows(screen) if (g.width, g.height) == (840, 420)), None
        )

    win = wait_for(locate, "840×420 native editor", 20)
    win.configure(x=50, y=70, border_width=0, stack_mode=X.Above)
    win.set_input_focus(X.RevertToParent, X.CurrentTime)
    screen.conn.sync()
    g = win.get_geometry()
    wait_for(lambda: thumb(screen, g.x, g.y) is not None, "first painted thumb", 12)
    sleep(0.2)
    screen.click(g.x + 420, g.y + 219)
    sleep(0.22)
    return g.x, g.y


def thumb(screen, x, y):
    # The rightmost saturated green in the rail ignores the darker trail.
    r, g, _ = screen.grab(x + 78, y + 287, 684, 50).split()
    box = ImageChops.subtract(g, r).point([0] * 90 + [255] * 166).getbbox()
    return 77 + box[2] if box else None


def sample(screen, pos, key):
    points = [[0, thumb(screen, *pos)]]
    start = monotonic()
    type_keys(screen, [key])
    while True:
        marker = thumb(screen, *pos)
        ms = round(1000 * (monotonic() - start), 1)
        if points[-1][1] != marker or ms >= 740:
            points.append([ms, marker])
        if ms >= 740:
            break
        sleep(0.006)
    return points


def run_client(exe, screen, log, out, reduced):
    with client(exe, reduced, log) as (proc, edits):
        x, y = focus(screen, proc)
        remote("-c")
        sleep(0.10)

        def key(*keys):
            # Hold each modifier through a compositor turn. Some backends query
            # the current keyboard state rather than the event's modifier mask.
            for chord in keys:
                if "+" not in chord:
                    type_keys(screen, [chord])
                    continue
                modifier, letter = chord.split("+")
                code = screen.conn.keysym_to_keycode(XK.string_to_keysym(modifier))
                xtest.fake_input(screen.conn, X.KeyPress, code)
                screen.conn.sync()
                sleep(0.055)
                type_keys(screen, [letter])
                sleep(0.055)
                xtest.fake_input(screen.conn, X.KeyRelease, code)
                screen.conn.sync()
                sleep(0.055)
            sleep(0.18)
            return edits[-1]

        def clear():
            if not key("Control_L+a", "BackSpace"):
                return True
            # A failed shortcut must not contaminate the next independent test.
            key("End", *(["BackSpace"] * len(edits[-1])))
            return False

        def shot(stage):
            screen.grab(x, y, 840, 420).save(
                out / f"{stage}.webp", lossless=True, method=3
            )

        result = {"forward": sample(screen, (x, y), "r"), "letter": edits[-1] == "r"}
        result["reverse"] = sample(screen, (x, y), "BackSpace")
        result["erased"] = edits[-1] == ""
        if reduced:
            return result
        key(*"skyline")
        sleep(0.5)
        shot("field")
        clear()
        result["plain"] = key(*"ridge") == "ridge"
        result["selection"] = key("Shift_L+Left", "Shift_L+Left", "x") == "ridx"
        result["select_all"] = key("Control_L+a", "m") == "m"
        result["reset"] = clear()
        # A separate private X selection owner. No access to a desktop clipboard.
        sp.run(
            ["xclip", "-selection", "clipboard", "-in"],
            input=PASTE.encode(),
            check=True,
            stderr=log,
        )
        assert (
            sp.check_output(["xclip", "-selection", "clipboard", "-out"], timeout=3)
            == PASTE.encode()
        )
        key("Control_L+v")
        sleep(0.25)
        result["unicode"] = edits[-1] == PASTE
        result["paste_length"] = len(edits[-1])
        clear()
        result["pre_ime"] = edits[-1]
        remote("-s", "pinyin")
        sleep(0.2)
        result["engine"] = remote("-n")

        def candidates():
            # Fcitx commonly reuses the mode-indicator XID for its list.
            return [
                (g.x, g.y, g.width, g.height)
                for _, g in windows(screen)
                if 135 < g.width < 830 and 12 < g.height < 340
            ]

        key("n", "i")
        sleep(0.23)
        result["pending"] = edits[-1]
        result["popup"] = candidates()
        screen.grab(0, 0, 1344, 900).save(out / "preedit.webp", lossless=True, method=2)
        result["cancel"] = (
            key("Escape") == ""
            and not result["pending"]
            and bool(result["popup"])
            and not candidates()
        )
        remote("-c")
        clear()
        remote("-s", "pinyin")
        sleep(0.20)
        result["second_engine"] = remote("-n")
        key("h", "a", "o")
        sleep(0.17)
        result["early"] = edits[-1]
        key("space")
        sleep(0.2)
        result["commit"] = edits[-1]
        remote("-c")
        sleep(0.2)
        result["after_exit"] = edits[-1]
        result["routing"] = key("z") == "好z"
        result["ime"] = (
            result["second_engine"] == "pinyin"
            and not result["pre_ime"]
            and not result["early"]
            and result["commit"] == "好"
            and result["routing"]
        )
        clear()
        key("r")
        # Reverse during the transition. The text state must win, even under load.
        type_keys(screen, ["BackSpace"])
        sleep(0.08)
        type_keys(screen, ["x"])
        sleep(0.7)
        result["interrupted"] = {"text": edits[-1], "end": thumb(screen, x, y)}
        if proc.poll() is not None:
            raise RuntimeError(f"{exe.name} exited during input")
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("names", nargs="+", choices=CLIENTS)
    args = parser.parse_args()
    if os.environ.get("DISPLAY") != os.environ[
        "GENTRIX_PRIVATE_DISPLAY"
    ] or Path.home() != Path(os.environ["XDG_RUNTIME_DIR"]):
        raise RuntimeError("private X server and temporary home required")
    screen = Surface()
    try:
        os.chdir(Path.home())
        os.environ["XMODIFIERS"] = "@im=fcitx"
        cache = Path.home() / "gtk.cache"
        with cache.open("wb") as fp:
            modules = Path(os.environ["ACCESS_PREFIX"]).glob(
                "lib/gtk-3.0/*/immodules/im-fcitx5.so"
            )
            sp.run(["gtk-query-immodules-3.0", *modules], check=True, stdout=fp)
        os.environ["GTK_IM_MODULE_FILE"] = str(cache)
        with (args.out / "private.log").open("w") as log, pinyin(log):
            for name in args.names:
                out = args.out / name
                out.mkdir()
                row = {}
                for mode in ("normal", "reduced"):
                    row[mode] = run_client(
                        args.directory / name, screen, log, out, mode == "reduced"
                    )
                    wait_for(
                        lambda: (
                            not any(
                                (g.width, g.height) == (840, 420)
                                for _, g in windows(screen)
                            )
                        ),
                        "control closed",
                    )
                (out / "input.json").write_text(
                    json.dumps(row, ensure_ascii=False, indent=2) + "\n"
                )
                r = row["normal"]
                print(
                    name,
                    "moves",
                    len(r["forward"]) - 2,
                    "snap",
                    len(row["reduced"]["forward"]) - 2,
                    {
                        k: r[k]
                        for k in (
                            "plain",
                            "selection",
                            "unicode",
                            "second_engine",
                            "commit",
                            "cancel",
                            "ime",
                        )
                    },
                    flush=True,
                )
    finally:
        screen.conn.close()


if __name__ == "__main__":
    main()
