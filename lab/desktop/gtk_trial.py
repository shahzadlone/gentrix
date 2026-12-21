"""GTK 4 + WebKitGTK 6. One widget tree, two persistent network sessions."""
import os
from pathlib import Path
import sys
import threading

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('WebKit', '6.0')
from gi.repository import Gdk, GLib, Gtk, WebKit


class Scene:
    def __init__(self):
        self.loop = GLib.MainLoop()
        self.window = Gtk.Window(decorated=False, default_width=1100, default_height=680)
        self.window.connect('close-request', lambda _: self.loop.quit())
        css = Gtk.CssProvider()
        css.load_from_string('''
            window { background: #101413; }
            label.grid { padding: 12px; font: 16px monospace; color: #80edaf; }
            label.search { color: #101413; background: #41e58c; font: bold 16px sans-serif; }
        ''')
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.stack = Gtk.Overlay()
        self.window.set_child(self.stack)
        layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.stack.set_child(layout)
        self.container = Gtk.Box(height_request=480)
        layout.append(self.container)
        self.terminal = Gtk.Label(xalign=0, yalign=0, css_classes=['grid'])
        layout.append(self.terminal)
        self.pages = []

    def open_pages(self):
        for name in ('work', 'review'):
            path = Path(os.environ['TRIAL_DIR']) / name
            path.mkdir(exist_ok=True)
            session = WebKit.NetworkSession.new(str(path), str(path / 'cache'))
            session.get_cookie_manager().set_persistent_storage(str(path / 'cookies.db'), WebKit.CookiePersistentStorage.SQLITE)
            page = WebKit.WebView(network_session=session, width_request=550, height_request=480)
            self.pages.append(page)
            self.container.append(page)
            page.load_uri(os.environ['TRIAL_URL'] + '/' + name)

    def handle(self, line):
        cmd, _, args = line.partition(' ')
        match cmd:
            case 'grid':
                self.terminal.set_text(args.replace('|', '\n'))
                if not self.window.get_visible():
                    self.window.present()
            case 'open':
                self.open_pages()
            case 'overlay':
                self.cover = Gtk.Label(label='Search across panes', css_classes=['search'],
                                       halign=Gtk.Align.START, valign=Gtk.Align.START,
                                       margin_start=400, margin_top=175, width_request=300, height_request=80)
                click = Gtk.GestureClick()
                click.connect('released', lambda *_: print('blocked', flush=True))
                self.cover.add_controller(click)
                self.stack.add_overlay(self.cover)
            case 'clear':
                self.stack.remove_overlay(self.cover)
            case 'split':
                width = int(args or 650)
                self.pages[0].set_size_request(width, 480)
                self.pages[1].set_size_request(1100 - width, 480)
            case 'park' | 'recover':
                for page in self.pages:
                    page.set_visible(cmd == 'recover')
            case 'act':
                self.pages[0].evaluate_javascript('window.trialAction()', -1, None, None, None, None)
            case 'quit':
                self.window.destroy()
                self.loop.quit()
            case _:
                raise ValueError(cmd)
        print(cmd, flush=True)
        return GLib.SOURCE_REMOVE

    def commands(self):
        for line in sys.stdin:
            GLib.idle_add(self.handle, line.rstrip('\n'))
            if line == 'quit\n':
                return
        GLib.idle_add(self.handle, 'quit')


if __name__ == '__main__':
    Gtk.init()
    scene = Scene()
    threading.Thread(target=scene.commands, daemon=True).start()
    scene.loop.run()
