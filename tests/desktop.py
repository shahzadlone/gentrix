"""Drive the native Qt integration against disposable local PTYs, never the user desk."""
import json
import os
from pathlib import Path
import subprocess as sp
import unittest

import runtime


class Desktop(runtime.LocalDesk):

    def test_search_and_return_to_existing_split(self):
        origin = self.cli('open', '--purpose', 'Original', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Other')
        left = self.cli('open', '--space', space, '--purpose', 'Same', '--', '/bin/cat')
        right = self.cli('split', left, 'right', '1', '--purpose', 'Same', '--', '/bin/cat')
        task = json.loads(self.cli('address', right))['task']
        self.cli('send', right, data=b'retained-on-right\n')
        before = [self.status(p) for p in (origin, left, right)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--search', origin, left, right, task],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'ticket').read_text(), f"{before[0]['pid']} original-draft\n")
        self.assertEqual(len(json.loads(self.cli('list'))), 3)
        for pane, original in zip((left, right), before[1:]):
            self.assertEqual(self.status(pane)['grants'], original['grants'])
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_adopt_only_launches_the_selected_project_on_request(self):
        active = self.cli('open', '--', '/bin/cat')
        first, second = (self.root / f'Tree {label}/work' for label in 'AB')
        for path in first, second:
            path.mkdir(parents=True)
            setup = path / 'setup.sh'
            setup.write_text('#!/bin/sh\ntouch setup-ran\n')
            setup.chmod(0o700)
        (self.root / 'alias').symlink_to(first)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--projects', active],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((first / 'here').read_text().strip(), str(first))
        self.assertFalse((second / 'here').exists())
        self.assertFalse(list(self.root.rglob('setup-ran')))
        self.assertIn('private draft', self.cli('capture', active))
        self.assertEqual(len(json.loads(self.cli('list'))), 2)

    def test_move_preserves_widget_and_input_generation(self):
        left = self.cli('open', '--', '/bin/sh', '-i')
        right = self.cli('split', left, 'right', '1', '--', '/bin/sh', '-i')
        before = self.status(right)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--spaces', left, right],
               cwd=self.root, env=env, timeout=25, check=True)
        current = self.status(right)
        self.assertEqual(current['target'], before['target'])
        self.assertEqual(current['grants']['writer']['generation'], '1')
        self.assertEqual((self.root / 'receipt').read_text(), f"{before['pid']} preserved\n")
        layout = json.loads(self.cli('tabs'))['layout']
        home, studio, other = json.loads(self.cli('spaces'))['spaces']
        self.assertEqual(other['tabs'], [])
        self.assertEqual(home['tabs'], [])
        self.assertEqual(studio['name'], 'Studio')
        self.assertEqual(studio['tabs'], [t['id'] for t in layout['tabs']])
        self.assertEqual(len(json.loads(self.cli('list'))), 3)

    def test_live_membership_preserves_focus_and_does_not_claim_imports(self):
        active = self.cli('open', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--watch', active],
               cwd=self.root, env=env, timeout=25, check=True)
        current, background = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(self.status(background['root']['pane'])['grants']['writer']['generation'], '0')
        self.assertIn('draft 日本', self.cli('capture', active))
        self.assertIn('external-local', self.cli('capture', current['splits'][0]['target']['pane']))

    def test_park_and_recover_split_drafts(self):
        left = self.cli('open', '--', '/bin/sh', '-i')
        right = self.cli('split', left, 'right', '1', '--', '/bin/sh', '-i')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[navigation]\npark_seconds=173\n')
        before = {pane: self.status(pane) for pane in (left, right)}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--park', left, right],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'after').read_text(), 'intact\n')
        for pane, side in [(left, 'left'), (right, 'right')]:
            current = self.status(pane)
            self.assertEqual(current['target'], before[pane]['target'])
            self.assertEqual(current['pid'], before[pane]['pid'])
            self.assertEqual((self.root / side).read_text(), f"{current['pid']} {side}\n")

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
        (self.root / '.inputrc').write_text('set enable-bracketed-paste on\n')
        shell = self.cli('open', '--', '/bin/bash', '--noprofile', '--norc', '-i')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([binary, *panes, sibling, probe, shell], cwd=self.root, env=env, timeout=45, check=True)
        self.assertEqual((self.root / 'inserted').read_text(), 'first\nsecond\n')
        self.assertIn('modes confirmed', self.cli('capture', probe))
        self.assertIn('right-side', self.cli('capture', sibling))
        self.assertNotIn('right-side', self.cli('capture', panes[0]))
        tab = json.loads(self.cli('tabs'))['layout']['tabs'][0]
        self.assertEqual([(b['anchor'], b['side']) for b in tab['splits']],
                         [(panes[0], 'right'), (sibling, 'below'), (sibling, 'above')])
        self.assertEqual(self.status(sibling)['grants']['size']['generation'], '0')
        self.assertEqual(self.status(tab['splits'][-1]['target']['pane'])['grants']['writer']['generation'], '0')
        profile_env = dict(env, XDG_CONFIG_HOME=str(self.root / 'private profile'))
        sp.run([binary, '--profile'], cwd=self.root, env=profile_env, timeout=25, check=True)
        self.assertNotIn('park_seconds', self.cli('capture', panes[0]))
        layouts = self.root / 'state/gentrix/layouts'
        layouts.chmod(0o750)
        self.cli('saved', failure='StorageBlocked')
        layouts.chmod(0o700)
        sp.run([binary, '--storage', sibling], cwd=self.root, env=env, timeout=15, check=True)
        self.assertIn('right-side-live', self.cli('capture', sibling))
        # Closing the desktop only releases its views. Both children still own
        # their PTYs, and the CLI can explicitly acquire each writer.
        for pane in panes:
            self.assertEqual(self.cli('send', pane, data=b'after-desktop\n'), '14')


if __name__ == '__main__':
    unittest.main(verbosity=2)
