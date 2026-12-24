"""A stock Tk guest; a pipe event wakes the Tk loop only when a page arrives."""

import os
import sys
import tkinter as tk

from PIL import Image, ImageTk


root = tk.Tk()
root.title("Gentrix · Tk")
root.overrideredirect(True)
root.geometry("960x644")
canvas = tk.Canvas(root, width=960, height=644, highlightthickness=0, bg="#0c1411")
canvas.pack()
commands = {
    "Home": "home",
    "End": "end",
    "Down": "down",
    "Up": "up",
    "Prior": "pageup",
    "Next": "pagedown",
    "Return": "enter",
    "KP_Enter": "enter",
    **{c: c for c in "vasc"},
}


def key(event):
    if command := commands.get(event.keysym):
        print(command, flush=True)


def stripe(y, height, color, bg=None):
    if bg:
        canvas.create_rectangle(0, y, 960, y + height, fill=bg, width=0)
    return canvas.create_text(
        22, y + height // 2, anchor="w", fill=color, font=("DejaVu Sans Mono", -16)
    )


selection = canvas.create_rectangle(0, 0, 0, 0, fill="#41e58c", width=0)
labels = [
    stripe(0, 64, "#55ed9d"),
    stripe(64, 42, "#abc8bb", "#17231e"),
    stripe(538, 54, "#ffd68a", "#1a201b"),
]
labels.extend(stripe(106 + 36 * i, 36, "#dbe8e1") for i in range(12))
labels.append(stripe(592, 52, "#9ec6b2"))
thumb = canvas.create_image(618, 122, anchor="nw")
photo = None
pending = bytearray()


def update(fd, _mask):
    global photo
    block = os.read(fd, 65536)
    if not block:
        root.quit()
        return
    pending.extend(block)
    if b"\n" not in block:
        return
    last = pending.rindex(b"\n")
    page = pending[pending.rfind(b"\n", 0, last) + 1 : last].decode().split("\t")
    del pending[: last + 1]
    if len(page) == 16:
        page.append(
            "↑↓  Select      PgUp / PgDn  Browse      V  Change view      Enter  Pin selection"
        )
    current = int(page[0])
    canvas.coords(selection, 0, 106 + 36 * current, 960, 142 + 36 * current)
    for i, label in enumerate(labels):
        canvas.itemconfigure(label, text=page[i + 1])
        if 3 <= i < 15:
            canvas.itemconfigure(
                label, fill="#08170e" if i == current + 3 else "#dbe8e1"
            )
    if len(page) > 17 and page[17]:
        photo = ImageTk.PhotoImage(
            Image.frombytes("RGBA", (320, 400), bytes.fromhex(page[17]))
        )
    else:
        photo = None
    canvas.itemconfigure(thumb, image=photo or "")


root.bind("<Key>", key)
root.createfilehandler(sys.stdin.fileno(), tk.READABLE, update)
root.mainloop()
root.destroy()
