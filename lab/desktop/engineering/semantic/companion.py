"""Use the unchanged GTK entry only on the two new, authenticated private seats."""
import os
from pathlib import Path
import sys


def private():
    root = Path.cwd()
    auth = root.parents[1] / 'auth'
    return (
        __debug__ and root == Path.home() == Path(os.environ['XDG_RUNTIME_DIR'])
        and os.environ['DISPLAY'] == os.environ['GENTRIX_PRIVATE_DISPLAY']
        and os.environ['DISPLAY'] in (':883', ':884')
        and auth == Path(os.environ['XAUTHORITY']) and auth.is_file()
        and not auth.stat().st_mode & 0o077
        and os.environ['ALSA_CONFIG_PATH'] == str(root / 'alsa.conf')
    )


def preview():
    """Present only real, local GTK contents to ATK, never an expected string."""
    import gi
    import json

    gi.require_version('Gtk', '3.0')
    gi.require_version('Gdk', '3.0')
    gi.require_version('GdkX11', '3.0')
    from gi.repository import Gdk, GdkX11, GLib, Gtk

    item = json.loads(sys.stdin.readline())
    window = Gtk.Window(title='Terminal companion', decorated=False)
    window.move(item['x'], 580)
    row = Gtk.Box(spacing=12, border_width=14)
    state = {'pending': '', 'requests': 0}
    editable = not item['review']
    if item['view']:
        field = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.NONE)
        field.set_size_request(225, 40)
        buf = field.get_buffer()
        buf.set_text(item['text'])

        def contents():
            return buf.get_text(*buf.get_bounds(), False)
    else:
        field = Gtk.Entry(text=item['text'], editable=editable, width_chars=24)
        contents = field.get_text

        def changed(_, text):
            state['pending'] = text

        field.connect('preedit-changed', changed)

    accessible = field.get_accessible()
    accessible.set_name(item['name'])
    row.pack_start(Gtk.Label(label=item['name']), False, False, 0)
    row.pack_start(field, True, True, 0)
    row.pack_start(Gtk.Label(label='F7 · Read'), False, False, 0)
    window.add(row)

    def key(_, event):
        if event.keyval != Gdk.KEY_F7:
            return False
        if field.has_focus():
            text = state['pending'] if editable else contents()
            if text:
                accessible.emit('announcement', text)
                state['requests'] += 1
        return True

    def respond(stream, _):
        if not stream.readline():
            Gtk.main_quit()
            return False
        print(json.dumps(dict(state, text=contents(), focus=field.has_focus())), flush=True)
        return True

    window.connect('key-press-event', key)
    window.show_all()
    window.set_focus(None)
    GLib.io_add_watch(sys.stdin, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, respond)
    print(GdkX11.X11Window.get_xid(window.get_window()), flush=True)
    Gtk.main()
    window.destroy()


if __name__ == '__main__':
    if not private():
        sys.exit('Use run.sh only')
    if os.environ['SEMANTIC_ARM'] == 'preview':
        preview()
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'composed'))
        from field import main
        main()
