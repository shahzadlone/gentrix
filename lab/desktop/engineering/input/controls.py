"""The unmodified effects/compose applications. No shared GTK editor in these runs."""

import subprocess
from time import sleep

import dbus
from effects.study import client, focus, remote, windows
from input.probe import type_keys
from run import wait_for
from Xlib import X, display
from Xlib.ext import xtest


def layout(screen, name, variant, key, keysym):
    subprocess.run(
        ["setxkbmap", "-layout", name, "-variant", variant, "-option", ""], check=True
    )
    # Xlib caches its keymap on connect. Check the server through a new connection.
    fresh = display.Display()
    try:
        assert keysym in fresh.get_keyboard_mapping(key, 1)[0]
    finally:
        fresh.close()
    screen.conn.sync()
    sleep(0.24)


def physical(screen, *codes):
    conn = screen.conn
    for code in codes:
        xtest.fake_input(conn, X.KeyPress, code)
        conn.sync()
        sleep(0.045)
    for code in reversed(codes):
        xtest.fake_input(conn, X.KeyRelease, code)
    conn.sync()


def standalone(obs, controls, log):
    screen, row = obs.screen, obs.row
    with client(controls / row["name"], False, log) as (proc, values):
        focus(screen, proc)
        (win,) = [w for w, g in windows(screen) if (g.width, g.height) == (840, 420)]
        target = screen.conn.get_input_focus().focus
        assert target not in (X.NONE, X.PointerRoot)
        prev = 1

        def step(stage, *keys, raw=(), move=None, delay=0.32):
            nonlocal prev
            obs.before(stage)
            assert screen.conn.get_input_focus().focus == target
            if raw:
                physical(screen, *raw)
            if keys:
                type_keys(screen, keys)
            if move and row["arm"] == "native":
                win.configure(x=move[0], y=move[1])
                screen.conn.sync()
                wait_for(
                    lambda: (win.get_geometry().x, win.get_geometry().y) == move,
                    "native move",
                    2,
                )
            sample, nodes, _ = obs.after(stage, delay)
            g = win.get_geometry()
            sample.update(value=values[-1], edits=values[prev:], xy=[g.x, g.y])
            prev = len(values)
            focused = [
                node
                for node in nodes.values()
                if node.focused and node.text is not None
            ]
            sample["at_match"] = any(node.text == values[-1] for node in focused)
            sample["at_editable"] = any(node.editable for node in focused)
            for node in focused:
                try:
                    selection = node.selection()
                except dbus.DBusException:
                    sample["range_error"] = True
                else:
                    if selection:
                        sample["selection"] = selection
            assert proc.poll() is None, proc.returncode
            return sample

        if row["arm"] in ("layout", "direct"):
            step("plain", "y")
            # evdev keycodes on the private server: physical US Y, E, right Alt, apostrophe.
            layout(screen, "de", "", 29, ord("z"))
            step("qwertz", raw=(29,))
            step("euro", raw=(108, 26))
            layout(screen, "us", "intl", 48, 0xFE51)
            step("acute", raw=(48,))
            step("accent", raw=(26,))
            step("selection", "Shift_L+Left")
            step("replace", "x")
            if row["arm"] == "layout":
                step("line", "KP_Up")
            else:
                # Same pause and fresh walk without sending the reader key.
                step("quiet", delay=0.345)
            layout(screen, "us", "", 29, ord("y"))
            step("restore", raw=(29,))
            return

        remote("-c")
        step("latin", *"map")
        step("review", "KP_Up")
        step("selection", "Shift_L+Left")
        step("move_range", move=(242, 142))
        step("replace", "t")
        step("line", "KP_Up")
        remote("-s", "pinyin")
        sleep(0.2)
        row["engine"] = remote("-n")
        step("ni", "n", "i")
        step("escape", "Escape")
        remote("-s", "pinyin")
        sleep(0.2)
        row["second_engine"] = remote("-n")
        step("hao", "h", "a", "o")
        step("move", move=(50, 70))
        step("choose", "space", delay=0.45)
        step("commit_line", "KP_Up")
        remote("-c")
        sleep(0.15)
        step("suffix", "z")
