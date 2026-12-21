import json
import sys
import threading

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('WebKit', '6.0')
from gi.repository import GLib, Gtk, WebKit


def reply(value):
    print(value, flush=True)


def evaluate(code):
    def done(page, task):
        reply(page.call_async_javascript_function_finish(task).to_json(0))
    page.call_async_javascript_function('return await (' + code + ')', -1, None, None, None, None, done)


def commands():
    for line in sys.stdin:
        GLib.idle_add(evaluate, json.loads(line))
    GLib.idle_add(loop.quit)


def loaded(page, event):
    if event == WebKit.LoadEvent.FINISHED:
        reply(json.dumps(f'GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()} / '
                         f'WebKitGTK {WebKit.get_major_version()}.{WebKit.get_minor_version()}.{WebKit.get_micro_version()}'))


Gtk.init()
loop = GLib.MainLoop()
window = Gtk.Window(decorated=False, default_width=1280, default_height=960)
page = WebKit.WebView(network_session=WebKit.NetworkSession.new_ephemeral())
window.set_child(page)
window.present()
page.connect('load-changed', loaded)
page.load_uri(sys.argv[1])
threading.Thread(target=commands, daemon=True).start()
loop.run()
window.destroy()
