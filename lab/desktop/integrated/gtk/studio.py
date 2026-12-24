"""GTK 4 Studio frontend for the shared PTY owner and two WebKitGTK guests."""

import os
import sys
from binascii import unhexlify
from pathlib import Path

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, GLib, GLibUnix, Gtk, Pango, WebKit

HERE = Path(__file__).resolve().parent
NAMES = ("Shell", "Codex")
KEYS = {
    Gdk.KEY_Return: "\r",
    Gdk.KEY_KP_Enter: "\r",
    Gdk.KEY_Escape: "\x1b",
    Gdk.KEY_Tab: "\t",
    Gdk.KEY_ISO_Left_Tab: "\x1b[Z",
    Gdk.KEY_BackSpace: "\x7f",
    Gdk.KEY_Up: "\x1b[A",
    Gdk.KEY_Down: "\x1b[B",
    Gdk.KEY_Right: "\x1b[C",
    Gdk.KEY_Left: "\x1b[D",
    Gdk.KEY_Home: "\x1b[H",
    Gdk.KEY_End: "\x1b[F",
    Gdk.KEY_Insert: "\x1b[2~",
    Gdk.KEY_Delete: "\x1b[3~",
    Gdk.KEY_Page_Up: "\x1b[5~",
    Gdk.KEY_Page_Down: "\x1b[6~",
}


def send(*fields):
    print(*fields, flush=True)


def put(parent, widget, x, y, width, height):
    widget.set_size_request(width, height)
    parent.put(widget, x, y)
    return widget


def box(parent, style, x, y, width, height):
    return put(parent, Gtk.Fixed(css_classes=[style]), x, y, width, height)


def label(parent, text, style, x, y, width, height, align=0):
    widget = Gtk.Label(label=text, css_classes=[style] if style else [], xalign=align)
    return put(parent, widget, x, y, width, height)


def name(widget, text):
    widget.update_property([Gtk.AccessibleProperty.LABEL], [text])


def guest(role):
    path = Path(os.environ["TRIAL_DIR"]) / role
    path.mkdir(exist_ok=True)
    if os.getenv("GENTRIX_HANDOFF") == "xft":
        Gtk.Settings.get_default().set_property("gtk-xft-dpi", 96 * 1024)
    session = WebKit.NetworkSession.new(str(path), str(path / "cache"))
    session.get_cookie_manager().set_persistent_storage(
        str(path / "cookies.db"), WebKit.CookiePersistentStorage.SQLITE
    )
    session.connect("download-started", lambda _, item: item.cancel())
    view = WebKit.WebView(network_session=session)
    uri = os.environ["TRIAL_URL"] + "/" + role
    name(view, role.title() + " browser")

    def policy(_, decision, kind):
        if kind == WebKit.PolicyDecisionType.RESPONSE:
            return False
        if (
            kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION
            and decision.get_navigation_action().get_request().get_uri() == uri
        ):
            return False
        decision.ignore()
        return True

    def deny(_, request):
        request.deny()
        return True

    view.connect("permission-request", deny)
    view.connect("decide-policy", policy)
    view.load_uri(uri)
    return view


class Matrix:
    shades = (
        0x0C1C14,
        0x0E261A,
        0x103522,
        0x14472C,
        0x145635,
        0x186940,
        0x238C53,
        0x59C889,
    )
    alphabet = "01+-=*;:ABCDEF3456789/"

    def __init__(self, sidebar):
        self.tick = 0
        self.area = put(sidebar, Gtk.DrawingArea(), 12, 430, 208, 330)
        self.area.set_draw_func(self.draw)
        self.timer = GLib.timeout_add(83, self.update)
        button = Gtk.ToggleButton(
            active=True, accessible_role=Gtk.AccessibleRole.SWITCH
        )
        name(button, "Matrix animation")
        put(sidebar, button, 13, 817, 206, 46)
        content = Gtk.Fixed()
        button.set_child(content)
        label(content, "Matrix", "", 9, 0, 90, 44)
        self.track = box(content, "track", 159, 12, 37, 20)
        self.knob = box(self.track, "knob", 20, 3, 14, 14)
        button.connect("toggled", self.toggle)

    def draw(self, _, cr, width, height):
        cr.select_font_face("DejaVu Sans Mono")
        cr.set_font_size(12)
        for col in range(16):
            cycle, pos = divmod(col * 173 + self.tick * (3 + col % 5), height + 136)
            for row, rgb in enumerate(self.shades):
                y = pos - 120 + row * 16
                if 0 < y < height + 14:
                    glyph = cycle * 19 + col * 7 + row * (13 + col + row)
                    cr.set_source_rgb(
                        (rgb >> 16) / 255, (rgb >> 8 & 255) / 255, (rgb & 255) / 255
                    )
                    cr.move_to(3 + col * 13, y)
                    cr.show_text(self.alphabet[glyph % len(self.alphabet)])

    def update(self):
        self.tick += 1
        self.area.queue_draw()
        return GLib.SOURCE_CONTINUE

    def toggle(self, button):
        enabled = button.get_active()
        if enabled:
            self.timer = GLib.timeout_add(83, self.update)
        else:
            GLib.source_remove(self.timer)
        self.track.move(self.knob, 20 if enabled else 3, 3)
        self.area.set_visible(enabled)
        send("event matrix", int(enabled))


