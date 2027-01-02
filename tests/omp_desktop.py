"""Installed Qt OMP history across the loss of both private services."""
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import unittest

from archive import KEYRING, isolated_keyring
from omp_history import HistoryDesk
from runtime import stop


@unittest.skipUnless(KEYRING, 'set GENTRIX_TEST_KEYRING to an absolute gnome-keyring-daemon executable')
class OmpDesktop(HistoryDesk):
    def test_device_references_read_one_original_and_unlink_only_missing_neighbor_without_services(self):
        isolated_keyring(self)
        first, sibling = self.scope(), self.scope()
        source = self.scan(self.fixture())['source']
        original = self.path.read_bytes()
        twin = self.sessions / 'same conversation.jsonl'
        twin.write_bytes(original)
        saved = self.apply(*self.review(first, source, 2))
        self.apply(*self.review(sibling, self.scan(twin)['source'], 3, dict(revision=saved['revision'], link=None)))
        twin.unlink()
        stop(self.node)
        stop(self.keeper)
        layouts = self.root / 'state/gentrix/layouts'
        layouts.rename(self.root / 'disconnected-layouts')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--omp-references', first['task'], sibling['task']],
               cwd=self.root, env=env, timeout=30, check=True)
        result = json.loads(self.cli('omp', 'references'))
        self.assertEqual(result['entries'], [dict(scope=first, link=saved['link'])])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(twin.exists())
        self.assertFalse(layouts.exists())
    def test_recovery_reads_the_reviewed_branch_not_newer_work(self):
        isolated_keyring(self)
        other = self.cli('open', '--', '/bin/cat')
        pane = self.cli('open', '--', '/bin/sh', '-c', 'echo started >> launches; exec cat')
        self.cli('send', pane, data=b'unfinished-draft')
        self.cli('wait-output', pane, '3', '--screen', 'unfinished-draft')
        address = json.loads(self.cli('address', pane))
        scope = dict(task=address['task'], target=address['target'])
        session = '16feeeab-a40a-440a-b610-16a8935dcc87'
        path = self.root / 'Release notes.jsonl'

        def line(record):
            return (json.dumps(record) + '\n').encode()

        def message(entry, parent, minute, role, content):
            return line(dict(type='message', id=entry, parentId=parent, timestamp=f'2026-10-21T11:{minute:02}:00.000Z',
                             message=dict(role=role, content=content)))

        header = dict(type='session', version=3, id=session, cwd=str(self.root), timestamp='2026-10-21T11:00:00.000Z')
        history = (line(header) + message('11ab11ab', None, 1, 'user', 'What should we check before release?') +
                   message('22bc22bc', '11ab11ab', 2, 'assistant', [
                       dict(type='thinking', thinking='private-reasoning'),
                       dict(type='text', text='Verify the signing manifest.')]) +
                   message('33cd33cd', '11ab11ab', 3, 'assistant', 'Sibling: publish immediately.'))
        path.write_bytes(history)
        path.chmod(0o600)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())

        def desktop(*selection):
            before = [self.cli(cmd) for cmd in ('saved', 'pending', 'journal')]
            sp.run([self.bin / 'gentrix-qt-test', '--omp-history', scope['task'], *selection],
                   cwd=self.root, env=env, timeout=30, check=True)
            self.assertEqual([self.cli(cmd) for cmd in ('saved', 'pending', 'journal')], before)
            self.assertEqual(path.read_bytes(), history)
            self.assertEqual((self.root / 'launches').read_text(), 'started\n')

        def linked():
            return json.loads(self.cli('omp', 'linked', data=json.dumps(scope).encode()))

        def tasks():
            return {p['target']['pane']: (p['target'], p['pid'], p['grants'], p['exit']) for p in json.loads(self.cli('list'))}

        original = tasks()
        desktop(path, '22bc22bc')
        self.assertEqual(tasks(), original)
        self.assertEqual(self.cli('capture', pane), 'unfinished-draft')
        self.assertEqual(self.cli('capture', other), '')
        saved = linked()
        self.assertEqual(saved['scope'], scope)
        self.assertEqual(saved['link']['head']['leaf'], '22bc22bc')
        source = saved['link']['source']
        self.assertEqual((source['path'], source['session']), (str(path), session))
        self.assertEqual(source['version'], 'sha256:' + hashlib.sha256(history).hexdigest())

        stop(self.node)
        stop(self.keeper)
        # This makes the reviewed leaf an interior node. Neither following the
        # newest tip nor repeating the original scan can recover the saved cut.
        later = message('44de44de', '22bc22bc', 4, 'user', 'Later: replace the manifest.')
        with path.open('ab') as stream:
            stream.write(later)
        history += later
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        desk = json.loads(self.cli('desk'))
        self.assertNotEqual(desk['layout']['instance'], scope['target']['instance'])
        self.assertEqual(desk['interrupted']['layout']['instance'], scope['target']['instance'])
        desktop()  # Fresh client: only the original task ID, no file or leaf.
        partial = b'{"type":"message","id":"55ef55ef","message":{"content":"unconfirmed tail'
        with path.open('ab') as stream:
            stream.write(partial)
        history += partial
        desktop('--incomplete')
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(linked(), saved)


if __name__ == '__main__':
    unittest.main(verbosity=2)
