"""Installed Qt saved-program journeys with private services, a keyring and real PTYs."""
import json
import os
from pathlib import Path
import subprocess as sp
import unittest

from archive import KEYRING, isolated_keyring
from runtime import LocalDesk


@unittest.skipUnless(KEYRING, 'set GENTRIX_TEST_KEYRING to an absolute gnome-keyring-daemon executable')
class ProgramPresets(LocalDesk):
    def test_saved_program_requires_a_fresh_launch_review_and_preserves_input(self):
        isolated_keyring(self)
        pane = self.cli('open', '--', '/bin/sh', '-c',
                        r'''IFS= read -r line; printf 'received <%s>\n' "$line"; exec cat''')
        original = self.status(pane)
        layout = json.loads(self.cli('tabs'))['layout']
        launches = self.root / 'launches'
        executable = self.root / 'private reporter'
        executable.write_text('''#!/usr/bin/python3
import json, os, sys
with open(os.path.join(os.environ['HOME'], 'launches'), 'a') as log:
    print(json.dumps([os.getpid(), os.getcwd(), sys.argv[1:]]), file=log)
print('audit-started', flush=True)
input()
''')
        executable.chmod(0o700)
        program = self.root / 'audit $inputs'
        program.symlink_to(executable)
        name = 'Release audit · 東京'
        args = ['two words', '', ' $HOME ', '*', '$(touch injected)', r'a"b\c', '--profile=private-check', '']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', SHELL=str(self.root / 'missing shell'))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())

        def desktop(mode):
            sp.run([self.bin / 'gentrix-qt-test', mode, pane, program, name, json.dumps(args)],
                   cwd=self.root, env=env, timeout=30, check=True)

        desktop('--manage-program-presets')
        self.assertFalse(launches.exists())
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        current, = json.loads(self.cli('list'))
        self.assertEqual((current['target'], current['pid']), (original['target'], original['pid']))
        self.assertEqual(self.cli('capture', pane), 'kept-draft')
        area = self.root / 'state/gentrix-desktop'
        store = area / 'program-presets'
        encrypted = store.read_bytes()
        for file in area.iterdir():
            if file.is_file():
                data = encrypted if file == store else file.read_bytes()
                for private in (b'Release audit', b'private-check', bytes(program), bytes(executable), b'discarded'):
                    self.assertNotIn(private, data, file.name)
        saved = json.loads(self.cli('programs', 'presets'))
        entry, = saved['entries']
        self.assertEqual(entry, dict(id=entry['id'], name=name, icon='test', argumentCount=len(args)))
        detail = json.loads(self.cli('programs', 'preset', saved['revision'], entry['id']))
        self.assertEqual(detail['preset'], dict(name=name, icon='test', program=str(program), args=args))
        self.assertEqual((detail['state'], detail['executable']), ('verified', str(executable)))

        # A fresh client must load the saved entry, not a lingering editor or review.
        desktop('--run-program-preset')
        self.assertEqual(store.read_bytes(), encrypted)
        jobs = json.loads(self.cli('list'))
        self.assertEqual(len(jobs), 2)
        launched, = (job for job in jobs if job['target']['pane'] != pane)
        self.assertEqual([json.loads(line) for line in launches.read_text().splitlines()],
                         [[launched['pid'], str(self.root), args]])
        self.assertEqual(self.cli('capture', launched['target']['pane']), 'audit-started')
        self.assertFalse((self.root / 'injected').exists())
        self.assertEqual(self.cli('capture', pane), 'kept-draft-returned')
        self.cli('send', pane, data=b'\n')
        self.cli('wait-output', pane, '3', '--screen', 'received <kept-draft-returned>')


if __name__ == '__main__':
    unittest.main(verbosity=2)
