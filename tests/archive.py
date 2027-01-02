"""Protected terminal text and saved programs with a real isolated session bus and login keyring."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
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
        self.presets = self.root / 'state/gentrix-desktop/program-presets'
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

    def save(self, *options):
        plan = self.archive('review', *self.scope, *options)
        return self.archive('save', *self.scope, *options, review=plan['review'])['id']

    def programs(self, *cmd, preset=None, failure=None):
        data = b'' if preset is None else json.dumps(preset, ensure_ascii=False).encode()
        result = json.loads(self.cli('programs', *cmd, data=data, failure=failure))
        if failure:
            reason = 'storage_blocked' if failure == 'StorageBlocked' else failure.lower()
            self.assertEqual(result, {'refused': reason})
        return result

    def preset_fixture(self):
        script = self.root / 'private executable'
        script.write_text(f'#!/bin/sh\ntouch "{self.root}/launched"\n')
        script.chmod(0o700)
        alias = self.root / 'private program link'
        alias.symlink_to(script)
        return dict(name='Private Builder λ', icon='build', program=str(alias),
                    args=['', 'private-argument λ', ' "$HOME" ', '*', '--review'])


class WithoutService(ArchiveDesk):
    def test_presets_require_keyring_without_plaintext_fallback(self):
        preset = self.preset_fixture()
        stop(self.node)
        stop(self.keeper)
        empty = dict(revision=None, entries=[])
        self.assertEqual(self.programs('presets'), empty)
        plan = self.programs('preset-review', 'none', preset=preset)
        self.assertEqual(plan, dict(revision=None, id=None, preset=preset, format='script',
                                    executable=str(Path(preset['program']).resolve()),
                                    interpreters=[dict(program='/bin/sh', executable=str(Path('/bin/sh').resolve()), argument=None)],
                                    version=plan['version'], review=plan['review']))
        self.assertRegex(plan['version'], r'^sha256:[0-9a-f]{64}$')
        self.assertRegex(plan['review'], r'^sha256:[0-9a-f]{64}$')
        self.programs('preset-save', 'none', plan['review'], preset=preset, failure='Offline')
        self.assertEqual(self.programs('presets'), empty)
        self.assertFalse(self.presets.exists())
        self.assertFalse((self.root / 'launched').exists())
        for path in self.presets.parent.glob('*'):
            if path.is_file():
                self.assertNotIn(b'private-argument', path.read_bytes())

    def test_preset_review_bounds_and_folder_exclusion(self):
        preset = self.preset_fixture()
        limit = dict(preset, name='λ' * 48, args=[''] * 256)
        self.assertEqual(self.programs('preset-review', 'none', preset=limit)['preset'], limit)
        for change in [dict(name=''), dict(name='  '), dict(name='λ' * 48 + 'z'), dict(icon='custom'),
                       dict(program='sh'), dict(args=[''] * 257), dict(args=['hidden\nline']),
                       dict(cwd=str(self.root)), dict(expectedVersion='sha256:' + '0' * 64)]:
            with self.subTest(change=change):
                self.programs('preset-review', 'none', preset=dict(preset, **change), failure='Invalid')
        self.programs('preset-review', 'none', preset=dict(preset, args=['a' * 32768]), failure='Exhausted')
        self.assertFalse(self.presets.exists())

    def test_no_implicit_storage_or_plaintext_fallback(self):
        self.assertFalse(self.area.exists())
        self.assertEqual(self.archive('status'), {'state': 'absent'})
        self.assertFalse(self.area.exists())
        self.archive('status', *self.scope, failure='Invalid')
        plan = self.archive('review', *self.scope)
        self.assertTrue(plan['first'])
        self.assertEqual(self.archive('status'), {'state': 'empty'})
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
        self.assertEqual(self.archive('status'), {'state': 'missing_header'})
        self.archive('list', failure='StorageBlocked')
        self.archive('review', *self.scope, failure='StorageBlocked')
        self.assertEqual((self.area / 'vault.stage').read_bytes(), b'partial')
        self.assertIn('not-stored', self.cli('capture', self.pane))

    def test_cell_maps_count_toward_the_encoded_limit_and_require_their_own_review(self):
        plain = self.archive('review', *self.scope)
        mapped = self.archive('review', *self.scope, '--cells')
        self.assertNotIn('cells', plain['text'])
        self.assertNotIn('spans', plain['text']['history'][0])
        self.assertNotEqual(plain['review'], mapped['review'])
        self.assertEqual(self.archive('review', *self.scope, '--cells', '--explain'), mapped)
        self.assertEqual(self.archive('review', *self.scope, '--explain'), plain)
        self.archive('save', *self.scope, '--explain', review=plain['review'], failure='Invalid')
        self.archive('review', *self.scope, '--explain', '--cells', failure='Invalid')
        self.archive('save', *self.scope, review=mapped['review'], failure='Stale')
        self.archive('save', *self.scope, '--cells', review=plain['review'], failure='Stale')
        self.archive('review', *self.scope, '--cells', '--cells', failure='Invalid')
        self.archive('review', *self.scope, '--cell', failure='Invalid')
        pane = self.cli('open', '--grid', '420x80', '--', '/usr/bin/python3', '-c',
                        r'''print(('界' * 200 + '\n') * 76 + 'ready')''')
        self.cli('wait', pane, '3')
        address = json.loads(self.cli('address', pane))
        scope = 'task:' + address['task'], '--target', json.dumps(address['target'])
        self.assertIn('ready', self.archive('review', *scope)['text']['screen'])
        self.archive('review', *scope, '--cells', failure='Exhausted')
        self.assertEqual(self.archive('review', *scope, '--cells', '--explain'), {'limit': 'cells'})
        self.archive('save', *scope, '--cells', review=self.archive('review', *scope)['review'], failure='Exhausted')
        self.assertFalse(list(self.area.iterdir()))

    def test_alternate_screen_and_oversize_refuse_before_persistence(self):
        for script, failure in [(r'printf "\033[?1049hready"', 'Unsupported'),
                                ("awk 'BEGIN {for(i=0;i<300;i++)printf \"%0500d\\n\",i}'; echo ready", 'Exhausted')]:
            pane = self.cli('open', '--grid', '510x26', '--', '/bin/sh', '-c', script + '; exec cat')
            self.cli('wait-output', pane, '3', '--screen', 'ready')
            address = json.loads(self.cli('address', pane))
            self.archive('review', 'task:' + address['task'], '--target', json.dumps(address['target']), failure=failure)
            scope = 'task:' + address['task'], '--target', json.dumps(address['target'])
            if failure == 'Unsupported':
                self.archive('review', *scope, '--cells', '--explain', failure=failure)
            else:
                for options in ([], ['--cells']):
                    self.assertEqual(self.archive('review', *scope, *options, '--explain'), {'limit': 'capture'})
        self.assertFalse(list(self.area.iterdir()))


def isolated_keyring(desk):
    desk.assertTrue(Path(KEYRING).is_absolute())
    env = dict(desk.env, XDG_DATA_HOME=str(desk.root / 'data'), GSETTINGS_BACKEND='memory')
    env.pop('DBUS_SESSION_BUS_ADDRESS', None)
    if libs := os.environ.get('GENTRIX_TEST_KEYRING_LIBS'):
        env['LD_LIBRARY_PATH'] = libs
    # Never borrow the caller's session, keyring or autolaunch address.
    bus = sp.Popen(['dbus-daemon', '--session', '--nofork', '--print-address=1',
                    '--address=unix:path=' + str(desk.root / 'bus')], env=env, cwd=desk.root,
                   stdin=sp.DEVNULL, stdout=sp.PIPE)
    desk.addCleanup(stop, bus)
    address = bus.stdout.readline().decode().strip()
    desk.assertTrue(address.startswith('unix:path=' + str(desk.root / 'bus')))
    env['DBUS_SESSION_BUS_ADDRESS'] = desk.env['DBUS_SESSION_BUS_ADDRESS'] = address
    for mode in ('--unlock', '--start'):
        sp.run([KEYRING, mode, '--components=secrets'], input=os.urandom(16).hex().encode() if mode == '--unlock' else b'',
               env=env, cwd=desk.root, timeout=5, stdout=sp.DEVNULL, check=True)
    sp.run(['gdbus', 'wait', '--session', '--timeout', '4', 'org.freedesktop.secrets'],
           env=env, cwd=desk.root, timeout=5, check=True)


@unittest.skipUnless(KEYRING, 'set GENTRIX_TEST_KEYRING to an absolute gnome-keyring-daemon executable')
class Protected(ArchiveDesk):
    def setUp(self):
        super().setUp()
        isolated_keyring(self)

    def files(self):
        return {path.name: path.read_bytes() for path in self.area.iterdir()}

    def create_preset(self, preset, revision='none'):
        plan = self.programs('preset-review', revision, preset=preset)
        result = self.programs('preset-save', revision, plan['review'], preset=preset)
        self.assertRegex(result['revision'], r'^[0-9a-f]{32}$')
        self.assertNotEqual(result['revision'], revision)
        self.assertRegex(result['id'], r'^[0-9a-f]{32}$')
        return result['revision'], result['id']

    def test_presets_two_editors_publish_only_one_review_and_never_reset_locked_data(self):
        preset = self.preset_fixture()
        rev, item = self.create_preset(preset)
        changes = [dict(preset, args=[arg]) for arg in ('first editor', 'other editor')]
        reviews = [self.programs('preset-review', rev, item, preset=edit)['review'] for edit in changes]
        def save(i):
            return sp.run([self.bin / 'gentrix', 'programs', 'preset-save', rev, reviews[i], item],
                          cwd=self.root, env=self.env, input=json.dumps(changes[i]).encode(),
                          capture_output=True, timeout=8)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, range(2)))
        winner, = [i for i, r in enumerate(results) if r.returncode == 0]
        self.assertIn(json.loads(results[1 - winner].stdout)['refused'], ('busy', 'stale'))
        current = json.loads(results[winner].stdout)['revision']
        self.assertEqual(self.programs('preset', current, item)['preset'], changes[winner])
        before = self.presets.read_bytes()
        sp.run(['secret-tool', 'lock'], cwd=self.root, env=self.env, timeout=5, check=True)
        self.programs('presets', failure='Denied')
        self.programs('preset-review', current, item, preset=preset, failure='Denied')
        self.programs('preset-remove-review', current, item, failure='Denied')
        self.assertEqual(self.presets.read_bytes(), before)
        records = json.loads(self.cli('footprint', '--device'))['desktop']['records']
        record, = (r for r in records if r['name'] == 'program-presets')
        self.assertEqual(record['logicalBytes'], str(len(before)))
        self.assertFalse(record['overLimit'])

    def test_presets_offline_aliases_and_stale_writes(self):
        preset = self.preset_fixture()
        stop(self.node)
        stop(self.keeper)
        first = self.programs('preset-review', 'none', preset=preset)
        self.programs('preset-save', 'none', first['review'], preset=dict(preset, args=[]), failure='Stale')
        rev, item = self.create_preset(preset)
        self.assertEqual(self.programs('presets'), dict(revision=rev, entries=[
            dict(id=item, name=preset['name'], icon='build', argumentCount=len(preset['args']))]))
        self.assertEqual(self.programs('preset', rev, item), dict(revision=rev, id=item, preset=preset,
                         state='verified', executable=first['executable'], format='script', version=first['version'],
                         interpreters=first['interpreters']))
        self.programs('preset-review', rev, preset=dict(preset, name=preset['name'].upper()), failure='Conflict')
        edit = dict(preset, args=['replacement'])
        change = self.programs('preset-review', rev, item, preset=edit)
        removal = self.programs('preset-remove-review', rev, item)
        self.assertEqual(removal['preset'], preset)
        alias = dict(preset, name='Separate test', icon='test', args=['second'])
        current, sibling = self.create_preset(alias, rev)
        self.assertNotEqual(item, sibling)
        prior = self.presets.read_bytes()
        self.programs('preset', rev, item, failure='Stale')
        self.programs('preset-save', rev, change['review'], item, preset=edit, failure='Stale')
        self.programs('preset-remove', rev, item, removal['review'], failure='Stale')
        self.programs('preset-save', current, change['review'], item, preset=edit, failure='Stale')
        self.programs('preset-remove', current, item, removal['review'], failure='Stale')
        remove = self.programs('preset-remove-review', current, item)
        self.programs('preset-remove', current, sibling, remove['review'], failure='Stale')
        self.assertEqual(self.presets.read_bytes(), prior)
        receipt = self.programs('preset-remove', current, item, remove['review'])
        self.assertEqual(receipt['removed'], item)
        self.assertNotEqual(receipt['revision'], current)
        self.assertEqual(self.programs('preset', receipt['revision'], sibling)['preset'], alias)
        self.assertEqual(self.programs('presets')['entries'], [
            dict(id=sibling, name=alias['name'], icon='test', argumentCount=1)])
        self.assertFalse((self.root / 'launched').exists())

    def test_preset_interpreter_replacement_requires_a_fresh_review_of_the_same_script(self):
        preset = self.preset_fixture()
        shell = self.root / 'interpreter'
        shell.symlink_to('/bin/sh')
        script = Path(preset['program']).resolve()
        script.write_text(f'#!{shell} -e\ntouch "{self.root}/launched"\n')
        review = self.programs('preset-review', 'none', preset=preset)
        self.assertEqual(review['interpreters'], [dict(program=str(shell), executable=str(shell.resolve()), argument='-e')])
        rev, key = self.create_preset(preset)
        old = self.programs('preset', rev, key)
        self.assertEqual(old['interpreters'], review['interpreters'])
        edit = self.programs('preset-review', rev, key, preset=preset)
        contents = self.presets.read_bytes()
        shell.unlink()
        self.assertEqual(self.programs('preset', rev, key)['state'], 'missing')
        shell.symlink_to('/bin/true')
        changed = self.programs('preset', rev, key)
        self.assertEqual(changed['state'], 'changed')
        self.assertNotIn('interpreters', changed)
        self.programs('preset-save', rev, edit['review'], key, preset=preset, failure='Stale')
        self.assertEqual(self.presets.read_bytes(), contents)
        replacement = self.programs('preset-review', rev, key, preset=preset)
        self.assertEqual(replacement['interpreters'][0]['executable'], str(shell.resolve()))
        self.assertNotEqual(replacement['version'], old['version'])
        self.assertFalse((self.root / 'launched').exists())

    def test_preset_replacement_requires_reviewed_repair_and_fresh_draft(self):
        preset = self.preset_fixture()
        space = self.cli('space-new', 'Programs')
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        preview = ('program-review', space, layout['revision'], '--stdin', '--instance', owner['boot'], owner['keeper'])
        rev, item = self.create_preset(preset)
        original = self.programs('preset', rev, item)
        change = self.programs('preset-review', rev, item, preset=preset)
        source = dict(program=preset['program'], args=preset['args'], cwd=str(self.root),
                      expectedVersion=original['version'])
        draft = json.dumps(source).encode()
        self.assertEqual(json.loads(self.cli(*preview, data=draft))['source'], source)
        path = Path(original['executable'])
        old = path.rename(self.root / 'old executable')
        self.assertEqual(self.programs('preset', rev, item)['state'], 'missing')
        path.write_bytes(old.read_bytes())
        path.chmod(0o700)
        changed = dict(original, state='changed')
        del changed['interpreters']
        self.assertEqual(self.programs('preset', rev, item), changed)
        self.programs('preset-save', rev, change['review'], item, preset=preset, failure='Stale')
        replacement = self.programs('preset-review', rev, item, preset=preset)
        self.assertNotEqual(replacement['version'], original['version'])
        result = self.programs('preset-save', rev, replacement['review'], item, preset=preset)
        self.assertEqual(result['id'], item)
        current = result['revision']
        self.assertNotEqual(current, rev)
        self.assertEqual(self.programs('preset', current, item),
                         dict(original, revision=current, version=replacement['version']))
        self.assertEqual(json.loads(self.cli(*preview, data=draft, failure='Stale')), {'refused': 'stale'})
        source['expectedVersion'] = replacement['version']
        self.assertEqual(json.loads(self.cli(*preview, data=json.dumps(source).encode()))['source'], source)
        path.unlink()
        removal = self.programs('preset-remove-review', current, item)
        receipt = self.programs('preset-remove', current, item, removal['review'])
        self.assertEqual(self.programs('presets'), dict(revision=receipt['revision'], entries=[]))
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertFalse((self.root / 'launched').exists())

    def test_preset_limit_never_evicts_an_alias(self):
        preset = self.preset_fixture()
        rev, ids = 'none', set()
        for index in range(32):
            rev, item = self.create_preset(dict(preset, name=f'Alias {index}'), rev)
            ids.add(item)
        prior = self.presets.read_bytes()
        self.programs('preset-review', rev, preset=preset, failure='Exhausted')
        self.assertEqual(self.presets.read_bytes(), prior)
        self.assertEqual(len(ids), 32)
        self.assertEqual({entry['id'] for entry in self.programs('presets')['entries']}, ids)

    def test_preset_ciphertext_and_keys_are_independent_of_saved_text(self):
        text = self.save()
        saved = self.files()
        preset = self.preset_fixture()
        rev, item = self.create_preset(preset)
        remove = self.programs('preset-remove-review', rev, item)
        prior = self.presets.read_bytes()
        self.assertEqual(self.presets.stat().st_mode & 0o777, 0o600)
        self.assertEqual(prior[:32], hashlib.sha256(prior[32:]).digest())
        envelope = json.loads(prior[32:])
        reference = envelope['vault']
        self.assertNotEqual(reference, json.loads(saved['vault'][32:])['vault'])
        for path in self.presets.parent.iterdir():
            if path.is_file():
                data = path.read_bytes()
                for secret in (b'Private Builder', b'private-argument', b'private program link', b'private executable'):
                    self.assertNotIn(secret, data)
        cipher = envelope['ciphertext']
        envelope['ciphertext'] = ('A' if cipher[0] != 'A' else 'B') + cipher[1:]
        body = json.dumps(envelope).encode()
        for damage in (b'torn', hashlib.sha256(body).digest() + body):
            self.presets.write_bytes(damage)
            self.programs('presets', failure='StorageBlocked')
            self.programs('preset-remove', rev, item, remove['review'], failure='StorageBlocked')
            self.assertEqual(self.presets.read_bytes(), damage)
        self.presets.write_bytes(prior)
        bus = self.env.pop('DBUS_SESSION_BUS_ADDRESS')
        self.programs('presets', failure='Offline')
        self.env['DBUS_SESSION_BUS_ADDRESS'] = bus
        self.assertEqual(self.programs('preset', rev, item)['preset'], preset)
        attributes = ['gentrix.programs.v1', reference]
        sp.run(['secret-tool', 'clear', *attributes], cwd=self.root, env=self.env, timeout=5, check=True)
        self.programs('presets', failure='Denied')
        self.programs('preset-remove', rev, item, remove['review'], failure='Denied')
        self.assertEqual(self.presets.read_bytes(), prior)
        sp.run(['secret-tool', 'store', '--label=Unrelated test key', *attributes], input=b'A' * 43 + b'=',
               cwd=self.root, env=self.env, timeout=5, check=True)
        self.programs('presets', failure='StorageBlocked')
        self.programs('preset-remove', rev, item, remove['review'], failure='StorageBlocked')
        self.assertEqual(self.presets.read_bytes(), prior)
        self.assertEqual(self.files(), saved)
        self.assertIn('private-screen', self.archive('read', text)['text']['screen'])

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

    def test_offline_status_distinguishes_slot_failures_without_disclosing_saved_text(self):
        self.save()
        self.save()
        stop(self.node)
        stop(self.keeper)
        slots = {f'text-{n}': 'saved' if n <= 2 else 'empty' for n in range(1, 9)}
        self.assertEqual(self.archive('status'), {'state': 'checked', 'slots': slots})
        fd = os.open(self.area, os.O_DIRECTORY | os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.assertEqual(self.archive('status'), {'state': 'busy'})
        finally:
            os.close(fd)
        (self.area / 'text-2').unlink()
        (self.area / 'text-3').write_bytes(b'torn')
        (self.area / 'text-4').write_bytes((self.area / 'text-1').read_bytes())
        (self.area / 'text-5').chmod(0o640)
        slots.update({'text-2': 'missing', 'text-3': 'unreadable', 'text-4': 'unverified', 'text-5': 'unreadable'})
        before = self.files()
        self.assertEqual(self.archive('status'), {'state': 'partial', 'slots': slots})
        self.assertEqual(self.files(), before)
        (self.area / 'vault').write_bytes(b'torn')
        self.assertEqual(self.archive('status'), {'state': 'unreadable_header'})
        (self.area / 'vault').unlink()
        self.assertEqual(self.archive('status'), {'state': 'missing_header'})
        self.area.chmod(0o750)
        self.assertEqual(self.archive('status'), {'state': 'unavailable'})
        self.area.rename(self.root / 'preserved')
        self.area.symlink_to(self.root / 'preserved')
        self.assertEqual(self.archive('status'), {'state': 'unavailable'})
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
        self.assertEqual(self.archive('review', *self.scope, '--cells', '--explain'), {'limit': 'collection'})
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
                original = self.save('--cells')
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
        self.check_unmapped_rectangle(self.save(), 7)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ARCHIVE_QT'), 'requires the Qt workbench')
    def test_cold_rectangle_outside_the_saved_grid_does_not_clip_to_the_last_cell(self):
        self.check_unmapped_rectangle(self.save('--cells'), 80)

    def check_unmapped_rectangle(self, item, column):
        cut = self.archive('read', item)['text']
        row = cut['screen'].split('\n').index('private-screen')
        point = dict(frame=cut['cut']['frame'], start=[column, row], end=[0, row], top=0, left=0, rectangle=True)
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
    def test_cold_rectangle_uses_exact_cells_across_history_and_screen_in_collection_and_copy(self):
        # The format mark expands in the reader, before the selected RT.
        lines = ['ab界Z', 'a界!Z', 'abe\u0301xZ', 'a\U0001f600QZ', 'a', 'a\u00adRTZ', 'private-screen']
        pane = self.cli('open', '--grid', '16x4', '--', '/bin/sh', '-c', 'printf "%s" "$1"; exec cat', 'sh', '\n'.join(lines))
        self.cli('wait-output', pane, '3', '--screen', 'private-screen')
        address = json.loads(self.cli('address', pane))
        self.scope = 'task:' + address['task'], '--target', json.dumps(address['target'])
        before = self.status(pane)
        item = self.save('--cells')
        text = self.archive('read', item)['text']
        self.assertEqual(text['cells'], dict(columns=16, screen=[[[1, 2, 2]], [], [], []]))
        self.assertEqual([row['spans'] for row in text['history']], [[[2, 2, 1]], [[1, 2, 1]], [[2, 1, 2]]])
        self.assertNotIn('spans', self.cli('archive', 'list'))
        self.assertNotIn('cells', self.cli('archive', 'list'))
        point = dict(frame=text['cut']['frame'], start=[3, 2], end=[2, -3], top=-3, left=0, rectangle=True)
        self.cli('recovery-focus', 'save', 'none', *self.scope, '--position', json.dumps(point))
        self.assertEqual(self.status(pane), before)
        path = self.export(item, self.root)
        self.assertNotIn(b'private-screen', path.read_bytes())
        self.cli('resize', pane, '17', '4')
        later = self.save('--cells')
        directory = self.root / 'later'
        directory.mkdir(mode=0o700)
        self.export(later, directory)
        self.archive('discard', later, review=self.archive('discard-review', later)['review'])
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        original = self.files()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--saved-output', 'rectangle-grid', pane, address['task']],
               cwd=self.root, env=env, timeout=20, check=True)
        self.assertEqual(self.files(), original)
        self.assertEqual(json.loads(self.cli('list')), [])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ARCHIVE_QT'), 'requires the Qt workbench')
    def test_cell_heavy_review_requires_fresh_text_only_approval_and_preserves_every_row(self):
        self.cli('park', json.loads(self.cli('address', self.pane))['tab'], '1', 'unlimited')
        pane = self.cli('open', '--grid', '420x80', '--', '/usr/bin/python3', '-c', r'''
import os, time
print(('界' * 200 + '\n') * 76 + 'dense-ready', flush=True)
for token in ['new-review', 'stale-review']:
    while not os.path.exists(token):
        time.sleep(.01)
    print(token, flush=True)
while True:
    time.sleep(10)
''')
        self.cli('wait-output', pane, '4', '--screen', 'dense-ready')
        address = json.loads(self.cli('address', pane))
        scope = 'task:' + address['task'], '--target', json.dumps(address['target'])
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--saved-output', 'dense', pane, address['task']],
               cwd=self.root, env=env, timeout=35, check=True)
        entry, = self.archive('list')['entries']
        text = self.archive('read', entry['id'])['text']
        self.assertEqual(text, self.archive('review', *scope)['text'])
        self.assertNotIn('cells', text)
        self.assertEqual(text['screen'].count('界'), 200 * 76)
        self.assertIn('dense-ready\nnew-review\nstale-review', text['screen'])
        self.assertNotIn(b'dense-ready', b''.join(self.files().values()))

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
        self.assertEqual(cut['cells']['columns'], 80)
        self.assertEqual(len(cut['cells']['screen']), 24)
        self.assertTrue(all(row['spans'] == [] for row in cut['history']))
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
        desk('copy')
        backup = self.root / 'gentrix-saved-text.json'
        self.assertEqual(self.archive('check-copy', backup)['id'], first['id'])
        self.assertEqual(self.files(), original)
        desk('discard')
        self.assertEqual([entry['id'] for entry in self.archive('list')['entries']], [second])
        desk('read-copy')
        self.assertEqual([entry['id'] for entry in self.archive('list')['entries']], [second])
        self.assertIn('other-task-private', self.archive('read', second)['text']['screen'])
        self.archive('read', first['id'], failure='Missing')
        self.assertEqual(json.loads(self.cli('list')), [])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ARCHIVE_QT'), 'requires the Qt workbench')
    def test_interrupted_task_checks_only_its_own_copies_even_with_a_broken_collection(self):
        task = self.scope[0][5:]
        first = self.save()
        cut = self.archive('read', first)['text']
        row = cut['screen'].split('\n').index('private-screen')
        point = dict(frame=cut['cut']['frame'], start=[0, row], end=[14, row], top=0, left=0)
        self.cli('recovery-focus', 'save', 'none', *self.scope, '--position', json.dumps(point))
        self.cli('send', self.pane, data=b'new-cut\n')
        self.cli('wait-output', self.pane, '3', '--screen', 'new-cut')
        later = self.save()
        other = self.cli('open', '--', '/bin/sh', '-c', 'echo other-task-private; exec cat')
        self.cli('wait-output', other, '3', '--screen', 'other-task-private')
        address = json.loads(self.cli('address', other))
        self.scope = ('task:' + address['task'], '--target', json.dumps(address['target']))
        for folder, item in [('other', self.save()), ('later', later), ('original', first)]:
            path = self.root / folder
            path.mkdir(mode=0o700)
            self.export(item, path)
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        (self.area / 'vault').write_bytes(b'torn')
        damaged = self.files()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--saved-output', 'run-copy', self.pane, task],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(self.files(), damaged)
        self.assertEqual(json.loads(self.cli('list')), [])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ARCHIVE_QT'), 'requires the Qt workbench')
    def test_keyboard_salvage_and_independent_check_with_unreadable_collection(self):
        first = self.save()
        self.save()
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        original = self.files()
        sp.run([self.bin / 'gentrix-qt-test', '--saved-output', 'twins', self.pane, self.scope[0][5:]],
               cwd=self.root, env=dict(self.env, QT_QPA_PLATFORM='offscreen'), timeout=24, check=True)
        self.assertEqual(self.files(), original)
        for name, mode in [('text-2', 'salvage'), ('vault', 'broken-vault')]:
            (self.area / name).write_bytes(b'torn')
            damaged = self.files()
            sp.run([self.bin / 'gentrix-qt-test', '--saved-output', mode, self.pane, self.scope[0][5:]],
                   cwd=self.root, env=dict(self.env, QT_QPA_PLATFORM='offscreen'), timeout=24, check=True)
            self.assertEqual(self.files(), damaged)
            self.assertEqual(self.archive('check-copy', self.root / 'gentrix-saved-text.json')['id'], first)
            self.assertEqual(json.loads(self.cli('list')), [])

    def export(self, item, folder):
        plan = self.archive('export', 'review', item, folder)
        self.assertFalse((folder / 'gentrix-saved-text.json').exists())
        self.assertEqual(plan['id'], item)
        self.assertNotIn('private-', str(plan))
        self.assertNotIn('text', plan)
        saved = self.archive('export', 'save', item, folder, review=plan.pop('review'))
        self.assertEqual(saved, dict(plan, saved=True))
        path = folder / 'gentrix-saved-text.json'
        self.assertEqual(saved['path'], str(path))
        self.assertEqual(path.stat().st_size, plan['bytes'])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        return path

    def test_encrypted_copy_recovers_only_reviewed_text_without_live_store_or_services(self):
        first, second = self.save(), self.save()
        expected = self.archive('read', first)
        original = self.files()
        stop(self.node)
        stop(self.keeper)
        path = self.export(first, self.root)
        self.assertEqual(self.files(), original)
        body = path.read_bytes()
        for hidden in [b'private-', first.encode(), second.encode(), self.scope[0][5:].encode(), self.pane.encode()]:
            self.assertNotIn(hidden, body)
        self.assertNotIn(json.loads(original['text-2'][32:])['ciphertext'].encode(), body)
        self.archive('discard', first, review=self.archive('discard-review', first)['review'])
        self.archive('read', first, failure='Missing')
        self.area.rename(self.root / 'elsewhere')
        check = self.archive('check-copy', path)
        self.assertEqual(check['id'], first)
        self.assertEqual(check['cut'], expected['text']['cut'])
        self.assertEqual(check['bytes'], len(body))
        self.assertNotIn('private-', str(check))
        self.assertNotIn('text', check)
        self.assertEqual(self.archive('read-copy', path, review=check['review']), expected)
        self.assertFalse(self.area.exists())
        self.assertIsNotNone(self.node.poll())
        self.assertIsNotNone(self.keeper.poll())
        self.assertEqual(path.read_bytes(), body)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ARCHIVE_QT'), 'requires the Qt workbench')
    def test_offline_settings_restores_a_copy_without_a_desk_or_profile_write(self):
        first = self.save()
        expected = self.archive('read', first)
        copy = self.export(first, self.root)
        stop(self.node)
        stop(self.keeper)
        no_bus = self.env.pop('DBUS_SESSION_BUS_ADDRESS')
        data = self.cli('footprint', '--device')
        self.env['DBUS_SESSION_BUS_ADDRESS'] = no_bus
        for hidden in ('private-', first, self.pane, str(self.root), self.scope[0][5:]):
            self.assertNotIn(hidden, data)
        sizes = {row['name']: row for row in json.loads(data)['savedText']['records']}
        self.assertEqual({name: int(row['logicalBytes']) for name, row in sizes.items()},
                         {name: len(body) for name, body in self.files().items()})
        self.area.rename(self.root / 'old-vault')
        self.cli('guide', 'set', 'none', 'split')
        profile = self.root / '.config/gentrix/gentrix.toml'
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--saved-output', 'offline', self.pane, self.scope[0][5:]],
               cwd=self.root, env=env, timeout=25, check=True)
        restored, = self.archive('list')['entries']
        self.assertEqual(restored['restored']['source'], first)
        self.assertEqual(self.archive('read', restored['id']), dict(expected, id=restored['id']))
        self.assertEqual(self.archive('check-copy', copy)['id'], first)
        self.assertFalse(profile.exists())
        self.cli('list', failure='cannot connect')
        self.assertIsNotNone(self.keeper.poll())
        self.assertIsNotNone(self.node.poll())

    def saved_search_fixture(self):
        hidden = self.save()
        self.assertNotIn('screenWraps', self.archive('read', hidden)['text'])
        pane = self.cli('open', '--grid', '12x5', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, 'old\r\n0123456789ABcd 𝄞xy\r\nabcdefghhard\r\nbreak\r\n01234567890 end'.encode())
os.read(0, 1)
''')
        self.cli('wait-output', pane, '3', '--screen', 'end')
        address = json.loads(self.cli('address', pane))
        self.scope = ('task:' + address['task'], '--target', json.dumps(address['target']))
        before = self.status(pane)
        first, second = self.save(), self.save()
        self.assertEqual(self.status(pane)['grants'], before['grants'])
        cut = self.archive('read', first)['text']
        self.assertEqual(cut['screenWraps'], [3])
        self.assertEqual(cut['screen'].splitlines(), ['cd 𝄞xy', 'abcdefghhard', 'break', '01234567890 ', 'end'])
        path = self.export(first, self.root)
        stop(self.node)
        stop(self.keeper)
        self.archive('discard', first, review=self.archive('discard-review', first)['review'])
        check = self.archive('check-copy', path)['review']
        self.assertEqual(self.archive('read-copy', path, review=check)['text'], cut)
        plan = self.archive('restore', 'review', path, review=check)
        restored = self.archive('restore', 'save', path, review=plan['review'])['id']
        self.assertEqual(self.archive('read', restored)['text'], cut)
        (self.area / 'text-4').write_bytes(b'torn')
        return hidden, restored, second

    def test_offline_search_keeps_run_scope_gaps_and_physical_unicode_coordinates(self):
        hidden, first, second = self.saved_search_fixture()
        before = self.files()
        def scan(query, scope=None):
            result = self.archive('search', *(self.scope if scope is None else scope), review=query)
            self.assertEqual(result['unavailable'], 1)
            for secret in ('private-history', 'private-screen', '0123456789', 'ABcd', '𝄞', 'break'):
                self.assertNotIn(secret, str(result))
            return result
        global_hits = scan('private-history', ())
        self.assertEqual((global_hits['scanned'], global_hits['partialHistory']), (3, 1))
        one, = global_hits['entries']
        self.assertEqual(one['id'], hidden)
        self.assertLess(one['start']['row'], 0)
        hits = scan('ABcd')
        self.assertEqual((hits['scanned'], hits['partialHistory']), (2, 0))
        self.assertEqual(hits['scope'], dict(task=self.scope[0][5:], target=json.loads(self.scope[2])))
        self.assertEqual([e['id'] for e in hits['entries']], [first, second])
        for e in hits['entries']:
            self.assertEqual(e['start'], dict(row=-1, column=10))
            self.assertEqual(e['end'], dict(row=0, column=2))
        self.assertEqual(scan('xy')['entries'][0]['start'], dict(row=0, column=5))
        self.assertEqual(scan(' 𝄞')['entries'][0]['end'], dict(row=0, column=5))
        self.assertEqual(scan('AB')['entries'][0]['end'], dict(row=-1, column=12))
        wrapped = scan('90 end')['entries']
        self.assertEqual([e['id'] for e in wrapped], [first, second])
        self.assertEqual(wrapped[0]['start'], dict(row=3, column=9))
        self.assertEqual(wrapped[0]['end'], dict(row=4, column=3))
        self.assertEqual(scan('end')['entries'][0]['start'], dict(row=4, column=0))
        for miss in ('abCD', 'hardbreak', '90end', '90  end', 'old0123', 'private-history', 'z' * 4096):
            self.assertEqual(scan(miss)['entries'], [])
        wrong = dict(json.loads(self.scope[2]), run='f' * 32)
        self.assertEqual(scan('ABcd', (*self.scope[:2], json.dumps(wrong)))['scanned'], 0)
        for bad in ('', '\n', 'x\0', 'x' * 4097):
            self.archive('search', review=bad, failure='Invalid')
        self.archive('search', 'ABcd', failure='Invalid')
        self.assertEqual(json.loads(self.cli('archive', 'search', data=b'\xff', failure='Invalid')), {'refused': 'invalid'})
        self.assertEqual(self.files(), before)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ARCHIVE_QT'), 'requires the Qt workbench')
    def test_offline_snapshot_search_opens_only_the_selected_cut_and_cancels_obsolete_reads(self):
        self.saved_search_fixture()
        before = self.files()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--saved-output', 'scan', self.scope[2], self.scope[0][5:]],
               env=env, cwd=self.root, timeout=20, check=True)
        self.assertEqual(self.files(), before)
        self.assertIsNotNone(self.keeper.poll())
        self.assertIsNotNone(self.node.poll())

    def test_scoped_list_never_substitutes_a_different_task_run_or_keeper(self):
        first = self.save()
        original = self.scope
        task, _, exact = original
        expected = json.loads(exact)
        pane = self.cli('open', '--', '/bin/sh', '-c', 'echo other-secret; exec cat')
        self.cli('wait-output', pane, '3', '--screen', 'other-secret')
        address = json.loads(self.cli('address', pane))
        self.scope = ('task:' + address['task'], '--target', json.dumps(address['target']))
        second = self.save()
        stop(self.node)
        stop(self.keeper)
        result = self.archive('list', *original)
        self.assertEqual(result['scope'], dict(task=task[5:], target=expected))
        self.assertEqual([entry['id'] for entry in result['entries']], [first])
        for hidden in (second, pane, address['task'], 'private-screen', 'other-secret'):
            self.assertNotIn(hidden, str(result))
        for mismatch in (address['target'], dict(expected, run=address['target']['run']),
                         dict(expected, instance=dict(expected['instance'], keeper='a' * 32))):
            self.assertEqual(self.archive('list', task, '--target', json.dumps(mismatch))['entries'], [])
        self.assertEqual(self.archive('list', self.scope[0], '--target', exact)['entries'], [])
        for invalid in [(task,), (pane, '--target', exact), (task, '--target', '{}'), ('label:test', '--target', exact)]:
            self.archive('list', *invalid, failure='Invalid')
        (self.area / 'text-2').write_bytes(b'torn')
        self.assertEqual(self.archive('list', *original), dict(result, unavailable=1))
        self.assertEqual(self.archive('list', *self.scope)['entries'], [])
        self.assertIsNotNone(self.keeper.poll())
        self.assertIsNotNone(self.node.poll())

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ARCHIVE_QT'), 'requires the Qt workbench')
    def test_cold_card_dates_only_the_selected_snapshot_and_keeps_file_recovery_unknown(self):
        root = self.root / 'adopted'
        root.mkdir()
        proof = root / 'proof.txt'
        proof.write_text('private-file-body')
        plan = json.loads(self.cli('project-review', root))
        project = self.cli('project-add', root, plan['review'])
        self.pane = self.cli('project-open', project, json.loads(self.cli('tabs'))['layout']['space'])
        self.cli('send', self.pane, data=b"seq 1 18000; printf 'private-%s\\n' screen; exec cat\n")
        self.cli('wait-output', self.pane, '4', '--screen', 'private-screen')
        address = json.loads(self.cli('address', self.pane))
        self.scope = ('task:' + address['task'], '--target', json.dumps(address['target']))
        first = self.save()
        direct = self.save()
        path = self.export(first, self.root)
        self.archive('discard', first, review=self.archive('discard-review', first)['review'])
        plan = self.archive('restore', 'review', path, review=self.archive('check-copy', path)['review'])
        restored = self.archive('restore', 'save', path, review=plan['review'])
        self.cli('resize', self.pane, '108', '30')
        resized = self.save()
        resized_cut = self.archive('read', resized)['text']['cut']
        self.assertGreater(int(resized_cut['frame']), int(restored['cut']['frame']))
        self.assertEqual(resized_cut['parsed'], restored['cut']['parsed'])
        for name, snapshot in [('resized', resized), ('restored', restored['id'])]:
            folder = self.root / name
            folder.mkdir(mode=0o700)
            self.export(snapshot, folder)
        self.archive('discard', resized, review=self.archive('discard-review', resized)['review'])
        other = self.cli('open', '--', '/bin/cat')
        address = json.loads(self.cli('address', other))
        self.scope = ('task:' + address['task'], '--target', json.dumps(address['target']))
        hidden = self.save()
        folder = self.root / 'other'
        folder.mkdir(mode=0o700)
        self.export(hidden, folder)
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        (self.area / 'text-4').write_bytes(b'torn')
        original = self.files()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_TEST_RESTORED=restored['id'],
                   GENTRIX_TEST_SOURCE=first, GENTRIX_TEST_DIRECT=direct, GENTRIX_TEST_HIDDEN=hidden)
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--saved-output', 'card-text', self.pane, restored['cut']['task']],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(proof.read_text(), 'private-file-body')
        self.assertEqual(self.files(), original)
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_offline_restore_preserves_cut_and_origin_but_never_resurrects_approvals(self):
        first = self.save()
        expected = self.archive('read', first)
        path = self.export(first, self.root)
        body = path.read_bytes()
        check = self.archive('check-copy', path)['review']
        self.archive('restore', 'review', path, review=check, failure='Conflict')
        discard = self.archive('discard-review', first)['review']
        self.archive('discard', first, review=discard)
        old = self.files()
        self.area.rename(self.root / 'old')
        stop(self.node)
        stop(self.keeper)
        plan = self.archive('restore', 'review', path, review=check)
        self.assertTrue(plan['first'])
        self.assertEqual(self.files(), {})
        self.assertNotIn('private-', str(plan))
        self.assertEqual(plan['source'], first)
        self.assertEqual(plan['cut'], expected['text']['cut'])
        self.archive('restore', 'save', path, review=check, failure='Stale')
        self.archive('read-copy', path, review=plan['review'], failure='Stale')
        reply = self.archive('restore', 'save', path, review=plan['review'])
        entry, = self.archive('list')['entries']
        self.assertEqual(reply, entry)
        new = entry['id']
        self.assertNotEqual(first, new)
        self.assertEqual(entry['restored']['source'], first)
        self.assertEqual(entry['restored']['original'], first)
        self.assertGreater(int(entry['restored']['restoredUnixMs']), 0)
        self.assertEqual(self.archive('read', new), dict(expected, id=new))
        self.archive('discard', new, review=discard, failure='Stale')
        self.archive('read', first, failure='Missing')
        self.assertNotEqual(json.loads(self.files()['vault'][32:])['vault'], json.loads(old['vault'][32:])['vault'])
        for data in self.files().values():
            for secret in (b'private-', first.encode(), new.encode(), self.pane.encode()):
                self.assertNotIn(secret, data)
        other = self.root / 'other'
        other.mkdir()
        copy = self.export(new, other)
        token = self.archive('check-copy', copy)['review']
        self.archive('discard', new, review=self.archive('discard-review', new)['review'])
        plan = self.archive('restore', 'review', copy, review=token)
        self.assertFalse(plan['first'])
        third = self.archive('restore', 'save', copy, review=plan['review'])
        self.assertEqual(third['restored']['source'], new)
        self.assertEqual(third['restored']['original'], first)
        self.assertEqual(self.archive('read', third['id']), dict(expected, id=third['id']))
        self.archive('restore', 'review', path, review=check, failure='Conflict')
        self.assertEqual(path.read_bytes(), body)

    def test_restore_rechecks_file_and_collection_and_serializes_two_writers(self):
        first = self.save()
        path = self.export(first, self.root)
        self.archive('discard', first, review=self.archive('discard-review', first)['review'])
        check = self.archive('check-copy', path)['review']
        token = self.archive('restore', 'review', path, review=check)['review']
        old = path.rename(self.root / 'old')
        path.write_bytes(old.read_bytes())
        path.chmod(0o600)
        self.archive('restore', 'review', path, review=check, failure='Stale')
        self.archive('restore', 'save', path, review=token, failure='Stale')
        path.unlink()
        old.rename(path)
        inside = self.area / 'text-1.stage'
        inside.write_bytes(path.read_bytes())
        inside.chmod(0o600)
        alias = self.root / 'alias'
        alias.symlink_to(self.area)
        via = alias / inside.name
        self.archive('restore', 'review', via, review=self.archive('check-copy', via)['review'], failure='Denied')
        self.assertEqual(inside.read_bytes(), path.read_bytes())
        inside.unlink()
        sibling = self.save()  # identical frame, independently saved
        self.archive('restore', 'save', path, review=token, failure='Stale')
        token = self.archive('restore', 'review', path, review=check)['review']
        def dispatch(_):
            return sp.run([self.bin / 'gentrix', 'archive', 'restore', 'save', path], input=token.encode(),
                          env=self.env, cwd=self.root, capture_output=True, timeout=12)
        with ThreadPoolExecutor(2) as pool:
            accepted, refused = sorted(pool.map(dispatch, range(2)), key=lambda r: r.returncode)
        self.assertEqual(accepted.returncode, 0)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(json.loads(refused.stdout), {'refused': 'conflict'})
        original, restored = self.archive('list')['entries']
        self.assertEqual(original['id'], sibling)
        self.assertEqual(restored['restored']['source'], first)
        self.assertEqual(restored, json.loads(accepted.stdout))
        self.assertEqual(original['cut'], restored['cut'])
        self.archive('discard', restored['id'], review=self.archive('discard-review', restored['id'])['review'])
        self.archive('restore', 'save', path, review=token, failure='Stale')

    def test_restore_never_repairs_or_evicts_slots_or_replaces_an_unavailable_key(self):
        first = self.save()
        path = self.export(first, self.root)
        self.archive('discard', first, review=self.archive('discard-review', first)['review'])
        check = self.archive('check-copy', path)['review']
        token = self.archive('restore', 'review', path, review=check)['review']
        for _ in range(8):
            self.save()
        full = self.files()
        self.archive('restore', 'review', path, review=check, failure='Exhausted')
        self.archive('restore', 'save', path, review=token, failure='Exhausted')
        self.assertEqual(full, self.files())
        (self.area / 'text-1').write_bytes(b'torn')
        damaged = self.files()
        self.archive('restore', 'review', path, review=check, failure='StorageBlocked')
        self.archive('restore', 'save', path, review=token, failure='StorageBlocked')
        self.assertEqual(damaged, self.files())
        self.area.rename(self.root / 'damaged')
        token = self.archive('restore', 'review', path, review=check)['review']
        reference = json.loads(full['vault'][32:])['vault']
        sp.run(['secret-tool', 'clear', 'gentrix.output.v1', reference], cwd=self.root, env=self.env, timeout=5, check=True)
        self.archive('restore', 'save', path, review=token, failure='Denied')
        self.assertEqual(self.files(), {})

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ARCHIVE_QT'), 'requires the Qt workbench')
    def test_keyboard_restore_reviews_and_reconciles_a_missing_reply_without_repeating(self):
        first = self.save()
        sibling = self.save()
        text = self.archive('read', first)
        path = self.export(first, self.root)
        body = path.read_bytes()
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        discard = first
        for mode in ['restore', 'restore-lost']:
            self.archive('discard', discard, review=self.archive('discard-review', discard)['review'])
            sp.run([self.bin / 'gentrix-qt-test', '--saved-output', mode, self.pane, self.scope[0][5:]],
                   cwd=self.root, env=env, timeout=26, check=True)
            restored, intact = self.archive('list')['entries']
            self.assertEqual(intact['id'], sibling)
            self.assertEqual(restored['restored']['source'], first)
            discard = restored['id']
            self.assertEqual(self.archive('read', discard), dict(text, id=discard))
            self.assertEqual(path.read_bytes(), body)
            self.assertEqual(json.loads(self.cli('list')), [])

    def test_copy_destination_and_source_replacement_require_new_approval(self):
        first, second = self.save(), self.save()
        folder = self.root / 'copies'
        folder.mkdir()
        approval = self.archive('export', 'review', first, folder)['review']
        self.archive('export', 'save', second, folder, review=approval, failure='Stale')
        folder.rename(self.root / 'previous')
        folder.mkdir()
        self.archive('export', 'save', first, folder, review=approval, failure='Stale')
        folder.chmod(0o777)
        self.archive('export', 'review', first, folder, failure='Denied')
        folder.chmod(0o700)
        path = self.export(first, folder)
        check = self.archive('check-copy', path)
        self.archive('export', 'review', second, folder, failure='Conflict')
        self.archive('read-copy', path, review=approval, failure='Stale')
        old = path.rename(folder / 'old')
        self.export(second, folder)
        self.archive('read-copy', path, review=check['review'], failure='Stale')
        self.assertEqual(self.archive('check-copy', path)['id'], second)
        path.write_bytes(old.read_bytes())
        self.archive('read-copy', path, review=check['review'], failure='Stale')
        self.assertEqual(self.archive('check-copy', path)['id'], first)
        pending = self.archive('export', 'review', first, self.root)['review']
        self.archive('discard', first, review=self.archive('discard-review', first)['review'])
        self.archive('export', 'save', first, self.root, review=pending, failure='Missing')
        self.assertFalse((self.root / 'gentrix-saved-text.json').exists())

    def test_copy_refuses_unsafe_or_damaged_files_and_can_salvage_a_sibling(self):
        self.save()
        item = self.save()
        (self.area / 'text-1').write_bytes(b'torn')
        original = self.files()
        path = self.export(item, self.root)
        body = path.read_bytes()
        link = self.root / 'linked'
        link.symlink_to(path)
        self.archive('check-copy', link, failure='Denied')
        link.unlink()
        os.mkfifo(link)
        self.archive('check-copy', link, failure='Denied')
        link.unlink()
        os.link(path, link)
        self.archive('check-copy', path, failure='Denied')
        link.unlink()
        path.chmod(0o644)
        self.archive('check-copy', path, failure='Denied')
        path.chmod(0o600)
        copy = json.loads(body)
        for data, error in [(b'torn', 'Invalid'), (b' ' * (256 * 1024 + 1), 'Exhausted'),
                            (json.dumps(dict(copy, version=2)).encode(), 'Unsupported'),
                            (json.dumps(dict(copy, slot='text-1')).encode(), 'StorageBlocked')]:
            path.write_bytes(data)
            self.archive('check-copy', path, failure=error)
        path.write_bytes(body)
        self.assertEqual(self.archive('check-copy', path)['id'], item)
        self.assertEqual(self.files(), original)

    def test_copy_check_never_replaces_a_missing_key(self):
        item = self.save()
        path = self.export(item, self.root)
        check = self.archive('check-copy', path)
        original = self.files()
        address = self.env.pop('DBUS_SESSION_BUS_ADDRESS')
        self.archive('check-copy', path, failure='Offline')
        self.env['DBUS_SESSION_BUS_ADDRESS'] = address
        reference = json.loads(original['vault'][32:])['vault']
        sp.run(['secret-tool', 'clear', 'gentrix.output.v1', reference], cwd=self.root, env=self.env, timeout=5, check=True)
        self.archive('read-copy', path, review=check['review'], failure='Denied')
        self.archive('check-copy', path, failure='Denied')
        self.assertEqual(self.files(), original)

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
        self.assertEqual(self.archive('status'), {'state': 'key_unavailable'})
        sp.run(['secret-tool', 'store', '--label=Unrelated test key', *attributes], input=b'A' * 43 + b'=',
               cwd=self.root, env=self.env, timeout=5, check=True)
        self.assertEqual(self.archive('status'), {'state': 'unverified_header'})
        self.archive('list', failure='StorageBlocked')
        self.archive('read', item, failure='StorageBlocked')
        self.archive('review', *self.scope, failure='StorageBlocked')
        self.assertEqual(self.files(), prior)

    def test_unavailable_or_locked_collection_never_resets_saved_output(self):
        item = self.save()
        prior = self.files()
        bus = self.env.pop('DBUS_SESSION_BUS_ADDRESS')
        self.archive('read', item, failure='Offline')
        self.assertEqual(self.archive('status'), {'state': 'keyring_unavailable'})
        self.archive('list', failure='Offline')
        self.env['DBUS_SESSION_BUS_ADDRESS'] = bus
        self.assertEqual(self.archive('read', item)['id'], item)
        sp.run(['secret-tool', 'lock'], cwd=self.root, env=self.env, timeout=5, check=True)
        self.archive('list', failure='Denied')
        self.assertEqual(self.archive('status'), {'state': 'key_unavailable'})
        self.archive('review', *self.scope, failure='Denied')
        self.assertEqual(self.files(), prior)
        self.assertIn('private-screen', self.cli('capture', self.pane))


if __name__ == '__main__':
    unittest.main(verbosity=2)
