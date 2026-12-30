"""Linux AT-SPI events and fresh state on the shipping client, never the user's display."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import select
import subprocess as sp
import sys
import time
import unittest

from runtime import LocalDesk

LAB = Path(__file__).resolve().parents[1] / 'lab/desktop'


@unittest.skipUnless(os.environ.get('GENTRIX_TEST_ATSPI') == '1', 'needs Xvfb and the Linux accessibility bridge')
class Accessibility(LocalDesk):
    def test_split_focus_value_and_return_reach_the_reader_and_original_terminal(self):
        source = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'ready')
with open('delivered', 'wb', buffering=0) as record:
    while True:
        data = os.read(0, 256)
        record.write(data)
        os.write(1, b'\x1b]2;Build & Test: final verification across two terminals\x07' + data)
''')
        other = self.cli('split', source, 'right', '1', '--', '/bin/cat')
        self.cli('wait-output', source, '3', '--screen', 'ready')
        tab = json.loads(self.cli('address', source))['tab']
        before = [self.status(pane) for pane in (source, other)]
        env = dict(self.env, QT_LINUX_ACCESSIBILITY_ALWAYS_ON='1', QT_QPA_PLATFORM='xcb', LIBGL_ALWAYS_SOFTWARE='1',
                   GSETTINGS_BACKEND='memory', DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(self.root / 'no-system'),
                   TMPDIR=str(self.root), PATH=os.environ['PATH'], PYTHONPATH=os.environ.get('PYTHONPATH', ''))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve()) + '.atspi.png'
        sp.run(['dbus-run-session', '--config-file=' + str(LAB / 'session.conf'), '--', sys.executable,
                '-B', Path(__file__).resolve(), '--reader', self.bin / 'gentrix-qt', source, other, tab],
               cwd=self.root, env=env, check=True, timeout=30)
        self.assertEqual((self.root / 'delivered').read_bytes(), b'ab')
        self.assertEqual(self.cli('capture', other), '')
        for initial, pane in zip(before, (source, other)):
            after = self.status(pane)
            for key in ('target', 'pid', 'size'):
                self.assertEqual(after[key], initial[key])
            self.assertEqual(after['grants']['size'], initial['grants']['size'])
            self.assertEqual(after['grants']['writer']['generation'], '1')


@contextmanager
def private_screen():
    from Xlib import display
    from types import SimpleNamespace
    # -displayfd is a readiness handshake with this child, not a probe for
    # any X server accepting connections at a guessed display number.
    number = str(1000 + os.getpid() % 30000)
    name = ':' + number
    auth = Path.cwd() / 'Xauthority'
    auth.touch(mode=0o600, exist_ok=False)
    os.environ['XAUTHORITY'] = str(auth)
    sp.run(['xauth', 'source', '-'], input=f'add {name} . {secrets.token_hex(16)}\n', text=True, check=True)
    with sp.Popen(['Xvfb', name, '-displayfd', '1', '-screen', '0', '1440x900x24', '-nolisten', 'tcp',
                   '-noreset', '-auth', auth], stdout=sp.PIPE) as server:
        try:
            if not select.select([server.stdout], [], [], 5)[0] or server.stdout.readline().decode().strip() != number:
                raise RuntimeError('private Xvfb did not acquire the requested display')
            conn = display.Display(name)
            os.environ['DISPLAY'] = name
            try:
                yield SimpleNamespace(conn=conn, root=conn.screen().root)
            finally:
                conn.close()
        finally:
            server.terminate()


def reader(binary, source, other, tab):
    if (not __debug__ or 'DISPLAY' in os.environ or 'WAYLAND_DISPLAY' in os.environ or
            Path.cwd() != Path.home() or Path(os.environ['XDG_RUNTIME_DIR']) != Path.cwd()):
        raise RuntimeError('run through the isolated test launcher')
    sys.path[:0] = [str(LAB), str(LAB / 'adaptation/access')]
    import dbus
    from Xlib import X
    from input.probe import AT, REGISTRY, accessibility, service_process, type_keys
    from observer import Signals, prop, read_node, scan

    class Events(Signals):
        def record(self, detail, first, *args, sender, path, member):
            if member == 'PropertyChange' and detail == 'accessible-value':
                self.events.append(((sender, path), 'value'))
            else:
                super().record(detail, first, *args, sender=sender, path=path, member=member)

    def wait_for(check, what):
        deadline = time.monotonic() + 4
        while True:
            result = check()
            if result:
                return result
            if time.monotonic() >= deadline:
                raise AssertionError(what)
            time.sleep(0.02)

    with private_screen() as screen, service_process('/usr/lib/at-spi-bus-launcher', '--launch-immediately'), accessibility() as bus:
        events = Events()
        registry = dbus.Interface(events.bus.get_object(REGISTRY[0], '/org/a11y/atspi/registry'), REGISTRY[0])
        registry.RegisterEvent('object:property-change:accessible-value', [], '', timeout=2)
        with service_process(binary):
            # No window manager on Xvfb. Give only the desk X focus, then
            # traverse its real input path without calling any widget methods.
            window = wait_for(lambda: next((w for w in screen.root.query_tree().children
                              if w.get_attributes().map_state == X.IsViewable and w.get_geometry().width >= 800), None), 'desk')
            window.configure(width=1340, height=800)
            window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
            screen.conn.sync()
            names = ['Terminal ' + source, 'Terminal ' + other, 'Terminal · ' + tab[:6], 'Column divider']

            def find():
                visible = {n.name: a for a, n in scan(bus)[0].items() if n.showing and n.name in names}
                if len(visible) == len(names):
                    return [visible[name] for name in names]

            original, sibling, button, handle = wait_for(find, 'two terminals, active tab and visible column divider')

            def key(name, address, kind='focused'):
                assert screen.conn.get_input_focus().focus == window
                events.drain()
                type_keys(screen, [name])
                wait_for(lambda: (address, kind) in events.drain(), (name, kind, address))
                target = read_node(bus, address)
                assert target.focused and target.showing and not target.defunct, (name, target)
                assert not any(read_node(bus, a).focused for a in (original, sibling, button, handle) if a != address)
                return target

            wait_for(lambda: read_node(bus, original).focused and 'ready' in (read_node(bus, original).text or ''), 'initial pane focus')
            events.drain()
            type_keys(screen, ['a'])
            wait_for(lambda: (button, 'name') in events.drain(), 'reported title change on original tab object')
            wait_for(lambda: 'readya' in read_node(bus, original).text, 'first PTY echo')
            active = key('F6', button)
            assert active.name == 'App · Build & Test: final verification across two terminals · ' + tab[:6], active.name
            detail = prop(active.obj, 'Accessible', 'Description')
            assert detail.startswith('Tab 1 of 1') and tab in detail and 'Reported title' in detail, detail
            seam = key('r', handle)
            value = lambda field: int(prop(seam.obj, 'Value', field))
            low, here, high = map(value, ['MinimumValue', 'CurrentValue', 'MaximumValue'])
            assert low < here < high and value('MinimumIncrement') == 1, (low, here, high)
            key('Right', handle, 'value')
            assert here < value('CurrentValue') <= high
            events.drain()
            # The uncached observer disables introspection. Set takes a
            # variant, not a bare double (which Qt can interpret as zero).
            seam.obj.Set(AT + 'Value', 'CurrentValue', dbus.Double(here, variant_level=1),
                         dbus_interface=dbus.PROPERTIES_IFACE, timeout=2)
            wait_for(lambda: (handle, 'value') in events.drain(), 'AT-SPI adjustment event')
            restored = value('CurrentValue')
            assert restored == here, (restored, here, low, high)
            assert read_node(bus, handle).focused
            if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
                from PIL import Image
                pixels = screen.root.get_image(0, 0, 1340, 800, X.ZPixmap, 0xffffffff)
                Image.frombytes('RGB', (1340, 800), pixels.data, 'raw', 'BGRX').save(capture)
            key('Escape', original)
            type_keys(screen, ['b'])
            wait_for(lambda: 'readyab' in read_node(bus, original).text, 'returned PTY echo')
        events.bus.close()


if __name__ == '__main__':
    if sys.argv[1:2] == ['--reader']:
        reader(*sys.argv[2:])
    else:
        unittest.main()
