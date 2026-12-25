"""One short-lived, workspace-owned GTK entry. No embedding or reparenting."""

import json
import os
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk


def main():
    lease = json.loads(sys.stdin.readline())
    password = lease["pane"] is None
    window = Gtk.Window(title=lease["name"])
    window.set_decorated(False)
    box = Gtk.Box(spacing=12, border_width=10)
    box.pack_start(Gtk.Label(label=lease["name"]), False, False, 2)
    field = Gtk.Entry()
    field.get_accessible().set_name(lease["name"])
    field.set_visibility(not password)
    field.set_text(lease["text"])
    box.pack_start(field, True, True, 0)
    window.add(box)
    css = Gtk.CssProvider()
    css.load_from_data(b"""
        window { background: #18332a; color: #76efb3; font: bold 14px Sans; }
        entry { background: #0d1814; color: #eefbf5; font: 16px Sans;
                border: 2px solid #67dfaa; padding: 5px 9px; }
        entry selection { color: #102620; background: #71e6b6; }
    """)
    Gtk.StyleContext.add_provider_for_screen(
        window.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    action = None

    def key(_, event):
        nonlocal action
        if event.keyval in (Gdk.KEY_Escape, Gdk.KEY_F8):
            action = "dismiss" if event.keyval == Gdk.KEY_Escape else "park"
            return True
        return False

    def position(rect):
        x, y, width, height = rect
        window.move(x, y)
        window.resize(width, height)

    def message(stream, _):
        line = stream.readline()
        if not line:
            Gtk.main_quit()
            return False
        request = json.loads(line)
        if "rect" in request:
            position(request["rect"])
        if "clipboard" in request:
            clipboard.set_text(request["clipboard"], -1)
        snapshot = {"pane": lease["pane"], "epoch": lease["epoch"], "action": action}
        if password:
            # Return only comparisons; never send the contents to the workspace.
            snapshot.update(
                entered=field.get_text() == request.get("expected"),
                copy_blocked=clipboard.wait_for_text() == "sentinel",
            )
        else:
            snapshot.update(
                text=field.get_text(),
                anchor=field.get_property("selection-bound"),
                caret=field.get_position(),
            )
        print(json.dumps(snapshot), flush=True)
        return True

    window.connect("key-press-event", key)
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
    if os.environ.get("DISPLAY") not in (":771", ":772") or os.environ[
        "DISPLAY"
    ] != os.getenv("GENTRIX_PRIVATE_DISPLAY"):
        sys.exit("private display required")
    main()
