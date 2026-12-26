import tkinter as tk

SURFACE, PANEL = "#0d1110", "#161c1a"
WHITE, MUTED = "#edf6f1", "#9eb2a9"
RULE, SELECTION = "#304039", "#25322d"
SOURCE, IRIS, OFF = "#45e594", "#bc92ff", "#52615b"


def box(parent, x, y, width, height, color):
    frame = tk.Frame(parent, bg=color, borderwidth=0, highlightthickness=0)
    frame.place(x=x, y=y, width=width, height=height)
    return frame


def label(parent, text, x, y, width, height, color=WHITE, size=15, bold=False, mono=False):
    family = "DejaVu Sans Mono" if mono else "DejaVu Sans"
    widget = tk.Label(
        parent, text=text, fg=color, bg=parent["bg"], anchor="w",
        font=(family, -size, "bold" if bold else "normal"),
        borderwidth=0, highlightthickness=0, padx=0, pady=0,
    )
    widget.place(x=x, y=y, width=width, height=height)
    return widget


def button(parent, title, x, y, width, height, command):
    widget = tk.Button(
        parent, text=title, command=command, cursor="hand2",
        font=("DejaVu Sans", -14, "bold"), relief="flat", borderwidth=0,
        fg=WHITE, bg=SELECTION, activeforeground=WHITE, activebackground=RULE,
        highlightthickness=1, highlightbackground=RULE, highlightcolor=WHITE,
    )
    widget.place(x=x, y=y, width=width, height=height)
    return widget


def panel(parent, title):
    pane = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=RULE)
    label(pane, title, 19, 0, 180, 60, size=18, bold=True)
    tk.Frame(pane, bg=RULE).place(y=60, relwidth=1, height=1)
    return pane


