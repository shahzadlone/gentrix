"""Exact local OMP v3 history and reviewed per-task references through the real CLI."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import subprocess as sp
import unittest

from archive import KEYRING, isolated_keyring
from runtime import LocalDesk, stop

SESSION = 'ef873bb2-732e-41af-975c-aceeca42165f'
OTHER = 'fea482b6-af01-4798-908f-be38a11c3612'
DIGEST = r'^sha256:[0-9a-f]{64}$'


def line(record):
    return (json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n').encode()


def at(n):
    return f'2026-05-01T12:00:00.{n:03d}Z'


def eid(n):
    return f'{n:08x}'


def entry(n, parent, kind, **fields):
    return dict(type=kind, id=eid(n), parentId=eid(parent) if parent else None, timestamp=at(n), **fields)


def message(n, parent, content, role='user', **fields):
    return entry(n, parent, 'message', message=dict(role=role, content=content), **fields)


def head(n, count):
    return dict(leaf=eid(n), at=at(n), entries=count)


def item(n, kind, text='', omitted=True):
    return dict(id=eid(n), at=at(n), kind=kind, text=text, omitted=omitted)


class HistoryDesk(LocalDesk):
    def setUp(self):
        super().setUp()
        self.store = self.root / 'state/gentrix-desktop/omp-links'
        self.sessions = self.root / 'private histories'
        self.sessions.mkdir(mode=0o700)
        self.path = self.sessions / 'chosen λ.jsonl'
        self.header = dict(type='session', version=3, id=SESSION, cwd=str(self.root), timestamp=at(0))
        self.turns = [message(1, None, 'private prompt λ'), message(2, 1, 'first answer', 'assistant'),
                      message(3, 1, 'second answer', 'assistant')]

    def fixture(self, session=SESSION):
        path = self.path if session == SESSION else self.sessions / 'another.jsonl'
        path.write_bytes(line(dict(self.header, id=session)) + b''.join(map(line, self.turns)))
        path.chmod(0o644)
        return path

    def omp(self, verb, request, *args, failure=None):
        result = json.loads(self.cli('omp', verb, *args, data=json.dumps(request).encode(), failure=failure))
        if failure:
            self.assertEqual(result, {'refused': failure.lower()})
        return result

    def scan(self, path):
        return self.omp('scan', dict(path=str(path)))

    def scope(self):
        pane = self.cli('open', '--cwd', str(self.root), '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        return dict(task=address['task'], target=address['target'])

    def instance(self):
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        return ('--instance', owner['boot'], owner['keeper'])

    def review(self, scope, source, leaf, prior=None):
        request = dict(scope=scope, revision=prior['revision'] if prior else None, source=source, leaf=eid(leaf))
        page = self.omp('read', dict(source=source, leaf=eid(leaf)))
        expected = dict(source=source, head=page['head'], cut=page['cut'])
        plan = self.omp('link-review', request, *self.instance())
        self.assertRegex(plan['review'], DIGEST)
        self.assertEqual(plan, dict(scope=scope, revision=request['revision'], previous=prior['link'] if prior else None,
                                    link=expected, review=plan['review']))
        return request, plan

    def apply(self, request, plan):
        result = self.omp('link', request, plan['review'], *self.instance())
        self.assertRegex(result['revision'], r'^[0-9a-f]{32}$')
        self.assertNotEqual(result['revision'], request['revision'])
        self.assertEqual(result, dict(scope=request['scope'], revision=result['revision'], link=plan['link']))
        return result


class LocalHistory(HistoryDesk):
    def test_offline_branch_paging_and_late_writes(self):
        stop(self.node)
        stop(self.keeper)
        slot = dict(type='title', v=1, title='private title', updatedAt=at(0), pad='')
        slot['pad'] = ' ' * (256 - len(line(slot)))
        records = [message(n, n - 1, f'turn {n}') for n in range(1, 28)]
        records += [message(28, 1, 'sibling'), message(29, 28, 'late answer', 'assistant', activeLeafId=eid(26))]
        original = line(slot) + line(self.header) + b''.join(map(line, records))
        self.path.write_bytes(original)
        self.path.chmod(0o600)
        before = self.path.stat()
        scan = self.scan(self.path)
        source = scan['source']
        self.assertRegex(source['identity'], DIGEST)
        self.assertEqual(source, dict(path=str(self.path), session=SESSION, cwd=str(self.root), started=at(0),
                                      identity=source['identity'], version='sha256:' + hashlib.sha256(original).hexdigest()))
        self.assertCountEqual(scan['heads'], [head(27, 27), head(29, 3), head(26, 26)])
        self.assertEqual(scan, dict(source=source, active=eid(26), heads=scan['heads']))
        request = dict(source=source, leaf=eid(27))
        newest = self.omp('read', request)
        self.assertRegex(newest['cut'], DIGEST)
        expected = [item(n, 'user', f'turn {n}', False) for n in range(1, 28)]
        self.assertEqual(newest, dict(source=source, head=head(27, 27), cut=newest['cut'], earlier=eid(4),
                                      items=expected[3:]))
        older = self.omp('read', dict(request, before=newest['earlier']))
        self.assertEqual(older, dict(newest, earlier=None, items=expected[:3]))
        self.omp('read', dict(request, before=eid(28)), failure='Stale')
        sibling = self.omp('read', dict(source=source, leaf=eid(29)))
        self.assertEqual(sibling['items'], [expected[0], item(28, 'user', 'sibling', False),
                                            item(29, 'assistant', 'late answer', False)])
        self.assertNotEqual(sibling['cut'], newest['cut'])
        self.assertEqual(self.scan(self.path), scan)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.path.stat().st_mtime_ns, before.st_mtime_ns)
        with self.path.open('ab') as f:
            f.write(line(message(30, 29, 'late after clear', activeLeafId=None)))
        cleared = self.scan(self.path)
        self.assertIsNone(cleared['active'])
        self.assertCountEqual(cleared['heads'], [head(27, 27), head(30, 4)])
        self.assertEqual(cleared['source']['identity'], source['identity'])
        self.assertNotEqual(cleared['source']['version'], source['version'])
        self.omp('read', request, failure='Stale')
        self.assertFalse(self.store.exists())

    def test_only_inline_dialogue_is_visible(self):
        stop(self.node)
        stop(self.keeper)
        marker = self.root / 'should-not-run'
        attachment = self.sessions / 'private.txt'
        attachment.write_text('private attachment')
        command = f'touch "{marker}"'
        records = [
            message(1, None, '  café\nnext line  '),
            message(2, 1, [dict(type='thinking', thinking='private reasoning'),
                           dict(type='text', text='visible answer'),
                           dict(type='toolCall', name='bash', arguments=dict(command=command))], 'assistant'),
            message(3, 2, [dict(type='text', text='private output')], 'toolResult'),
            message(4, 3, 'private prompt', 'system'),
            entry(5, 4, 'message', message=dict(role='bashExecution', command=command, output='private stdout')),
            entry(6, 5, 'credential_pin', provider='private provider', hash='a' * 64),
            entry(7, 6, 'reset_boundary'),
            entry(8, 7, 'compaction', summary='private compaction', firstKeptEntryId=eid(7), tokensBefore=21),
            entry(9, 8, 'branch_summary', summary='private summary', fromId=eid(3)),
            entry(10, 9, 'custom_message', customType='extension', display=True, content='private plugin text'),
            message(11, 10, [dict(type='image', data='cHJpdmF0ZQ==', mimeType='image/png'),
                             dict(type='file', path=str(attachment)), dict(type='text', text='question')]),
        ]
        self.path.write_bytes(line(dict(self.header, providerPromptCacheKey='private cache')) + b''.join(map(line, records)))
        scan = self.scan(self.path)
        self.assertEqual(scan['active'], eid(11))
        self.assertNotIn('private cache', json.dumps(scan))
        page = self.omp('read', dict(source=scan['source'], leaf=eid(11)))
        self.assertEqual(page, dict(source=scan['source'], head=head(11, 11), cut=page['cut'], earlier=None, items=[
            item(1, 'user', '  café\nnext line  ', False), item(2, 'assistant', 'visible answer'),
            item(3, 'tool'), item(4, 'other'), item(5, 'other'), item(6, 'other'), item(7, 'reset'),
            item(8, 'compaction'), item(9, 'branch_summary'), item(10, 'other'), item(11, 'user', 'question')]))
        self.assertFalse(marker.exists())
        self.assertEqual(attachment.read_text(), 'private attachment')

    def test_fallback_id_and_text_on_both_sides_of_an_omitted_block(self):
        record = message(1, None, [dict(type='text', text='Do not'), dict(type='image', data='private'),
                                   dict(type='text', text='continue')], 'assistant')
        record['id'] = 'abcdaabb101025ff'
        self.path.write_bytes(line(self.header) + line(record).rstrip())
        scan = self.scan(self.path)
        self.assertEqual(scan['active'], record['id'])
        page = self.omp('read', dict(source=scan['source'], leaf=record['id']))
        self.assertEqual(page['items'], [dict(item(1, 'assistant', 'Do not\ncontinue'), id=record['id'])])

    def test_branch_and_page_limits_never_expose_a_partial_entry(self):
        records = [line(message(n, None, 'branch')) for n in range(1, 514)]
        self.path.write_bytes(line(self.header) + b''.join(records[:-1]))
        self.assertEqual(len(self.scan(self.path)['heads']), 512)
        with self.path.open('ab') as f:
            f.write(records[-1])
        self.omp('scan', dict(path=str(self.path)), failure='Exhausted')
        self.path.write_bytes(line(self.header) + line(message(1, None, 'a' * (2 << 20))) + line(message(2, 1, 'end')))
        source = self.scan(self.path)['source']
        page = self.omp('read', dict(source=source, leaf=eid(2)))
        self.assertEqual((page['items'], page['earlier']), ([item(2, 'user', 'end', False)], eid(2)))
        self.omp('read', dict(source=source, leaf=eid(2), before=page['earlier']), failure='Exhausted')

    def test_malformed_or_ambiguous_graph_never_returns_a_partial_session(self):
        header = line(self.header)
        root = line(self.turns[0])
        valid = header + root
        bad = {
            'truncated': valid + b'{"type":"message","id":"0000',
            'broken middle': valid + b'{]\n' + line(self.turns[1]),
            'invalid utf8': valid + line(self.turns[1]).replace(b'first', b'\xff'),
            'duplicate header': valid + header,
            'duplicate field': header + root.replace(b'"id":', b'"id":"ffffffff","id":'),
            'reused id': valid + line(message(2, 1, 'first')) + line(message(2, 1, 'repeated')),
            'dangling parent': valid + line(message(2, 9, 'orphan')),
            'dangling active': valid + line(message(2, 1, 'late', activeLeafId=eid(9))),
            'missing parent': header + root.replace(b'"parentId":null,', b''),
        }
        for name, data in bad.items():
            with self.subTest(name=name):
                self.path.write_bytes(data)
                self.omp('scan', dict(path=str(self.path)), failure='Invalid')
                self.assertEqual(self.path.read_bytes(), data)
        for version in (2, 4):
            self.path.write_bytes(line(dict(self.header, version=version)) + root)
            self.omp('scan', dict(path=str(self.path)), failure='Unsupported')

    def test_exact_private_regular_file_only(self):
        path = self.fixture()
        original = path.read_bytes()
        alias = self.root / 'alias.jsonl'
        alias.symlink_to(path)
        directory = self.root / 'alias dir'
        directory.symlink_to(self.sessions)
        wrong = self.sessions / 'wrong.txt'
        wrong.write_bytes(original)
        for name, reason in [(path.name, 'Invalid'), (str(self.sessions / '..' / self.sessions.name / path.name), 'Invalid'),
                             (str(wrong), 'Invalid'), (str(alias), 'Denied'), (str(directory / path.name), 'Denied'),
                             (str(self.sessions / 'missing.jsonl'), 'Missing')]:
            with self.subTest(name=name):
                self.omp('scan', dict(path=name), failure=reason)
        source = self.scan(path)['source']
        hard = self.root / 'additional.jsonl'
        os.link(path, hard)
        self.omp('scan', dict(path=str(hard)), failure='Denied')
        self.omp('read', dict(source=source, leaf=eid(2)), failure='Denied')
        hard.unlink()
        path.chmod(0o664)
        self.omp('scan', dict(path=str(path)), failure='Denied')
        self.assertEqual(path.read_bytes(), original)
        huge = self.sessions / 'oversize.jsonl'
        with huge.open('wb') as f:
            f.truncate(64 * 1024 * 1024 + 1)
        self.omp('scan', dict(path=str(huge)), failure='Exhausted')

    def test_no_bus_means_no_plaintext_fallback(self):
        scope = self.scope()
        source = self.scan(self.fixture())['source']
        empty = dict(scope=scope, revision=None, link=None)
        self.assertEqual(json.loads(self.cli('omp', 'references')), dict(revision=None, entries=[]))
        self.assertEqual(self.omp('linked', scope), empty)
        request, plan = self.review(scope, source, 2)
        self.omp('link', request, plan['review'], *self.instance(), failure='Offline')
        self.assertEqual(self.omp('linked', scope), empty)
        self.assertFalse(self.store.exists())
        for path in self.store.parent.glob('*'):
            if path.is_file():
                for private in (SESSION.encode(), bytes(self.path), b'private prompt'):
                    self.assertNotIn(private, path.read_bytes())


@unittest.skipUnless(KEYRING, 'set GENTRIX_TEST_KEYRING to an absolute gnome-keyring-daemon executable')
class ProtectedHistory(HistoryDesk):
    def setUp(self):
        super().setUp()
        isolated_keyring(self)
        self.first = self.scope()
        self.source = self.scan(self.fixture())['source']

    def test_offline_reference_list_distinguishes_identical_sessions_without_probing_files(self):
        sibling = self.scope()
        twin = self.sessions / 'identical.jsonl'
        twin.write_bytes(self.path.read_bytes())
        duplicate = self.scan(twin)['source']
        first = self.apply(*self.review(self.first, self.source, 2))
        second = self.apply(*self.review(sibling, duplicate, 2, dict(revision=first['revision'], link=None)))
        stop(self.node)
        stop(self.keeper)
        twin.unlink()
        self.path.unlink()
        self.path.mkdir()
        before = self.store.read_bytes()
        result = json.loads(self.cli('omp', 'references'))
        self.assertEqual(result['revision'], second['revision'])
        self.assertCountEqual(result['entries'], [dict(scope=row['scope'], link=row['link']) for row in (first, second)])
        self.assertNotEqual(first['link']['source']['identity'], second['link']['source']['identity'])
        self.assertNotIn('private prompt', json.dumps(result))
        stale = dict(revision=result['revision'], scope=sibling)
        current = dict(revision=result['revision'], scope=self.first)
        self.omp('check', stale, failure='Missing')
        self.omp('unlink-review', dict(current, revision=first['revision']), failure='Stale')
        self.assertEqual(self.store.read_bytes(), before)
        review = self.omp('unlink-review', current)
        removed = self.omp('unlink', current, review['review'])
        self.omp('check', stale, failure='Stale')
        self.omp('unlink-review', stale, failure='Stale')
        self.assertEqual(json.loads(self.cli('omp', 'references')), dict(revision=removed['revision'],
                         entries=[dict(scope=sibling, link=second['link'])]))
        del self.env['DBUS_SESSION_BUS_ADDRESS']
        self.assertEqual(json.loads(self.cli('omp', 'references', failure='Offline')), {'refused': 'offline'})

    def test_sibling_tasks_and_sessions_share_neither_selection_nor_input(self):
        sibling = self.scope()
        other = self.scan(self.fixture(OTHER))['source']
        self.assertNotEqual(self.source['identity'], other['identity'])
        self.assertEqual(other['session'], OTHER)
        self.omp('read', dict(source=dict(self.source, session=OTHER), leaf=eid(2)), failure='Stale')
        pane = self.first['target']['pane']
        self.cli('send', pane, data=b'kept-draft')
        self.cli('wait-output', pane, '3', '--screen', 'kept-draft')
        layout = json.loads(self.cli('tabs'))['layout']
        original = self.path.read_bytes()
        guard = self.instance()
        request, plan = self.review(self.first, self.source, 2)
        self.omp('link-review', request, failure='Invalid')
        self.omp('link-review', dict(request, scope=dict(self.first, target=sibling['target'])), *guard, failure='Stale')
        for change in (dict(scope=sibling), dict(source=other), dict(leaf=eid(3))):
            self.omp('link', dict(request, **change), plan['review'], *guard, failure='Stale')
        saved = self.apply(request, plan)
        empty = dict(scope=sibling, revision=saved['revision'], link=None)
        self.assertEqual(self.omp('linked', sibling), empty)
        second = self.apply(*self.review(sibling, other, 3, empty))
        self.assertEqual(self.omp('linked', self.first), dict(saved, revision=second['revision']))
        self.assertEqual(self.omp('linked', sibling), second)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(self.cli('capture', pane), 'kept-draft')
        self.assertEqual(self.cli('capture', sibling['target']['pane']), '')
        encrypted = self.store.read_bytes()
        for path in self.store.parent.iterdir():
            if path.is_file():
                data = encrypted if path == self.store else path.read_bytes()
                for private in (SESSION, OTHER, str(self.path), other['path'], self.source['identity'], saved['link']['cut'],
                                'private prompt', 'first answer', 'second answer'):
                    self.assertNotIn(private.encode(), data, path.name)
        del self.env['DBUS_SESSION_BUS_ADDRESS']
        self.omp('linked', self.first, failure='Offline')
        self.assertEqual(self.store.read_bytes(), encrypted)

    def test_competing_replacements_and_delayed_unlink_cannot_overwrite_winner(self):
        original = self.apply(*self.review(self.first, self.source, 2))
        current = dict(scope=self.first, revision=original['revision'])
        removal = self.omp('unlink-review', current)
        choices = [self.review(self.first, self.source, 3, original),
                   self.review(self.first, self.scan(self.fixture(OTHER))['source'], 2, original)]
        guard = self.instance()

        def save(choice):
            request, plan = choice
            return sp.run([self.bin / 'gentrix', 'omp', 'link', plan['review'], *guard],
                          input=json.dumps(request).encode(), capture_output=True, cwd=self.root, env=self.env, timeout=10)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, choices))
        winner, = [i for i, result in enumerate(results) if result.returncode == 0]
        self.assertIn(json.loads(results[1 - winner].stdout)['refused'], ('busy', 'stale'))
        saved = json.loads(results[winner].stdout)
        self.assertNotEqual(saved['revision'], current['revision'])
        self.assertEqual(saved['link'], choices[winner][1]['link'])
        request, plan = choices[1 - winner]
        self.omp('link', request, plan['review'], *guard, failure='Stale')
        self.omp('unlink', current, removal['review'], failure='Stale')
        self.omp('check', current, failure='Stale')
        self.assertEqual(self.omp('linked', self.first), saved)

    def test_cold_keeper_requires_current_instance_without_restarting_task(self):
        sibling = self.scope()
        old = self.instance()
        request, plan = self.review(self.first, self.source, 2)
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        cold = json.loads(self.cli('tabs'))
        self.assertIn('interrupted', cold)
        self.omp('link-review', request, *old, failure='Stale')
        crossed = dict(self.first, task=sibling['task'])
        self.omp('link-review', dict(request, scope=crossed), *self.instance(), failure='Stale')
        self.omp('link', request, plan['review'], *self.instance(), failure='Stale')
        saved = self.apply(*self.review(self.first, self.source, 2))
        self.assertEqual(self.omp('linked', self.first), saved)
        self.assertEqual(json.loads(self.cli('tabs'))['interrupted'], cold['interrupted'])
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_torn_tail_never_promotes_a_prefix_to_a_complete_scan_or_changes_the_saved_leaf(self):
        records = [message(n, n - 1, f'line {n}') for n in range(1, 28)]
        intact = line(self.header) + b''.join(map(line, records))
        self.path.write_bytes(intact)
        source = self.scan(self.path)['source']
        proposal = self.review(self.first, source, 27)
        saved = self.apply(*proposal)
        request = dict(scope=self.first, revision=saved['revision'])
        strict = dict(source=source, leaf=eid(27))
        expected = self.omp('read', strict)
        self.omp('read-prefix', request, failure='Conflict')
        complete = intact + line(message(28, 27, 'newer work')) + line(message(29, 1, 'other branch'))
        partial = b'{"type":"message","id":"0000001e","message":{"role":"user","content":"private fragment \xe2\x82'
        damaged = complete + partial
        self.path.write_bytes(damaged)
        before = self.store.read_bytes()
        self.omp('scan', dict(path=str(self.path)), failure='Invalid')
        self.omp('read', strict, failure='Invalid')
        self.omp('link-review', dict(request, **strict), *self.instance(), failure='Invalid')
        self.omp('check', request, failure='Gap')
        self.omp('read-prefix', dict(request, leaf=eid(28)), failure='Invalid')
        self.omp('read-prefix', dict(request, revision='b' * 32), failure='Stale')
        stop(self.node)
        stop(self.keeper)
        page = self.omp('read-prefix', request)
        version = 'sha256:' + hashlib.sha256(damaged).hexdigest()
        self.assertEqual(page, dict(expected, **request, tailBytes=len(partial), source=dict(source, version=version)))
        cursor = dict(request, before=page['earlier'])
        self.omp('read-prefix', cursor, failure='Invalid')
        older = self.omp('read-prefix', dict(cursor, version=version))
        self.assertEqual(older, dict(page, earlier=None, items=[item(n, 'user', f'line {n}', False) for n in range(1, 4)]))
        self.omp('read-prefix', dict(request, before=eid(29), version=version), failure='Stale')
        self.assertEqual(self.path.read_bytes(), damaged)
        self.path.write_bytes(damaged + b'\xac')
        self.omp('read-prefix', dict(cursor, version=version), failure='Stale')
        self.path.write_bytes(complete)
        self.omp('read-prefix', dict(cursor, version=version), failure='Stale')
        self.omp('read-prefix', request, failure='Conflict')
        self.assertEqual(self.omp('check', request)['link']['cut'], expected['cut'])
        self.assertEqual(self.store.read_bytes(), before)

    def test_only_one_incomplete_final_object_after_an_intact_saved_cut_is_recoverable(self):
        saved = self.apply(*self.review(self.first, self.source, 2))
        request = dict(scope=self.first, revision=saved['revision'])
        complete = self.path.read_bytes()
        fragment = b'{"type":"message","id":"0000'
        self.path.write_bytes(complete + fragment)
        self.omp('check', request, failure='Gap')
        self.assertEqual(self.omp('read-prefix', request)['tailBytes'], len(fragment))
        for corrupt, failure in [
            (complete + fragment + b'\n', 'Invalid'), (complete + b'{]', 'Invalid'),
            (complete + b'{"invalid":}', 'Invalid'), (complete + b'{}', 'Invalid'),
            (complete + fragment + b'\xff', 'Invalid'), (complete + b'\n' + fragment, 'Invalid'),
            (complete + fragment + b'\n' + fragment, 'Invalid'),
            (complete + line(message(4, 999, 'dangling')) + fragment, 'Invalid'),
            (complete + line(message(2, 1, 'duplicate')) + fragment, 'Invalid'),
            (line(self.header) + line(self.turns[0]) + fragment, 'Stale'),
            (complete.replace(b'private prompt', b'changed prompt') + fragment, 'Stale'),
        ]:
            with self.subTest(tail=corrupt[-56:]):
                self.path.write_bytes(corrupt)
                for verb in ('check', 'read-prefix'):
                    self.omp(verb, request, failure=failure)
                self.assertEqual(self.path.read_bytes(), corrupt)
        self.path.rename(self.sessions / 'detached')
        self.path.write_bytes(complete + fragment)
        self.omp('check', request, failure='Stale')
        self.omp('read-prefix', request, failure='Stale')

    def test_exact_review_but_append_safe_check_and_offline_removal(self):
        request, plan = self.review(self.first, self.source, 2)
        with self.path.open('ab') as f:
            f.write(line(message(4, 2, 'new turn')))
        self.omp('link', request, plan['review'], *self.instance(), failure='Stale')
        source = self.scan(self.path)['source']
        saved = self.apply(*self.review(self.first, source, 4))
        current = dict(scope=self.first, revision=saved['revision'])
        stop(self.node)
        stop(self.keeper)
        with self.path.open('ab') as f:
            f.write(line(message(5, 4, 'later response', 'assistant')))
        appended = self.scan(self.path)['source']
        self.assertNotEqual(appended['version'], source['version'])
        checked = self.omp('check', current)
        self.assertEqual(checked, dict(saved, link=dict(saved['link'], source=appended)))
        page = self.omp('read', dict(source=appended, leaf=eid(4)))
        self.assertEqual(page['cut'], saved['link']['cut'])
        self.assertEqual([row['id'] for row in page['items']], [eid(1), eid(2), eid(4)])
        self.assertEqual(self.omp('linked', self.first), saved)
        original = self.path.read_bytes()
        self.path.write_bytes(original.replace(b'private prompt', b'changed prompt'))
        self.omp('check', current, failure='Stale')
        self.path.write_bytes(original)
        self.assertEqual(self.omp('check', current), checked)
        moved = self.path.rename(self.sessions / 'moved.jsonl')
        self.path.write_bytes(original)
        replacement = self.scan(self.path)['source']
        self.assertEqual(replacement['version'], appended['version'])
        self.assertNotEqual(replacement['identity'], appended['identity'])
        self.omp('read', dict(source=appended, leaf=eid(4)), failure='Stale')
        self.omp('check', current, failure='Stale')
        self.path.unlink()
        self.omp('check', current, failure='Missing')
        self.assertEqual(self.omp('linked', self.first), saved)
        removal = self.omp('unlink-review', current)
        self.assertRegex(removal['review'], DIGEST)
        self.assertEqual(removal, dict(current, previous=saved['link'], link=None, review=removal['review']))
        cleared = self.omp('unlink', current, removal['review'])
        self.assertRegex(cleared['revision'], r'^[0-9a-f]{32}$')
        self.assertNotEqual(cleared['revision'], saved['revision'])
        self.assertEqual(cleared, dict(scope=self.first, revision=cleared['revision'], link=None))
        self.assertEqual(self.omp('linked', self.first), cleared)
        self.assertFalse(self.path.exists())
        self.assertEqual(moved.read_bytes(), original)


if __name__ == '__main__':
    unittest.main(verbosity=2)
