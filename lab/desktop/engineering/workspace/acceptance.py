"""Launch the interactive build as a real subprocess; drive its windows on a private seat."""

import argparse
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
import subprocess as sp
import sys
from time import monotonic, sleep
import traceback
from Xlib import X, XK
from Xlib.ext import xtest
from launch import HOSTS
from probe import Surface, Host, wait_for, ms
from session import HERE, Shells


def layout(root):
    with closing(sqlite3.connect(root / "layout.sqlite")) as db:
        return json.loads(db.execute("select data from view where id=1").fetchone()[0])


def button(s, down):
    xtest.fake_input(s.conn, X.ButtonPress if down else X.ButtonRelease, 1)
    s.conn.sync()


def click(s, x, y):
    s.move(x, y)
    sleep(0.025)
    button(s, True)
    button(s, False)


def type_in(h, keys):
    for key in keys:
        assert h.owns_focus()
        s = h.screen
        code = s.conn.keysym_to_keycode(
            XK.string_to_keysym(key if key != " " else "space")
        )
        assert code
        xtest.fake_input(s.conn, X.KeyPress, code)
        xtest.fake_input(s.conn, X.KeyRelease, code)
        s.conn.sync()
        sleep(0.025)


@contextmanager
def desktop(argv, log, screen, row):
    t = monotonic()
    with sp.Popen(argv, stdout=log, stderr=log, stdin=sp.DEVNULL) as proc:
        try:
            h = Host(screen, proc)
            wait_for(h.locate, "workspace", 20)
            wait_for(
                lambda: (
                    sum(screen.grab(264, 110, 1030, 600).convert("L").getextrema())
                    > 130
                ),
                "first paint",
                5,
            )
            row["open_ms"].append(ms(t))
            yield h
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=6)

            # EOF on the private pipe closes only this adapter, not either PTY.
            def gone():
                return h.window is None or h.window.id not in {
                    w.id for w in screen.root.query_tree().children
                }

            wait_for(gone, "presentation window release", 12)


