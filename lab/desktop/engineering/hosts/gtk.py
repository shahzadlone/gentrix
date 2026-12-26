import gi
from events import SIZE, down, key, receive

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

Gtk.init()
loop = GLib.MainLoop()
w, h = SIZE
window = Gtk.Window(
    title="Gentrix · GTK",
    decorated=False,
    resizable=False,
    default_width=w,
    default_height=h,
)
window.connect("close-request", lambda _: loop.quit())
keys = Gtk.EventControllerKey()
keys.connect(
    "key-pressed",
    lambda _, k, code, state: key(Gdk.keyval_name(k), chr(Gdk.keyval_to_unicode(k))),
)
window.add_controller(keys)
press = Gtk.GestureClick()
press.connect("pressed", lambda _, count, x, y: down(x, y))
window.add_controller(press)
image = Gtk.Picture(content_fit=Gtk.ContentFit.FILL, can_shrink=True)
window.set_child(image)
window.present()


def draw(frame):
    image.set_paintable(
        Gdk.MemoryTexture.new(
            w, h, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(frame), w * 4
        )
    )


receive(GLib.idle_add, draw, loop.quit)
loop.run()
window.destroy()
