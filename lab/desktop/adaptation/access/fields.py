"""Two real editable controls over the release's draft rows on the lab X server."""

import json
import os
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import GdkX11, GLib, Gtk


def main():
    window = Gtk.Window(title="Session replies", decorated=False)
    window.move(224, 428)
    window.resize(1120, 80)
    row = Gtk.Box(homogeneous=True)
    window.add(row)
    fields = []
    for title, value in zip(
        ("Ridgeline reply", "Review reply"), sys.argv[1:], strict=True
    ):
        box = Gtk.Box(spacing=12, border_width=12)
        field = Gtk.Entry(text=value)
        field.get_accessible().set_name(title)
        box.pack_start(Gtk.Label(label=title), False, False, 0)
        box.pack_start(field, True, True, 0)
        fields.append(field)
        row.add(box)

    def snapshot(stream, _):
        if not stream.readline():
            Gtk.main_quit()
            return False
        print(
            json.dumps(
                [
                    {
                        "text": f.get_text(),
                        "focus": f.has_focus(),
                        "range": f.get_selection_bounds(),
                        "caret": f.get_position(),
                    }
                    for f in fields
                ]
            ),
            flush=True,
        )
        return True

    window.show_all()
    fields[0].grab_focus()
    GLib.io_add_watch(
        sys.stdin, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, snapshot
    )
    print(GdkX11.X11Window.get_xid(window.get_window()), flush=True)
    Gtk.main()
    window.destroy()


if __name__ == "__main__":
    if os.environ.get("DISPLAY") not in (":821", ":822", ":823", ":824") or os.environ[
        "DISPLAY"
    ] != os.getenv("GENTRIX_PRIVATE_DISPLAY"):
        sys.exit("private display required")
    main()
