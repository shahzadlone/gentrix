"""GTK 4: GtkEntry owns editing; the frame clock drives a CSS-styled thumb."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

STYLE = """
window { background: #070d10; color: #e9f6f2; font: 16px 'DejaVu Sans'; }
.panel {
    background: linear-gradient(130deg, #142624, #0d181d 72%);
    border: 1px solid #305049;
    border-radius: 25px;
    box-shadow: 0 12px 24px rgba(0,0,0,0.5), inset 0 1px rgba(170,255,218,0.05);
}
.brand { font-size: 26px; font-weight: bold; }
.toolkit { color: #91aea9; font-size: 18px; }
.ready {
    color: #83efb7; font-size: 14px; font-weight: bold;
    background: #17362c; border: 1px solid #275642; border-radius: 17px;
}
.rule { background: #263b3b; }
.caption { color: #bed6d0; font-weight: bold; }
entry {
    color: #edf9f6; caret-color: #41e58c; font-size: 21px;
    background: #080f13; border: 1px solid #395854; border-radius: 12px;
    padding: 0 16px; min-height: 0; outline: none; box-shadow: none;
    transition: none;
}
entry:focus-within { border-color: #41e58c; box-shadow: 0 0 0 4px rgba(65,229,140,0.1); }
entry selection { background: #277157; color: white; }
.track { background: #283e40; border-radius: 3px; }
.thumb {
    background: #41e58c; border-radius: 10px;
    box-shadow: 0 0 0 4px rgba(65,229,140,0.13), 0 0 12px rgba(65,229,140,0.53);
}
"""


class Card:
    def __init__(self):
        self.surface = Gtk.Fixed()
        self.put(Gtk.Box(css_classes=["panel"]), 48, 48, 744, 324)
        self.put(Gtk.Label(label="Gentrix", css_classes=["brand"], xalign=0), 90, 79, 116, 36)
        self.put(Gtk.Label(label="/  GTK 4", css_classes=["toolkit"], xalign=0), 214, 83, 180, 32)
        self.put(Gtk.Label(label="Ready", css_classes=["ready"]), 664, 80, 86, 34)
        self.put(Gtk.Box(css_classes=["rule"]), 90, 133, 660, 1)

        caption = Gtk.Label(label="Message", css_classes=["caption"], xalign=0)
        self.put(caption, 90, 154, 160, 26)
        entry = Gtk.Entry()
        caption.set_mnemonic_widget(entry)
        entry.update_property([Gtk.AccessibleProperty.LABEL], ["Message"])
        self.put(entry, 90, 190, 660, 58)
        entry.connect("changed", self.changed)

        self.put(Gtk.Box(css_classes=["track"]), 110, 309, 620, 6)
        self.thumb = Gtk.Box(css_classes=["thumb"], accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self.put(self.thumb, 100, 302, 20, 20)
        self.x = self.target = 100
        self.running = False
        self.reduce = os.getenv("GENTRIX_REDUCE") == "1"

    def put(self, child, x, y, width, height):
        child.set_size_request(width, height)
        self.surface.put(child, x, y)

    def changed(self, entry):
        value = entry.get_text()
        print(f"EDIT:{value}", flush=True)
        target = 720 if value else 100
        if target == self.target:
            return
        self.target = target
        if self.reduce:
            self.surface.move(self.thumb, target, 302)
            return
        self.start = self.x
        self.since = GLib.get_monotonic_time()
        if not self.running:
            self.running = True
            self.surface.add_tick_callback(self.tick)

    def tick(self, surface, clock):
        t = min(1, max(0, clock.get_frame_time() - self.since) / 450_000)
        self.x = self.start + (self.target - self.start) * t * t * (3 - 2 * t)
        surface.move(self.thumb, self.x, 302)
        self.running = t < 1 and self.start != self.target
        return self.running


if __name__ == "__main__":
    Gtk.init()
    css = Gtk.CssProvider()
    css.load_from_string(STYLE)
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    loop = GLib.MainLoop()
    window = Gtk.Window(title="Gentrix · GTK 4", decorated=False, resizable=False)
    window.set_default_size(840, 420)
    window.set_child(Card().surface)
    window.connect("close-request", lambda *_: loop.quit())
    window.present()
    loop.run()
