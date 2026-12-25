"""Tk 8.6: a real Entry over Canvas shapes, animated with the Tk event loop."""

import os
import time
import tkinter as tk


class Card:
    def __init__(self, root):
        self.canvas = c = tk.Canvas(root, bg="#070d10", highlightthickness=0, takefocus=False)
        c.pack(fill="both", expand=True)
        self.rounded(41, 53, 799, 391, 31, "#050a0c")
        self.rounded(45, 54, 795, 384, 28, "#030708")
        self.rounded(48, 48, 792, 372, 25, "#101e20", "#305049")
        c.create_text(90, 97, anchor="w", text="Gentrix", fill="#e9f6f2", font=("DejaVu Sans", -26, "bold"))
        c.create_text(214, 99, anchor="w", text="/  Tk", fill="#91aea9", font=("DejaVu Sans", -18))
        self.rounded(664, 80, 750, 114, 17, "#17362c", "#275642")
        c.create_text(707, 97, text="Ready", fill="#83efb7", font=("DejaVu Sans", -14, "bold"))
        c.create_line(90, 133, 750, 133, fill="#263b3b")
        tk.Label(
            root, text="Message", bg="#101e20", fg="#bed6d0", font=("DejaVu Sans", -16, "bold"),
            anchor="w", borderwidth=0, padx=0,
        ).place(x=90, y=154, width=160, height=26)

        ring = self.rounded(85, 185, 755, 253, 12, "#080f13", "#395854")
        self.value = tk.StringVar(root)
        entry = tk.Entry(
            root, name="message", textvariable=self.value, font=("DejaVu Sans", -21),
            bg="#080f13", fg="#edf9f6", insertbackground="#41e58c", selectbackground="#277157",
            selectforeground="white", selectborderwidth=0, relief="flat", borderwidth=12,
            highlightthickness=0,
        )
        entry.place(x=90, y=190, width=660, height=58)
        entry.bind("<FocusIn>", lambda _: c.itemconfigure(ring, outline="#41e58c", width=2))
        entry.bind("<FocusOut>", lambda _: c.itemconfigure(ring, outline="#395854", width=1))
        # X11 Tk assigns Ctrl+A to the Emacs line-start action. Use its built-in
        # SelectAll action instead; the Entry class still owns every selection.
        root.event_delete("<<LineStart>>", "<Control-Key-a>")
        root.event_add("<<SelectAll>>", "<Control-Key-a>")
        self.value.trace_add("write", self.changed)

        c.create_line(110, 312, 730, 312, width=6, capstyle="round", fill="#283e40")
        for r, color in ((20, "#122a28"), (17, "#163a30"), (14, "#226043"), (10, "#41e58c")):
            c.create_oval(110-r, 312-r, 110+r, 312+r, fill=color, outline="", tags="thumb")
        self.x = self.target = 110
        self.running = False
        self.reduce = os.getenv("GENTRIX_REDUCE") == "1"

    def rounded(self, x, y, right, bottom, r, fill, outline=""):
        return self.canvas.create_polygon(
            x+r, y, right-r, y, right, y, right, y+r, right, bottom-r, right, bottom,
            right-r, bottom, x+r, bottom, x, bottom, x, bottom-r, x, y+r, x, y,
            smooth=True, fill=fill, outline=outline,
        )

    def changed(self, *_):
        value = self.value.get()
        print(f"EDIT:{value}", flush=True)
        target = 730 if value else 110
        if target == self.target:
            return
        self.target = target
        if self.reduce:
            self.canvas.move("thumb", target - self.x, 0)
            self.x = target
            return
        self.start = self.x
        self.since = time.monotonic()
        if not self.running:
            self.tick()

    def tick(self):
        t = min(1, (time.monotonic() - self.since) / 0.45)
        x = self.start + (self.target - self.start) * t * t * (3 - 2 * t)
        self.canvas.move("thumb", x - self.x, 0)
        self.x = x
        self.running = t < 1 and self.start != self.target
        if self.running:
            self.canvas.after(16, self.tick)


if __name__ == "__main__":
    root = tk.Tk()
    root.title("Gentrix · Tk")
    root.overrideredirect(True)
    root.geometry("840x420+0+0")
    root.resizable(False, False)
    Card(root)
    root.mainloop()