class Studio:
    def __init__(self):
        self.loop = GLib.MainLoop()
        self.window = Gtk.Window(
            title="Gentrix · Studio",
            decorated=False,
            resizable=False,
            default_width=1344,
            default_height=900,
        )
        self.window.connect("close-request", lambda _: self.loop.quit())
        self.split = 550
        self.drag_start = None
        self.parked = False
        self.inbox = False
        self.selected = 0
        self.frames = [None, None]
        self.pending = bytearray()
        self.maps = []
        self.sessions = []
        root = Gtk.Fixed()
        self.window.set_child(root)
        self.sidebar = box(root, "sidebar", 0, 0, 232, 900)
        self.navigation()
        bar = box(root, "bar", 232, 0, 1112, 60)
        studio = box(bar, "card", 8, 7, 277, 46)
        self.layout_map(studio, 12, 9, 39, 26)
        label(studio, "Studio", "title", 64, 0, 56, 44)
        self.summary = label(studio, "", "small", 124, 0, 150, 44)
        self.park = put(
            bar, Gtk.Button(label="Park", css_classes=["park"]), 958, 11, 120, 38
        )
        self.park.connect("clicked", self.toggle_park)
        self.notice = box(root, "parked", 608, 354, 360, 228)
        self.layout_map(self.notice, 148, 26, 62, 42)
        label(self.notice, "Studio is parked", "title", 0, 83, 358, 32, 0.5)
        label(
            self.notice,
            "Browsers and terminal sessions are still open.",
            "small",
            0,
            115,
            358,
            24,
            0.5,
        )
        recover = put(
            self.notice,
            Gtk.Button(label="Recover Studio", css_classes=["park"]),
            109,
            158,
            140,
            38,
        )
        recover.connect("clicked", self.toggle_park)
        self.notice.set_visible(False)
        self.work = box(root, "work", 240, 66, 1100, 826)
        self.browsers()
        self.terminal()
        self.refresh()

    def layout_map(self, parent, x, y, width, height):
        area = put(parent, Gtk.DrawingArea(), x, y, width, height)
        area.set_draw_func(self.draw_map)
        self.maps.append(area)

    def draw_map(self, _, cr, width, height):
        left, top = round((width - 2) * self.split / 1100), round(height * 0.54)
        cr.set_source_rgb(32 / 255, 72 / 255, 50 / 255)
        cr.rectangle(0, 0, left, top)
        cr.fill()
        cr.set_source_rgb(30 / 255, 57 / 255, 86 / 255)
        cr.rectangle(left + 2, 0, width - left - 2, top)
        cr.fill()
        cr.set_source_rgb(
            *(
                (118 / 255, 183 / 255, 1)
                if self.selected
                else (65 / 255, 229 / 255, 140 / 255)
            )
        )
        cr.rectangle(0, top + 2, width, height - top - 2)
        cr.fill()

    def navigation(self):
        side = self.sidebar
        icon = Gtk.Picture.new_for_filename(
            str(HERE.parents[3] / "design/marks/weave.svg")
        )
        put(side, icon, 17, 18, 32, 32)
        label(side, "Gentrix", "brand", 57, 0, 125, 68)
        card = box(side, "card", 13, 72, 206, 72)
        self.layout_map(card, 13, 19, 42, 32)
        label(card, "Laptop", "small", 69, 11, 100, 18)
        label(card, "Gentrix", "title", 69, 29, 100, 26)
        label(side, "Agents", "title", 19, 161, 140, 30)
        label(side, "2", "small", 202, 161, 16, 30)
        nav = box(side, "slot", 10, 203, 212, 38)
        self.views = []
        for i, text in enumerate(("Nested", "Inbox")):
            button = Gtk.ToggleButton(label=text, css_classes=["nav"])
            button.connect("clicked", self.set_view, i)
            self.views.append(put(nav, button, 2 + 104 * i, 2, 102, 32))
        self.branch = box(side, "branch", 20, 270, 9, 81)
        box(self.branch, "line", 0, 0, 1, 81)
        for y in (20, 80):
            box(self.branch, "line", 0, y, 9, 1)
        self.groups = [
            label(side, "", "group", 20, 247 + 60 * i, 193, 20) for i in range(2)
        ]
        for i in range(2):
            self.session_button(side, i, 32, 269 + 60 * i, 187, 42)
        for y in (402, 794):
            box(side, "line", 18, y, 196, 1)
        self.matrix = Matrix(side)

    def set_view(self, _, inbox):
        self.inbox = bool(inbox)
        self.branch.set_visible(not inbox)
        x = 13 if inbox else 32
        for i, button in enumerate(self.sessions[:2]):
            self.sidebar.move(button, x, 269 + 60 * i)
            button.set_size_request(219 - x, 42)
        self.refresh()
        send("event inbox", inbox)

    def session_button(self, parent, i, x, y, width, height):
        title = (">_   Shell", "</>   Codex")[i]
        if parent is self.sidebar:
            title += ("   ·  editor", "   ·  CLI")[i]
        button = Gtk.ToggleButton(label=title, css_classes=["review" if i else "shell"])
        name(button, ("Shell editor", "Codex CLI")[i])
        button.connect("clicked", self.select, i)
        self.sessions.append(put(parent, button, x, y, width, height))

    def select(self, _, i):
        self.im.reset()
        self.selected = i
        self.screen.grab_focus()
        self.refresh()
        send("event terminal", i)

    def toggle_park(self, _):
        self.park.grab_focus()
        self.parked = not self.parked
        self.work.set_visible(not self.parked)
        self.notice.set_visible(self.parked)
        self.park.set_label("Recover" if self.parked else "Park")
        if not self.parked:
            self.screen.grab_focus()
        self.refresh()
        send("event park", int(self.parked))

    def refresh(self):
        for i, button in enumerate(self.views):
            button.set_active(i == self.inbox)
        for i, button in enumerate(self.sessions):
            button.set_active(i % 2 == self.selected)
            button.set_sensitive(not self.parked)
        for area in self.maps:
            area.queue_draw()
        self.summary.set_text(
            "Parked" if self.parked else "Work / Review / " + NAMES[self.selected]
        )
        name(self.screen, NAMES[self.selected] + " input")
        if self.selected:
            self.panel.add_css_class("review")
        else:
            self.panel.remove_css_class("review")
        self.focus_labels()
        self.paint()

    def browsers(self):
        pages = self.pages = box(self.work, "pages", 0, 0, 1100, 488)
        self.left = put(pages, guest("work"), 0, 0, self.split, 480)
        self.right = put(pages, guest("review"), self.split, 0, 1100 - self.split, 480)
        self.handle = box(pages, "handle", self.split - 5, 0, 11, 488)
        self.handle.set_cursor_from_name("col-resize")
        self.handle.set_focusable(True)
        self.handle.set_accessible_role(Gtk.AccessibleRole.SEPARATOR)
        name(self.handle, "Resize browsers")
        box(self.handle, "divider", 4, 0, 1, 480)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.nudge)
        self.handle.add_controller(keys)
        # Use the stationary container's coordinates as both guest allocations move.
        drag = Gtk.GestureDrag(button=1, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        drag.connect("drag-begin", self.begin)
        drag.connect("drag-update", self.drag)
        drag.connect("drag-end", self.drag)
        pages.add_controller(drag)

    def begin(self, gesture, x, y):
        if abs(x - self.split) > 5:
            self.drag_start = None
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self.handle.grab_focus()
        self.drag_start = self.split

    def drag(self, _, dx, dy):
        if self.drag_start is not None:
            self.resize(round(self.drag_start + dx))

    def nudge(self, _, key, code, modifiers):
        if key not in (Gdk.KEY_Left, Gdk.KEY_Right):
            return False
        self.resize(self.split + (10 if key == Gdk.KEY_Right else -10))
        return True

    def resize(self, width):
        width = min(800, max(300, width))
        if self.split == width:
            return
        self.split = width
        self.left.set_size_request(width, 480)
        self.right.set_size_request(1100 - width, 480)
        self.pages.move(self.right, width, 0)
        self.pages.move(self.handle, width - 5, 0)
        for area in self.maps:
            area.queue_draw()
        send("event split", width)

    def terminal(self):
        self.panel = box(self.work, "terminal", 0, 488, 1100, 338)
        tabs = box(self.panel, "tabs", 0, 0, 1098, 42)
        for i in range(2):
            self.session_button(tabs, i, 21 + 140 * i, 3, 136, 34)
        self.status = label(tabs, "", "small", 870, 0, 210, 41, 1)
        self.status.add_css_class("status")
        self.screen = box(self.panel, "screen", 0, 42, 1098, 294)
        self.screen.set_focusable(True)
        self.screen.set_cursor_from_name("text")
        self.grid = label(self.screen, "", "grid", 20, 19, 1058, 252)
        self.grid.set_yalign(0)
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_line_height_new_absolute(21 * Pango.SCALE))
        self.grid.set_attributes(attrs)
        # Round positions, not the fractional glyph advance, across all 114 columns.
        self.cell = self.grid.create_pango_layout("0").get_size()[0] / Pango.SCALE
        self.cursor = label(self.screen, "", "cursor", 20, 19, round(self.cell), 21)
        click = Gtk.GestureClick(button=1)
        click.connect("pressed", lambda *_: self.screen.grab_focus())
        self.screen.add_controller(click)
        self.im = Gtk.IMMulticontext()
        self.im.set_client_widget(self.screen)
        self.im.connect("commit", lambda _, text: self.write(text))
        self.im.connect("preedit-changed", self.preedit)
        # A terminal controller, not a window shortcut: WebKit owns guest input.
        keys = Gtk.EventControllerKey()
        keys.set_im_context(self.im)
        keys.connect("key-pressed", self.control)
        self.screen.add_controller(keys)
        self.screen.connect("notify::has-focus", self.focus)

    def focus(self, screen, _):
        if screen.has_focus():
            self.im.focus_in()
        else:
            self.im.reset()
            self.im.focus_out()
        self.focus_labels()

    def focus_labels(self):
        focus = self.screen.has_focus()
        self.status.set_text("Keyboard focus" if focus else "Click terminal to focus")
        self.groups[1].set_visible(self.inbox and not self.parked)
        for i, group in enumerate(self.groups):
            if not self.inbox:
                text = "GENTRIX"
            elif self.parked:
                text = "PARKED"
            elif i != self.selected:
                text = "BACKGROUND"
            else:
                text = "KEYBOARD FOCUS" if focus else "IN VIEW"
            group.set_text(text)

    def preedit(self, context):
        text, attrs, _ = context.get_preedit_string()
        self.cursor.set_text(text)
        self.cursor.set_attributes(attrs)
        if text:
            self.cursor.add_css_class("preedit")
        else:
            self.cursor.remove_css_class("preedit")

    def control(self, _, key, code, mods):
        seq = KEYS.get(key)
        if mods & Gdk.ModifierType.CONTROL_MASK:
            if key in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
                self.views[self.inbox].grab_focus()
                return True
            upper = Gdk.keyval_to_upper(key)
            if upper == Gdk.KEY_space or Gdk.KEY_at <= upper <= Gdk.KEY_underscore:
                seq = chr(upper & 31)
        if not seq:
            return False
        self.write(("\x1b" if mods & Gdk.ModifierType.ALT_MASK else "") + seq)
        return True

    def write(self, text):
        if text and not self.parked and self.screen.has_focus():
            send("key", self.selected, text.encode().hex())

    def paint(self):
        frame = self.frames[self.selected]
        if self.parked or frame is None:
            return
        col, row, text = frame
        self.grid.set_text(text)
        rect = Gdk.Rectangle()
        rect.x, rect.y = 20 + round(col * self.cell), 19 + row * 21
        rect.width, rect.height = round(self.cell), 21
        self.screen.move(self.cursor, rect.x, rect.y)
        self.im.set_cursor_location(rect)

    def receive(self, fd, condition, _):
        data = os.read(fd, 65536)
        if not data:
            self.loop.quit()
            return GLib.SOURCE_REMOVE
        self.pending.extend(data)
        visible = False
        while (end := self.pending.find(b"\n")) != -1:
            line = self.pending[:end]
            del self.pending[: end + 1]
            if line == b"quit":
                self.loop.quit()
                return GLib.SOURCE_REMOVE
            kind, index, col, row, payload = line.split()
            if kind != b"grid":
                raise ValueError(kind)
            i = int(index)
            self.frames[i] = (int(col), int(row), unhexlify(payload).decode())
            visible |= i == self.selected
        if visible:
            self.paint()
        return GLib.SOURCE_CONTINUE

    def run(self):
        GLibUnix.fd_add_full(
            GLib.PRIORITY_DEFAULT,
            sys.stdin.fileno(),
            GLib.IOCondition.IN | GLib.IOCondition.HUP,
            self.receive,
            None,
        )
        self.window.present()
        self.screen.grab_focus()
        send("ready")
        self.loop.run()
        self.im.set_client_widget(None)
        self.window.destroy()


if __name__ == "__main__":
    Gtk.init()
    css = Gtk.CssProvider()
    css.load_from_path(str(HERE / "studio.css"))
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    Studio().run()
