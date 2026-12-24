"""Binary workspace frames and X11 key names shared by both Python clients."""

import sys
from threading import Thread
from typing import NamedTuple


class Pane(NamedTuple):
    title: str
    lines: list[str]
    rgba: bytes


class Frame(NamedTuple):
    pulse: bool
    split: int
    title: str
    status: str
    agents: list[str]
    left: Pane
    right: Pane
    terminal: str
    rows: list[str]


def encode(fields: list[str], left: bytes = b"", right: bytes = b"") -> bytes:
    """Append the image flags to the 45 text fields and pack the opaque panes."""
    if len(fields) != 45:
        raise ValueError("expected 45 fields before image flags")
    split = int(fields[1])
    if left and len(left) != split * 448 * 4:
        raise ValueError("left image does not match split")
    if right and len(right) != (1120 - split) * 448 * 4:
        raise ValueError("right image does not match split")
    flags = int(bool(left)) | (int(bool(right)) << 1)
    header = "\t".join([*fields, f"{flags}\n"]).encode()
    return b"".join((header, left, right)) if flags else header


def frames(stream):
    # Buffered binary reads fill the requested size across short pipe reads.
    while header := stream.readline():
        if not header.endswith(b"\n"):
            return
        fields = header[:-1].decode().split("\t")
        split, flags = int(fields[1]), int(fields[45])
        left_size = split * 448 * 4 if flags & 1 else 0
        right_size = (1120 - split) * 448 * 4 if flags & 2 else 0
        left = stream.read(left_size)
        right = stream.read(right_size)
        if len(left) != left_size or len(right) != right_size:
            return
        yield Frame(
            fields[0] == "1",
            split,
            fields[2],
            fields[3],
            fields[4:8],
            Pane(fields[8], fields[9:19], left),
            Pane(fields[19], fields[20:30], right),
            fields[30],
            fields[31:45],
        )


def receive(schedule, render, quit_loop):
    """Keep blocking pipe reads off the GUI thread, including partial images."""

    def run():
        try:
            with open(sys.stdin.fileno(), "rb", closefd=False) as stream:
                for frame in frames(stream):
                    schedule(render, frame)
        finally:
            schedule(quit_loop)

    Thread(target=run, daemon=True).start()


KEYS = {
    "Return": "enter",
    "KP_Enter": "enter",
    "BackSpace": "backspace",
    "Tab": "tab",
    "ISO_Left_Tab": "tab",
    "space": "space",
    "Left": "left",
    "Right": "right",
    "Up": "up",
    "Down": "down",
    "F8": "f8",
    "F9": "f9",
    **{
        c: c.lower() for c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ1234"
    },
}


def send_key(name):
    if command := KEYS.get(name):
        print(command, flush=True)
        return True
    return False


def click(x, y):
    print("click", int(x), int(y), flush=True)
