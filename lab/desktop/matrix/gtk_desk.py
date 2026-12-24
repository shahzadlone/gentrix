"""GTK 4 split workspace. Only the embedded sessions use pixel surfaces."""

import gi
import wire

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango

STYLE = """
window { background: #080e0c; color: #dbe8e1; font: 14px 'DejaVu Sans'; }
.rail, .right { background: #0c1512; }
.header { background: #101b17; }
.left { background: #101916; }
.brand { color: #7aefad; font-size: 22px; font-weight: bold; }
.section { color: #87a99a; font-size: 12px; font-weight: bold; letter-spacing: 1px; }
.selected { background: #183828; color: #7aefad; font-weight: bold; }
.title { color: #e7f6ed; font-size: 18px; font-weight: bold; }
.heading { color: #7aefad; font-size: 17px; font-weight: bold; }
.mint { color: #7aefad; }
.hint { color: #9ec6b2; font-size: 13px; }
.row { font: 14px 'DejaVu Sans Mono'; }
.rule { background: #2a4237; }
.stripe { background: #43ba7e; }
.on { background: #41e58c; }
.off { background: #76b7ff; }
"""


def put(parent, child, x, y, width, height):
    child.set_size_request(width, height)
    parent.put(child, x, y)
    return child


def group(parent, name, style, x, y, width, height):
    box = Gtk.Fixed(css_classes=[style], accessible_role=Gtk.AccessibleRole.GROUP)
    box.update_property([Gtk.AccessibleProperty.LABEL], [name])
    return put(parent, box, x, y, width, height)


def label(text="", style="", align=0):
    # Keep long session and PTY lines from increasing the natural window width.
    return Gtk.Label(
        label=text,
        xalign=align,
        css_classes=[style] if style else [],
        ellipsize=Pango.EllipsizeMode.END,
        max_width_chars=1,
    )


class Session:
    def __init__(self, parent, side):
        self.stack = Gtk.Stack(hhomogeneous=False, vhomogeneous=False)
        self.stack.update_property(
            [Gtk.AccessibleProperty.LABEL], [f"{side.title()} session"]
        )
        parent.put(self.stack, 224, 60)
        self.text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=[side])
        self.text.append(Gtk.Box(css_classes=["stripe"], height_request=3))
        self.heading = label(style="heading")
        self.lines = [label(style="mint" if i in (0, 5) else "") for i in range(10)]
        for widget in (self.heading, *self.lines):
            widget.set_margin_start(16)
            widget.set_margin_end(16)
            widget.set_size_request(-1, 57 if widget is self.heading else 36)
            self.text.append(widget)
        self.image = Gtk.Picture(content_fit=Gtk.ContentFit.FILL, can_shrink=True)
        self.stack.add_child(self.text)
        self.stack.add_child(self.image)

    def render(self, pane, width):
        self.stack.set_size_request(width, 448)
        if pane.rgba:
            texture = Gdk.MemoryTexture.new(
                width,
                448,
                Gdk.MemoryFormat.R8G8B8A8,
                GLib.Bytes.new(pane.rgba),
                width * 4,
            )
            self.image.set_alternative_text(pane.title)
            self.image.set_paintable(texture)
            self.stack.set_visible_child(self.image)
        else:
            self.image.set_paintable(None)
            self.heading.set_text(pane.title)
            for widget, value in zip(self.lines, pane.lines):
                widget.set_text(value)
            self.stack.set_visible_child(self.text)


class Workspace:
    def __init__(self):
        self.loop = GLib.MainLoop()
        self.window = Gtk.Window(
            title="Gentrix · GTK 4",
            decorated=False,
            resizable=False,
            default_width=1344,
            default_height=900,
        )
        self.window.connect("close-request", lambda _: self.loop.quit())
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect(
            "key-pressed",
            lambda _, key, code, state: wire.send_key(Gdk.keyval_name(key)),
        )
        self.window.add_controller(keys)
        press = Gtk.GestureClick()
        press.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        press.connect("pressed", lambda _, count, x, y: wire.click(x, y))
        self.window.add_controller(press)

        self.layout = Gtk.Fixed()
        self.window.set_child(self.layout)
        rail = group(self.layout, "Workspace navigation", "rail", 0, 0, 224, 900)
        put(rail, label("Gentrix", "brand"), 20, 0, 184, 60)
        put(rail, label("SPACES", "section"), 20, 81, 184, 24)
        put(rail, label("Laptop"), 20, 111, 184, 34)
        put(rail, label("Ridgeline", "selected", 0.22), 12, 147, 200, 36)
        put(rail, Gtk.Box(css_classes=["stripe"]), 12, 147, 3, 36)
        put(rail, label("AGENTS", "section"), 20, 220, 184, 24)
        self.agents = [put(rail, label(), 20, 252 + 38 * i, 192, 38) for i in range(4)]
        put(rail, label("Enter   View", "hint"), 20, 850, 184, 44)

        header = group(self.layout, "Workspace status", "header", 224, 0, 1120, 60)
        self.title = put(header, label(style="title"), 16, 0, 496, 60)
        self.status = put(header, label(style="mint", align=1), 528, 0, 532, 60)
        self.pulse = put(header, Gtk.Box(), 1080, 16, 24, 24)
        self.left = Session(self.layout, "left")
        self.right = Session(self.layout, "right")
        self.divider = put(self.layout, Gtk.Box(css_classes=["rule"]), 784, 60, 1, 448)

        terminal = group(self.layout, "Terminal", "terminal", 224, 508, 1120, 392)
        self.terminal = put(terminal, label(style="heading"), 16, 8, 1088, 28)
        self.rows = [
            put(terminal, label(style="row"), 16, 40 + 21 * i, 1088, 21)
            for i in range(14)
        ]
        put(terminal, Gtk.Box(css_classes=["rule"]), 0, 342, 1120, 1)
        hints = "1/2  Session      3/4  Vim / Codex      Enter  View      ← →  Resize      F8  Park"
        put(terminal, label(hints, "hint"), 16, 343, 1088, 44)

    def render(self, frame):
        for widget, value in zip(self.agents, frame.agents):
            widget.set_text(value)
        self.title.set_text(frame.title)
        self.status.set_text(frame.status)
        self.layout.move(self.right.stack, 224 + frame.split, 60)
        self.layout.move(self.divider, 224 + frame.split, 60)
        self.left.render(frame.left, frame.split)
        self.right.render(frame.right, 1120 - frame.split)
        self.terminal.set_text(frame.terminal)
        for widget, value in zip(self.rows, frame.rows):
            widget.set_text(value)
        self.pulse.set_css_classes(["on" if frame.pulse else "off"])
        if not self.window.get_visible():
            self.window.present()
        return GLib.SOURCE_REMOVE

    def run(self):
        wire.receive(GLib.idle_add, self.render, self.loop.quit)
        self.loop.run()
        self.window.destroy()


if __name__ == "__main__":
    Gtk.init()
    css = Gtk.CssProvider()
    css.load_from_string(STYLE)
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    Workspace().run()
