"""One pair of native GTK 3 entries above a live matrix release on the private seat."""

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
    window = Gtk.Window(title="Workspace replies", decorated=False)
    window.move(224, 428)
    window.resize(1120, 80)
    row = Gtk.Box()
    window.add(row)
    boxes, entries = [], []
    preedit = ["", ""]
    active = lease["active"]
    private = False
    commands, changes = [], []
    sequence = 0

    def pending(_, text, pane):
        preedit[pane] = text
        changes.append([pane, text])

    for pane, item in enumerate(lease["fields"]):
        box = Gtk.Box(spacing=10, border_width=10)
        field = Gtk.Entry(text=item["text"])
        field.get_accessible().set_name(item["name"])
        field.connect("preedit-changed", pending, pane)
        box.pack_start(Gtk.Label(label=item["name"]), False, False, 0)
        box.pack_start(field, True, True, 0)
        row.pack_start(box, False, False, 0)
        boxes.append(box)
        entries.append(field)

    def size(width):
        for box, w in zip(boxes, (width, 1120 - width)):
            box.set_size_request(w, 80)

    def activate(index, anchor, caret):
        nonlocal active
        active = index
        if private:
            entries[1 - index].set_visibility(False)
            entries[index].set_visibility(True)
        field = entries[index]
        field.grab_focus()
        field.select_region(anchor, caret)

    def key(_, event):
        command = {Gdk.KEY_F6: "switch", Gdk.KEY_F8: "park"}.get(event.keyval)
        if not command:
            return False
        # Never blur and implicitly commit a half-composed word on a shortcut.
        commands.append("busy" if preedit[active] else command)
        return True

    def snapshot(stream, _):
        nonlocal sequence, private
        line = stream.readline()
        if not line:
            Gtk.main_quit()
            return False
        request = json.loads(line)
        if request.get("private"):
            private = True
            entries[1 - active].set_visibility(False)
        if "split" in request:
            size(request["split"])
        if "focus" in request:
            activate(*request["focus"])
        field = entries[active]
        text = field.get_text()
        cursor = field.get_position()
        rect = field.get_layout().index_to_pos(len(text[:cursor].encode()))
        wx, wy = window.get_position()
        x, y = field.translate_coordinates(window, 0, 0)
        ox, oy = field.get_layout_offsets()
        sequence += 1
        packet = {
            "epoch": lease["epoch"],
            "seq": sequence,
            "pane": active,
            "focus": [f.has_focus() for f in entries],
            "texts": [f.get_text() for f in entries],
            "anchor": field.get_property("selection-bound"),
            "caret": cursor,
            "layout": field.get_layout().get_text(),
            "preedit": preedit[active],
            "point": [
                wx + x + ox + rect.x // Pango.SCALE,
                wy + y + oy + (rect.y + rect.height) // Pango.SCALE,
            ],
            "width": boxes[1].get_allocation().x - boxes[0].get_allocation().x,
            "commands": commands,
            "changes": changes,
        }
        print(json.dumps(packet), flush=True)
        changes.clear()
        commands.clear()
        return True

    window.connect("key-press-event", key)
    size(lease["split"])
    window.show_all()
    for field, item in zip(entries, lease["fields"]):
        field.select_region(*item["range"])
    if lease.get("registered"):
        window.set_focus(None)
    else:
        activate(active, *lease["fields"][active]["range"])
    GLib.io_add_watch(
        sys.stdin, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, snapshot
    )
    print(GdkX11.X11Window.get_xid(window.get_window()), flush=True)
    Gtk.main()
    window.destroy()


if __name__ == "__main__":
    if os.getenv("DISPLAY") not in (":821", ":822", ":823", ":824") or os.getenv(
        "DISPLAY"
    ) != os.getenv("GENTRIX_PRIVATE_DISPLAY"):
        sys.exit("private seat required")
    main()
