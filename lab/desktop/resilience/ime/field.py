"""Instrumented GTK 3 lease, compatible with proof/editor's exchange protocol."""

import json
import os
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk, Pango


def main():
    lease = json.loads(sys.stdin.readline())
    window = Gtk.Window(title=lease["name"])
    window.set_decorated(False)
    box = Gtk.Box(spacing=12, border_width=10)
    box.pack_start(Gtk.Label(label=lease["name"]), False, False, 2)
    field = Gtk.Entry()
    field.set_text(lease["text"])
    box.pack_start(field, True, True, 0)
    window.add(box)
    events = []
    action = None

    def key(_, event):
        nonlocal action
        if event.keyval in (Gdk.KEY_Escape, Gdk.KEY_F8):
            action = "dismiss" if event.keyval == Gdk.KEY_Escape else "park"
            return True
        return False

    def position(rect):
        x, y, w, h = rect
        window.move(x, y)
        window.resize(w, h)

    def message(stream, _):
        line = stream.readline()
        if not line:
            Gtk.main_quit()
            return False
        request = json.loads(line)
        if "rect" in request:
            position(request["rect"])
        x, y = field.translate_coordinates(window, 0, 0)
        wx, wy = window.get_position()
        ox, oy = field.get_layout_offsets()
        text = field.get_text()
        caret = field.get_position()
        # Measure the insertion origin in the committed layout BEFORE typing.
        rect = field.get_layout().index_to_pos(len(text[:caret].encode()))
        point = [
            wx + x + ox + rect.x // Pango.SCALE,
            wy + y + oy + (rect.y + rect.height) // Pango.SCALE,
        ]
        print(
            json.dumps(
                {
                    "pane": lease["pane"],
                    "epoch": lease["epoch"],
                    "action": action,
                    "text": text,
                    "caret": caret,
                    "anchor": field.get_property("selection-bound"),
                    "layout": field.get_layout().get_text(),
                    "point": point,
                    "events": events,
                }
            ),
            flush=True,
        )
        events.clear()
        return True

    window.connect("key-press-event", key)
    field.connect("preedit-changed", lambda _, s: events.append(["preedit", s]))
    field.connect("changed", lambda e: events.append(["value", e.get_text()]))
    position(lease["rect"])
    window.show_all()
    field.grab_focus()
    field.select_region(lease["anchor"], lease["caret"])
    GLib.io_add_watch(
        sys.stdin, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, message
    )
    print(GdkX11.X11Window.get_xid(window.get_window()), flush=True)
    Gtk.main()
    window.destroy()


if __name__ == "__main__":
    if os.getenv("DISPLAY") not in (":781", ":782") or os.getenv(
        "DISPLAY"
    ) != os.getenv("GENTRIX_PRIVATE_DISPLAY"):
        sys.exit("private seat required")
    main()
