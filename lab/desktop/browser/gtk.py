import json
from pathlib import Path
import sys
from threading import Thread

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('WebKit', '6.0')
from gi.repository import GLib, Gtk, WebKit


def send(*event):
    print(json.dumps(event), flush=True)


def download(_, item, i):
    def destination(item, suggested):
        item.set_destination(str(root / f'{i}.bin'))
        return True

    item.connect('decide-destination', destination)
    item.connect('failed', lambda _, error: send('file', i, str(error)))
    item.connect('finished', lambda _: send('file', i, 'completed'))


def loaded(page, event, i):
    # Downloads can finish a provisional navigation without committing a document.
    if event == WebKit.LoadEvent.COMMITTED:
        committed.add(i)
    elif event == WebKit.LoadEvent.FINISHED and i in committed:
        committed.remove(i)
        send('load', i)


def show_tools(inspector):
    tools.set_child(inspector.get_web_view())
    tools.present()
    return True


def receive(cmd, i, script):
    page = pages[i]
    match cmd:
        case 'eval':
            def value(view, result):
                send('value', i, view.evaluate_javascript_finish(result).to_string())
            page.evaluate_javascript(script, -1, 'review', None, None, value)
        case 'reload':
            page.reload()
        case 'lose':
            page.terminate_web_process()
        case 'inspect':
            inspector = page.get_inspector()
            inspector.connect('open-window', show_tools)
            inspector.show()
        case 'quit':
            tools.destroy()
            win.destroy()
            loop.quit()
    return GLib.SOURCE_REMOVE


def commands():
    for line in sys.stdin:
        cmd, i, script = json.loads(line)
        GLib.idle_add(receive, cmd, i, script)
        if cmd == 'quit':
            return
    GLib.idle_add(loop.quit)


Gtk.init()
root, url = Path(sys.argv[1]), sys.argv[2]
loop = GLib.MainLoop()
win = Gtk.Window(decorated=False, default_width=1100, default_height=680)
tools = Gtk.Window(decorated=False, title='Inspector', default_width=1100, default_height=680)
layout = Gtk.Box(homogeneous=True)
win.set_child(layout)
pages = []
committed = set()
for i in range(2):
    path = root / f'profile{i}'
    session = WebKit.NetworkSession.new(str(path), str(path / 'cache'))
    session.get_cookie_manager().set_persistent_storage(str(path / 'cookies.db'), WebKit.CookiePersistentStorage.SQLITE)
    session.connect('download-started', download, i)
    # Register the named world for the document's lifetime, not just one evaluation.
    manager = WebKit.UserContentManager()
    manager.add_script(WebKit.UserScript.new_for_world(
        'globalThis.approved = null', WebKit.UserContentInjectedFrames.TOP_FRAME,
        WebKit.UserScriptInjectionTime.START, 'review'))
    page = WebKit.WebView(network_session=session, user_content_manager=manager)
    page.get_settings().set_enable_developer_extras(True)
    page.connect('load-changed', loaded, i)
    page.connect('web-process-terminated', lambda _, reason, i=i: send('lost', i, reason.value_nick))
    pages.append(page)
    layout.append(page)
    page.load_uri(url)
win.present()
send('version', f'GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}, '
                f'WebKitGTK {WebKit.get_major_version()}.{WebKit.get_minor_version()}.{WebKit.get_micro_version()}')
Thread(target=commands, daemon=True).start()
loop.run()
