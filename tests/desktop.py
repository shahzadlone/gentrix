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
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([binary, *panes, sibling], cwd=self.root, env=env, timeout=35, check=True)
        self.assertIn('right-side', self.cli('capture', sibling))
        self.assertNotIn('right-side', self.cli('capture', panes[0]))
        # Closing the desktop only releases its views. Both children still own
        # their PTYs, and the CLI can explicitly acquire each writer.
        for pane in panes:
            self.assertEqual(self.cli('send', pane, data=b'after-desktop\n'), '14')


if __name__ == '__main__':
    unittest.main(verbosity=2)
