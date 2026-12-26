"""One local line. This process has no keeper handle or terminal-writing interface."""

import json
import os
from pathlib import Path
import sys


def private():
    return (
        Path.home() == Path.cwd() == Path(os.environ["XDG_RUNTIME_DIR"])
        and os.environ["DISPLAY"] == os.environ["GENTRIX_PRIVATE_DISPLAY"]
        and os.environ["DISPLAY"] in (":872", ":873", ":874", ":875")
    )


def main():
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkX11", "3.0")
    from gi.repository import Gdk, GdkX11, GLib, Gtk

    item = json.loads(sys.stdin.readline())
    window = Gtk.Window(title="Terminal companion", decorated=False)
    window.move(item["x"], 580)
    row = Gtk.Box(spacing=12, border_width=14)
    field = Gtk.Entry(text=item["text"], editable=not item["review"], width_chars=24)
    field.get_accessible().set_name(item["name"])
    row.pack_start(Gtk.Label(label=item["name"]), False, False, 0)
    row.pack_start(field, True, True, 0)
    help_text = "Review" if item["review"] else "F6 · Stage"
    row.pack_start(Gtk.Label(label=help_text), False, False, 0)
    window.add(row)
    preedit = ""
    commands = []

    def composing(_, text):
        nonlocal preedit
        preedit = text

    def key(_, event):
        if event.keyval != Gdk.KEY_F6:
            return False
        if item["review"] or preedit or not field.has_focus():
            commands.append("blocked")
        else:
            commands.append("stage")
            field.set_editable(False)
        return True

    def respond(stream, _):
        line = stream.readline()
        if not line:
            Gtk.main_quit()
            return False
        if json.loads(line).get("activate"):
            field.grab_focus()
            field.set_position(-1)
        packet = {
            "pane": item["pane"],
            "focus": field.has_focus(),
            "text": field.get_text(),
            "editable": field.get_editable(),
            "pending": bool(preedit),
            "commands": commands,
        }
        print(json.dumps(packet), flush=True)
        commands.clear()
        return True

    window.connect("key-press-event", key)
    field.connect("preedit-changed", composing)
    window.show_all()
    window.set_focus(None)
    GLib.io_add_watch(sys.stdin, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, respond)
    print(GdkX11.X11Window.get_xid(window.get_window()), flush=True)
    Gtk.main()
    window.destroy()


if __name__ == "__main__":
    if not private():
        sys.exit("use run.sh")
    main()
