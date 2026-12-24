"""Tk split workspace with native labels and one PhotoImage per embedded pane."""

import tkinter as tk
from functools import partial

import wire
from PIL import Image, ImageTk

MINT = "#7aefad"
HINT = "#9ec6b2"
RULE = "#2a4237"
STRIPE = "#43ba7e"


def box(parent, name, bg, x, y, width, height):
    widget = tk.Frame(parent, name=name, bg=bg, borderwidth=0, highlightthickness=0)
    widget.place(x=x, y=y, width=width, height=height)
    return widget


def label(
    parent,
    name,
    x,
    y,
    width,
    height,
    text="",
    color="#dbe8e1",
    size=14,
    *,
    bold=False,
    mono=False,
    anchor="w",
):
    family = "DejaVu Sans Mono" if mono else "DejaVu Sans"
    widget = tk.Label(
        parent,
        name=name,
        text=text,
        anchor=anchor,
        fg=color,
        bg=parent["bg"],
        font=(family, -size, "bold" if bold else "normal"),
        padx=0,
        pady=0,
        borderwidth=0,
        highlightthickness=0,
    )
    # Negative widths reserve a fixed inset on both sides of a variable-width pane.
    widget.place(x=x, y=y, width=width, height=height, relwidth=1 if width < 0 else 0)
    return widget


class Session:
    def __init__(self, parent, side, bg):
        self.pane = tk.Frame(parent, name=side, bg=bg)
        self.text = tk.Frame(self.pane, name="content", bg=bg)
        stripe = tk.Frame(self.text, name="stripe", bg=STRIPE)
        stripe.place(x=0, y=0, relwidth=1, height=3)
        self.heading = label(
            self.text, "title", 16, 3, -32, 57, color=MINT, size=17, bold=True
        )
        self.lines = [
            label(
                self.text,
                f"line{i}",
                16,
                60 + 36 * i,
                -32,
                36,
                color=MINT if i in (0, 5) else "#dbe8e1",
            )
            for i in range(10)
        ]
        self.image = tk.Label(
            self.pane,
            name="embedded",
            anchor="nw",
            bg=bg,
            padx=0,
            pady=0,
            borderwidth=0,
            highlightthickness=0,
        )
        self.photo = None
        self.text.place(x=0, y=0, relwidth=1, relheight=1)

    def render(self, pane, x, width):
        self.pane.place(x=x, y=60, width=width, height=448)
        if pane.rgba:
            pixels = Image.frombuffer(
                "RGBA", (width, 448), pane.rgba, "raw", "RGBA", 0, 1
            )
            if self.photo is None:
                self.text.place_forget()
                self.image.place(x=0, y=0, relwidth=1, relheight=1)
            if self.photo is None or self.photo.width() != width:
                self.photo = ImageTk.PhotoImage(pixels)
                self.image.configure(image=self.photo)
            else:
                self.photo.paste(pixels)
            self.image.configure(text=pane.title)
        else:
            if self.photo is not None:
                self.image.place_forget()
                self.image.configure(image="")
                self.photo = None
                self.text.place(x=0, y=0, relwidth=1, relheight=1)
            self.heading.configure(text=pane.title)
            for widget, value in zip(self.lines, pane.lines):
                widget.configure(text=value)


class Workspace:
    def __init__(self):
        self.root = root = tk.Tk()
        root.withdraw()
        root.title("Gentrix · Tk")
        root.overrideredirect(True)
        root.geometry("1344x900+0+0")
        root.configure(bg="#080e0c")
        root.bind("<KeyPress>", lambda e: "break" if wire.send_key(e.keysym) else None)
        root.bind(
            "<ButtonPress-1>",
            lambda e: wire.click(
                e.x_root - root.winfo_rootx(), e.y_root - root.winfo_rooty()
            ),
        )

        rail = box(root, "navigation", "#0c1512", 0, 0, 224, 900)
        label(rail, "brand", 20, 0, 184, 60, "Gentrix", MINT, 22, bold=True)
        label(rail, "spaces", 20, 81, 184, 24, "SPACES", "#87a99a", 12, bold=True)
        label(rail, "machine", 20, 111, 184, 34, "Laptop")
        selected = box(rail, "selected", "#183828", 12, 147, 200, 36)
        box(selected, "stripe", STRIPE, 0, 0, 3, 36)
        label(selected, "space", 24, 0, 172, 36, "Ridgeline", MINT, bold=True)
        label(rail, "agents", 20, 220, 184, 24, "AGENTS", "#87a99a", 12, bold=True)
        self.agents = [
            label(rail, f"agent{i}", 20, 252 + 38 * i, 192, 38) for i in range(4)
        ]
        label(rail, "shortcut", 20, 850, 184, 44, "Enter   View", HINT, 13)

        header = box(root, "header", "#101b17", 224, 0, 1120, 60)
        self.title = label(
            header, "title", 16, 0, 496, 60, color="#e7f6ed", size=18, bold=True
        )
        self.status = label(header, "status", 528, 0, 532, 60, color=MINT, anchor="e")
        self.pulse = box(header, "pulse", "#101b17", 1080, 16, 24, 24)
        self.left = Session(root, "left", "#101916")
        self.right = Session(root, "right", "#0c1512")
        self.divider = box(root, "divider", RULE, 784, 60, 1, 448)

        terminal = box(root, "terminal", "#080e0c", 224, 508, 1120, 392)
        self.terminal = label(
            terminal, "title", 16, 8, 1088, 28, color=MINT, size=17, bold=True
        )
        self.rows = [
            label(terminal, f"row{i}", 16, 40 + 21 * i, 1088, 21, mono=True)
            for i in range(14)
        ]
        box(terminal, "rule", RULE, 0, 342, 1120, 1)
        hints = "1/2  Session      3/4  Vim / Codex      Enter  View      ← →  Resize      F8  Park"
        label(terminal, "shortcuts", 16, 343, 1088, 44, hints, HINT, 13)

    def render(self, frame):
        for widget, value in zip(self.agents, frame.agents):
            widget.configure(text=value)
        self.title.configure(text=frame.title)
        self.status.configure(text=frame.status)
        self.left.render(frame.left, 224, frame.split)
        self.right.render(frame.right, 224 + frame.split, 1120 - frame.split)
        self.divider.place_configure(x=224 + frame.split)
        self.terminal.configure(text=frame.terminal)
        for widget, value in zip(self.rows, frame.rows):
            widget.configure(text=value)
        self.pulse.configure(bg="#41e58c" if frame.pulse else "#76b7ff")
        if self.root.state() == "withdrawn":
            self.root.deiconify()

    def run(self):
        self.root.after_idle(
            wire.receive, partial(self.root.after, 0), self.render, self.root.quit
        )
        self.root.mainloop()
        self.root.destroy()


if __name__ == "__main__":
    Workspace().run()