def run(argv, log, screen, row, root, keeper):
    def call(*extra, data=b""):
        return sp.run(
            [*argv, *extra], input=data, stdout=log, stderr=log, timeout=10
        ).returncode

    row["phase"] = "open"
    with desktop([*argv, "--project", root], log, screen, row) as h:
        state = layout(root)
        owner = Shells(root / "owner", keeper, state["epoch"])

        def status():
            return [r.split()[2] for r in owner.request("list").splitlines()[2:]]

        assert status() == ["live", "live"]
        assert call() != 0
        assert layout(root) == state
        row["phase"] = "type"
        type_in(h, [*"echo confirmed", "Return", *"unsent"])
        saved = owner.wait_for(0, "lab $ unsent")
        assert "\nconfirmed\n" in saved and "confirmed" not in owner.request(
            "capture", 1
        )
        row["phase"] = "move"
        for start, finish, field, expected in [
            ((799, 402), (916, 402), "width", 652),
            ((313, 135), (1090, 452), "slots", [1, 0]),
        ]:
            screen.move(*start)
            sleep(0.025)
            button(screen, True)
            try:
                sleep(0.22)
                screen.move(*finish)
                sleep(0.15)
            finally:
                button(screen, False)
            wait_for(lambda: layout(root)[field] == expected, field, 4)
        click(screen, 110, 797)
        click(screen, 214, 377)
        wait_for(
            lambda: layout(root)["theme"] == "Iris" and layout(root)["inbox"],
            "theme + inbox",
            6,
        )
        row["phase"] = "kill"
        h.proc.kill()
        h.proc.wait(timeout=6)
    assert owner.request("capture", 0) == saved
    row["phase"] = "partial park"
    owner.request("park", 0)
    assert status() == ["parked", "live"]
    with desktop([*argv, "--reduced-motion"], log, screen, row) as h:
        state = layout(root)
        assert (
            state["parked"]
            and state["inbox"]
            and state["theme"] == "Iris"
            and state["slots"] == [1, 0]
            and state["width"] == 652
        )
        assert status() == ["parked", "parked"]
        row["phase"] = "recover"
        t = monotonic()
        type_in(h, ["x", "F9"])
        wait_for(lambda: not layout(root)["parked"], "recover", 4)
        assert status() == ["live", "live"]
        assert owner.request("capture", 0) == saved
        row["return_ms"] = ms(t)
        row["phase"] = "immediate input"
        # No wait between each click and the first key; verify BOTH panes.
        for left, right in zip("abcd", "wxyz"):
            click(screen, 420, 342)
            type_in(h, left)
            click(screen, 1150, 344)
            type_in(h, right)
        try:
            owner.wait_for(0, "unsentwxyz")
            owner.wait_for(1, "lab $ abcd")
        except TimeoutError:
            for pane in (0, 1):
                print(
                    pane, owner.request("capture", pane).strip(), file=log, flush=True
                )
            raise
        type_in(h, ["BackSpace"] * 4)
        wait_for(lambda: owner.request("capture", 0) == saved, "undo four letters", 5)
        click(screen, 420, 342)
        type_in(h, ["BackSpace"] * 4)
        wait_for(
            lambda: owner.request("capture", 1).strip() == "lab $",
            "empty second prompt",
            5,
        )
        row["phase"] = "exit pane"
        type_in(h, [*"exit", "Return"])
        wait_for(lambda: status() == ["live", "closed"], "exit second shell", 5)
        type_in(h, ["x", "F8"])
        wait_for(lambda: status() == ["parked", "closed"], "park survivor", 5)
        type_in(h, ["F9"])
        wait_for(lambda: status() == ["live", "closed"], "restore survivor", 5)
        assert owner.request("capture", 0) == saved
        row["phase"] = "leave"
        click(screen, 1210, 78)
        assert h.proc.wait(timeout=10) == 0
    row["phase"] = "cancel"
    assert call("--end-sessions", data=b"cancel\n") == 0
    assert status() == ["live", "closed"] and owner.request("capture", 0) == saved
    row["phase"] = "end"
    assert call("--end-sessions", data=b"end\n") == 0
    row["phase"] = "stale"
    assert call("--project", root) != 0
    assert layout(root)["epoch"] == owner.epoch
    row["phase"] = "complete"


def main(out, release, keeper, names):
    if os.environ["DISPLAY"] != os.environ["GENTRIX_PRIVATE_DISPLAY"] or os.environ[
        "DISPLAY"
    ] not in (":754", ":842"):
        raise RuntimeError("private display only")
    rows = {}
    s = Surface()
    with (out / "private.log").open("w") as log:
        for name in names or HOSTS:
            if name not in HOSTS:
                raise ValueError(name)
            root = out / name
            root.mkdir(mode=0o700)
            argv = [
                sys.executable,
                "-B",
                HERE / "launch.py",
                "--keeper",
                keeper,
                "--session",
                root,
                "--client",
                name,
                "--build",
                release.parent,
            ]
            row = rows[name] = {"open_ms": []}
            try:
                run(argv, log, s, row, root, keeper)
            except (
                AssertionError,
                RuntimeError,
                OSError,
                ValueError,
                sp.SubprocessError,
            ) as exc:
                traceback.print_exc(file=log)
                log.flush()
                print(name, repr(exc), flush=True)
                if (root / "layout.sqlite").exists():
                    epoch = layout(root)["epoch"]
                    owner = Shells(root / "owner", keeper, epoch)
                    sp.run(
                        [*owner.prefix, "stop", epoch],
                        stdout=log,
                        stderr=log,
                        timeout=8,
                    )
            print(name, row, flush=True)
            (out / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
    if not all(row["phase"] == "complete" for row in rows.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for pos in ("out", "release", "keeper"):
        p.add_argument(pos, type=Path)
    p.add_argument("names", nargs="*")
    main(**vars(p.parse_args()))
