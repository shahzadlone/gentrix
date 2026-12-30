"""Native Qt on private Sway outputs. No XWayland, inherited seat or physical displays."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import unittest

from accessibility import wait_for
from pixels import HERE, color
from runtime import LocalDesk, stop

SMALL = 'HEADLESS-1'
LARGE = 'HEADLESS-2'


def windows(node):
    yield node
    for child in node['nodes'] + node['floating_nodes']:
        yield from windows(child)


@unittest.skipUnless(os.environ.get('GENTRIX_TEST_WAYLAND') == '1', 'needs Sway, grim, wtype and Pillow')
class Wayland(LocalDesk):
    def compositor(self):
        # LocalDesk constructs a fresh environment and runtime directory. Use
        # only sockets created here, including for the virtual keyboard.
        conf = self.root / 'sway.conf'
        conf.write_text(f'''xwayland disable
swaybg_command -
default_border none
default_floating_border none
focus_follows_mouse no
mouse_warping none
output {SMALL} mode 960x600 pos 0 0 scale 1
output {LARGE} mode 1680x1125 pos 960 0 scale 1.25
''')
        self.seat = dict(self.env, PATH=os.environ['PATH'], WLR_BACKENDS='headless', WLR_HEADLESS_OUTPUTS='2',
                         WLR_RENDERER='pixman', XDG_SESSION_TYPE='wayland', TMPDIR=str(self.root),
                         DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(self.root / 'no-system'),
                         DBUS_SESSION_BUS_ADDRESS='unix:path=' + str(self.root / 'no-session'))
        if libs := os.environ.get('GENTRIX_TEST_WAYLAND_LIBS'):
            self.seat['LD_LIBRARY_PATH'] = libs
        sway = sp.Popen(['sway', '-c', conf], env=self.seat, cwd=self.root, stdin=sp.DEVNULL, stdout=sp.DEVNULL)
        self.addCleanup(stop, sway)

        def socket(pattern):
            self.assertIsNone(sway.poll())
            return next((str(p) for p in self.root.glob(pattern) if p.is_socket()), None)
        self.seat['SWAYSOCK'] = wait_for(lambda: socket('sway-ipc.*.sock'), 'private Sway IPC')
        self.seat['WAYLAND_DISPLAY'] = wait_for(lambda: socket('wayland-*'), 'private Wayland display')
        self.outputs({SMALL: 1, LARGE: 1.25})
        self.command('focus output ' + SMALL)
        # A headless seat has no keyboard until its first virtual device.
        # Keep that capability throughout; the short wtype commands below
        # must not race Qt binding wl_keyboard on each key press.
        keyboard = sp.Popen(['wtype', '-s', '60000'], cwd=self.root, env=self.seat, stdin=sp.DEVNULL)
        self.addCleanup(stop, keyboard)
        wait_for(lambda: any(d['type'] == 'keyboard' for d in self.ipc('-t', 'get_inputs')), 'virtual keyboard')

    def ipc(self, *args):
        return json.loads(sp.check_output(['swaymsg', '-r', *args], cwd=self.root, env=self.seat, timeout=3))

    def command(self, command):
        result = self.ipc(command)
        self.assertTrue(result and all(r['success'] for r in result), result)

    def outputs(self, expected):
        def active():
            found = {o['name']: o for o in self.ipc('-t', 'get_outputs') if o['active']}
            if {k: v['scale'] for k, v in found.items()} == expected:
                return found
        self.screens = wait_for(active, expected)

    def surface(self, title):
        return next((n for n in windows(self.ipc('-t', 'get_tree')) if n.get('pid') == self.desk.pid
                     and (n['name'] or '').startswith(title)), None)

    def visible(self, title, output, focused=True):
        region = self.screens[output]['rect']
        def fits():
            self.assertIsNone(self.desk.poll())
            node = self.surface(title)
            if not node or not node['visible'] or node['focused'] != focused:
                return None
            rect = node['rect']
            if all(region[p] <= rect[p] <= region[p] + region[d] - rect[d] for p, d in [('x', 'width'), ('y', 'height')]):
                return node
        node = wait_for(fits, (title, output, focused))
        self.assertEqual(node['shell'], 'xdg_shell')
        return node['id']

    def keys(self, *args):
        sp.run(['wtype', *args], env=self.seat, cwd=self.root, check=True, timeout=3)

    def frame(self, output, name, *indices):
        from PIL import Image
        state = self.screens[output]
        markers = [bytes(color(i)) * 30 for i in indices]
        def capture():
            raw = sp.check_output(['grim', '-t', 'ppm', '-s', str(state['scale']), '-o', output, '-'],
                                  env=self.seat, cwd=self.root, timeout=4)
            if markers and not any(raw.count(marker) >= 5 for marker in markers):
                return None
            return Image.open(BytesIO(raw))
        with wait_for(capture, ('visible terminal echo', name)) as image:
            self.assertEqual(image.size, tuple(state['current_mode'][d] for d in ('width', 'height')))
            if path := os.environ.get('GENTRIX_QT_CAPTURE'):
                image.save(path + '.wayland-' + name + '.png')

    def move_desk(self):
        pane = self.cli('open', '--grid', '240x40', '--', sys.executable, '-B', HERE, '--sink', 'quiet')
        self.cli('wait-output', pane, '5', '--screen', 'ready')
        self.compositor()
        self.desk = sp.Popen([self.bin / 'gentrix-qt'], env=dict(self.seat, QT_QPA_PLATFORM='wayland',
                             LIBGL_ALWAYS_SOFTWARE='1', GSETTINGS_BACKEND='memory'), cwd=self.root, stdin=sp.DEVNULL)
        self.addCleanup(stop, self.desk)
        main = 'Gentrix · '
        desk = self.visible(main, SMALL)
        wait_for(lambda: self.status(pane)['grants']['writer']['owner'], 'writer grant')
        before = self.status(pane)
        self.frame(SMALL, 'ready', 0)
        self.keys('a')
        self.frame(SMALL, 'initial', 1)
        self.command(f'[con_id={desk}] move container to output {LARGE}')
        self.command(f'[con_id={desk}] focus')
        self.assertEqual(self.visible(main, LARGE), desk)
        return pane, before, desk

    def test_input_at_reentry_never_delivers_a_truncated_line(self):
        pane, before, _ = self.move_desk()
        # No wait for a new frame: wl_keyboard.enter and the key can precede
        # Qt window activation. If b is refused, even a later c must be held
        # out of the raw guest until the user explicitly dismisses Review.
        self.keys('b')
        self.frame(LARGE, 'reentry', 1, 2)
        self.keys('c')
        self.frame(LARGE, 'tail', 1, 3)
        # Use one keyboard and distinct physical codes for resume + typing.
        self.keys('-k', 'Escape', 'd')
        def received():
            return bytes.fromhex(''.join(r.split()[1] for r in (self.root / 'delivery').read_text().splitlines()))
        wait_for(lambda: received().endswith(b'd'), 'fresh key after Escape')
        self.assertIn(received(), (b'ad', b'abc\x1bd'))
        self.assertEqual(self.status(pane)['grants'], before['grants'])

    def test_fractional_scale_and_output_withdrawal_during_search(self):
        pane, before, desk = self.move_desk()
        main, search = 'Gentrix · ', 'Search · Local'
        # Sway IPC can report focus before Qt window activation. Require
        # the quiet guest's existing frame on the new output.
        self.frame(LARGE, 'migrated', 1)
        self.keys('b')
        self.frame(LARGE, 'fractional', 2)
        self.keys('-M', 'ctrl', '-M', 'shift', '-k', 'p', '-m', 'shift', '-m', 'ctrl')
        dialog = self.visible(search, LARGE)
        self.keys('k')
        self.command(f'output {LARGE} disable')
        self.outputs({SMALL: 1})
        # An evacuated workspace can be hidden. A focus bit alone doesn't
        # mean it's safe to type. Only return to the original dialog by ID.
        moved = self.surface(search)
        self.assertEqual(moved['id'], dialog)
        if not moved['visible'] or not moved['focused']:
            self.command(f'[con_id={dialog}] focus')
        self.assertEqual(self.visible(search, SMALL), dialog)
        self.assertEqual(self.visible(main, SMALL, False), desk)
        self.frame(SMALL, 'withdrawn')
        self.keys('-k', 'Escape')
        wait_for(lambda: not self.surface(search), 'close Search')
        self.assertEqual(self.visible(main, SMALL), desk)
        self.frame(SMALL, 'restored', 2)
        self.keys('c')
        self.frame(SMALL, 'return', 3)
        after = self.status(pane)
        for key in ('target', 'pid', 'size', 'grants'):
            self.assertEqual(after[key], before[key])
        self.assertEqual(self.cli('capture', pane).strip(), 'echo:abc')
        self.assertEqual([r.split()[1] for r in (self.root / 'delivery').read_text().splitlines()], ['61', '62', '63'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
