"""Protected terminal text with a real isolated session bus and login keyring."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import unittest

from runtime import LocalDesk, stop

KEYRING = os.environ.get('GENTRIX_TEST_KEYRING')


class ArchiveDesk(LocalDesk):
    def setUp(self):
        super().setUp()
        self.area = self.root / 'state/gentrix-output'
        self.pane = self.cli('open', '--', '/bin/sh', '-c',
                             'seq 1 18000; echo private-history; seq 1 40; echo private-screen; exec cat')
        self.cli('wait-output', self.pane, '4', '--screen', 'private-screen')
        address = json.loads(self.cli('address', self.pane))
        self.scope = ('task:' + address['task'], '--target', json.dumps(address['target']))

    def archive(self, *cmd, review='', failure=None):
        result = self.cli('archive', *cmd, data=review.encode(), failure=failure)
        if failure:
            reason = 'storage_blocked' if failure == 'StorageBlocked' else failure.lower()
            self.assertEqual(json.loads(result), {'refused': reason})
        return json.loads(result)

    def save(self):
        plan = self.archive('review', *self.scope)
        return self.archive('save', *self.scope, review=plan['review'])['id']


class WithoutService(ArchiveDesk):
    def test_no_implicit_storage_or_plaintext_fallback(self):
        self.assertFalse(self.area.exists())
        plan = self.archive('review', *self.scope)
        self.assertTrue(plan['first'])
        self.assertFalse(list(self.area.iterdir()))
        self.archive('save', *self.scope, review=plan['review'], failure='Offline')
        self.assertEqual(self.archive('list')['entries'], [])
        self.assertFalse(list(self.area.iterdir()))
        self.cli('send', self.pane, data=b'not-stored\n')
        self.cli('wait-output', self.pane, '3', '--screen', 'not-stored')
        self.archive('save', *self.scope, review=plan['review'], failure='Stale')
        self.archive('save', *self.scope, review='a' * 65, failure='Invalid')
        self.archive('review', self.pane, *self.scope[1:], failure='Invalid')
        self.archive('review', 'task:' + 'f' * 32, *self.scope[1:], failure='Stale')
        (self.area / 'vault.stage').write_bytes(b'partial')
        self.archive('list', failure='StorageBlocked')
        self.archive('review', *self.scope, failure='StorageBlocked')
        self.assertEqual((self.area / 'vault.stage').read_bytes(), b'partial')
        self.assertIn('not-stored', self.cli('capture', self.pane))

    def test_alternate_screen_and_oversize_refuse_before_persistence(self):
        for script, failure in [(r'printf "\033[?1049hready"', 'Unsupported'),
                                ("awk 'BEGIN {for(i=0;i<300;i++)printf \"%0500d\\n\",i}'; echo ready", 'Exhausted')]:
            pane = self.cli('open', '--grid', '510x26', '--', '/bin/sh', '-c', script + '; exec cat')
            self.cli('wait-output', pane, '3', '--screen', 'ready')
            address = json.loads(self.cli('address', pane))
            self.archive('review', 'task:' + address['task'], '--target', json.dumps(address['target']), failure=failure)
        self.assertFalse(list(self.area.iterdir()))


@unittest.skipUnless(KEYRING, 'set GENTRIX_TEST_KEYRING to an absolute gnome-keyring-daemon executable')
class Protected(ArchiveDesk):
    def setUp(self):
        super().setUp()
        self.assertTrue(Path(KEYRING).is_absolute())
        env = dict(self.env, XDG_DATA_HOME=str(self.root / 'data'), GSETTINGS_BACKEND='memory')
        if libs := os.environ.get('GENTRIX_TEST_KEYRING_LIBS'):
            env['LD_LIBRARY_PATH'] = libs
        # Never borrow the caller's session, keyring or autolaunch address.
        bus = sp.Popen(['dbus-daemon', '--session', '--nofork', '--print-address=1',
                        '--address=unix:path=' + str(self.root / 'bus')], env=env, cwd=self.root,
                       stdin=sp.DEVNULL, stdout=sp.PIPE)
        self.addCleanup(stop, bus)
        address = bus.stdout.readline().decode().strip()
        self.assertTrue(address.startswith('unix:path=' + str(self.root / 'bus')))
        env['DBUS_SESSION_BUS_ADDRESS'] = self.env['DBUS_SESSION_BUS_ADDRESS'] = address
        for mode in ('--unlock', '--start'):
            sp.run([KEYRING, mode, '--components=secrets'], input=os.urandom(16).hex().encode() if mode == '--unlock' else b'',
                   env=env, cwd=self.root, timeout=5, stdout=sp.DEVNULL, check=True)
        sp.run(['gdbus', 'wait', '--session', '--timeout', '4', 'org.freedesktop.secrets'],
               env=env, cwd=self.root, timeout=5, check=True)

    def files(self):
        return {path.name: path.read_bytes() for path in self.area.iterdir()}

    def test_cold_exact_cut_no_plaintext_and_offline_discard(self):
        before = self.status(self.pane)
        plan = self.archive('review', *self.scope)
        text = plan['text']
        self.assertEqual(text['cut']['target'], before['target'])
        self.assertTrue(text['cut']['historyGap'])
        self.assertGreater(text['cut']['omittedRows'], 0)
        rows = [r['text'] for r in text['history']]
        self.assertEqual(len(rows), 256)
        self.assertIn('private-history', rows)
        self.assertIn('private-screen', text['screen'])
        self.assertNotIn('private-screen', rows)
        self.assertEqual(self.files(), {})
        def dispatch(_):
            return sp.run([self.bin / 'gentrix', 'archive', 'save', *self.scope], input=plan['review'].encode(),
                          env=self.env, cwd=self.root, capture_output=True, timeout=12)
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(dispatch, range(2)))
        success, stale = sorted(replies, key=lambda r: r.returncode)
        self.assertEqual(success.returncode, 0, success.stderr)
        self.assertNotEqual(stale.returncode, 0)
        self.assertEqual(json.loads(stale.stdout), {'refused': 'stale'})
        receipt = json.loads(success.stdout)
        self.assertEqual(self.status(self.pane)['pid'], before['pid'])
        self.assertNotIn('private-', self.cli('health', '--redacted'))
        self.assertNotIn('private-', self.cli('archive', 'list'))
        for path in self.area.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            for secret in (b'private-', self.scope[0][5:].encode(), self.pane.encode()):
                self.assertNotIn(secret, path.read_bytes())
        self.cli('send', self.pane, data=b'after-review\n')
        self.cli('wait-output', self.pane, '3', '--screen', 'after-review')
        stop(self.node)
        stop(self.keeper)
        item = receipt['id']
        self.assertEqual(self.archive('read', item), dict(receipt, text=text))
        review = self.archive('discard-review', item)
        self.assertEqual(review['cut'], text['cut'])
        self.assertNotIn('text', review)
        self.archive('discard', item, review=plan['review'], failure='Stale')
        self.assertEqual(self.archive('discard', item, review=review['review']), {'discarded': item})
        self.archive('read', item, failure='Missing')
        self.assertEqual(self.archive('list')['entries'], [])
        self.assertIsNotNone(self.node.poll())
        self.assertIsNotNone(self.keeper.poll())

    def test_bad_or_missing_slot_preserves_siblings_and_blocks_mutation(self):
        first, second = self.save(), self.save()
        good = self.files()
        self.assertNotEqual(good['text-1'], good['text-2'])
        path = self.area / 'text-1'
        envelope = json.loads(good['text-1'][32:])
        cipher = envelope['ciphertext']
        envelope['ciphertext'] = ('A' if cipher[0] != 'A' else 'B') + cipher[1:]
        body = json.dumps(envelope).encode()
        for data in (None, b'torn', good['text-2'], hashlib.sha256(body).digest() + body):
            if data is None:
                path.unlink()
            else:
                path.write_bytes(data)
                path.chmod(0o600)
            snapshot = self.files()
            report = self.archive('list')
            self.assertEqual(report['unavailable'], 1)
            self.assertEqual([e['id'] for e in report['entries']], [second])
            self.archive('read', first, failure='StorageBlocked')
            self.assertIn('private-screen', self.archive('read', second)['text']['screen'])
            self.archive('discard-review', second, failure='StorageBlocked')
            self.archive('review', *self.scope, failure='StorageBlocked')
            self.assertEqual(self.files(), snapshot)
        path.write_bytes(good['text-1'])
        header = self.area / 'vault'
        header.unlink()
        self.archive('list', failure='StorageBlocked')
        header.write_bytes(good['vault'])
        header.chmod(0o600)
        (self.area / 'text-3.stage').write_bytes(b'incomplete staging file')
        self.assertEqual(self.archive('read', first)['id'], first)
        third = self.save()
        self.assertEqual(self.archive('read', third)['id'], third)
        self.assertFalse((self.area / 'text-3.stage').exists())

    def test_full_archive_never_evicts_or_reuses_a_review(self):
        first = self.save()
        old = self.archive('discard-review', first)
        ids = [first] + [self.save() for _ in range(7)]
        self.assertEqual([e['id'] for e in self.archive('list')['entries']], ids)
        prior = self.files()
        self.archive('review', *self.scope, failure='Exhausted')
        self.archive('discard', first, review=old['review'], failure='Stale')
        self.assertEqual(self.files(), prior)
        self.archive('discard', first, review=self.archive('discard-review', first)['review'])
        replacement = self.save()
        self.assertNotIn(replacement, ids)
        self.archive('read', first, failure='Missing')
        self.assertEqual([e['id'] for e in self.archive('list')['entries']], [replacement] + ids[1:])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ARCHIVE_QT'), 'requires the Qt workbench')
    def test_return_uses_only_the_explicitly_opened_original_frame(self):
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        self.save()
        self.cli('park', json.loads(self.cli('address', self.pane))['tab'], '1', 'unlimited')
        for mode in ('archived', 'omitted'):
            with self.subTest(mode=mode):
                for file in ('advance', 'saved-later'):
                    (self.root / file).unlink(missing_ok=True)
                pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, time
rows = ['before %d' % i for i in range(315)] + ['q'*78+'界EdgeMatch'] + ['visible %d' % i for i in range(23)]
os.write(1, '\n'.join(rows).encode())
while not os.path.exists('advance'):
    time.sleep(.01)
os.write(1, b'\r\nnew-cut')
''')
                self.cli('wait-output', pane, '3', '--screen', 'visible 22')
                dest = self.cli('open', '--', '/bin/cat')
                location = json.loads(self.cli('address', pane))
                self.scope = ('task:' + location['task'], '--target', json.dumps(location['target']))
                original = self.save()
                before = [self.status(p)['grants'] for p in (pane, dest)]
                proc = sp.Popen([self.bin / 'gentrix-qt-test', '--held-return', mode, pane, dest, location['tab']],
                                cwd=self.root, env=env)
                self.addCleanup(stop, proc)
                self.cli('wait-output', pane, '6', '--screen', 'new-cut')
                self.cli('wait', pane, '3')
                later = self.save()
                self.assertNotEqual(self.archive('read', original)['text']['cut']['frame'],
                                    self.archive('read', later)['text']['cut']['frame'])
                (self.root / 'saved-later').touch()
                self.assertEqual(proc.wait(timeout=20), 0)
                self.assertEqual([self.status(p)['grants'] for p in (pane, dest)], before)
                self.cli('park', json.loads(self.cli('address', dest))['tab'], '1', 'unlimited')

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ARCHIVE_QT'), 'requires the Qt workbench')
    def test_cold_rectangle_finds_the_row_without_guessing_terminal_cells(self):
        cut = self.archive('read', self.save())['text']
        row = cut['screen'].split('\n').index('private-screen')
        point = dict(frame=cut['cut']['frame'], start=[7, row], end=[0, row], top=0, left=0, rectangle=True)
        self.cli('recovery-focus', 'save', 'none', *self.scope, '--position', json.dumps(point))
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        original = self.files()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--saved-output', 'rectangle', self.pane, self.scope[0][5:]],
               cwd=self.root, env=env, timeout=20, check=True)
        self.assertEqual(self.files(), original)
        self.assertEqual(json.loads(self.cli('list')), [])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ARCHIVE_QT'), 'requires the Qt workbench')
    def test_keyboard_review_cold_observer_and_permanent_discard(self):
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        task = self.scope[0][5:]
        def desk(mode):
            sp.run([self.bin / 'gentrix-qt-test', '--saved-output', mode, self.pane, task],
                   cwd=self.root, env=env, timeout=28, check=True)
        desk('save')
        first, = self.archive('list')['entries']
        self.assertEqual(first['cut']['task'], task)
        cut = self.archive('read', first['id'])['text']
        row = cut['screen'].split('\n').index('private-screen')
        point = dict(frame=cut['cut']['frame'], start=[0, row], end=[14, row], top=0, left=0)
        self.cli('recovery-focus', 'save', 'none', *self.scope, '--position', json.dumps(point))
        other = self.cli('open', '--', '/bin/sh', '-c', 'echo other-task-private; exec cat')
        self.cli('wait-output', other, '3', '--screen', 'other-task-private')
        address = json.loads(self.cli('address', other))
        self.scope = ('task:' + address['task'], '--target', json.dumps(address['target']))
        second = self.save()
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        original = self.files()
        desk('observer')
        desk('position')
        self.assertEqual(self.files(), original)
        desk('discard')
        self.assertEqual([entry['id'] for entry in self.archive('list')['entries']], [second])
        self.assertIn('other-task-private', self.archive('read', second)['text']['screen'])
        self.archive('read', first['id'], failure='Missing')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_removed_or_replaced_device_key_preserves_all_slots(self):
        item = self.save()
        prior = self.files()
        # Only the public reference for our disposable collection. Never
        # export the generated secret, even in a failed test assertion.
        reference = json.loads(prior['vault'][32:])['vault']
        attributes = ['gentrix.output.v1', reference]
        sp.run(['secret-tool', 'clear', *attributes], cwd=self.root, env=self.env, timeout=5, check=True)
        self.archive('read', item, failure='Denied')
        self.archive('review', *self.scope, failure='Denied')
        sp.run(['secret-tool', 'store', '--label=Unrelated test key', *attributes], input=b'A' * 43 + b'=',
               cwd=self.root, env=self.env, timeout=5, check=True)
        self.archive('list', failure='StorageBlocked')
        self.archive('read', item, failure='StorageBlocked')
        self.archive('review', *self.scope, failure='StorageBlocked')
        self.assertEqual(self.files(), prior)

    def test_unavailable_or_locked_collection_never_resets_saved_output(self):
        item = self.save()
        prior = self.files()
        bus = self.env.pop('DBUS_SESSION_BUS_ADDRESS')
        self.archive('read', item, failure='Offline')
        self.archive('list', failure='Offline')
        self.env['DBUS_SESSION_BUS_ADDRESS'] = bus
        self.assertEqual(self.archive('read', item)['id'], item)
        sp.run(['secret-tool', 'lock'], cwd=self.root, env=self.env, timeout=5, check=True)
        self.archive('list', failure='Denied')
        self.archive('review', *self.scope, failure='Denied')
        self.assertEqual(self.files(), prior)
        self.assertIn('private-screen', self.cli('capture', self.pane))


if __name__ == '__main__':
    unittest.main(verbosity=2)
