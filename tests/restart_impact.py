"""Native restart-impact review against disposable private services and PTYs."""
import json
import os
from pathlib import Path
import subprocess as sp
import unittest

from runtime import LocalDesk, stop, until


class RestartImpact(LocalDesk):
    def review(self, *panes):
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        args = [self.bin / 'gentrix-qt-test', '--restart-impact', *(self.cli('address', p) for p in panes)]
        ui = sp.Popen(args, cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(stop, ui)
        return ui

    def test_review_tracks_parked_exit_without_touching_other_work(self):
        home = self.cli('open', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'impact-secret-space')
        worker = self.cli('open', '--space', space, '--purpose', 'impact-secret-label', '--', '/bin/cat')
        gate = self.root / 'release'
        os.mkfifo(gate, 0o600)
        self.addCleanup(os.close, os.open(gate, os.O_RDWR | os.O_NONBLOCK))
        parked = self.cli('open', '--space', space, '--purpose', 'impact-secret-label', '--', '/bin/sh', '-c',
                          'echo impact-secret-output; read reply < release; exit 23', 'impact-secret-argument')
        self.cli('wait-output', parked, '3', '--screen', 'impact-secret-output')
        location = json.loads(self.cli('address', parked))
        self.cli('park', location['tab'], location['tabRevision'], 'unlimited')
        layout = json.loads(self.cli('tabs'))['layout']
        original = {p: self.status(p) for p in (home, worker, parked)}
        ui = self.review(home, worker, parked)
        output, _ = ui.communicate(timeout=25)
        self.assertEqual(ui.returncode, 0, output)
        self.assertEqual((self.root / 'impact-proof').read_text(), 'impact-secret-draft-kept\n')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(self.status(home)['grants']['writer']['generation'], '1')
        for pane, before in original.items():
            after = self.status(pane)
            self.assertEqual(after['target'], before['target'])
            if pane != home:
                self.assertEqual(after['grants'], before['grants'])
            if pane != parked:
                self.assertEqual(after['pid'], before['pid'])
                self.assertIsNone(after['exit'])
        self.assertEqual(self.cli('capture', worker), '')

    def test_refresh_drops_evidence_instead_of_following_a_replacement_keeper(self):
        home = self.cli('open', '--', '/bin/sh', '-i')
        ui = self.review(home)
        until(ui.stdout.fileno(), b'impact-ready')
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        new = self.cli('open', '--', '/bin/cat')
        before = self.status(new)
        (self.root / 'replacement').touch()
        output, _ = ui.communicate(timeout=15)
        self.assertEqual(ui.returncode, 0, output)
        self.assertEqual(self.status(new)['grants'], before['grants'])
        self.assertIsNone(self.status(new)['exit'])


if __name__ == '__main__':
    unittest.main()