class Desk:
    def __init__(self, root):
        root.title("Gentrix Lab")
        root.geometry("1000x640+0+0")
        root.resizable(False, False)
        if root.tk.call("tk", "windowingsystem") == "x11":
            root.overrideredirect(True)
        root.configure(bg=SURFACE)
        self.accent = SOURCE
        self.attention = self.wide = self.parked = False
        self.selected = self.index = 0
        self.ink = []
        self.solid = []

        side = box(root, 0, 0, 220, 640, PANEL)
        box(side, 219, 0, 1, 640, RULE)
        box(root, 0, 71, 1000, 1, RULE)
        for i, height in enumerate((14, 24, 19)):
            self.solid.append(box(side, 24 + 9 * i, 48 - height, 5, height, SOURCE))
        label(side, "Gentrix", 59, 0, 150, 72, size=23, bold=True)
        label(side, "SPACES", 24, 94, 150, 20, MUTED, 12, True)
        label(side, "Laptop", 24, 122, 150, 36, MUTED)
        current = box(side, 16, 158, 188, 40, SELECTION)
        self.solid.append(box(current, 0, 0, 3, 40, SOURCE))
        self.ink.append(label(current, "Gentrix", 26, 0, 150, 40, SOURCE, bold=True))
        label(side, "Studio", 24, 198, 150, 36, MUTED)
        label(side, "DefraDB", 42, 234, 150, 40)
        box(side, 0, 283, 219, 1, RULE)
        label(side, "AGENTS", 24, 302, 90, 36, MUTED, 12, True)
        self.inbox = button(side, "Inbox", 122, 302, 86, 36, self.toggle_inbox)
        self.parent = label(side, "Gents", 24, 357, 160, 40, bold=True)
        self.rows = []
        for _ in range(2):
            row = box(side, 0, 0, 188, 66, PANEL)
            bar = box(row, 0, 0, 3, 66, PANEL)
            name = label(row, "", 16, 0, 168, 40, bold=True)
            detail = label(row, "Gents · Gentrix", 12, 33, 168, 24, MUTED, 12)
            self.rows.append((row, bar, name, detail))

        self.map_left = box(root, 244, 21, 31, 30, SOURCE)
        self.map_right = box(root, 278, 21, 30, 30, RULE)
        self.solid.append(self.map_left)
        self.ink.append(label(root, "Design", 336, 0, 84, 71, SOURCE, bold=True))
        label(root, "Review", 422, 0, 90, 71, MUTED)
        self.theme = button(root, "Source", 826, 15, 150, 42, self.toggle_theme)

        self.terminal = panel(root, "Terminal")
        self.gents = panel(root, "Gents")
        self.divider = tk.Frame(root, bg=RULE)
        self.shelf = panel(root, "Parked tabs")
        for y in (83, 182):
            self.ink.append(label(self.terminal, "$", 19, y, 15, 33, SOURCE, 16, True, True))
        label(self.terminal, "cargo test", 39, 83, 180, 33, WHITE, 16, mono=True)
        label(self.terminal, "running 32 tests", 19, 116, 220, 33, MUTED, 16, mono=True)
        self.ink.append(label(self.terminal, "32 passed", 19, 149, 180, 33, SOURCE, 16, True, True))
        self.cursor = label(self.terminal, "_", 39, 182, 15, 33, SOURCE, 16, True, True)
        self.ink.append(self.cursor)
        for pane, tag, title, text, width in (
            (self.gents, "CODEX", "Review the change", "All checks passed.", 190),
            (self.shelf, "DESIGN", "Terminal  /  Gents", "Recover to restore both panes.", 400),
        ):
            self.ink.append(label(pane, tag, 19, 90, width, 20, SOURCE, 12, True))
            label(pane, title, 19, 125, width, 22, bold=True)
            label(pane, text, 19, 158, width, 22, MUTED)

        box(root, 220, 545, 780, 1, RULE)
        button(root, "Resize", 244, 572, 132, 42, self.resize)
        self.ratio = label(root, "50:50", 376, 572, 78, 42, MUTED, 14)
        self.ratio.configure(anchor="center")
        self.park = button(root, "Park tab", 454, 572, 132, 42, self.toggle_park)
        self.playhead = box(root, 615, 582, 10, 20, SOURCE)
        self.solid.append(self.playhead)
        self.marker = box(root, 875, 574, 80, 36, SOURCE)
        self.layout()
        self.show_agents()
        self.apply_theme()
        root.bind("<KeyPress>", self.key)

    def layout(self):
        split = 495 if self.wide else 366
        left = 41 if self.wide else 31
        self.map_left.place_configure(width=left)
        self.map_right.place_configure(x=247 + left, width=61 - left)
        self.ratio.configure(text="68:32" if self.wide else "50:50")
        self.park.configure(text="Recover" if self.parked else "Park tab")
        if self.parked:
            for pane in (self.terminal, self.gents, self.divider):
                pane.place_forget()
            self.shelf.place(x=244, y=96, width=732, height=425)
        else:
            self.shelf.place_forget()
            self.terminal.place(x=244, y=96, width=split - 8, height=425)
            self.divider.place(x=243 + split, y=96, width=2, height=425)
            self.gents.place(x=252 + split, y=96, width=724 - split, height=425)

    def resize(self):
        self.wide = not self.wide
        self.layout()

    def toggle_park(self):
        self.parked = not self.parked
        self.layout()

    def show_agents(self):
        if self.attention:
            self.parent.place_forget()
            self.inbox.configure(bg=self.accent, fg=SURFACE)
        else:
            self.parent.place(x=24, y=357, width=160, height=40)
            self.inbox.configure(bg=SELECTION, fg=WHITE)
        for i, (row, _, name, detail) in enumerate(self.rows):
            if self.attention:
                row.place(x=16, y=357 + 66 * i, width=188, height=66)
                name.configure(text=("Codex needs you", "OMP ready")[i])
                name.place(x=12, y=9, width=168, height=24)
                detail.place(x=12, y=33, width=168, height=24)
            else:
                row.place(x=30, y=397 + 40 * i, width=174, height=40)
                name.configure(text=("Codex", "OMP")[i])
                name.place(x=16, y=0, width=154, height=40)
                detail.place_forget()
        self.highlight()

    def highlight(self):
        for i, (row, bar, name, detail) in enumerate(self.rows):
            active = self.selected == i
            bg = SELECTION if active else PANEL
            row.configure(bg=bg)
            bar.configure(bg=self.accent if active else PANEL)
            name.configure(bg=bg, fg=self.accent if active else WHITE)
            detail.configure(bg=bg)
        self.cursor.place_configure(x=39 + 30 * self.selected)
        self.marker.configure(bg=OFF if self.selected else self.accent)

    def toggle_inbox(self):
        self.attention = not self.attention
        self.show_agents()

    def toggle_theme(self):
        self.accent = IRIS if self.accent == SOURCE else SOURCE
        self.apply_theme()

    def apply_theme(self):
        for widget in self.ink:
            widget.configure(fg=self.accent)
        for widget in self.solid:
            widget.configure(bg=self.accent)
        self.theme.configure(text="Source" if self.accent == SOURCE else "Iris", bg=self.accent, fg=SURFACE)
        self.inbox.configure(bg=self.accent if self.attention else SELECTION)
        self.highlight()

    def key(self, event):
        if event.state & 0x4D:  # Shift, Control, Mod1, Mod4 under X11
            return
        if event.char == "j":
            self.selected ^= 1
            self.highlight()
        elif event.char == "k":
            self.index = (self.index + 1) % 16
            self.playhead.place_configure(x=615 + 14 * self.index)


root = tk.Tk()
Desk(root)
root.mainloop()
