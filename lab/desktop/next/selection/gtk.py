import sys
from threading import Thread

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango

COMMANDS = {
    Gdk.KEY_Home: "home",
    Gdk.KEY_End: "end",
    Gdk.KEY_Down: "down",
    Gdk.KEY_Up: "up",
    Gdk.KEY_Page_Up: "pageup",
    Gdk.KEY_Page_Down: "pagedown",
    Gdk.KEY_Return: "enter",
    Gdk.KEY_KP_Enter: "enter",
    Gdk.KEY_v: "v",
    Gdk.KEY_V: "v",
    Gdk.KEY_a: "a",
    Gdk.KEY_s: "s",
    Gdk.KEY_c: "c",
}


def key_pressed(controller, keyval, keycode, state):
    command = COMMANDS.get(keyval)
    if not command:
        return False
    print(command, flush=True)
    return True


def stripe(height, name):
    return Gtk.Label(
        xalign=0,
        height_request=height,
        css_classes=[name],
        ellipsize=Pango.EllipsizeMode.END,
    )


def render(cells):
    title.set_text(cells[1])
    columns.set_text(cells[2])
    pin.set_text(cells[3])
    hints.set_text(cells[16] if len(cells) > 16 else HELP)
    texture = None
    if len(cells) > 17 and len(cells[17]) == 320 * 400 * 8:
        pixels = bytes.fromhex(cells[17])
        texture = Gdk.MemoryTexture.new(
            320, 400, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(pixels), 320 * 4
        )
    preview.set_paintable(texture)
    for i, row in enumerate(rows):
        row.set_text(cells[i + 4])
    catalog.select_row(catalog.get_row_at_index(int(cells[0])))
    if not window.get_visible():
        window.present()
    return GLib.SOURCE_REMOVE


def receive():
    for line in sys.stdin:
        GLib.idle_add(render, line.rstrip("\n").split("\t"))
    GLib.idle_add(loop.quit)


Gtk.init()
loop = GLib.MainLoop()
window = Gtk.Window(
    decorated=False, resizable=False, default_width=960, default_height=644
)
window.connect("close-request", lambda _: loop.quit())
keys = Gtk.EventControllerKey()
keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
keys.connect("key-pressed", key_pressed)
window.add_controller(keys)

css = Gtk.CssProvider()
css.load_from_string("""
    window, list { background: #0c1411; color: #dbe8e1; }
    label { padding-left: 22px; font: 16px "DejaVu Sans Mono"; }
    .title { color: #55ed9d; }
    .columns { background: #17231e; color: #abc8bb; }
    list > row { padding: 0; margin: 0; border: none; outline: none;
                 background: #0c1411; color: #dbe8e1; transition: none; }
    list > row:selected { background: #41e58c; color: #08170e; }
    .pin { background: #1a201b; color: #ffd68a; }
    .keys { color: #9ec6b2; }
""")
Gtk.StyleContext.add_provider_for_display(
    Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
)
layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
overlay = Gtk.Overlay(child=layout)
window.set_child(overlay)
preview = Gtk.Picture(
    halign=Gtk.Align.END, valign=Gtk.Align.START, margin_end=22, margin_top=122
)
overlay.add_overlay(preview)
title = stripe(64, "title")
columns = stripe(42, "columns")
catalog = Gtk.ListBox(can_target=False)
rows = [stripe(36, "record") for _ in range(12)]
for row in rows:
    catalog.append(row)
pin = stripe(54, "pin")
hints = stripe(52, "keys")
HELP = (
    "↑↓  Select      PgUp / PgDn  Browse      V  Change view      Enter  Pin selection"
)
for widget in (title, columns, catalog, pin, hints):
    layout.append(widget)

Thread(target=receive, daemon=True).start()
loop.run()
window.destroy()
