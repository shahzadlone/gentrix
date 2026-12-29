"""Drive the native Qt integration against disposable local PTYs, never the user desk."""
import os
from pathlib import Path
import subprocess as sp
import unittest

import runtime


class Desktop(runtime.LocalDesk):

    def test_native_views(self):
        binary = runtime.BIN / 'gentrix-qt-test'
        panes = [self.cli('open', '--', '/bin/cat') for _ in range(2)]
        sibling = self.cli('split', panes[0], 'right', '1', '--', '/bin/cat')
        probe = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'\x1b[?1049h\x1b[?1h\x1b[1;4;38;2;12;210;96;48;2;32;48;64mREADY\x1b[0m')
def read(n):
    data = b''
    while len(data) < n:
        data += os.read(0, n - len(data))
    return data
assert read(3) == b'\x1bOA'
os.write(1, b'\x1b[?1l\r\x1b[38;2;225;60;75mREADY\x1b[0m')
assert read(3) == b'\x1b[A'
os.write(1, b'\r\nmodes confirmed')
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([binary, *panes, sibling, probe], cwd=self.root, env=env, timeout=35, check=True)
        self.assertIn('modes confirmed', self.cli('capture', probe))
        self.assertIn('right-side', self.cli('capture', sibling))
        self.assertNotIn('right-side', self.cli('capture', panes[0]))
        # Closing the desktop only releases its views. Both children still own
        # their PTYs, and the CLI can explicitly acquire each writer.
        for pane in panes:
            self.assertEqual(self.cli('send', pane, data=b'after-desktop\n'), '14')


if __name__ == '__main__':
    unittest.main(verbosity=2)
