"""Opaque workspace frames; the GUI event loop never waits for a partial frame."""

import sys
import threading

SIZE = (1344, 900)


def key(name, char):
    special = {
        "BackSpace": "backspace",
        "Return": "enter",
        "Left": "left",
        "Right": "right",
        "F8": "f8",
        "F9": "f9",
        "Tab": "tab",
        "space": "space",
    }
    if name in special:
        print(special[name], flush=True)
    elif len(char) == 1 and char.isascii() and char.isprintable():
        print("text", char, flush=True)


def down(x, y):
    print("click", int(x), int(y), flush=True)


def receive(dispatch, draw, stop):
    def read():
        slot = threading.Event()

        def apply(frame):
            draw(frame)
            slot.set()

        n = SIZE[0] * SIZE[1] * 4
        while len(frame := sys.stdin.buffer.read(n)) == n:
            slot.clear()
            dispatch(apply, frame)
            slot.wait()
        dispatch(stop)

    threading.Thread(target=read, daemon=True).start()
