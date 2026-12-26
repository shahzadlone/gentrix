"""Run a fixed-size native engineering client. Close the window to leave the keeper running."""

import argparse
import contextlib
import fcntl
import os
import socket
import stat
import sys
from pathlib import Path
from select import select
from time import monotonic

from session import HERE, Session
from scene import Scene

sys.path.insert(0, str(HERE.parents[1]))
from effects.replay import CLIENTS, command, process
from Xlib import X, display
from Xlib.error import BadWindow, BadDrawable

HOSTS = [*CLIENTS, "quick"]


def private(root):
    root.mkdir(mode=0o700, exist_ok=True)
    meta = root.lstat()
    if (
        not stat.S_ISDIR(meta.st_mode)
        or meta.st_uid != os.getuid()
        or meta.st_mode & 0o077
    ):
        raise PermissionError("Use a private session folder (0700)")
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def present(proc, pic):
    # RGB's internal fourth byte is padding and can be zero after resampling.
    proc.stdin.write(pic.convert("RGBA").tobytes())
    proc.stdin.flush()


def changes(proc):
    pending = b""
    while True:
        if not select([proc.stdout], [], [], 0.022)[0]:
            yield ()
            continue
        data = os.read(proc.stdout.fileno(), 4096)
        if not data:
            return
        pending += data
        complete, _, pending = pending.rpartition(b"\n")
        if complete:
            # Drain every complete event in order. Painting one obsolete
            # 4.6 MiB image per buffered key can stall delivery for seconds.
            yield complete.decode().splitlines()


def pointer(conn):
    # Follow a drag only while it belongs to our own window on X11.
    if not conn:
        return None
    window = conn.get_input_focus().focus
    if not hasattr(window, "query_pointer"):
        return None
    # A few adapters use an unnamed toplevel or a hidden keyboard proxy.
    # Cursor tracking starts only on receipt of our native mouse-down.
    try:
        node = window
        while node != conn.screen().root:
            bounds = node.get_geometry()
            if (bounds.width, bounds.height) == (1344, 900):
                p = node.query_pointer()
                return p.win_x, p.win_y, bool(p.mask & X.Button1Mask)
            node = node.query_tree().parent
    except (BadWindow, BadDrawable):
        return None
    return None


def interact(proc, m, reduced):
    conn = display.Display() if os.environ.get("DISPLAY") else None
    scene = Scene(m)
    last = scene.paint(reduced=reduced)
    present(proc, last)
    next_frame = 0
    last_refresh = 0
    for events in changes(proc):
        t = monotonic()
        transition = None
        for event in events:
            transition = m.input(event)
            if transition == "leave":
                return
        if not events and t < next_frame:
            continue
        was_dragging = bool(m.drag)
        if m.drag:
            pos = pointer(conn)
            if pos:
                m.motion(*pos)
            else:
                m.drag = m.highlight = None
        elif m.trail:
            m.trail.popleft()
        changed = False
        if (m.view == "Terminal" or m.overlay in ("Focus", "Gather")) and (
            events or t - last_refresh >= 0.16
        ):
            changed = m.refresh()
            last_refresh = t
        if (
            reduced
            and not events
            and not changed
            and not was_dragging
            and not (m.transfer and m.transfer.worker)
        ):
            continue
        if transition and len(events) == 1 and not reduced:
            start = monotonic()
            while (progress := (monotonic() - start) / 0.24) < 1:
                if select([proc.stdout], [], [], 0)[0]:
                    break
                present(proc, scene.paint(transition, last, progress))
        last = scene.paint(reduced=reduced)
        present(proc, last)
        next_frame = t + (0.025 if m.drag or m.trail else 0.18)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, required=True)
    p.add_argument("--keeper", type=Path, required=True)
    p.add_argument("--client", choices=HOSTS, default="quick")
    p.add_argument("--session", type=Path, required=True)
    p.add_argument(
        "--project", type=Path, help="directory for both shells on first launch"
    )
    p.add_argument("--reduced-motion", action="store_true")
    p.add_argument(
        "--end-sessions",
        action="store_true",
        help="permanently end the two running shells with confirmation",
    )
    args = p.parse_args()
    os.umask(0o077)
    with contextlib.ExitStack() as scope:
        scope.callback(os.close, private(args.session))
        if args.end_sessions and not (args.session / "layout.sqlite").is_file():
            raise SystemExit("No saved session")
        m = Session(args.session, args.keeper, args.project)
        scope.callback(m.close)
        if args.end_sessions:
            if input("End BOTH shells and processes permanently? Type end: ") == "end":
                m.shells.request("stop")
            return
        print(
            f"{socket.gethostname()} · {m.project} · session {m.shells.epoch}",
            flush=True,
        )
        print(
            "Leave desktop keeps both shells. Reopen with the same --session. Use --end-sessions to end them explicitly.",
            flush=True,
        )
        if args.client == "floem":
            os.environ["FLOEM_FORCE_TINY_SKIA"] = "1"
        with process(
            command(args.client, args.build.resolve() / "release"), sys.stderr
        ) as proc:
            interact(proc, m, args.reduced_motion)


if __name__ == "__main__":
    main()
