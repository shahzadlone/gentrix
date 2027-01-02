"""Opt-in tests of the real published CLI on private loopback, optionally with pinned inference."""
import hashlib
import json
import os
from pathlib import Path
import select
import shlex
import shutil
import signal
import socket
import subprocess as sp
import time
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

import runtime

CLI = os.environ.get('GENTRIX_TEST_GENTS_RC8')
ENDPOINT = 'http://127.0.0.1:9191/api/v0/graphql'


@unittest.skipUnless(CLI, 'requires the published Linux rc8 CLI and isolated loopback')
class InstalledGents(runtime.LocalDesk):
    def setUp(self):
        self.assertEqual([name for _, name in socket.if_nameindex()], ['lo'])
        self.assertTrue(Path(CLI).is_absolute())
        with open(CLI, 'rb') as f:
            self.assertEqual(hashlib.file_digest(f, 'sha256').hexdigest(),
                             'edc72d85f5a1bb1923fc0eca09077a1d9fd92b491e5e42ecb445546c0d882f72')
        super().setUp()
        self.runtime = self.root / '.gents'
        self.install = self.root / 'gents'
        self.install.symlink_to(CLI)
        self.start_installation()

    def start_installation(self):
        init = self.query('init', '--node-name', 'desk', '--tool-package', 'minimal', '--backend-preset',
                          'llama-cpp', '--inference-url', 'http://127.0.0.1:8080/v1', '--model-name', 'local',
                          '--openai-wire-api', 'chat-completions', live=False)
        self.assertEqual(init['tool_ceiling'], 'meta-only')

    def start_server(self, runnable):
        self.server = sp.Popen([CLI, 'runtime', 'server', '--p2p-transport', 'none', '--tool-ceiling', 'meta-only',
                                '--bash-mode', 'off', '--store-memory', 'desktop'], env=self.env, cwd=self.root,
                               stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        self.addCleanup(runtime.stop, self.server)
        end = time.monotonic() + 15
        while time.monotonic() < end:
            self.assertIsNone(self.server.poll())
            try:
                status = self.query('status', '--output', 'json')
            except sp.CalledProcessError:
                pass
            else:
                if status['node_readiness'].get('process_state') == 'ready' and status['runnable_agent_count'] == runnable:
                    break
            time.sleep(.1)
        else:
            self.fail('Gents server not ready')

    def query(self, *args, live=True):
        return json.loads(sp.check_output([CLI, *args, *(['--graphql', ENDPOINT] if live else [])],
                                          stdin=sp.DEVNULL, stderr=sp.DEVNULL, env=self.env, cwd=self.root,
                                          umask=0o077, timeout=12))

    def configure(self, executable):
        runtime.stop(self.node)
        self.env.update(GENTRIX_GENTS_RC8=str(executable), GENTRIX_GENTS_HOME=str(self.runtime))
        self.node = self.service('gentrix-node')


class OfflineAdapter(InstalledGents):
    def test_programs_distinguish_configured_adapter_from_same_named_path_command(self):
        self.configure(CLI)
        pane = self.cli('open', '--', '/bin/sh', '-i')
        before = self.status(pane)
        # A desktop executable named gents is not the node's typed adapter.
        self.install.unlink()
        self.install.write_text('#!/bin/sh\necho ran > "$HOME/client-ran"\n')
        self.install.chmod(0o700)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', PATH=str(self.root) + ':' + self.env['PATH'])
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        with socket.create_server(('127.0.0.1', 9191)) as listener:
            sp.run([self.bin / 'gentrix-qt-test', '--programs-native', pane, self.install, CLI],
                   env=env, cwd=self.root, timeout=30, check=True)
            self.assertEqual(select.select([listener], [], [], 0)[0], [])
        self.assertFalse((self.root / 'client-ran').exists())
        self.assertIn('echo original', self.cli('capture', pane))
        current, = json.loads(self.cli('list'))
        self.assertEqual((current['target'], current['pid']), (before['target'], before['pid']))

    def test_adapter_checks_execute_access_without_running_gents_or_contacting_loopback(self):
        self.install.unlink()
        shutil.copyfile(CLI, self.install)
        self.install.chmod(0o400)
        self.configure(self.install)
        with socket.create_server(('127.0.0.1', 9191)) as listener:
            sample = json.loads(self.cli('gents', 'adapter'))['adapter']
            self.assertIs(sample['executeAccess'], False)
            self.install.chmod(0o500)
            fresh = json.loads(self.cli('gents', 'adapter'))['adapter']
            self.assertIs(fresh['executeAccess'], True)
            self.assertEqual(fresh['installation'], sample['installation'])
            self.assertEqual(select.select([listener], [], [], 0)[0], [])
            self.install.unlink()
            self.install.write_bytes(b'not the published build')
            self.cli('gents', 'adapter', failure='UnsupportedBuild')


class Gents(InstalledGents):
    def start_installation(self):
        super().start_installation()
        self.start_server(0)

    def test_runtime_replacement_does_not_retarget_same_named_session(self):
        self.configure(CLI)
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        def create():
            self.query('utils', 'debug', 'request', 'submit', '--content', 'private', '--no-wait', '--session-id', 'twin')
            entry, = json.loads(self.cli('gents', 'list'))['sessions']
            return entry['scope']
        initial = create()
        verified = self.cli('gents', 'show', json.dumps(initial))
        runtime.stop(self.server)
        self.runtime.rename(self.root / 'previous-home')
        self.start_installation()
        current = create()
        self.assertNotEqual(initial['installation'], current['installation'])
        self.assertEqual(initial['sessionId'], current['sessionId'])
        self.cli('gents', 'show', json.dumps(initial), failure='IdentityChanged')
        self.assertEqual(json.loads(self.cli('gents', 'continuation', '--stdin', '--instance', owner['boot'],
                                             owner['keeper'], data=json.dumps(initial).encode(), failure='IdentityChanged')),
                         {'refused': 'identity_changed'})
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--gents-source', json.dumps(owner), verified, json.dumps(current)],
               cwd=self.root, env=env, timeout=30, check=True)
        pane = self.cli('open', '--', '/bin/cat')
        before = json.loads(self.cli('tabs'))['layout']
        sp.run([self.bin / 'gentrix-qt-test', '--agent-pins', pane, json.dumps(owner), verified, json.dumps(current)],
               cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual(self.cli('capture', pane), 'originalF-safe')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        self.assertEqual((session['scope'], session['requestCount']), (current, '1'))

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_ATSPI') == '1', 'requires the Linux accessibility bridge')
    def test_focus_reader_keeps_the_filtered_session_and_returns_input_to_the_original(self):
        from accessibility import run_reader
        self.configure(CLI)
        for name in ('alpha', 'beta'):
            self.query('utils', 'debug', 'request', 'submit', '--no-wait', '--session-id', name,
                       '--content', 'private-session-message')
        origin = self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        before = self.status(origin)
        run_reader(self, 'focus', origin)
        self.assertEqual(self.cli('capture', origin), 'ab')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        after = self.status(origin)
        for key in ('target', 'pid', 'size'):
            self.assertEqual(after[key], before[key])
        self.assertEqual(after['grants']['size'], before['grants']['size'])
        self.assertEqual(after['grants']['writer']['generation'], '1')
        self.assertFalse((self.root / 'state/gentrix-desktop/request-reads').exists())
        self.assertEqual(self.query('sessions', 'show', 'alpha')['request_count'], 1)

    def test_gather_inventory_freezes_even_an_empty_listing_and_refuses_session_replacement(self):
        self.configure(CLI)
        origin = self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--gather-all', origin], cwd=self.root, env=env)
        self.addCleanup(runtime.stop, ui)

        def stage(name):
            deadline = time.monotonic() + 15
            while not (self.root / name).exists():
                self.assertIsNone(ui.poll())
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.02)

        def create():
            self.query('utils', 'debug', 'request', 'submit', '--no-wait', '--session-id', 'same',
                       '--content', 'private-session-message')
            session, = json.loads(self.cli('gents', 'list'))['sessions']
            return session['scope']

        stage('empty-list')
        first = create()
        (self.root / 'first-arrival').touch()
        stage('holding-list')
        runtime.stop(self.server)
        (self.root / 'source-stopped').touch()
        stage('unknown-count')
        self.start_server(0)
        (self.root / 'source-returned').touch()
        stage('verified-count')
        runtime.stop(self.server)
        self.runtime.rename(self.root / 'previous-home')
        self.start_installation()
        other = create()
        self.assertNotEqual(first['installation'], other['installation'])
        (self.root / 'new-source').touch()
        self.assertEqual(ui.wait(timeout=20), 0)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertFalse((self.root / 'state/gentrix-desktop/request-reads').exists())
        self.assertEqual(self.query('sessions', 'show', 'same')['request_count'], 1)

    def test_agent_returns_keep_separate_pin_and_scroll_choices_without_reopening_a_session(self):
        self.configure(CLI)
        for n in range(12):
            self.query('utils', 'debug', 'request', 'submit', '--no-wait', '--session-id', f'work-{n:02}',
                       '--content', 'not for navigation')
        sessions = json.loads(self.cli('gents', 'list'))['sessions']
        self.assertEqual(len(sessions), 12)
        runtime.stop(self.server)
        origin = self.cli('open', '--', '/bin/cat')
        other = self.cli('open', '--space', self.cli('space-new', 'Elsewhere'), '--', '/bin/cat')
        before = self.status(other)['grants']
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True, exist_ok=True)
        profile.write_text('schema=1\n[bindings]\n"alt+j"="agent.next"\n"alt+k"="agent.previous"\n'
                           '"leader 9"="agent.9"\n"alt+1"="agent.1"\n"ctrl+b"="leader.alternate"\n')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--agent-visits', origin, other, json.dumps(sessions)],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(self.cli('capture', origin), 'original-safe')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual(self.status(other)['grants'], before)
        self.assertEqual(self.cli('capture', other), '')

    def continuation_dialog(self, owner, scope, command):
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--gents-continuation', json.dumps(owner),
                self.cli('gents', 'show', json.dumps(scope)), command],
               cwd=self.root, env=env, timeout=30, check=True)

    def test_continuation_refuses_unavailable_agent_bad_pins_and_offline_runtime(self):
        self.configure(CLI)
        self.query('utils', 'debug', 'request', 'submit', '--no-wait', '--session-id', 'private-original',
                   '--content', 'private-continuation-message')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = session['scope']
        pin = json.dumps(scope).encode()
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        args = ['gents', 'continuation', '--stdin']
        blocked = json.loads(self.cli(*args, *guard, data=pin))
        self.assertEqual(blocked['session'], session)
        self.assertEqual(blocked['blocked'], 'agent_not_ready')
        self.assertIsNone(blocked['review'])
        self.assertIsNone(blocked['command'])
        self.assertNotIn('private-continuation-message', str(blocked))
        self.cli(*args, *guard[:-1], 'f' * 32, data=pin, failure='Stale')
        for key in ('nodeDid', 'requesterDid', 'agentDid', 'installation', 'createdAt', 'sessionId'):
            wrong = dict(scope, **{key: '--help' if key == 'sessionId' else scope[key] + 'x'})
            self.assertEqual(json.loads(self.cli(*args, *guard, data=json.dumps(wrong).encode(),
                                                 failure='IdentityChanged')), {'refused': 'identity_changed'})
        self.cli(*args, *guard, data=json.dumps(dict(scope, sessionId='missing')).encode(),
                 failure='SessionUnavailable')
        for options, data in [
            (args, pin), (['gents', 'continuation', pin.decode(), *guard], b''),
            ([*args, *guard], pin + pin), ([*args, *guard], pin.ljust(8193)),
            ([*args, *guard], pin[:-1] + b',"sessionId":"private-other"}'),
            ([*args, *guard], pin[:-1] + b',"requestId":"private-other"}'),
            ([*args, '--confirm', 'bad-review', *guard], pin),
        ]:
            result = sp.run([self.bin / 'gentrix', *options], input=data, capture_output=True, env=self.env,
                            cwd=self.root, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b'--continue ', result.stdout)
            self.assertNotIn(b'private-', result.stdout + result.stderr)
        self.continuation_dialog(owner, scope, '-')
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(self.query('sessions', 'show', scope['sessionId'])['request_count'], 1)
        self.assertEqual(self.query('sessions', 'list', '--output', 'json')['count'], 1)
        self.configure(self.install)
        self.cli(*args, *guard, data=pin, failure='UnsupportedBuild')
        self.configure(CLI)
        runtime.stop(self.server)
        self.cli(*args, *guard, data=pin, failure='RuntimeUnavailable')
        self.runtime.rename(self.root / 'previous-home')
        self.cli(*args, *guard, data=pin, failure='HomeUnavailable')
        self.assertFalse(self.runtime.exists())
        self.runtime.mkdir(mode=0o700)
        self.cli(*args, *guard, data=pin, failure='IdentityChanged')
        self.assertEqual(list(self.runtime.iterdir()), [])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_continuation_copies_only_the_reviewed_original_without_new_work(self):
        executable = self.root / "operator's private gents"
        shutil.copyfile(CLI, executable)
        executable.chmod(0o500)
        self.configure(executable)
        self.running_agent()
        origin = self.cli('open', '--', '/bin/cat')
        self.cli('send', origin, data=b'manual-draft')
        self.cli('wait-output', origin, '3', '--screen', 'manual-draft')
        before = self.status(origin)
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        adapter = json.loads(self.cli('gents', 'adapter', *guard))['adapter']
        def submit(name):
            request = self.query('utils', 'debug', 'request', 'submit', '--no-wait', '--session-id', name,
                                 '--content', 'What is the capital of France? Answer with just a word.')
            self.await_request(request['request_id'], 'completed')
        submit('private-original')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = session['scope']
        pin = json.dumps(scope).encode()
        def read(*options, data=pin, failure=None):
            raw = self.cli('gents', 'continuation', '--stdin', *options, *guard, data=data, failure=failure)
            if failure:
                self.assertNotIn('--continue ', raw)
                return
            return json.loads(raw)
        review = read()
        self.assertEqual(set(review), {'instance', 'session', 'readiness', 'executable', 'home', 'build',
                                       'sha256', 'observedUnixMs', 'blocked', 'review', 'command'})
        self.assertIsNone(review['blocked'])
        self.assertIsNone(review['command'])
        self.assertRegex(review['review'], r'^sha256:[0-9a-f]{64}$')
        self.assertEqual(review['instance'], owner)
        self.assertEqual(review['session'], session)
        self.assertEqual(review['home'], str(self.runtime))
        self.assertEqual(review['executable'], str(executable))
        for key in ('sha256', 'build'):
            self.assertEqual(review[key], adapter[key])
        self.assertGreater(int(review['observedUnixMs']), 0)
        self.assertNotIn('capital of France', str(review))
        confirm = ['--confirm', review['review']]
        # The newer session appears between inspection and copying, in the same cwd.
        submit('private-newer')
        listing = json.loads(self.cli('gents', 'list'))['sessions']
        other, = [s['scope'] for s in listing if s['scope'] != scope]
        self.assertEqual(other['sessionId'], 'private-newer')
        read(*confirm, data=json.dumps(other).encode(), failure='Stale')
        read('--confirm', 'sha256:' + '0' * 64, failure='Stale')
        confirmed = read(*confirm)
        command = confirmed['command']
        self.assertEqual(shlex.split(command), [str(executable), '--home', str(self.runtime),
                                                '--continue', 'private-original'])
        self.assertEqual(confirmed, dict(review, command=command, observedUnixMs=confirmed['observedUnixMs']))
        self.continuation_dialog(owner, scope, command)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(json.loads(self.cli('list')), [before])
        self.assertEqual(self.cli('capture', origin), 'manual-draft')
        self.assertEqual(json.loads(self.cli('gents', 'list'))['sessions'], listing)
        self.assertEqual(self.query('sessions', 'list', '--output', 'json')['count'], 2)
        for name in ('private-original', 'private-newer'):
            self.assertEqual(self.query('sessions', 'show', name)['request_count'], 1)
        self.assertFalse((self.root / 'state/gentrix-desktop/request-reads').exists())
        for surface in [('tabs',), ('desk', '--no-launch'), ('saved',), ('pending',), ('journal',), ('describe',)]:
            public = self.cli(*surface)
            for private in (scope['sessionId'], scope['requesterDid'], str(self.runtime), str(executable),
                            review['review'], 'capital of France'):
                self.assertNotIn(private, public)
        location = json.loads(self.cli('address', origin))
        row, = json.loads(self.cli('gents', 'updates', json.dumps(scope)))['requests']
        entry = dict(scope=scope, requestId=row['requestId'], createdAt=row['createdAt'],
                     documentId=row['update']['documentId'])
        plan = json.loads(self.cli('gents', 'link-review', 'task:' + location['task'], '--target',
                                   json.dumps(location['target']), *guard, data=json.dumps(entry).encode()))
        linked = ['gents', 'continuation', '--linked', '--stdin']
        link = plan['request']
        payload = json.dumps(link).encode()
        self.assertEqual(json.loads(self.cli(*linked, *guard, data=payload, failure='Missing')), {'refused': 'missing'})
        self.cli('gents', 'link', plan['review'], *guard, data=payload)
        self.cli(*linked, data=payload, failure='Gentrix')
        self.cli(*linked, *guard, data=pin, failure='Gentrix')
        self.cli(*linked, *guard, data=payload.ljust(8193), failure='Gentrix')
        self.cli(*linked, *guard, data=json.dumps(dict(link, latest=True)).encode(), failure='Gentrix')
        read(data=payload, failure='Gentrix')
        for wrong in (dict(link, entry=dict(entry, documentId=None)), dict(link, entry=dict(entry, scope=other)),
                      dict(link, entry=dict(entry, createdAt=entry['createdAt'] + '0')),
                      dict(link, operation='8' * 32), dict(link, tabRevision=str(int(link['tabRevision']) + 1))):
            self.assertEqual(json.loads(self.cli(*linked, *guard, data=json.dumps(wrong).encode(), failure='Stale')),
                             {'refused': 'stale'})
        before_review = [self.cli(c) for c in ('journal', 'pending', 'saved')]
        bound = json.loads(self.cli(*linked, *guard, data=payload))
        self.assertEqual(bound['link'], link)
        self.assertEqual(bound['session'], session)
        self.assertEqual(bound['status']['lifecycle'], 'completed')
        self.assertTrue(bound['status']['terminal'])
        self.assertNotIn('capital of France', str(bound))
        self.assertIsNone(bound['command'])
        self.assertNotEqual(bound['review'], review['review'])
        linked_confirm = ['--confirm', bound['review']]
        read(*linked_confirm, failure='Stale')
        self.assertEqual(json.loads(self.cli(*linked, *confirm, *guard, data=payload, failure='Stale')),
                         {'refused': 'stale'})
        self.assertEqual(json.loads(self.cli(*linked, *linked_confirm, *guard, data=payload))['command'], command)
        self.assertEqual([self.cli(c) for c in ('journal', 'pending', 'saved')], before_review)
        self.assertEqual(self.cli('capture', origin), 'manual-draft')
        submit('private-original')
        read(*confirm, failure='Stale')
        self.assertEqual(json.loads(self.cli(*linked, *linked_confirm, *guard, data=payload, failure='Stale')),
                         {'refused': 'stale'})
        changed = read()
        self.assertEqual(changed['session']['requestCount'], '2')
        self.assertNotEqual(changed['session']['latestRequest'], session['latestRequest'])
        self.assertNotEqual(changed['review'], review['review'])
        # Even the same verified bytes need a new review after the build stamp changes.
        executable.chmod(0o700)
        read('--confirm', changed['review'], failure='Stale')
        changed = read()
        executable.unlink()
        executable.write_bytes(b'not the published build')
        executable.chmod(0o500)
        read('--confirm', changed['review'], failure='UnsupportedBuild')
        read(failure='UnsupportedBuild')

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_linked_continuation_from_interrupted_task_keeps_original_session_and_newer_work(self):
        self.configure(CLI)
        self.running_agent()
        place = json.loads(self.cli('address', self.cli('open', '--', '/bin/cat')))
        original = place['target']['instance']
        guard = ['--instance', original['boot'], original['keeper']]
        address = ['task:' + place['task'], '--target', json.dumps(place['target'])]

        def complete(session, country):
            request = self.query('utils', 'debug', 'request', 'submit', '--no-wait', '--session-id', session,
                                 '--content', f'What is the capital of {country}? Answer with just a word.')
            self.await_request(request['request_id'], 'completed')
            return request['request_id']

        first = complete('original', 'France')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = session['scope']
        row, = json.loads(self.cli('gents', 'updates', json.dumps(scope)))['requests']
        self.assertEqual(row['requestId'], first)
        key = dict(scope=scope, requestId=first, createdAt=row['createdAt'], documentId=row['update']['documentId'])
        self.link_task(place, key, guard)
        link = json.loads(self.cli('gents', 'linked', *address, *guard))
        self.assertEqual(link['entry'], key)
        latest = complete('original', 'Germany')
        other = complete('different-session', 'Italy')
        self.assertNotEqual(first, latest)

        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        current = json.loads(self.cli('tabs'))['layout']['instance']
        self.assertNotEqual(original, current)
        guard = ['--instance', current['boot'], current['keeper']]
        self.assertEqual(json.loads(self.cli('gents', 'linked', *address, *guard)), link)
        sessions = json.loads(self.cli('gents', 'list'))['sessions']
        self.assertEqual({s['scope']['sessionId']: s['latestRequest'] for s in sessions},
                         {'original': latest, 'different-session': other})
        before = [self.cli(c) for c in ('saved', 'pending', 'journal')]
        interrupted = json.loads(self.cli('desk'))['interrupted']
        self.assertTrue(interrupted)
        args = ['gents', 'continuation', '--linked', '--stdin']
        pin = json.dumps(link).encode()
        review = json.loads(self.cli(*args, *guard, data=pin))
        self.assertEqual(review['instance'], current)
        self.assertEqual(review['link'], link)
        status = review['status']
        self.assertEqual((status['lifecycle'], status['terminal'], status['terminalizedAt']),
                         ('completed', True, row['update']['terminalizedAt']))
        self.assertEqual(review['session']['scope'], scope)
        self.assertEqual(review['session']['latestRequest'], latest)
        self.assertIsNone(review['command'])
        self.assertNotIn('capital of', str(review))
        command = json.loads(self.cli(*args, '--confirm', review['review'], *guard, data=pin))['command']
        self.assertEqual(shlex.split(command), [str(Path(CLI).resolve()), '--home', str(self.runtime), '--continue', 'original'])

        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())

        def recover(expected):
            sp.run([self.bin / 'gentrix-qt-test', '--linked-continuation', json.dumps(review), expected],
                   cwd=self.root, env=env, timeout=30, check=True)
            self.assertEqual(json.loads(self.cli('list')), [])
            self.assertEqual(json.loads(self.cli('desk'))['interrupted'], interrupted)
            self.assertEqual([self.cli(c) for c in ('saved', 'pending', 'journal')], before)
            self.assertEqual(json.loads(self.cli('gents', 'linked', *address, *guard)), link)
            self.assertFalse((self.root / 'state/gentrix-desktop/request-reads').exists())

        recover(command)
        self.assertEqual(json.loads(self.cli('gents', 'list'))['sessions'], sessions)
        self.assertEqual(self.query('sessions', 'list', '--output', 'json')['count'], 2)
        for name, count in [('original', 2), ('different-session', 1)]:
            self.assertEqual(self.query('sessions', 'show', name)['request_count'], count)
        runtime.stop(self.server)
        recover('-')

    def test_verified_scope_and_offline_recovery(self):
        pane = self.cli('open', '--', '/bin/sh', '-i')
        owner = self.status(pane)['target']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        probe = ['gents', 'runtime', *guard]
        adapter = ['gents', 'adapter', *guard]
        self.configure(self.install)
        self.cli(*adapter, failure='UnsupportedBuild')
        self.cli(*probe, failure='UnsupportedBuild')
        self.cli('gents', 'list', failure='UnsupportedBuild')
        self.configure(CLI)
        self.runtime.chmod(0o755)
        self.cli(*adapter, failure='HomeUnavailable')
        self.cli(*probe, failure='HomeUnavailable')
        self.cli('gents', 'list', failure='HomeUnavailable')
        self.runtime.chmod(0o700)
        self.assertEqual(json.loads(self.cli('gents', 'list', *guard))['sessions'], [])
        for name in ['original', 'newer']:
            self.query('utils', 'debug', 'request', 'submit', '--content', 'private-message-' + name + '\n<b>literal</b>\x1b[2J\u202eok',
                       '--no-wait', '--session-id', name)
        original = self.query('sessions', 'show', 'original')
        listing = json.loads(self.cli('gents', 'list', *guard))
        self.assertFalse(listing['exact'])
        self.assertNotIn('private-message', str(listing))
        self.assertNotIn(str(self.root), str(listing))
        self.assertEqual({s['scope']['sessionId'] for s in listing['sessions']}, {'original', 'newer'})
        pin = next(s['scope'] for s in listing['sessions'] if s['scope']['sessionId'] == 'original')
        self.assertEqual(pin['nodeDid'], original['node_did'])
        self.assertEqual(pin['agentDid'], original['agent_did'])
        self.assertEqual(pin['requesterDid'], original['requester_did'])
        self.assertEqual(pin['createdAt'], original['created_at'])
        self.assertEqual(pin['installation'], listing['installation'])
        self.cli(*adapter[:-1], '7' * 32, failure='Stale')
        description = json.loads(self.cli('describe', '--examples', *guard))
        self.assertEqual(shlex.split(description['examples']['gents.adapter']['command']), ['gentrix', *adapter])
        result = json.loads(self.cli(*adapter))
        self.assertEqual(result['instance'], owner)
        self.assertEqual(set(result['negotiated']), {m['capability'] for m in description['description']['methods']
                                                   if m['capability'].startswith('gents.')})
        verified = result['adapter']
        self.assertEqual(verified['installation'], pin['installation'])
        self.assertEqual(verified['executable'], str(Path(CLI).resolve()))
        self.assertEqual(verified['sha256'], 'edc72d85f5a1bb1923fc0eca09077a1d9fd92b491e5e42ecb445546c0d882f72')
        self.assertTrue(verified['executeAccess'])
        self.assertFalse(verified['queueEditsEnabled'])
        self.assertGreater(int(verified['observedUnixMs']), 0)
        for private in (str(self.runtime), pin['nodeDid'], pin['requesterDid'], 'private-message'):
            self.assertNotIn(private, str(result))
        command = description['examples']['gents.runtime']['command']
        self.assertEqual(shlex.split(command), ['gentrix', *probe])
        self.cli(*probe[:-1], '7' * 32, failure='Stale')
        start = time.time_ns() // 1_000_000
        status = json.loads(self.cli(*probe))
        observed = int(status.pop('observedUnixMs'))
        self.assertLessEqual(start, observed)
        self.assertLessEqual(observed, time.time_ns() // 1_000_000)
        self.assertEqual(status, dict(installation=pin['installation'], nodeDid=pin['nodeDid'],
                                      readiness=listing['readiness'], runnableAgentCount=0))
        show = ['gents', 'show', json.dumps(pin), *guard]
        sample = json.loads(self.cli(*show))
        self.assertTrue(sample['exact'])
        session, = sample['sessions']
        self.assertEqual(session['scope'], pin)
        self.assertEqual((session['agent'], session['requestCount']), ('unavailable', '1'))
        for key in ['agentDid', 'requesterDid', 'nodeDid', 'installation', 'createdAt']:
            wrong = dict(pin, **{key: pin[key] + 'x'})
            self.assertEqual(json.loads(self.cli('gents', 'show', json.dumps(wrong), failure='IdentityChanged')),
                             {'refused': 'identity_changed'})
        self.cli('gents', 'show', json.dumps(dict(pin, sessionId='missing')), failure='SessionUnavailable')
        self.cli('gents', 'show', json.dumps(dict(pin, sessionId='--help')), failure='IdentityChanged')
        self.cli(*show[:-1], '7' * 32, failure='Stale')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--gents', pane, json.dumps(pin)], cwd=self.root,
               env=env, timeout=30, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'unsubmitted-intact\n')
        self.assertEqual(self.query('sessions', 'show', 'original')['request_count'], 1)
        self.assertEqual(self.query('sessions', 'list', '--output', 'json')['count'], 2)
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        self.assertEqual(self.status(pane)['target']['instance'], owner)
        location = json.loads(self.cli('address', pane))
        reference = json.loads(self.cli('gents', 'linked', 'task:' + location['task'], '--target',
                                        json.dumps(location['target']), *guard))
        self.assertEqual(reference['entry']['scope'], pin)
        folder = json.loads(self.cli('recovery-folder', 'review', 'task:' + location['task'], '--target',
                                     json.dumps(location['target']), *guard))
        self.cli('recovery-folder', 'save', folder['review'], *guard, data=json.dumps(folder['request']).encode())
        samples = json.loads(self.cli('describe', '--examples', 'task:' + location['task'], '--target',
                                      json.dumps(location['target']), *guard))['examples']
        for name, expected in [('layout.folder', folder['request']), ('gents.link', reference)]:
            command = shlex.split(samples[name]['command'])[1:]
            self.assertNotIn(reference['entry']['requestId'], samples[name]['command'])
            self.assertNotIn(folder['request']['entry']['path'], samples[name]['command'])
            self.assertEqual(json.loads(self.cli(*command)), expected)
            read = samples[name]['request']
            self.assertEqual(json.loads(self.cli('observe', data=json.dumps(read).encode())), expected)
            original = read['scope']['reference']
            stale = dict(read, scope=dict(reference=dict(original, target=dict(location['target'], occupant='2'))))
            self.cli('observe', data=json.dumps(stale).encode(), failure='Stale')
            command[command.index('--target') + 1] = json.dumps(dict(location['target'], occupant='2'))
            self.cli(*command, failure='Stale')
        self.query('utils', 'debug', 'request', 'submit', '--content', 'never-substitute-a-newer-request',
                   '--no-wait', '--session-id', 'original')
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        before = [self.cli(c) for c in ('saved', 'pending', 'journal')]
        def cold(mode):
            sp.run([self.bin / 'gentrix-qt-test', '--linked-recovery', mode, location['task'], reference['entry']['requestId'],
                    CLI, ENDPOINT, pin['nodeDid']],
                   cwd=self.root, env=env, timeout=20, check=True)
            self.assertEqual(json.loads(self.cli('list')), [])
            self.assertEqual([self.cli(c) for c in ('saved', 'pending', 'journal')], before)
        cold('online')
        current = json.loads(self.cli('tabs'))['layout']['instance']
        check = ['gents', 'link-check', 'task:' + location['task'], '--target', json.dumps(location['target']),
                 '--instance', current['boot'], current['keeper']]
        result = json.loads(self.cli(*check))
        self.assertEqual(result['link'], reference)
        latest, saved = json.loads(self.cli('gents', 'updates', json.dumps(pin)))['requests']
        self.assertEqual(latest['lifecycle'], 'pending')
        self.assertEqual(saved['update']['documentId'], reference['entry']['documentId'])
        self.assertEqual(result['status']['lifecycle'], 'interrupted')
        self.assertTrue(result['status']['terminal'])
        self.assertEqual(result['status']['terminalizedAt'], saved['update']['terminalizedAt'])
        self.assertGreater(int(result['status']['observedUnixMs']), 0)
        self.assertNotIn('private-message', str(result))
        self.assertNotIn(latest['requestId'], str(result))
        self.assertEqual(self.query('sessions', 'show', 'original')['request_count'], 2)
        self.assertEqual(self.query('sessions', 'show', 'newer')['request_count'], 1)
        runtime.stop(self.server)
        cold('offline')
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        self.cli(*adapter, failure='Stale')
        offline = json.loads(self.cli('gents', 'adapter', '--instance', owner['boot'], owner['keeper']))
        self.assertEqual(offline['adapter']['installation'], pin['installation'])
        self.assertNotIn('readiness', offline['adapter'])
        serial = json.loads(self.cli('desk'))['interrupted']['serial']
        card = json.loads(self.cli('recovery-evidence', 'task:' + location['task'], serial, '--target', json.dumps(location['target']),
                                   '--instance', owner['boot'], owner['keeper']))
        for method, expected in [('gents.link', reference), ('layout.folder', folder['request'])]:
            live = samples[method]['request']
            self.cli('observe', data=json.dumps(live).encode(), failure='Stale')
            lookup = card['requests'][method]
            self.assertEqual(lookup, dict(live, scope=dict(reference=dict(live['scope']['reference'], instance=owner))))
            self.assertEqual(json.loads(self.cli('observe', data=json.dumps(lookup).encode())), expected)
        self.assertEqual([self.cli(c) for c in ('saved', 'pending', 'journal')], before)
        show[-2:] = [owner['boot'], owner['keeper']]
        self.cli('gents', 'runtime', *show[-3:], failure='RuntimeUnavailable')
        self.cli(*show, failure='RuntimeUnavailable')
        self.runtime.rename(self.root / 'disconnected')
        self.cli(*show, failure='HomeUnavailable')
        self.assertFalse(self.runtime.exists())
        self.runtime.mkdir(mode=0o700)
        self.cli(*show, failure='IdentityChanged')
        self.assertEqual(json.loads(self.cli(*check, failure='IdentityChanged')), {'refused':'identity_changed'})
        self.assertEqual(list(self.runtime.iterdir()), [])
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_linked_search_reports_oversized_input_and_a_real_partial_walk(self):
        self.configure(CLI)
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        group = self.cli('space-new', 'Overflow')
        root = self.root / 'last project'
        root.mkdir()
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        for i in range(9):
            self.query('utils', 'debug', 'request', 'submit', '--content', 'match-' + ('x' * 32768 if not i else str(i)),
                       '--no-wait', '--session-id', 'bulk')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = session['scope']
        entries = json.loads(self.cli('gents', 'queue', json.dumps(scope)))['entries']
        self.assertEqual(len(entries), 9)
        for i, item in enumerate(entries):
            pane = self.cli('project-open', project, group) if i == 8 else self.cli('open', '--', '/bin/cat')
            location = json.loads(self.cli('address', pane))
            key = dict(scope=scope, requestId=item['requestId'], createdAt=item['createdAt'], documentId=item['documentId'])
            plan = json.loads(self.cli('gents', 'link-review', 'task:' + location['task'], '--target',
                                       json.dumps(location['target']), *guard, data=json.dumps(key).encode()))
            self.cli('gents', 'link', plan['review'], *guard, data=json.dumps(plan['request']).encode())
        def scan(*args):
            return json.loads(self.cli('gents', 'search-linked', *args, *guard, data=b'match-'))
        report = scan()
        self.assertTrue(report['limited'])
        self.assertEqual((report['eligible'], report['unavailable'], report['issues']), (9, 1, ['limit']))
        self.assertLessEqual(report['documents'], 8)
        self.assertEqual(report['scanned'] + report['unavailable'], report['documents'])
        self.assertEqual(len(report['results']), report['scanned'])
        self.assertNotIn(location['task'], [hit['task'] for hit in report['results']])
        narrowed = scan('--space', group)
        self.assertFalse(narrowed['limited'])
        self.assertEqual([hit['task'] for hit in narrowed['results']], [location['task']])
        last = scan('--tab', location['tab'])
        self.assertEqual((last['tab'], last['documents'], last['eligible'], last['limited']), (location['tab'], 1, 1, False))
        self.assertEqual(last['results'], narrowed['results'])
        # The eight earlier links (including oversized input) cannot consume the selected project's read budget.
        projects = ['f' * 32, project]
        scoped = scan('--projects', ','.join(projects))
        self.assertEqual(scoped['projects'], projects)
        self.assertEqual((scoped['eligible'], scoped['documents'], scoped['scanned'], scoped['unavailable'],
                          scoped['limited'], scoped['issues']), (1, 1, 1, 0, False, []))
        self.assertEqual(scoped['results'], last['results'])
        absent = scan('--projects', projects[0])
        self.assertEqual((absent['eligible'], absent['documents'], absent['results']), (0, 0, []))

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_SYSTEMD') == '1', 'needs a live user systemd manager')
    def test_linked_prompt_survives_owner_loss_after_opening_search(self):
        from managed import Managed
        Managed.start_managed_keeper(self)
        del self.env['DBUS_SESSION_BUS_ADDRESS']
        self.env.update(GENTRIX_GENTS_RC8=CLI, GENTRIX_GENTS_HOME=str(self.runtime))
        self.node = self.service('gentrix-node')
        origin = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Other')
        pane = Managed.launch(self, '--space', group, '--purpose', 'Twin', '--', '/bin/cat')
        link = json.loads(self.cli('address', pane))
        owner = json.loads(self.cli('memory', pane))['managed']['ownerPid']
        instance = link['target']['instance']
        guard = ['--instance', instance['boot'], instance['keeper']]
        def submit(text):
            self.query('utils', 'debug', 'request', 'submit', '--content', text, '--no-wait', '--session-id', 'lost')
        submit('saved privatephrase')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        entry, = json.loads(self.cli('gents', 'updates', json.dumps(session['scope'])))['requests']
        key = dict(scope=session['scope'], requestId=entry['requestId'], createdAt=entry['createdAt'],
                   documentId=entry['update']['documentId'])
        self.link_task(link, key, guard)
        submit('never use this newer prompt')
        before = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--linked-owner', origin, link['task'], entry['requestId']],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'linked-reviewed')
        cursor = json.loads(self.cli('events'))['resume']
        Managed.kill_unit(self, 'owner', link['target'], [owner])
        event, = json.loads(self.cli('events', '--after', cursor, '--wait', '3000'))['events']
        self.assertIn('ownerLoss', event['activity']['program'])
        report = json.loads(self.cli('gents', 'search-linked', '--tab', link['tab'], '--layout', before['revision'],
                                     *guard, data=b'privatephrase'))
        self.assertEqual((report['scanned'], report['unavailable']), (1, 0))
        hit, = report['results']
        self.assertEqual(hit['target'], link['target'])
        self.assertTrue(hit['ownerUnavailable'])
        (self.root / 'loss-observed').touch()
        output = ui.communicate(timeout=25)[0]
        self.assertEqual(ui.returncode, 0, output.decode())
        self.assertEqual(self.cli('capture', origin), 'draft-intact')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(self.query('sessions', 'show', 'lost')['request_count'], 2)
        self.assertFalse((self.root / 'state/gentrix-desktop/request-reads').exists())

    def test_linked_prompt_search_is_scoped_private_deduplicated_and_never_follows_latest(self):
        self.configure(CLI)
        origin = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Group')
        folder = self.root / 'same'
        folder.mkdir()
        panes = [self.cli('open', '--cwd', folder, '--purpose', 'Twin', '--', '/bin/cat') for _ in range(3)]
        links = [json.loads(self.cli('address', pane)) for pane in panes]
        owner = links[0]['target']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        text = 'prefix 𝄞\u202e private-phrase\nsecond line'
        def submit(session, content):
            self.query('utils', 'debug', 'request', 'submit', '--content', content, '--no-wait', '--session-id', session)
        for session in ('room-one', 'room-two'):
            submit(session, text)
        keys = {}
        for row in json.loads(self.cli('gents', 'list'))['sessions']:
            scope = row['scope']
            entry, = json.loads(self.cli('gents', 'updates', json.dumps(scope)))['requests']
            keys[scope['sessionId']] = dict(scope=scope, requestId=entry['requestId'], createdAt=entry['createdAt'],
                                           documentId=entry['update']['documentId'])
        def address(row):
            return ['task:' + row['task'], '--target', json.dumps(row['target'])]
        for row, session in zip(links, ['room-one', 'room-two', 'room-one'], strict=True):
            plan = json.loads(self.cli('gents', 'link-review', *address(row), *guard, data=json.dumps(keys[session]).encode()))
            self.cli('gents', 'link', plan['review'], *guard, data=json.dumps(plan['request']).encode())
        submit('room-one', 'different-newer-prompt')
        def scan(*args, query=b'private-phrase'):
            public = self.cli('gents', 'search-linked', *args, *guard, data=query)
            for secret in ['private-phrase', 'second line', 'room-one', 'room-two', 'different-newer', 'Twin',
                           *[key[k] for key in keys.values() for k in ['requestId', 'documentId']]]:
                self.assertNotIn(secret, public)
            return json.loads(public)
        def read(row, pin, failure=None):
            result = self.cli('gents', 'linked-prompt', *address(row), *guard, data=json.dumps(pin).encode(), failure=failure)
            return json.loads(result)
        report = scan()
        self.assertEqual((report['eligible'], report['scanned'], report['unlinked'], report['documents'], report['unavailable'],
                          report['limited'], report['issues']), (4, 3, 1, 2, 0, False, []))
        self.assertEqual([m['task'] for m in report['results']], [r['task'] for r in links])
        first, second, duplicate = report['results']
        one = scan('--tab', duplicate['tab'])
        self.assertEqual((one['results'], one['documents'], one['eligible']), ([duplicate], 1, 1))
        self.assertEqual((first['promptStart'], first['promptEnd']), (11, 25))
        self.assertNotEqual(first['pin'], duplicate['pin'])
        self.assertNotEqual(first['pin'], second['pin'])
        self.assertEqual(read(first, first['pin']), dict(task=first['task'], target=first['target'], pin=first['pin'], prompt=text))
        self.assertEqual(read(duplicate, first['pin'], 'Stale'), {'refused': 'stale'})
        self.assertEqual(read(second, dict(second['pin'], sample=first['pin']['sample']), 'Stale'), {'refused': 'stale'})
        self.assertEqual(scan(query=b'different-newer')['results'], [])
        self.assertEqual(scan('--space', group)['eligible'], 0)
        for row in links:
            revision = json.loads(self.cli('tabs'))['layout']['revision']
            self.cli('move', row['tab'], row['tabRevision'], row['space'], group, revision)
        self.cli('gents', 'search-linked', '--layout', report['revision'], *guard, data=b'x', failure='Stale')
        self.cli('gents', 'search-linked', '--tab', first['tab'], '--space', first['space'], *guard, data=b'x', failure='Stale')
        self.cli('gents', 'search-linked', '--space', 'f' * 32, *guard, data=b'x', failure='Missing')
        self.cli('gents', 'search-linked', '--instance', owner['boot'], 'f' * 32, data=b'x', failure='Stale')
        self.cli('gents', 'search-linked', '--recent', '2', *guard, data=b'x', failure='Gentrix')
        self.cli('gents', 'search-linked', '--command', *guard, data=b'x', failure='Gentrix')
        self.cli('gents', 'search-linked', '--output', *guard, data=b'x', failure='Gentrix')
        self.cli('gents', 'search-linked', *guard, data=b'x\n', failure='1..4096')
        self.assertEqual(read(first, first['pin'])['prompt'], text)
        self.cli('park', duplicate['tab'], '2', 'unlimited')
        held, = scan('--space', group, '--state', 'parked')['results']
        sessions = ['gents', 'linked-sessions', '--layout']
        revision = json.loads(self.cli('tabs'))['layout']['revision']
        self.cli(*sessions, revision, failure='Gentrix')
        self.cli(*sessions, report['revision'], *guard, failure='Stale')
        self.cli(*sessions, revision, '--instance', owner['boot'], 'f' * 32, failure='Stale')
        grouped = json.loads(self.cli(*sessions, revision, *guard))
        self.assertEqual(grouped, dict(instance=owner, revision=revision, sessions=[
            dict(scope=keys['room-one']['scope'], tasks=[first['task'], duplicate['task']]),
            dict(scope=keys['room-two']['scope'], tasks=[second['task']])]))
        self.assertEqual((held['target'], held['space'], held['pin']), (duplicate['target'], group, duplicate['pin']))
        grants = [self.status(p)['grants'] for p in panes]
        journal = self.cli('journal')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--linked-search', origin, *panes], cwd=self.root, env=env, timeout=40, check=True)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual([self.status(p)['grants'] for p in panes], grants)
        self.assertEqual(self.cli('journal'), journal)
        self.assertFalse((self.root / 'state/gentrix-desktop/request-reads').exists())
        self.assertEqual(self.query('sessions', 'show', 'room-one')['request_count'], 2)
        runtime.stop(self.server)
        self.assertEqual(json.loads(self.cli(*sessions, revision, *guard)), grouped)
        self.assertEqual(scan('--space', first['space'])['unlinked'], 1)
        offline = scan('--space', group, '--state', 'parked')
        self.assertEqual((offline['scanned'], offline['unavailable'], offline['issues'], offline['results']),
                         (0, 1, ['runtime_unavailable'], []))
        self.assertEqual(read(first, first['pin'], 'RuntimeUnavailable'), {'refused': 'runtime_unavailable'})
        self.assertEqual(read(first, duplicate['pin'], 'Stale'), {'refused': 'stale'})

    def test_exact_task_history_survives_moves_lost_ack_and_cold_offline_recovery(self):
        from events import Events
        self.configure(CLI)
        names = ['31521702-f5a8-4f6f-a1fb-2e16db89dbd7', 'ecf84ef8-cd39-4611-990e-c4551c94a212']
        desk = self.root / 'shared'
        desk.mkdir()
        panes = [self.cli('open', '--cwd', desk, '--', '/bin/cat') for _ in range(3)]
        a, b, unlinked = [json.loads(self.cli('address', p)) for p in panes]
        dest = self.cli('space-new', 'Other')
        def current():
            owner = json.loads(self.cli('tabs'))['layout']['instance']
            return '--instance', owner['boot'], owner['keeper']
        guard = current()
        def submit(name, text):
            self.query('utils', 'debug', 'request', 'submit', '--content', text, '--no-wait', '--session-id', name)
        for name in names:
            submit(name, 'private-history-' + name)
        scopes = {s['scope']['sessionId']: s['scope'] for s in json.loads(self.cli('gents', 'list'))['sessions']}
        def entry(name):
            scope = scopes[name]
            row, = json.loads(self.cli('gents', 'updates', json.dumps(scope)))['requests']
            return dict(scope=scope, requestId=row['requestId'], createdAt=row['createdAt'], documentId=row['update']['documentId'])
        x, y = map(entry, names)
        def session_links(scope, failure=None):
            return json.loads(self.cli('gents', 'session-links', *guard, data=json.dumps(scope).encode(), failure=failure))
        raw = json.dumps(x['scope']).encode()
        self.cli('gents', 'session-links', data=raw, failure='Gentrix')
        self.cli('gents', 'session-links', *guard, data=raw.ljust(8193), failure='Gentrix')
        self.cli('gents', 'session-links', *guard, data=json.dumps(x).encode(), failure='Gentrix')
        self.assertEqual(session_links(dict(x['scope'], installation='bad'), 'Invalid'), {'refused': 'invalid'})
        self.assertEqual(session_links(x['scope']), dict(scope=x['scope'], links=[]))
        def address(location):
            return 'task:' + location['task'], '--target', json.dumps(location['target'])
        def review(location, key, failure=None):
            body = self.cli('gents', 'link-review', *address(location), *guard, data=json.dumps(key).encode(), failure=failure)
            if not failure:
                return json.loads(body)
        def apply(plan, failure=None):
            body = self.cli('gents', 'link', plan['review'], *guard, data=json.dumps(plan['request']).encode(), failure=failure)
            if not failure:
                self.assertEqual(json.loads(body), plan['request'])
        def coverage():
            for location, history, directory in [(a, 'recorded', 'recorded'), (b, 'recorded', 'missing'), (unlinked, 'missing', 'missing')]:
                facts = json.loads(self.cli('task-references', *address(location)))
                self.assertEqual(facts, dict(task=location['task'], target=location['target'],
                                             references=dict(gents=history, folder=directory)))
        def linked(location, failure=None):
            body = self.cli('gents', 'linked', *address(location), *guard, failure=failure)
            if not failure:
                return json.loads(body)
        before = self.cli('journal')
        review(a, dict(x, scope=y['scope']), 'RequestUnavailable')
        review(a, dict(x, documentId=y['documentId']), 'IdentityChanged')
        review(a, dict(x, createdAt=y['createdAt'] + '0'), 'IdentityChanged')
        review(a, dict(x, documentId=None), 'IdentityChanged')
        review(dict(a, target=b['target']), x, 'Stale')
        plan, competing, stale = review(a, x), review(a, y), review(b, y)
        self.assertEqual(self.cli('journal'), before)
        self.assertNotIn('private-history-', str(plan))
        linked(a, 'Missing')
        apply(dict(plan, request=dict(plan['request'], entry=y)), 'Stale')
        def move(location):
            m = json.loads(self.cli('move-review', location['tab'], location['tabRevision'], dest))
            self.cli('move', location['tab'], location['tabRevision'], location['space'], dest, m['layout'])
        folder = json.loads(self.cli('recovery-folder', 'review', *address(a), *guard))
        self.cli('recovery-folder', 'save', folder['review'], *guard, data=json.dumps(folder['request']).encode())
        move(b)
        apply(stale, 'Stale')
        linked(b, 'Missing')
        second = review(b, y)
        submit(names[0], 'never-follow-latest-in-session')
        submit('newer', 'wrong-conversation')
        apply(plan)
        apply(competing, 'Conflict')
        move(a)
        # Lose the acknowledgement: the consumer never reads the receipt.
        with sp.Popen([self.bin / 'gentrix', 'gents', 'link', second['review'], *guard], cwd=self.root,
                      stdout=sp.DEVNULL, stderr=sp.PIPE, stdin=sp.PIPE, env=self.env) as publish:
            _, err = publish.communicate(json.dumps(second['request']).encode(), timeout=10)
            self.assertEqual(publish.returncode, 0, err)
        self.assertEqual(json.loads(self.cli('inspect', second['request']['operation'])), {'gents_linked':second['request']})
        self.assertEqual(linked(a), plan['request'])
        self.assertEqual(linked(b), second['request'])
        for field, replacement in [('installation', '0' * 64), ('nodeDid', 'did:key:zother'),
                                   ('requesterDid', 'did:key:zother'), ('agentDid', 'did:key:zother'),
                                   ('sessionId', 'other'), ('createdAt', 'other')]:
            changed = dict(x['scope'], **{field: replacement})
            self.assertEqual(session_links(changed), dict(scope=changed, links=[]))
        for record in (plan['request'], second['request']):
            scope = record['entry']['scope']
            self.assertEqual(session_links(scope), dict(scope=scope, links=[record]))
        linked(dict(a, target=b['target']), 'Stale')
        linked(unlinked, 'Missing')
        def check(location, failure=None):
            body = self.cli('gents', 'link-check', *address(location), *guard, failure=failure)
            if not failure:
                return json.loads(body)
        check(dict(a, target=b['target']), 'Stale')
        check(unlinked, 'Missing')
        for location, expected in [(a, plan['request']), (b, second['request'])]:
            result = check(location)
            self.assertEqual(result['link'], expected)
            self.assertFalse(result['status']['terminal'])
            self.assertEqual(result['status']['lifecycle'], 'pending')
        query = dict(gents_link_check=dict(task=a['task'], target=a['target']))
        with self.assertRaises(EOFError):
            Events.connect(self, ['gents.link', 'gents.updates'])(**query)
        self.assertEqual(Events.connect(self, ['gents.link_check'])(**query), {'refused':'denied'})
        self.assertNotIn(names[0], self.cli('saved'))
        self.assertNotIn(names[1], self.cli('tabs'))
        self.assertEqual([self.query('sessions', 'show', n)['request_count'] for n in names], [2, 1])
        legacy = Events.connect(self, ['run.inspect'])
        self.assertEqual(legacy(inspect=dict(operation=plan['request']['operation'])), {'refused':'unsupported'})
        def activity(mode):
            env = dict(self.env, QT_QPA_PLATFORM='offscreen')
            if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
                env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
            refs = [json.dumps(dict(task=r['task'], space=r['space'], document=r['entry']['documentId'],
                                    session=r['entry']['scope']['sessionId'])) for r in (plan['request'], second['request'])]
            state = [self.status(p)['grants'] for p in panes]
            journal = self.cli('journal')
            sp.run([self.bin / 'gentrix-qt-test', '--linked-activity', mode, *refs], cwd=self.root, env=env,
                   timeout=30, check=True)
            self.assertEqual([self.status(p)['grants'] for p in panes], state)
            self.assertEqual(self.cli('journal'), journal)
            self.assertFalse((self.root / 'state/gentrix-desktop/request-reads').exists())
        coverage()
        activity('online')
        runtime.stop(self.server)
        self.configure(CLI)
        self.cli('park', a['tab'], '2', 'unlimited')
        coverage()
        activity('offline')
        after = self.cli('journal')
        apply(plan)
        apply(second)
        self.assertEqual(self.cli('journal'), after)
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        desk.rename(self.root / 'unmounted')
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.cli('gents', 'session-links', *guard, data=raw, failure='Stale')
        guard = current()
        checkpoint = json.loads(self.cli('desk'))['interrupted']
        raw = Events.connect(self, ['layout.interrupted', 'layout.references'])
        for location, history, directory in [(a, 'recorded', 'recorded'), (b, 'recorded', 'missing'), (unlinked, 'missing', 'missing')]:
            task, *target = address(location)
            facts = json.loads(self.cli('recovery-evidence', task, checkpoint['serial'], *target, *guard))['evidence']
            self.assertEqual(facts['references'], dict(gents=history, folder=directory))
            for private in [*names, x['documentId'], y['requestId'], 'private-history-', str(desk)]:
                self.assertNotIn(private, str(facts))
            self.assertNotIn('references', raw(interrupted=facts['key'])['interrupted'])
        self.assertEqual(json.loads(self.cli('recovery-folder', 'check', *address(a), *guard))['state'], 'missing')
        check(unlinked, 'Missing')
        check(a, 'RuntimeUnavailable')
        for location, expected in [(a, plan['request']), (b, second['request'])]:
            self.assertEqual(linked(location), expected)
            scope = expected['entry']['scope']
            self.assertEqual(session_links(scope), dict(scope=scope, links=[expected]))
            tab = next(t for t in checkpoint['layout']['tabs'] if t['id'] == location['tab'])
            self.assertEqual(tab['space'], dest)
            self.assertEqual(tab['root'], location['target'])
            self.assertEqual(json.loads(self.cli('inspect', expected['operation'])), dict(gents_linked=expected))
        linked(unlinked, 'Missing')
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertFalse(desk.exists())
        self.assertEqual(self.cli('journal'), after)
        self.cli('space-new', 'Live')
        self.cli('space-new', 'Another')
        after_edits = self.cli('journal')
        self.configure(CLI)
        live = json.loads(self.cli('tabs'))
        entry, = live['earlierLayouts']['entries']
        self.assertEqual(entry['instance'], checkpoint['layout']['instance'])
        for secret in [*names, x['documentId'], y['requestId'], 'private-history-', str(desk)]:
            self.assertNotIn(secret, str(live))
        for location, expected in [(a, plan['request']), (b, second['request'])]:
            task, *target = address(location)
            card = json.loads(self.cli('recovery-evidence', task, checkpoint['serial'], '--earlier', *target, *guard))
            self.assertEqual(card['evidence']['references']['gents'], 'recorded')
            self.assertEqual(json.loads(self.cli('observe', data=json.dumps(card['requests']['gents.link']).encode())), expected)
            self.assertEqual('layout.folder' in card['requests'], location == a)
            self.assertEqual(linked(location), expected)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(self.cli('journal'), after_edits)

    def test_desktop_map_request_picker_checks_older_document_without_marking_or_pairing(self):
        import bookmarks
        self.configure(CLI)
        pane = self.cli('open', '--', '/bin/sh', '-i')
        space = json.loads(self.cli('address', pane))['space']
        for _ in range(2):
            self.query('utils', 'debug', 'request', 'submit', '--content', 'never-in-the-picker',
                       '--no-wait', '--session-id', 'first')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = session['scope']
        page = json.loads(self.cli('gents', 'updates', json.dumps(scope)))
        newest, older = page['requests']
        expected = dict(scope=scope, requestId=older['requestId'], createdAt=older['createdAt'],
                        documentId=older['update']['documentId'])
        self.assertNotEqual(newest['requestId'], older['requestId'])
        bookmarks.imported(self)
        before = self.cli('journal')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--map-request', pane, older['requestId']], cwd=self.root,
               env=env, check=True, timeout=45)
        library = json.loads(self.cli('map', 'list'))
        self.assertEqual(library['bindings'], {bookmarks.FIRST: 'request'})
        self.assertEqual(json.loads(self.cli('map', 'inspect', bookmarks.FIRST, library['revision']))['binding'],
                         dict(request=dict(space=space, entry=expected)))
        self.assertEqual(json.loads(self.cli('gents', 'updates', json.dumps(scope))), page)
        self.assertEqual(self.cli('journal'), before)
        self.assertFalse((self.root / 'state/gentrix-desktop/request-reads').exists())

    def test_private_map_request_is_one_physical_document_not_a_session_or_task_link(self):
        import bookmarks
        self.configure(CLI)
        pane = self.cli('open', '--', '/bin/cat')
        space = json.loads(self.cli('address', pane))['space']
        def send(session):
            return self.query('utils', 'debug', 'request', 'submit', '--content', 'never-in-the-bookmark',
                              '--no-wait', '--session-id', session)['request_id']
        original, another = send('same'), send('same')
        send('elsewhere')
        scopes = {s['scope']['sessionId']: s['scope'] for s in json.loads(self.cli('gents', 'list'))['sessions']}
        scope = scopes['same']
        page = json.loads(self.cli('gents', 'updates', json.dumps(scope)))
        pins = {r['requestId']: dict(scope=scope, requestId=r['requestId'], createdAt=r['createdAt'],
                                    documentId=r['update']['documentId']) for r in page['requests']}
        key = pins[original]
        rev = bookmarks.imported(self)
        entry = bookmarks.FIRST
        before = self.status(pane), self.cli('journal')
        def propose(pin, *token, workspace=space, **kw):
            return json.loads(self.cli('map', 'bind' if token else 'review', entry, rev, 'request', workspace,
                                       '--stdin', *token, data=json.dumps(pin).encode(), **kw))
        def rejected(pin, *token, **kw):
            self.assertEqual(set(propose(pin, *token, **kw)), {'refused'})
        rejected(key, workspace='d' * 32, failure='workspace unavailable')
        for bad in (scope, {k:v for k,v in key.items() if k != 'documentId'}, dict(key, documentId=None),
                    dict(key, documentId=''), dict(key, extra='private')):
            rejected(bad, failure='Gentrix')
        for bad in (dict(key, documentId=pins[another]['documentId']), dict(key, createdAt=key['createdAt'] + 'x'),
                    dict(key, scope=scopes['elsewhere'])):
            rejected(bad, failure='Gents:')
        review = propose(key)
        expected = dict(request=dict(space=space, entry=key))
        self.assertEqual(review['binding'], expected)
        rejected(pins[another], review['review'], failure='changed')
        self.cli('map', 'bind', entry, rev, 'gents', space, '--stdin', review['review'], data=json.dumps(scope).encode(), failure='changed')
        self.assertEqual(json.loads(self.cli('map', 'list'))['bindings'], {})
        saved = propose(key, review['review'])['revision']
        self.cli('map', 'resolve', entry, rev, failure='changed')
        listing = json.loads(self.cli('map', 'list'))
        self.assertEqual(listing['bindings'], {entry: 'request'})
        self.assertNotIn(key['documentId'], str(listing))
        def resolve():
            result = json.loads(self.cli('map', 'resolve', entry, saved))
            self.assertEqual(set(result), {'request', 'status'})
            self.assertEqual(result['request'], expected['request'])
            self.assertNotIn('never-in-the-bookmark', str(result))
            self.assertGreater(int(result['status']['observedUnixMs']), 0)
            return result['status']
        self.assertFalse(resolve()['terminal'])
        self.query('utils', 'debug', 'request', 'interrupt', original, '--node-did', scope['nodeDid'], '--output', 'json')
        send('same')
        ended = resolve()
        self.assertTrue(ended['terminal'])
        self.assertEqual(ended['lifecycle'], 'interrupted')
        self.assertEqual((self.status(pane), self.cli('journal')), before)
        private = self.root / 'state/gentrix-desktop'
        self.assertFalse((private / 'request-reads').exists())
        self.assertNotIn(b'never-in-the-bookmark', (private / 'session-map').read_bytes())
        runtime.stop(self.server)
        self.cli('map', 'resolve', entry, saved, failure='RuntimeUnavailable')
        self.runtime.rename(self.root / 'old-runtime')
        self.start_installation()
        send('same')
        self.cli('map', 'resolve', entry, saved, failure='IdentityChanged')
        self.assertEqual(json.loads(self.cli('map', 'inspect', entry, saved))['binding'], expected)
        self.cli('map', 'forget', entry, saved)
        self.assertEqual(json.loads(self.cli('map', 'list'))['bindings'], {})

    def test_two_private_map_bookmarks_and_no_latest_session_fallback(self):
        import bookmarks
        self.configure(CLI)
        pane = self.cli('open', '--', '/bin/sh', '-i')
        space = json.loads(self.cli('address', pane))['space']
        for name in ['first', 'latest']:
            self.query('utils', 'debug', 'request', 'submit', '--content', 'never-display-' + name,
                       '--no-wait', '--session-id', name)
        scopes = {s['scope']['sessionId']: s['scope'] for s in json.loads(self.cli('gents', 'list'))['sessions']}
        first, latest = [json.dumps(scopes[name]) for name in ['first', 'latest']]
        rev = bookmarks.imported(self)
        a, b = bookmarks.FIRST, bookmarks.SECOND
        self.cli('map', 'review', a, rev, 'gents', 'e' * 32, first, failure='workspace unavailable')
        args = [b, rev, 'gents', space]
        token = json.loads(self.cli('map', 'review', *args, latest))['review']
        self.cli('map', 'bind', *args, first, token, failure='changed')
        stdin = [*args, '--stdin']
        self.assertEqual(json.loads(self.cli('map', 'review', *stdin, data=latest.encode().ljust(8192)))['review'], token)
        self.cli('map', 'bind', *stdin, token, data=first.encode(), failure='changed')
        for raw in (latest.encode().ljust(8193), b'{"sensitive-session-id":1}', b'{}', latest.encode() + b'\0',
                    b'{"sessionId":"another",' + latest.encode()[1:]):
            denied = sp.run([self.bin / 'gentrix', 'map', 'review', *stdin], input=raw,
                            env=self.env, cwd=self.root, capture_output=True, timeout=5)
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn('Invalid map', json.loads(denied.stdout)['refused'])
            self.assertNotIn(b'sensitive-session-id', denied.stdout + denied.stderr)
            self.assertNotIn(scopes['latest']['nodeDid'].encode(), denied.stdout + denied.stderr)
        self.assertEqual(json.loads(self.cli('map', 'list'))['bindings'], {})
        self.cli('map', 'bind', *stdin, token, data=latest.encode())
        bookmarks.window(self, pane, first)
        library = json.loads(self.cli('map', 'list'))
        self.assertNotIn('nodeDid', str(library))
        self.assertEqual(library['bindings'], {a: 'gents', b: 'gents'})
        for row, name in [(b, 'latest'), (a, 'first')]:
            result = json.loads(self.cli('map', 'resolve', row, library['revision']))
            self.assertTrue(result['gents']['exact'])
            session, = result['gents']['sessions']
            self.assertEqual(session['scope'], scopes[name])
            self.assertEqual(self.query('sessions', 'show', name)['request_count'], 1)
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        runtime.stop(self.server)
        self.cli('map', 'resolve', a, library['revision'], failure='RuntimeUnavailable')
        self.assertEqual(json.loads(self.cli('map', 'inspect', a, library['revision']))['binding'],
                         {'gents': {'space': space, 'scope': scopes['first']}})
        self.assertEqual(json.loads(self.cli('map', 'list')), library)

    def test_history_and_pending_keep_a_distinct_visible_record_across_writers(self):
        self.configure(CLI)
        for _ in range(28):
            self.query('utils', 'debug', 'request', 'submit', '--session-id', 'reading', '--no-wait',
                       '--content', 'same content')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = json.dumps(session['scope'])
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--gents-reading', json.dumps(owner), self.cli('gents', 'show', scope),
                CLI, ENDPOINT], cwd=self.root, env=env, timeout=30, check=True)
        history = json.loads(self.cli('gents', 'requests', scope))['requests']
        self.assertEqual(len(history), 29)
        self.assertEqual(sum(row['lifecycle'] == 'interrupted' for row in history), 2)
        self.assertEqual(len(json.loads(self.cli('gents', 'queue', scope))['entries']), 27)

    def test_physical_history_window_scope_interruption_and_empty_fork(self):
        self.configure(CLI)
        def submit(session):
            return self.query('utils', 'debug', 'request', 'submit', '--session-id', session, '--no-wait',
                              '--content', 'private-<command>-never-returned')['request_id']

        ids = {submit('a') for _ in range(3)}
        other = submit('b')
        scopes = {s['scope']['sessionId']: s['scope'] for s in json.loads(self.cli('gents', 'list'))['sessions']}
        a, b = scopes['a'], scopes['b']
        read = ['gents', 'requests', json.dumps(a)]
        for limit in ['0', '65', 'x']:
            self.cli(*read, '--limit', limit, failure='Invalid request limit')
        for key in a:
            wrong = dict(a, **{key: 'absent' if key == 'sessionId' else a[key] + 'x'})
            body = self.cli('gents', 'requests', json.dumps(wrong), failure='Gents:')
            self.assertEqual(set(json.loads(body)), {'refused'})
        page = json.loads(self.cli(*read, '--limit', '64'))
        self.assertEqual(page['scope'], a)
        self.assertEqual(page['sessionCount'], '3')
        self.assertFalse(page['limited'])
        self.assertEqual({r['requestId'] for r in page['requests']}, ids)
        self.assertNotIn(other, str(page))
        self.assertNotIn('never-returned', str(page))
        for row in page['requests']:
            self.assertEqual(set(row), {'requestId', 'lifecycle', 'admission', 'createdAt', 'claimedAt', 'origin', 'retries'})
            self.assertEqual((row['lifecycle'], row['admission'], row['origin'], row['retries']),
                             ('pending', 'client', 'interactive', '0'))
        window = json.loads(self.cli(*read, '--limit', '2'))
        self.assertEqual(window['requests'], page['requests'][:2])
        self.assertTrue(window['limited'])
        updates = json.loads(self.cli('gents', 'updates', json.dumps(a), '--limit', '2'))
        docs = [row.pop('update') for row in updates['requests']]
        self.assertEqual(updates, window)
        self.assertEqual(len({doc['documentId'] for doc in docs}), 2)
        self.assertTrue(all(doc['terminalizedAt'] is None for doc in docs))
        before, = json.loads(self.cli('gents', 'updates', json.dumps(b)))['requests']
        self.assertEqual(before['requestId'], other)
        self.assertIsNone(before['update']['terminalizedAt'])
        # Change lifecycle through the issuer, not through the read-only view.
        self.query('utils', 'debug', 'request', 'interrupt', other, '--node-did', b['nodeDid'], '--output', 'json')
        end = time.monotonic() + 5
        while True:
            row, = json.loads(self.cli('gents', 'requests', json.dumps(b)))['requests']
            self.assertEqual(row['requestId'], other)
            if row['lifecycle'] == 'interrupted':
                break
            self.assertLess(time.monotonic(), end, row)
        after, = json.loads(self.cli('gents', 'updates', json.dumps(b)))['requests']
        stamp = after.pop('update')
        self.assertEqual(after, row)
        self.assertEqual(stamp['documentId'], before['update']['documentId'])
        self.assertTrue(stamp['terminalizedAt'])
        sp.run([CLI, 'sessions', 'fork', '--from', 'b', '--at-user-turn', '0', '--requester-did', b['requesterDid'],
                '--node-did', b['nodeDid'], '--home', self.runtime, '--graphql', ENDPOINT], env=self.env, cwd=self.root,
               stdin=sp.DEVNULL, stdout=sp.DEVNULL, check=True, timeout=8)
        child, = [s['scope'] for s in json.loads(self.cli('gents', 'list'))['sessions'] if s['scope']['sessionId'] not in scopes]
        empty = json.loads(self.cli('gents', 'requests', json.dumps(child)))
        self.assertEqual(empty, dict(scope=child, sessionCount='0', limited=False, requests=[]))
        self.assertEqual(json.loads(self.cli('gents', 'updates', json.dumps(child))), empty)
        runtime.stop(self.server)
        self.assertEqual(json.loads(self.cli(*read, failure='RuntimeUnavailable')), {'refused': 'runtime_unavailable'})

    def test_desktop_gents_updates_follow_only_explicit_read_actions(self):
        self.configure(CLI)
        for _ in range(2):
            self.query('utils', 'debug', 'request', 'submit', '--session-id', 'notes', '--no-wait',
                       '--content', 'same private text')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = json.dumps(session['scope'])
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--gents-updates', json.dumps(owner), self.cli('gents', 'show', scope),
                CLI, ENDPOINT], cwd=self.root, env=env, timeout=45, check=True)
        page = self.cli('gents', 'updates', scope)
        self.assertEqual([row['lifecycle'] for row in json.loads(page)['requests']], ['interrupted', 'pending'])
        self.assertEqual(json.loads(self.cli('gents', 'read-state', data=page.encode()))['unread'], 2)
        self.assertEqual(len(json.loads(self.cli('gents', 'queue', scope))['entries']), 1)

    def test_local_update_marks_do_not_follow_new_completions_or_lagging_readers(self):
        self.configure(CLI)
        for _ in range(2):
            self.query('utils', 'debug', 'request', 'submit', '--session-id', 'private-room', '--no-wait',
                       '--content', 'never-in-the-mark')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = session['scope']
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        def updates():
            return json.loads(self.cli('gents', 'updates', json.dumps(scope), *guard))
        def local(page, failure=None):
            result = self.cli('gents', 'read-state', *guard, data=json.dumps(page).encode(), failure=failure)
            return None if failure else json.loads(result)
        def edit(row, revision, read, failure=None):
            result = self.cli('gents', 'mark-read' if read else 'mark-unread', revision, *guard,
                              data=json.dumps(dict(scope=scope, request=row)).encode(), failure=failure)
            if not failure:
                self.assertEqual(json.loads(result), dict(documentId=row['update']['documentId'], read=read))
        page = updates()
        x, y = page['requests']
        a, b = (r['update']['documentId'] for r in (x, y))
        record = self.root / 'state/gentrix-desktop/request-reads'
        initial = local(page)
        self.assertEqual(initial['unread'], 2)
        self.assertEqual(set(initial['marks']), {a, b})
        self.assertFalse(record.exists())
        rev_x, rev_y = (initial['marks'][doc]['revision'] for doc in (a, b))
        edit(x, rev_y, True, 'Stale')
        edit(x, rev_x, True)
        undo = local(page)['marks'][a]['revision']
        edit(y, rev_y, True)  # another window's original snapshot
        self.assertEqual(local(page)['unread'], 0)
        edit(x, undo, False)
        stored = record.read_bytes()
        for private in [a, b, x['requestId'], y['requestId'], scope['requesterDid'], 'private-room', 'never-in-the-mark']:
            self.assertNotIn(private.encode(), stored)
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        edit(x, rev_x, True, 'Stale')  # absence after undo is a new generation
        self.assertEqual(record.read_bytes(), stored)
        state = local(page)
        self.assertFalse(state['marks'][a]['read'])
        self.assertTrue(state['marks'][b]['read'])
        self.assertEqual(local(dict(page, requests=[y, x], sessionCount='9')), state)
        self.assertEqual(local(dict(page, scope=dict(scope, createdAt='other')))['unread'], 2)
        self.assertEqual(local(dict(page, requests=[dict(y, lifecycle='processing')]))['unread'], 0)
        self.assertEqual(local(dict(page, requests=[dict(y, update=dict(y['update'], documentId='other'))]))['unread'], 1)
        self.query('utils', 'debug', 'request', 'interrupt', y['requestId'], '--node-did', scope['nodeDid'], '--output', 'json')
        fresh = updates()
        finished, = [r for r in fresh['requests'] if r['requestId'] == y['requestId']]
        self.assertEqual(finished['lifecycle'], 'interrupted')
        self.assertEqual(local(fresh)['unread'], 2)
        self.assertEqual(local(page), state)  # the covered view never fetched or acknowledged the finish
        edit(y, state['marks'][b]['revision'], False, 'Stale')
        edit(finished, state['marks'][b]['revision'], True, 'Stale')
        self.assertEqual(record.read_bytes(), stored)
        edit(finished, local(fresh)['marks'][b]['revision'], True)
        final = local(fresh)
        self.assertEqual(final['unread'], 1)
        self.assertTrue(final['marks'][b]['read'])
        self.assertFalse(final['marks'][a]['read'])
        self.assertEqual(local(dict(fresh, requests=[dict(finished, update=dict(finished['update'], terminalizedAt='other'))]))['unread'], 1)
        content = record.read_bytes()
        record.write_bytes(content[:-1])
        local(fresh, 'damaged')
        edit(finished, final['marks'][b]['revision'], False, 'damaged')
        self.assertEqual(record.read_bytes(), content[:-1])
        record.write_bytes(content)
        runtime.stop(self.server)
        self.assertEqual(local(fresh), final)
        edit(finished, final['marks'][b]['revision'], False, 'RuntimeUnavailable')
        self.assertEqual(record.read_bytes(), content)

    def test_private_json_pins_never_downgrade_to_a_session_or_newer_request(self):
        self.configure(CLI)
        def submit(text):
            return self.query('utils', 'debug', 'request', 'submit', '--no-wait', '--session-id', 'sensitive',
                              '--content', text)['request_id']
        first = submit('original private input')
        latest = submit('newer private input')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = session['scope']
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        def read(verb, value, *args, **kw):
            data = value if isinstance(value, bytes) else json.dumps(value).encode()
            return json.loads(self.cli('gents', verb, '--stdin', *args, *guard, data=data, **kw))
        pin = json.dumps(scope).encode()
        self.assertEqual(read('show', pin.ljust(8192))['sessions'], [session])
        for verb in ('questions', 'queue', 'requests'):
            self.assertEqual(read(verb, scope), json.loads(self.cli('gents', verb, pin.decode())))
        page = read('updates', scope, '--limit', '1')
        self.assertTrue(page['limited'])
        # rc8 breaks same-second ties by request ID, not submission order.
        rows = read('updates', scope)['requests']
        self.assertEqual(page['requests'], rows[:1])
        inputs = {first: 'original private input', latest: 'newer private input'}
        self.assertEqual({row['requestId'] for row in rows}, set(inputs))
        for row in rows:
            request = row['requestId']
            key = dict(scope=scope, requestId=request, createdAt=row['createdAt'], documentId=row['update']['documentId'])
            self.assertEqual(read('message', key)['content'], inputs[request])
        for verb in ('message', 'reply', 'tools', 'usage'):
            self.assertEqual(read(verb, dict(key, documentId=key['documentId'] + 'x'), failure='IdentityChanged'),
                             {'refused': 'identity_changed'})
        invalid = json.dumps(key).encode()
        for verb, data, rest in [
            ('show', pin.ljust(8193), []), ('queue', b'', []), ('updates', pin + pin, []),
            ('message', invalid, ['--document', key['documentId']]), ('message', invalid, [first, key['createdAt']]),
            ('message', json.dumps(dict(key, documentId=None)).encode(), []),
            ('message', invalid[:-1] + b',"requestId":"private-extra-value"}', []),
            ('question', invalid, []), ('show', pin[:-1] + b',"private-extra-field":true}', []),
        ]:
            result = sp.run([self.bin / 'gentrix', 'gents', verb, '--stdin', *rest, *guard], input=data,
                            capture_output=True, env=self.env, cwd=self.root, timeout=8)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b'')
            self.assertNotIn(b'private-extra', result.stderr)
            self.assertNotIn(first.encode(), result.stderr)
        self.assertFalse((self.root / 'state/gentrix-desktop/request-reads').exists())

    def test_exact_private_message_unicode_pages_limits_and_issuer_changes(self):
        self.configure(CLI)
        def submit(session, text):
            return self.query('utils', 'debug', 'request', 'submit', '--session-id', session, '--no-wait',
                              '--content', text)['request_id']
        prefix = 'field-boundary-' + 'x' * 1984 + '界\n\u009b\u202e\x1b[2J'
        text = prefix + 'a' * (32768 - len(prefix.encode()))
        key = submit('first', text)
        big = submit('first', text + '!')
        other = submit('second', 'elsewhere-not-in-first')
        scopes = {s['scope']['sessionId']: s['scope'] for s in json.loads(self.cli('gents', 'list'))['sessions']}
        scope = scopes['first']
        history = self.cli('gents', 'requests', json.dumps(scope))
        self.assertNotIn('field-boundary-', history)
        records = {r['requestId']: r['createdAt'] for r in json.loads(history)['requests']}
        def read(pin=scope, request=key, created=records[key], **kw):
            return self.cli('gents', 'message', json.dumps(pin), request, created, **kw)
        actual = read()
        self.assertFalse(any(c in actual for c in '\x1b\u009b\u202e'))
        self.assertEqual(json.loads(actual), dict(key=dict(scope=scope, requestId=key, createdAt=records[key]),
                                                 lifecycle='pending', content=text))
        for args, issue in [({'request': big, 'created': records[big]}, 'limit'),
                            ({'request': other}, 'request_unavailable'),
                            ({'pin': scopes['second']}, 'request_unavailable'),
                            ({'created': records[key] + 'x'}, 'identity_changed'),
                            ({'pin': dict(scope, requesterDid=scope['requesterDid'] + 'x')}, 'identity_changed')]:
            self.assertEqual(json.loads(read(**args, failure='Gents:')), {'refused': issue})
        self.query('utils', 'debug', 'request', 'interrupt', other, '--node-did', scope['nodeDid'], '--output', 'json')
        second = scopes['second']
        deadline = time.monotonic() + 5
        while True:
            row, = json.loads(self.cli('gents', 'requests', json.dumps(second)))['requests']
            if row['lifecycle'] == 'interrupted':
                break
            self.assertLess(time.monotonic(), deadline, row)
        observed = json.loads(read(second, other, row['createdAt']))
        self.assertEqual((observed['lifecycle'], observed['content']), ('interrupted', 'elsewhere-not-in-first'))
        reply = json.loads(self.cli('gents', 'reply', json.dumps(second), other, row['createdAt']))
        self.assertEqual((reply['lifecycle'], reply['message']), ('interrupted', None))
        self.assertIn(reply['selection'], ('loading', 'terminal_no_message'))
        self.assertNotIn('elsewhere-not-in-first', str(reply))
        self.assertEqual(self.query('sessions', 'show', 'first')['request_count'], 2)
        runtime.stop(self.server)
        self.assertEqual(json.loads(read(failure='RuntimeUnavailable')), {'refused': 'runtime_unavailable'})

    def test_physical_queue_limit_cross_session_and_empty_after_interrupt(self):
        self.configure(CLI)
        def send(session):
            return self.query('utils', 'debug', 'request', 'submit', '--session-id', session, '--no-wait',
                              '--content', 'private-dupe')['request_id']
        single = send('other')
        first = self.query('utils', 'debug', 'request', 'submit', '--session-id', 'queue', '--no-wait',
                           '--content', 'private-dupe-original')['request_id']
        scopes = {s['scope']['sessionId']: s['scope'] for s in json.loads(self.cli('gents', 'list'))['sessions']}
        a, b = scopes['queue'], scopes['other']
        def observe(scope, **kw):
            return json.loads(self.cli('gents', 'queue', json.dumps(scope), **kw))
        self.assertEqual(observe(dict(b, agentDid=a['agentDid'] + 'x'), failure='IdentityChanged'),
                         {'refused': 'identity_changed'})
        other, = observe(b)['entries']
        self.assertEqual(other['requestId'], single)
        self.query('utils', 'debug', 'request', 'interrupt', single, '--node-did', b['nodeDid'], '--output', 'json')
        self.assertEqual(observe(b), {'scope': b, 'entries': []})
        row, = observe(a)['entries']
        self.assertEqual(row['requestId'], first)
        self.assertEqual(set(row), {'requestId', 'createdAt', 'documentId', 'group'})
        message = ('gents', 'message', json.dumps(a), first, row['createdAt'], '--document')
        self.assertEqual(json.loads(self.cli(*message, other['documentId'], failure='IdentityChanged')),
                         {'refused': 'identity_changed'})
        self.assertEqual(json.loads(self.cli(*message, row['documentId']))['content'], 'private-dupe-original')
        pane = self.cli('open', '--', '/bin/cat')
        location = json.loads(self.cli('address', pane))
        owner = location['target']['instance']
        args = ['task:' + location['task'], '--target', json.dumps(location['target']), '--instance', owner['boot'], owner['keeper']]
        key = dict(scope=a, requestId=first, createdAt=row['createdAt'], documentId=row['documentId'])
        plan = json.loads(self.cli('gents', 'link-review', *args, data=json.dumps(key).encode()))
        self.cli('gents', 'link', plan['review'], *args[-3:], data=json.dumps(plan['request']).encode())
        ids = {send('queue') for _ in range(63)} | {first}
        page = observe(a)
        self.assertNotIn('private-dupe', str(page))
        self.assertEqual({e['requestId'] for e in page['entries']}, ids)
        expected = self.query('utils', 'debug', 'request', 'pending', '--session-id', 'queue',
                              '--node-did', a['nodeDid'], '--output', 'json')['entries']
        self.assertEqual([e['documentId'] for e in page['entries']], [e['request_doc_id'] for e in expected])
        self.assertEqual({e['group'] for e in page['entries']}, {1})
        send('queue')
        self.assertEqual(observe(a, failure='Limit'), {'refused': 'limit'})
        recent = json.loads(self.cli('gents', 'updates', json.dumps(a), '--limit', '64'))
        self.assertTrue(recent['limited'])
        import bookmarks
        rev = bookmarks.imported(self)
        pin = json.dumps(key).encode()
        ref = [bookmarks.FIRST, rev, 'request', location['space'], '--stdin']
        digest = json.loads(self.cli('map', 'review', *ref, data=pin))['review']
        saved = json.loads(self.cli('map', 'bind', *ref, digest, data=pin))['revision']
        result = json.loads(self.cli('map', 'resolve', bookmarks.FIRST, saved))
        self.assertEqual(result['request'], dict(space=location['space'], entry=key))
        self.assertEqual(result['status']['lifecycle'], 'pending')
        self.assertNotIn(first, [r['requestId'] for r in recent['requests']])
        older = json.loads(self.cli('gents', 'link-check', *args))
        self.assertEqual(older['link']['entry'], key)
        self.assertEqual(older['status']['lifecycle'], 'pending')
        self.assertNotIn('private-dupe', str(older))
        ref = dict(task=location['task'], space=location['space'], document=key['documentId'], session=a['sessionId'])
        before = self.cli('journal'), self.status(pane)
        sp.run([self.bin / 'gentrix-qt-test', '--linked-activity', 'limited', json.dumps(ref)],
               cwd=self.root, env=dict(self.env, QT_QPA_PLATFORM='offscreen'), timeout=20, check=True)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--map-older', pane, json.dumps(key)], cwd=self.root,
               env=env, timeout=30, check=True)
        self.assertEqual((self.cli('journal'), self.status(pane)), before)
        self.assertFalse((self.root / 'state/gentrix-desktop/request-reads').exists())

    def running_agent(self):
        # The published issuer applies signed queue edits through an active
        # agent worker. Keep inference in its own scratch home on loopback.
        base = Path(os.environ['GENTRIX_TEST_GENTS_MODEL']).resolve()
        for path, digest in [('ll/llama-server', '67a1301576e257d73878a8a4a04270d25951866c8de632059a116799a6a008b7'),
                             ('q.gguf', '74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db')]:
            with (base / path).open('rb') as f:
                self.assertEqual(hashlib.file_digest(f, 'sha256').hexdigest(), digest)
        home = self.root / 'inference'
        home.mkdir(mode=0o700)
        model = sp.Popen([base / 'll/llama-server', '--model', base / 'q.gguf', '--alias', 'local', '--host', '127.0.0.1',
                          '--port', '8080', '--ctx-size', '12288', '--parallel', '1', '--threads', '4', '--threads-batch',
                          '4', '--seed', '2', '--temp', '0', '--predict', '128', '--no-webui'], cwd=home,
                         env=dict(PATH='/usr/bin', HOME=str(home), LD_LIBRARY_PATH=str(base / 'll')),
                         stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        self.addCleanup(runtime.stop, model)
        end = time.monotonic() + 15
        while True:
            self.assertIsNone(model.poll())
            self.assertLess(time.monotonic(), end, 'llama-server did not become ready')
            try:
                with urlopen('http://127.0.0.1:8080/health', timeout=1) as response:
                    if json.load(response)['status'] == 'ok':
                        break
            except HTTPError as error:
                error.close()
                if error.code != 503:
                    raise
            except OSError:
                pass
            time.sleep(.1)
        runtime.stop(self.server)
        self.start_server(1)
        return model

    def mailbox(self, *args):
        return self.query('automation', 'mailbox', *args, '--output', 'json')

    def await_request(self, request_id, expected):
        deadline = time.monotonic() + 35
        while True:
            rows = self.query('utils', 'data', 'query', 'find', '--collection', 'AgentRequest',
                              '--allow-collection', 'AgentRequest', '--filter', json.dumps({'request_id': {'_eq': request_id}}),
                              '--field', 'terminalized_at', '--field', 'lifecycle_state', '--field', 'failure_reason')['results']
            if rows:
                row, = rows
                if row['terminalized_at']:
                    self.assertEqual(row['lifecycle_state'], expected, row)
                    return row
            self.assertLess(time.monotonic(), deadline, rows)
            time.sleep(.25)

    def completed_usage(self, pin, ident, stamp):
        # Observe all calls only in this private fixture, to catch inclusion of
        # the separate title audit (same session and agent, different requester).
        fields = ('_docID', 'request_id', 'request_doc_id', 'call_id', 'call_kind', 'model_name', 'session_id',
                  'prompt_tokens', 'completion_tokens', 'cached_input_tokens', 'provider_total_tokens')
        observed = self.query('utils', 'data', 'query', 'find', '--collection', 'InferenceCall',
                              *[arg for key in fields for arg in ('--field', key)])['results']
        own = {r['call_id']: r for r in observed if r['request_id'] == ident}
        self.assertTrue(own)
        self.assertTrue(any(r['request_id'] != ident and r['session_id'] == json.loads(pin)['sessionId']
                            and r['call_kind'] == 'oneoff' for r in observed))
        doc = next(iter(own.values()))['request_doc_id']
        command = ['gents', 'usage', pin, ident, stamp, '--document', doc]
        start = time.time_ns() // 1_000_000
        page = json.loads(self.cli(*command))
        self.assertLessEqual(start, int(page['observedUnixMs']))
        self.assertLessEqual(int(page['observedUnixMs']), time.time_ns() // 1_000_000)
        self.assertEqual(page['key'], dict(scope=json.loads(pin), requestId=ident, createdAt=stamp, documentId=doc))
        self.assertEqual((page['lifecycle'], page['documentId']), ('completed', doc))
        self.assertCountEqual([c['callId'] for c in page['calls']], own)
        total = 0
        for call in page['calls']:
            raw = own[call['callId']]
            self.assertEqual(call['documentId'], raw['_docID'])
            self.assertEqual(call['model'], raw['model_name'])
            self.assertEqual(call['coverage'], 'complete')
            for field, column in [('input', 'prompt_tokens'), ('output', 'completion_tokens'),
                                  ('cacheRead', 'cached_input_tokens'), ('providerTotal', 'provider_total_tokens')]:
                self.assertEqual(call[field], None if raw[column] is None else str(raw[column]))
            total += raw['prompt_tokens'] + raw['completion_tokens']
        self.assertEqual(page['observedTokens'], str(total))
        return page

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_private_reply_only_for_selected_assistant_message(self):
        self.configure(CLI)
        self.running_agent()
        request = self.query('utils', 'debug', 'request', 'submit', '--content',
                             'What is the capital of France? Answer with just a word.',
                             '--session-id', 'tiny', '--no-wait')
        ident = request['request_id']
        self.await_request(ident, 'completed')
        canonical = self.query('utils', 'debug', 'response', 'show', '--node-did', request['node_did'],
                               '--request-id', ident)
        output = canonical['output']
        self.assertEqual(output['kind'], 'terminal_message')
        text = output['presentation']['body_markdown']
        self.assertTrue(text.strip())
        meta = canonical['request']
        doc = meta['request_doc_id']
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = session['scope']
        pin = json.dumps(scope)
        rows = json.loads(self.cli('gents', 'requests', pin))['requests']
        row, = [r for r in rows if r['requestId'] == ident]
        self.assertNotIn('content', row)
        evidence, = json.loads(self.cli('gents', 'updates', pin))['requests']
        self.assertEqual(evidence.pop('update'), dict(documentId=doc, terminalizedAt=meta['terminalized_at']))
        self.assertEqual(evidence, row)
        command = ['gents', 'reply', pin, ident, row['createdAt']]
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        read = json.loads(self.cli(*command, '--document', doc, *guard))
        self.assertEqual(read, dict(key=dict(scope=scope, requestId=ident, createdAt=row['createdAt'], documentId=doc),
                                    documentId=doc, lifecycle='completed', terminalizedAt=meta['terminalized_at'],
                                    selection='terminal_message', message=dict(content=text, partial=False, recovered=False,
                                    sequence=output['header']['sequence'], createdAt=output['header']['created_at'])))
        for wrong in [command + ['--document', doc + 'x'], command[:-1] + [row['createdAt'] + 'x'],
                      ['gents', 'reply', json.dumps(dict(scope, requesterDid='other')), *command[3:]]]:
            self.assertEqual(json.loads(self.cli(*wrong, failure='IdentityChanged')), {'refused': 'identity_changed'})
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        usage = self.completed_usage(pin, ident, row['createdAt'])
        call, = usage['calls']
        self.assertEqual(call['model'], 'local')
        self.assertIsNone(call['limitTokens'])
        self.assertNotIn('capital of France', str(usage))
        self.assertEqual(json.loads(self.cli('gents', 'usage', pin, ident, row['createdAt'], '--document', doc + 'x',
                                             *guard, failure='IdentityChanged')), {'refused': 'identity_changed'})
        (self.root / 'expected-usage').write_text(json.dumps(usage))
        (self.root / 'expected-reply').write_text(text)
        sp.run([self.bin / 'gentrix-qt-test', '--gents-reply', json.dumps(owner),
                self.cli('gents', 'show', pin, *guard), ident], env=env, cwd=self.root, check=True, timeout=30)
        self.assertEqual(self.query('sessions', 'show', 'tiny')['request_count'], 1)

    def ask(self, question):
        import gents_mailbox
        self.configure(CLI)
        gents_mailbox.start(self, CLI, ENDPOINT, question)
        request = self.query('utils', 'debug', 'request', 'submit', '--session-id', 'focus', '--no-wait',
                             '--content', 'Please ask using mailbox which file I want to review.')
        self.await_request(request['request_id'], 'completed')
        item, = self.mailbox('list')
        self.assertEqual([item[k] for k in ('source_kind', 'status', 'kind', 'action', 'session_id', 'request_id')],
                         ['agent', 'open', 'ask', 'start_request', 'focus', request['request_id']])
        doc = item['_docID']
        self.assertEqual(self.mailbox('show', doc), item)
        self.assertEqual(item['title'], 'Local review')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = session['scope']
        pin = json.dumps(scope)
        key = dict(documentId=doc, requestId=item['request_id'], createdAt=item['created_at'],
                   updatedAt=item['updated_at'], deadlineAt=item['deadline_at'])
        listing = self.cli('gents', 'questions', pin)
        self.assertNotIn(item['title'], listing)
        self.assertNotIn(question['prompt'], listing)
        self.assertEqual(json.loads(listing), dict(scope=scope, questions=[key]))
        read = ['gents', 'question', pin, doc, item['updated_at']]
        source = json.dumps([item[k] for k in ('title', 'summary', 'payload', 'request_id')],
                            ensure_ascii=False, separators=(',', ':'))
        expected = dict(version=question['version'], prompt=question['prompt'], multiSelect=False,
                        allowFreeText=question.get('allow_free_text', False), optional=False, recommendedOrder=None,
                        options=[dict(option, description=None, prompt=None) for option in question['options']])
        self.assertEqual(json.loads(self.cli(*read)), dict(scope=scope, item=key, title=item['title'],
                         summary=item['summary'], sourceHash='sha256:' + hashlib.sha256(source.encode()).hexdigest(),
                         question=expected))
        return item, read

    def link_task(self, location, key, guard):
        plan = json.loads(self.cli('gents', 'link-review', 'task:' + location['task'], '--target',
                                   json.dumps(location['target']), *guard, data=json.dumps(key).encode()))
        saved = json.loads(self.cli('gents', 'link', plan['review'], *guard, data=json.dumps(plan['request']).encode()))
        self.assertEqual(saved, plan['request'])
        return {k: saved[k] for k in ('operation', 'task', 'target', 'tab', 'space')}

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_question_origin_is_the_open_revision_not_the_last_turn_or_a_preferred_pane(self):
        first, _ = self.ask(dict(version=1, prompt='Which file?',
                                 options=[dict(id='one', label='Notes'), dict(id='two', label='Index')]))
        route, = json.loads(self.cli('gents', 'inbox'))['questions']
        self.assertEqual(route['item']['documentId'], first['_docID'])
        later = self.query('utils', 'debug', 'request', 'submit', '--session-id', 'focus', '--no-wait',
                           '--content', 'Say hello.')
        self.await_request(later['request_id'], 'completed')
        page = json.loads(self.cli('gents', 'updates', json.dumps(route['scope'])))
        def key(request):
            row, = [r for r in page['requests'] if r['requestId'] == request]
            return dict(scope=page['scope'], requestId=request, createdAt=row['createdAt'], documentId=row['update']['documentId'])
        original = key(first['request_id'])
        self.assertNotEqual(original['documentId'], first['_docID'])
        places = [json.loads(self.cli('address', self.cli('open', '--purpose', 'Same', '--', '/bin/cat'))) for _ in range(3)]
        owner = places[0]['target']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        links = []
        def origin(entry=route, failure=None):
            before = self.cli('journal')
            start = time.time_ns() // 1_000_000
            seen = json.loads(self.cli('gents', 'origin', *guard, data=json.dumps(entry).encode(), failure=failure))
            if not failure:
                stamp = int(seen.pop('observedUnixMs'))
                self.assertLessEqual(start, stamp)
                self.assertLessEqual(stamp, time.time_ns() // 1_000_000)
                self.assertEqual(seen, dict(question=route['item'], request=original,
                                            links=sorted(links, key=lambda link: link['operation'])))
            self.assertEqual(self.cli('journal'), before)
            return seen
        later_link = self.link_task(places[0], key(later['request_id']), guard)
        origin()
        links.append(self.link_task(places[1], original, guard))
        origin()
        dest = self.cli('space-new', 'Moved')
        place = places[1]
        move = json.loads(self.cli('move-review', place['tab'], place['tabRevision'], dest))
        self.cli('move', place['tab'], place['tabRevision'], place['space'], dest, move['layout'])
        links.append(self.link_task(places[2], original, guard))
        origin()
        self.configure(CLI)
        origin()
        for name in ('documentId', 'updatedAt', 'createdAt', 'requestId', 'deadlineAt'):
            changed = dict(route, item=dict(route['item'], **{name: 'other'}))
            self.assertEqual(origin(changed, 'QuestionChanged'), {'refused': 'question_changed'})
        self.assertEqual(origin(dict(route, scope=dict(route['scope'], requesterDid='did:key:zother')), 'IdentityChanged'),
                         {'refused': 'identity_changed'})
        self.assertEqual(self.mailbox('list'), [first])
        self.assertEqual(json.loads(self.cli('gents', 'updates', json.dumps(route['scope']))), page)
        other = places[2]
        split = self.cli('split', other['target']['pane'], 'right', other['tabRevision'], '--', '/bin/cat')
        links.append(self.link_task(json.loads(self.cli('address', split)), original, guard))
        self.cli('park', places[0]['tab'], '1', 'unlimited')
        self.cli('park', other['tab'], '2', '600')
        layout = json.loads(self.cli('tabs'))['layout']
        held, = [tab for tab in layout['tabs'] if tab['id'] == other['tab']]
        before = [self.status(p)['grants'] for p in (other['target']['pane'], split)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--shelf-questions', places[0]['tab'], held['id'], held['revision'],
                held['hold']['operation'], first['_docID']], cwd=self.root, env=env, timeout=25, check=True)
        after = json.loads(self.cli('tabs'))['layout']
        for tab in layout['tabs']:
            if tab != held:
                self.assertIn(tab, after['tabs'])
        replacement, = [tab for tab in after['tabs'] if tab['id'] == held['id']]
        self.assertNotEqual(held['hold']['operation'], replacement['hold']['operation'])
        self.assertEqual(replacement['root'], held['root'])
        self.assertEqual(replacement['splits'], held['splits'])
        self.assertEqual([self.status(p)['grants'] for p in (other['target']['pane'], split)], before)
        self.assertEqual(self.mailbox('list'), [first])
        sp.run([self.bin / 'gentrix-qt-test', '--shelf-question-return', places[0]['tab'], replacement['id'],
                replacement['revision'], replacement['hold']['operation'], first['_docID']],
               cwd=self.root, env=env, timeout=25, check=True)
        remaining, = json.loads(self.cli('parked'))['layout']['tabs']
        self.assertEqual(remaining['id'], places[0]['tab'])
        self.assertEqual(self.mailbox('list'), [first])
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.cli('gents', 'origin', *guard, data=json.dumps(route).encode(), failure='Stale')
        current = json.loads(self.cli('describe'))['instance']
        guard = ['--instance', current['boot'], current['keeper']]
        origin()
        self.assertEqual(json.loads(self.cli('list')), [])
        runtime.stop(self.server)
        self.assertEqual(origin(failure='RuntimeUnavailable'), {'refused': 'runtime_unavailable'})
        saved = json.loads(self.cli('gents', 'session-links', *guard, data=json.dumps(route['scope']).encode()))
        self.assertEqual(saved['scope'], route['scope'])
        self.assertEqual([row['operation'] for row in saved['links']], sorted(l['operation'] for l in [*links, later_link]))
        for row in saved['links']:
            self.assertEqual(row['entry'], key(later['request_id']) if row['task'] == later_link['task'] else original)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_question_task_preview_follows_only_the_exact_occupant_and_returns_to_draft(self):
        import layout
        question, _ = self.ask(dict(version=1, prompt='Which file?',
                                    options=[dict(id='one', label='Notes'), dict(id='two', label='Index')]))
        route, = json.loads(self.cli('gents', 'inbox'))['questions']
        page = json.loads(self.cli('gents', 'updates', json.dumps(route['scope'])))
        turn, = page['requests']
        key = dict(scope=page['scope'], requestId=turn['requestId'], createdAt=turn['createdAt'],
                   documentId=turn['update']['documentId'])
        def shell():
            return self.cli('open', '--purpose', 'Same', '--', '/bin/sh', '-i')
        origin = self.cli('open', '--purpose', 'Same', '--', '/bin/sh', '-c',
                          r"printf '\033]7501;state=blocked\007waiting'; exec /bin/sh -i")
        self.cli('wait-output', origin, '3', '--screen', 'waiting')
        parked = shell()
        folder = self.root / 'checked folder'
        folder.mkdir()
        project = self.cli('project-add', folder, json.loads(self.cli('project-review', folder))['review'])
        moved = self.cli('project-open', project, json.loads(self.cli('address', origin))['space'])
        removed = self.cli('split', parked, 'right', '1', '--purpose', 'Same', '--', '/bin/sh', '-i')
        owner = self.status(origin)['target']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        for pane in (moved, parked, removed):
            self.link_task(json.loads(self.cli('address', pane)), key, guard)
        self.cli('send', removed, data=b'echo private-removed; exit\n')
        self.cli('wait', removed, '3')
        place = json.loads(self.cli('address', parked))
        tab = next(t for t in json.loads(self.cli('tabs'))['layout']['tabs'] if t['id'] == place['tab'])
        terminal, process, _ = layout.Layout.review(self, tab, removed, command='close-pane')
        os.write(terminal, f'close {removed}\n'.encode())
        change = json.loads(process.communicate(timeout=4)[0])['changed']
        self.assertEqual(change['closed'], removed)
        self.cli('park', place['tab'], change['revision'], 'unlimited')
        place = json.loads(self.cli('address', moved))
        dest = self.cli('space-new', 'Moved')
        plan = json.loads(self.cli('move-review', place['tab'], place['tabRevision'], dest))
        self.cli('move', place['tab'], place['tabRevision'], place['space'], dest, plan['layout'])
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        def visit(source, mode):
            sp.run([self.bin / 'gentrix-qt-test', '--gents-origin', source, mode, moved, parked, removed,
                    question['_docID'], key['documentId']], cwd=self.root, env=env, timeout=35, check=True)
            self.assertEqual(self.mailbox('list'), [question])
            self.assertEqual(json.loads(self.cli('gents', 'read-state', data=json.dumps(page).encode()))['unread'], 1)
        before = [self.status(p)['grants'] for p in (moved, parked)]
        rev = json.loads(self.cli('tabs'))['layout']['revision']
        command = ['gents', 'inbox', '--tasks', '--layout']
        def projection():
            return json.loads(self.cli(*command, rev, *guard))
        journal = self.cli('journal')
        report = projection()
        row, = report['active']
        self.assertRegex(row['key'], r'^[0-9a-f]{64}$')
        self.assertCountEqual(row['tasks'], [json.loads(self.cli('address', p))['task'] for p in (moved, parked)])
        self.assertEqual(report, dict(instance=owner, revision=rev, active=[row], snoozed=0))
        grouped = json.loads(self.cli('gents', 'linked-sessions', '--layout', rev, *guard))
        session, = grouped['sessions']
        self.assertEqual(session['scope'], route['scope'])
        self.assertCountEqual(session['tasks'], row['tasks'])
        for secret in (question['_docID'], question['request_id'], key['documentId'], 'Which file?', 'checked folder', removed):
            self.assertNotIn(secret, str(report))
        self.assertEqual(self.cli('journal'), journal)
        self.cli(*command, plan['layout'], *guard, failure='Stale')
        self.cli(*command, rev, '--instance', owner['boot'], 'f' * 32, failure='Stale')
        self.cli(*command, rev, failure='Gentrix')
        raw = json.dumps(route).encode()
        state = json.loads(self.cli('gents', 'attention', data=json.dumps([route]).encode()))
        saved = json.loads(self.cli('gents', 'snooze', '600', state['revision'], *guard, data=raw))
        self.assertEqual(projection(), dict(report, snoozed=1, active=[]))
        self.cli('gents', 'restore-question', saved['revision'], *guard, data=raw)
        self.assertEqual(projection(), report)
        batch = dict(changes=[dict(project=project, root=str(folder), visibility='archived')])
        archived = json.loads(self.cli('project-visibility', 'none', *guard, data=json.dumps(batch).encode()))
        self.assertEqual(projection(), report)
        delivery = dict(roots=[dict(project=project, root=str(folder))], columns=[dict(name='Delivered', projects=[project])])
        self.cli('project-board', archived['revision'], *guard, data=json.dumps(delivery).encode())
        self.assertEqual(projection(), report)
        visit(origin, 'live')
        self.assertEqual((self.root / 'origin-proof').read_text(), 'kept-draft\n')
        self.assertEqual([self.status(p)['grants'] for p in (moved, parked)], before)
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        new = shell()
        self.cli(*command, rev, *guard, failure='Stale')
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        rev = layout['revision']
        guard = ['--instance', owner['boot'], owner['keeper']]
        self.assertEqual(projection(), dict(instance=owner, revision=rev, active=[dict(row, tasks=[])], snoozed=0))
        self.assertEqual(json.loads(self.cli('gents', 'linked-sessions', '--layout', rev, *guard)),
                         dict(instance=owner, revision=rev, sessions=[]))
        visit(new, 'earlier')
        only, = json.loads(self.cli('list'))
        self.assertEqual(only['target']['pane'], new)
        runtime.stop(self.server)
        self.assertEqual(json.loads(self.cli(*command, rev, *guard, failure='RuntimeUnavailable')),
                         {'refused': 'runtime_unavailable'})

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_matching_questions_follow_the_filtered_panes_not_the_selected_pane(self):
        self.ask(dict(version=1, prompt='Which file?',
                      options=[dict(id='one', label='Notes'), dict(id='two', label='Index')]))
        request = self.query('utils', 'debug', 'request', 'submit', '--session-id', 'second', '--no-wait',
                             '--content', 'Please ask using mailbox which file I want to review.')
        self.await_request(request['request_id'], 'completed')
        pane = self.cli('open', '--purpose', 'First review', '--', '/bin/cat')
        other = self.cli('open', '--space', self.cli('space-new', 'Other'), '--purpose', 'Second review', '--', '/bin/cat')
        original = self.status(other)['grants']
        layout = json.loads(self.cli('tabs'))['layout']
        guard = ['--instance', layout['instance']['boot'], layout['instance']['keeper']]
        routes = json.loads(self.cli('gents', 'inbox', *guard))['questions']
        pages = []
        for target, route in zip((pane, other), routes, strict=True):
            page = json.loads(self.cli('gents', 'updates', json.dumps(route['scope'])))
            turn, = page['requests']
            pages.append(page)
            self.link_task(json.loads(self.cli('address', target)),
                           dict(scope=page['scope'], requestId=turn['requestId'], createdAt=turn['createdAt'],
                                documentId=turn['update']['documentId']), guard)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--matching-questions', pane, *(r['item']['documentId'] for r in routes)],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual(json.loads(self.cli('gents', 'inbox', *guard))['questions'], routes)
        self.assertEqual(json.loads(self.cli('gents', 'attention', *guard, data=json.dumps(routes).encode()))['snoozed'], {})
        for page in pages:
            self.assertEqual(json.loads(self.cli('gents', 'read-state', data=json.dumps(page).encode()))['unread'], 1)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(self.cli('capture', pane), 'kept-safe')
        self.assertEqual(self.status(other)['grants'], original)
        sp.run([self.bin / 'gentrix-qt-test', '--question-visit', pane, other,
                *(r['item']['documentId'] for r in routes), CLI, ENDPOINT],
               cwd=self.root, env=env, timeout=45, check=True)
        self.assertEqual(json.loads(self.cli('gents', 'inbox', *guard))['questions'], routes[:1])
        self.assertEqual(json.loads(self.cli('gents', 'attention', *guard, data=json.dumps(routes).encode()))['snoozed'], {})
        for page in pages:
            self.assertEqual(json.loads(self.cli('gents', 'read-state', data=json.dumps(page).encode()))['unread'], 1)
        self.assertEqual(self.cli('capture', pane), 'kept-safeab')
        self.assertEqual(self.cli('capture', other), '')
        self.assertEqual(self.status(other)['grants'], original)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_question_inbox_preserves_only_exact_routes_across_sessions(self):
        first, _ = self.ask(dict(version=1, prompt='Which file?',
                                 options=[dict(id='one', label='Notes'), dict(id='two', label='Index')]))
        request = self.query('utils', 'debug', 'request', 'submit', '--session-id', 'second', '--no-wait',
                             '--content', 'Please ask using mailbox which file I want to review.')
        self.await_request(request['request_id'], 'completed')
        second, = [item for item in self.mailbox('list') if item['session_id'] == 'second']
        self.assertEqual(second['payload'], first['payload'])
        self.assertEqual(json.loads(self.cli('gents', 'runtime'))['runnableAgentCount'], 1)
        pane = self.cli('open', '--', '/bin/sh', '-i')
        owner = self.status(pane)['target']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        listing = json.loads(self.cli('gents', 'list'))
        scopes = {s['scope']['sessionId']: s['scope'] for s in listing['sessions']}
        entries = []
        for question in (first, second):
            scope = scopes[question['session_id']]
            item, = json.loads(self.cli('gents', 'questions', json.dumps(scope)))['questions']
            entries.append(dict(scope=scope, item=item))
        inbox = json.loads(self.cli('gents', 'inbox', *guard))
        self.assertEqual(inbox, dict(installation=listing['installation'], nodeDid=listing['nodeDid'],
                                     sessionCount=2, questions=entries))
        current = json.loads(self.cli('tabs'))['layout']['revision']
        task_check = ('gents', 'inbox', '--tasks', '--layout', current, *guard)
        unanswered = json.loads(self.cli(*task_check))
        self.assertEqual(len({entry['key'] for entry in unanswered['active']}), 2)
        self.assertTrue(all(not entry['tasks'] for entry in unanswered['active']))
        fingerprints = [entry['key'] for entry in unanswered['active']]
        delivery = ('gents', 'inbox', '--delivery', *guard)
        burst = json.loads(self.cli(*delivery))
        self.assertRegex(burst['source'], r'^[a-f0-9]{64}$')
        self.assertEqual(burst, dict(instance=owner, active=fingerprints, source=burst['source'], snoozed=0))
        self.assertEqual(json.loads(self.cli(*delivery)), burst)
        grouped = ('gents', 'inbox', '--delivery', '--by-session', *guard)
        def session_key(scope):
            fields = ['installation', 'nodeDid', 'agentDid', 'requesterDid', 'sessionId', 'createdAt']
            key = json.dumps([scope[k] for k in fields], separators=(',', ':')).encode()
            return hashlib.sha256(b'gentrix.v1.gents-session\0' + key).hexdigest()
        scoped = [dict(key=key, session=session_key(entry['scope'])) for key, entry in zip(fingerprints, entries)]
        self.assertNotEqual(scoped[0]['session'], scoped[1]['session'])
        self.assertEqual(json.loads(self.cli(*grouped)), dict(burst, active=scoped))
        self.cli('gents', 'inbox', '--delivery', '--by-session', failure='Gentrix')
        self.cli('gents', 'inbox', '--delivery', failure='Gentrix')
        self.cli('gents', 'inbox', '--delivery', '--instance', owner['boot'], 'f' * 32, failure='Stale')
        selection = ('gents', 'inbox', '--selected')
        def selected(values):
            return json.loads(self.cli(*selection, *guard, data=json.dumps(values).encode()))
        self.assertEqual(selected(fingerprints[::-1]), inbox)
        for fingerprint, entry in zip(fingerprints, entries):
            self.assertEqual(selected([fingerprint]), dict(inbox, questions=[entry]))
        self.assertEqual(selected(['0' * 64]), dict(inbox, questions=[]))
        for invalid in ([], [None], [fingerprints[0]] * 2, ['a' * 63], ['F' * 64], ['g' * 64],
                        [f'{i:064x}' for i in range(65)]):
            self.assertEqual(self.cli(*selection, *guard, data=json.dumps(invalid).encode(), failure='Gentrix'), '')
        self.cli(*selection, data=json.dumps(fingerprints).encode(), failure='Gentrix')
        self.cli(*selection, '--instance', owner['boot'], 'f' * 32, data=json.dumps(fingerprints).encode(), failure='Stale')
        samples = json.loads(self.cli('describe', '--examples', *guard))['examples']
        for name, expected in (('gents.inbox', inbox), ('gents.read', listing)):
            command = shlex.split(samples[name]['command'])
            self.assertEqual(command[-3:], guard)
            self.assertNotIn(first['_docID'], str(samples))
            self.assertEqual(json.loads(self.cli(*command[1:])), expected)
        updates = json.loads(self.cli('gents', 'updates', json.dumps(scopes['focus'])))
        turn, = updates['requests']
        self.assertEqual(turn['requestId'], first['request_id'])
        projection = json.loads(self.cli('gents', 'read-state', data=json.dumps(updates).encode()))
        revision = projection['marks'][turn['update']['documentId']]['revision']
        self.cli('gents', 'mark-read', revision, *guard, data=json.dumps(dict(scope=scopes['focus'], request=turn)).encode())
        self.assertEqual(json.loads(self.cli('gents', 'read-state', data=json.dumps(updates).encode()))['unread'], 0)
        self.assertEqual(json.loads(self.cli('gents', 'inbox', *guard)), inbox)
        self.cli('gents', 'inbox', '--instance', owner['boot'], 'f' * 32, failure='Stale')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True, exist_ok=True)
        profile.write_text('schema=1\n[bindings]\n"primary+shift+n"="attention.next"\n"leader n"="attention.next"\n'
                           '"alt+1"="agent.1"\n"alt+2"="agent.2"\n"leader 1"="agent.1"\n')
        marks = self.root / 'state/gentrix-desktop/request-reads'
        unchanged = marks.read_bytes()
        with profile.open('a') as settings:
            settings.write('[navigation]\nalerts="grouped"\nagents="inbox"\n[attention]\ncoalesce_ms=100\n')
        for reduced in ('1', '0'):
            with self.subTest(reduced=reduced):
                proof = self.root / 'delivery-proof'
                proof.unlink(missing_ok=True)
                sp.run([self.bin / 'gentrix-qt-test', '--gents-delivery', pane, first['_docID'], second['_docID']],
                       cwd=self.root, env=dict(env, GENTRIX_REDUCE_MOTION=reduced), timeout=55, check=True)
                self.assertEqual(proof.read_text(), 'draft\n')
                self.assertIn('agents="inbox"', profile.read_text())
                self.assertEqual(marks.read_bytes(), unchanged)
                self.assertEqual(json.loads(self.cli(*delivery)), burst)
        sp.run([self.bin / 'gentrix-qt-test', '--gents-oldest', pane, first['_docID'], second['_docID']],
               cwd=self.root, env=env, timeout=45, check=True)
        self.assertEqual((self.root / 'oldest-proof').read_text(), 'still-here\n')
        self.assertEqual(marks.read_bytes(), unchanged)
        self.assertEqual(json.loads(self.cli('gents', 'inbox', *guard)), inbox)
        self.assertEqual(json.loads(self.cli('gents', 'attention', data=json.dumps(entries).encode()))['snoozed'], {})
        sp.run([self.bin / 'gentrix-qt-test', '--gents-inbox', pane, CLI, ENDPOINT, first['_docID'], second['_docID']],
               cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual((self.root / 'inbox-proof').read_text(), 'kept-draft\n')
        self.assertEqual(self.mailbox('list'), [second])
        self.assertEqual(json.loads(self.cli('gents', 'inbox'))['questions'], entries[1:])
        self.assertEqual(selected(fingerprints[:1]), dict(inbox, questions=[]))
        self.assertEqual(selected(fingerprints), dict(inbox, questions=entries[1:]))
        self.assertEqual(json.loads(self.cli(*delivery)), dict(burst, active=fingerprints[1:]))
        self.assertEqual(json.loads(self.cli(*grouped)), dict(burst, active=scoped[1:]))
        def local():
            return json.loads(self.cli('gents', 'attention', *guard, data=json.dumps(entries).encode()))
        def edit(entry, rev, *args, failure=None):
            return self.cli('gents', *args, rev, *guard, data=json.dumps(entry).encode(), failure=failure)
        state = local()
        self.assertEqual((state['active'], state['snoozed']), (2, {}))   # local snapshot, not an issuer read
        original = state['revision']
        edit(entries[0], original, 'snooze', '600', failure='Stale')
        changed = dict(entries[1], item=dict(entries[1]['item'], updatedAt='another'))
        edit(changed, original, 'snooze', '600', failure='Stale')
        for n in ('0', '86401'):
            edit(entries[1], original, 'snooze', n, failure='1..86400')
        self.assertEqual(local()['revision'], original)
        saved = json.loads(edit(entries[1], original, 'snooze', '2'))
        record = self.root / 'state/gentrix-desktop/question-snoozes'
        content = record.read_bytes()
        for value in (second['_docID'], second['request_id'], second['target_agent_did'], 'Which file?', 'second'):
            self.assertNotIn(value.encode(), content)
        observed = local()
        self.assertEqual(observed['snoozed'], {second['_docID']: saved['untilMs']})
        self.assertEqual(json.loads(self.cli(*delivery)), dict(burst, active=[], snoozed=1))
        self.assertEqual(json.loads(self.cli(*grouped)), dict(burst, active=[], snoozed=1))
        self.assertEqual(observed['active'], 1)
        self.assertEqual(json.loads(self.cli('gents', 'attention', data=json.dumps([changed]).encode()))['snoozed'], {})
        edit(entries[1], original, 'restore-question', failure='Stale')
        self.assertEqual(self.mailbox('list'), [second])
        self.assertEqual(record.read_bytes(), content)
        self.assertEqual(local()['revision'], saved['revision'])
        remaining = int(saved['untilMs']) - time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        time.sleep(max(0, remaining + 10) / 1000)
        self.assertEqual(local()['snoozed'], {})
        edit(entries[1], saved['revision'], 'restore-question', failure='Stale')
        record.write_bytes(content[:-1])
        self.cli('gents', 'attention', data=b'[]', failure='damaged')
        self.assertEqual(self.cli(*task_check, failure='damaged'), '')
        self.assertEqual(self.cli(*delivery, failure='damaged'), '')
        edit(entries[1], saved['revision'], 'snooze', '60', failure='damaged')
        self.assertEqual(record.read_bytes(), content[:-1])
        self.assertEqual(json.loads(self.cli('gents', 'inbox'))['questions'], entries[1:])
        record.write_bytes(content)
        for name in scopes:
            self.assertEqual(self.query('sessions', 'show', name)['request_count'], 1)
        runtime.stop(self.server)
        self.assertEqual(json.loads(self.cli('gents', 'inbox', failure='RuntimeUnavailable')), {'refused': 'runtime_unavailable'})
        self.assertEqual(json.loads(self.cli(*delivery, failure='RuntimeUnavailable')), {'refused': 'runtime_unavailable'})
        self.assertEqual(local()['active'], 2)
        edit(entries[1], saved['revision'], 'snooze', '60', failure='RuntimeUnavailable')
        self.assertEqual(record.read_bytes(), content)

    @staticmethod
    def question_pin(snapshot):
        return {key: snapshot[key] for key in ('scope', 'item', 'sourceHash')}

    def resolution(self, pin, *guard, failure=None):
        result = json.loads(self.cli('gents', 'question-state', *guard, data=json.dumps(pin).encode(), failure=failure))
        if failure:
            return result
        self.assertEqual(set(result), {'pin', 'observation'})
        self.assertEqual(result['pin'], pin)
        return result['observation']

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_question_resolution_traces_the_winning_document_not_the_latest_turn(self):
        item, read = self.ask(dict(version=1, prompt='Which file?',
                                   options=[dict(id='one', label='Notes'), dict(id='two', label='Index')]))
        snapshot = json.loads(self.cli(*read))
        pin = self.question_pin(snapshot)
        self.assertEqual(self.resolution(pin), dict(status='open'))
        self.cli('gents', 'question-state', data=json.dumps(snapshot).encode(), failure='Gentrix')
        self.cli('gents', 'question-state', data=b' ' * 8193, failure='Gentrix')
        self.assertEqual(self.resolution(dict(pin, sourceHash='bad'), failure='Invalid'), {'refused': 'invalid'})
        doc = item['_docID']
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--gents-answered', json.dumps(owner),
                       self.cli('gents', 'show', read[2]), doc], cwd=self.root, env=env)
        self.addCleanup(runtime.stop, ui)
        deadline = time.monotonic() + 15
        while not (self.root / 'reading-question').exists():
            self.assertIsNone(ui.poll())
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.02)
        receipt = self.mailbox('reply', doc, 'Notes')
        self.await_request(receipt['request_id'], 'completed')
        answered = self.mailbox('show', doc)
        self.assertEqual(answered['resolved_doc_id'], receipt['request_doc_id'])
        later = self.query('utils', 'debug', 'request', 'submit', '--session-id', 'focus', '--no-wait',
                           '--content', 'Say hello.')
        self.await_request(later['request_id'], 'completed')
        history = json.loads(self.cli('gents', 'requests', read[2]))['requests']
        reply, = [r for r in history if r['requestId'] == receipt['request_id']]
        expected = dict(status='acted', resolvedAt=answered['resolved_at'], documentId=receipt['request_doc_id'],
                        requestId=receipt['request_id'], createdAt=reply['createdAt'], lifecycle='completed')
        self.assertNotEqual(expected['requestId'], later['request_id'])
        self.assertEqual(self.resolution(pin), expected)
        args = [read[2], reply['requestId'], reply['createdAt'], '--document', receipt['request_doc_id']]
        message = json.loads(self.cli('gents', 'message', *args))['content']
        output = json.loads(self.cli('gents', 'reply', *args))
        usage = json.loads(self.cli('gents', 'usage', *args))
        self.assertIn('Notes', message)
        self.assertEqual(output['selection'], 'terminal_message')
        self.assertTrue(usage['calls'])
        # The original prompt invoked a tool. Neither a response nor the latest
        # request may borrow rows from a different physical request in focus.
        source, = [r for r in history if r['requestId'] == item['request_id']]
        fields = ('_docID', 'request_doc_id', 'tool_call_id', 'tool_name', 'message_sequence', 'status',
                  'lifecycle_state', 'await_mode', 'tool_failure_class', 'started_at', 'completed_at', 'deadline_at')
        tool, = self.query('utils', 'data', 'query', 'find', '--collection', 'AgentToolCall',
                           '--filter', json.dumps({'request_id': {'_eq': item['request_id']}}),
                           *[arg for key in fields for arg in ('--field', key)])['results']
        self.assertEqual(tool['tool_name'], 'mailbox')
        tool_doc = tool['request_doc_id']
        command = ['gents', 'tools', read[2], item['request_id'], source['createdAt'], '--document', tool_doc]
        start = time.time_ns() // 1_000_000
        page = json.loads(self.cli(*command, '--instance', owner['boot'], owner['keeper']))
        observed = int(page.pop('observedUnixMs'))
        self.assertLessEqual(start, observed)
        self.assertLessEqual(observed, time.time_ns() // 1_000_000)
        self.assertEqual(page, dict(key=dict(scope=pin['scope'], requestId=item['request_id'],
            createdAt=source['createdAt'], documentId=tool_doc), documentId=tool_doc, lifecycle='completed',
            tools=[dict(documentId=tool['_docID'], callId=tool['tool_call_id'], name='mailbox',
                sequence=str(tool['message_sequence']), status=tool['status'], lifecycle=tool['lifecycle_state'],
                awaitMode=tool['await_mode'], failureClass=tool['tool_failure_class'], startedAt=tool['started_at'],
                completedAt=tool['completed_at'], deadlineAt=tool['deadline_at'])]))
        for wrong in (command[:-1] + [expected['documentId']], command[:4] + [source['createdAt'] + 'x'],
                      command[:2] + [json.dumps(dict(pin['scope'], requesterDid='other'))] + command[3:]):
            self.assertEqual(json.loads(self.cli(*wrong, failure='IdentityChanged')), {'refused': 'identity_changed'})
        latest, = [r for r in history if r['requestId'] == later['request_id']]
        self.assertEqual(json.loads(self.cli('gents', 'tools', read[2], later['request_id'], latest['createdAt']))['tools'], [])
        winner_tools = json.loads(self.cli('gents', 'tools', *args))
        self.assertNotIn(tool['_docID'], str(winner_tools))
        (self.root / 'linked-request').write_text(json.dumps(dict(expected, message=message,
            reply=output['message']['content'], call=usage['calls'][0]['callId'], tools=len(winner_tools['tools']),
            sourceTool=tool['_docID'], latest=later['request_id'])))
        (self.root / 'check-response').touch()
        self.assertEqual(ui.wait(timeout=40), 0)
        self.assertEqual(self.resolution(dict(pin, sourceHash='sha256:' + '0' * 64), failure='QuestionChanged'),
                         {'refused': 'question_changed'})
        for key in ('documentId', 'requestId', 'createdAt', 'deadlineAt'):
            stale = dict(pin, item=dict(pin['item'], **{key: 'elsewhere'}))
            self.assertEqual(self.resolution(stale, failure='QuestionChanged'), {'refused': 'question_changed'})
        self.assertEqual(self.mailbox('show', doc), answered)
        self.assertEqual(self.query('sessions', 'show', 'focus')['request_count'], 3)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_mailbox_questions_and_external_dismissal(self):
        item, read = self.ask(dict(version=1, prompt='Which file?',
                                   options=[dict(id='one', label='Notes'), dict(id='two', label='Index')]))
        pin, doc, stamp = read[2:]
        body = json.loads(self.cli(*read))
        original = self.question_pin(body)
        key = dict(scope=json.loads(pin), documentId=doc, updatedAt=stamp)
        self.assertEqual(json.loads(self.cli('gents', 'question', '--stdin', data=json.dumps(key).encode())), body)
        self.assertEqual(json.loads(self.cli('gents', 'question', '--stdin', failure='QuestionChanged',
                                             data=json.dumps(dict(key, updatedAt=stamp + 'x')).encode())),
                         {'refused': 'question_changed'})
        other = self.query('utils', 'debug', 'request', 'submit', '--session-id', 'other', '--no-wait',
                           '--content', 'Say hello.')
        self.await_request(other['request_id'], 'completed')
        other_scope, = [s['scope'] for s in json.loads(self.cli('gents', 'list'))['sessions']
                        if s['scope']['sessionId'] == 'other']
        self.assertEqual(json.loads(self.cli('gents', 'questions', json.dumps(other_scope))),
                         dict(scope=other_scope, questions=[]))
        self.assertEqual(self.resolution(dict(original, scope=other_scope), failure='QuestionChanged'),
                         {'refused': 'question_changed'})
        stale = dict(original, item=dict(original['item'], updatedAt=stamp + 'x'))
        self.assertEqual(self.resolution(stale, failure='QuestionChanged'), {'refused': 'question_changed'})
        for scope, updated in [(json.dumps(other_scope), stamp), (pin, stamp + 'x')]:
            self.assertEqual(json.loads(self.cli('gents', 'question', scope, doc, updated, failure='Gents:')),
                             {'refused': 'question_changed'})
        wrong = json.dumps(dict(json.loads(pin), agentDid=item['target_agent_did'] + 'x'))
        self.assertEqual(json.loads(self.cli('gents', 'questions', wrong, failure='IdentityChanged')),
                         {'refused': 'identity_changed'})
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        self.assertEqual(len(json.loads(self.cli('gents', 'questions', pin, *guard))['questions']), 1)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--gents-questions', json.dumps(owner),
                self.cli('gents', 'show', pin, *guard), CLI, ENDPOINT, doc], cwd=self.root, env=env,
               timeout=30, check=True)
        self.assertEqual(self.mailbox('show', doc)['status'], 'dismissed')
        route = dict(scope=original['scope'], item=original['item'])
        self.assertEqual(json.loads(self.cli('gents', 'origin', *guard, data=json.dumps(route).encode(),
                                            failure='QuestionChanged')), {'refused': 'question_changed'})
        self.assertEqual(self.resolution(original, *guard), dict(status='dismissed', resolvedAt=self.mailbox('show', doc)['resolved_at']))
        self.cli('gents', 'question-state', '--instance', owner['boot'], 'f' * 32,
                 data=json.dumps(original).encode(), failure='Stale')
        self.assertEqual(self.mailbox('list'), [])
        self.assertEqual(json.loads(self.cli('gents', 'questions', pin, *guard)), dict(scope=json.loads(pin), questions=[]))
        self.assertEqual(json.loads(self.cli(*read, *guard, failure='Gents:')), {'refused': 'question_changed'})
        self.assertEqual(self.query('sessions', 'show', 'focus')['request_count'], 1)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_mailbox_failed_text_reply_keeps_question_open(self):
        item, read = self.ask(dict(version=3, prompt='Which file?', allow_free_text=True, options=[]))
        before = json.loads(self.cli(*read))
        receipt = self.mailbox('reply', item['_docID'], 'notes.txt')
        self.assertEqual(receipt['mailbox_item_id'], item['_docID'])
        self.assertEqual(receipt['session_id'], 'focus')
        self.assertTrue(receipt['request_doc_id'])
        failed = self.await_request(receipt['request_id'], 'failed')
        self.assertIn('source-bound answer', failed['failure_reason'])
        history = json.loads(self.cli('gents', 'requests', read[2]))['requests']
        answered, = [r for r in history if r['requestId'] == item['request_id']]
        usage = self.completed_usage(read[2], item['request_id'], answered['createdAt'])
        self.assertGreaterEqual(len(usage['calls']), 2, 'the model asked a question then finished the turn')
        row, = [r for r in history if r['requestId'] == receipt['request_id']]
        reply = ['gents', 'reply', read[2], row['requestId'], row['createdAt']]
        seen = json.loads(self.cli(*reply))
        denied = ['gents', 'usage', *reply[2:]]
        unused = json.loads(self.cli(*denied))
        self.assertEqual((unused['lifecycle'], unused['calls'], unused['observedTokens']), ('failed', [], None))
        self.assertEqual(seen['lifecycle'], 'failed')
        self.assertEqual(seen['documentId'], receipt['request_doc_id'])
        self.assertNotIn('source-bound answer', str(seen))
        self.assertNotIn('notes.txt', str(seen))
        self.assertEqual(self.mailbox('show', item['_docID']), item)
        self.assertEqual(self.mailbox('list'), [item])
        self.assertEqual(json.loads(self.cli(*read)), before)
        pin = self.question_pin(before)
        self.assertEqual(self.resolution(pin), dict(status='open'))
        runtime.stop(self.server)
        self.assertEqual(self.resolution(pin, failure='RuntimeUnavailable'), {'refused': 'runtime_unavailable'})
        for command in (read, ['gents', 'questions', read[2]], reply, denied):
            self.assertEqual(json.loads(self.cli(*command, failure='RuntimeUnavailable')),
                             {'refused': 'runtime_unavailable'})

    def busy_session(self, *, edits=False):
        if edits:
            self.env['GENTRIX_GENTS_QUEUE_EDITS'] = '1'
        self.configure(CLI)
        model = self.running_agent()
        model.send_signal(signal.SIGSTOP)
        _, status = os.waitpid(model.pid, os.WUNTRACED)
        self.assertTrue(os.WIFSTOPPED(status))
        def submit(text):
            return self.query('utils', 'debug', 'request', 'submit', '--session-id', 'ordered', '--no-wait',
                              '--content', text)['request_id']
        active = submit('working')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        scope = json.dumps(session['scope'])
        deadline = time.monotonic() + 6
        while True:
            rows = json.loads(self.cli('gents', 'requests', scope))['requests']
            if any(r['requestId'] == active and r['lifecycle'] == 'processing' for r in rows):
                break
            self.assertLess(time.monotonic(), deadline, rows)
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        self.guard = ['--instance', owner['boot'], owner['keeper']]
        return active, scope, submit

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_queue_refresh_after_signed_reorder_drops_both_superseded_origins(self):
        active, scope, submit = self.busy_session()
        pair = {submit('two identical messages') for _ in range(2)}
        rows = json.loads(self.cli('gents', 'requests', scope))['requests']
        stamps = {r['requestId']: r['createdAt'] for r in rows}
        pending = next(iter(pair))
        blocked = json.loads(self.cli('gents', 'usage', scope, pending, stamps[pending], *self.guard))
        self.assertEqual((blocked['lifecycle'], blocked['calls'], blocked['observedTokens']), ('pending', [], None))
        end = time.monotonic() + 6
        while True:
            running = json.loads(self.cli('gents', 'usage', scope, active, stamps[active], *self.guard))
            if any(c['state'] == 'running' for c in running['calls']):
                break
            self.assertLess(time.monotonic(), end, running)
        current_call, = running['calls']
        self.assertEqual((current_call['coverage'], current_call['input'], current_call['output']), ('missing', None, None))
        self.assertIsNone(running['observedTokens'])
        current = json.loads(self.cli('gents', 'queue', scope))
        self.assertFalse(current.get('canReorder'))
        before = current['entries']
        # Even a client claiming permission cannot override the node switch.
        self.cli('gents', 'queue-review', json.dumps(dict(current, canReorder=True)),
                 before[0]['documentId'], before[1]['documentId'], *self.guard, failure='Denied')
        self.assertEqual({e['requestId'] for e in before}, pair)
        self.assertEqual([e['group'] for e in before], [1, 1])
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        sp.run([self.bin / 'gentrix-qt-test', '--gents-queue', json.dumps(owner), self.cli('gents', 'show', scope),
                CLI, ENDPOINT, *[e['documentId'] for e in before]], cwd=self.root, env=env, timeout=30, check=True)
        after = json.loads(self.cli('gents', 'queue', scope))['entries']
        self.assertTrue(pair.isdisjoint(e['requestId'] for e in after))
        statuses = {r['requestId']: r['lifecycle'] for r in json.loads(self.cli('gents', 'requests', scope))['requests']}
        self.assertEqual([statuses[i] for i in pair], ['superseded', 'superseded'])
        self.assertEqual(statuses[active], 'processing')
        self.assertEqual([statuses[r['requestId']] for r in after], ['pending', 'pending'])

    def queue_plan(self, page, start, end, **kwargs):
        args = ['gents', 'queue-review', json.dumps(page), page['entries'][start]['documentId'],
                page['entries'][end]['documentId'], *self.guard]
        return json.loads(self.cli(*args, **kwargs))

    def queue_commit(self, plan):
        return ['gents', 'queue-move', json.dumps(plan['request']), plan['review'], *self.guard]

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_queue_move_rotation_exact_replay_and_scope_guards(self):
        active, scope, submit = self.busy_session(edits=True)
        self.assertTrue(json.loads(self.cli('gents', 'adapter', *self.guard))['adapter']['queueEditsEnabled'])
        originals = {submit(word): word for word in ['first', 'second', 'third']}
        def observe():
            return json.loads(self.cli('gents', 'queue', scope, *self.guard))
        initial = observe()
        self.assertTrue(initial['canReorder'])
        hold = self.queue_plan(initial, 0, 2)
        self.cli('inspect', hold['request']['operation'], failure='Missing')
        fourth = submit('fourth')
        self.cli(*self.queue_commit(hold), failure='Stale')
        self.cli('inspect', hold['request']['operation'], failure='Missing')
        page = observe()
        ids = [e['documentId'] for e in page['entries']]
        self.assertEqual(page['entries'][-1]['requestId'], fourth)
        self.queue_plan(page, 0, 0, failure='Invalid')
        for group in [None, 2]:
            changed = json.loads(json.dumps(page))
            changed['entries'][1]['group'] = group
            self.queue_plan(changed, 0, 2, failure='Denied')
        reordered = dict(page, entries=page['entries'][::-1])
        self.queue_plan(reordered, 0, 2, failure='Stale')
        self.assertEqual(self.queue_plan(page, 2, 0)['order'], [ids[2], ids[0], ids[1]])
        selection = dict(queue=page, source=ids[0], destination=ids[2])
        review = ['gents', 'queue-review', '--stdin', *self.guard]
        source = json.dumps(selection).encode()
        self.cli(*review, data=source.ljust((1 << 20) + 1), failure='Gentrix · local runtime')
        plan = json.loads(self.cli(*review, data=source.ljust(1 << 20)))
        self.assertEqual({k: plan['request'][k] for k in selection}, selection)
        self.assertEqual(plan['order'], [ids[1], ids[2], ids[0]])
        operation = plan['request']['operation']
        commit = self.queue_commit(plan)
        self.cli(*commit[:-3], failure='Gentrix · local runtime')
        self.cli(*commit[:-1], 'f' * 32, failure='Stale')
        self.cli(*self.queue_commit(dict(plan, review='wrong')), failure='Stale')
        private_move = ['gents', 'queue-move', '--stdin', plan['review'], *self.guard]
        self.cli(*private_move, data=json.dumps(dict(plan['request'], destination=ids[1])).encode(), failure='Stale')
        self.cli('inspect', operation, failure='Missing')
        self.assertEqual(observe(), page)
        output = json.loads(self.cli(*private_move, data=json.dumps(plan['request']).encode()))
        receipt = output['gents_reordered']
        self.assertEqual(receipt['operation'], operation)
        self.assertRegex(receipt['commandDigest'], r'^sha256:[0-9a-f]{64}$')
        self.assertEqual(set(receipt), {'operation', 'instance', 'binding', 'commandId', 'commandDigest', 'replacements'})
        now = observe()['entries']
        self.assertEqual(now[-1], page['entries'][-1])
        self.assertEqual(receipt['replacements'], [{k: e[k] for k in ('requestId', 'documentId')} for e in now[:3]])
        expected = [originals[page['entries'][i]['requestId']] for i in (1, 2, 0)]
        actual = [json.loads(self.cli('gents', 'message', scope, e['requestId'], e['createdAt'], '--document',
                                      e['documentId']))['content'] for e in now[:3]]
        self.assertEqual(actual, expected)
        self.assertNotIn(active, {e['requestId'] for e in now})
        self.assertEqual(json.loads(self.cli('inspect', operation)), output)
        self.cli('open', '--operation', operation, '--', '/bin/cat', failure='Conflict')
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])
        self.env.pop('GENTRIX_GENTS_QUEUE_EDITS')
        self.configure(self.install)  # Gents unavailable; the original receipt survives.
        self.assertEqual(json.loads(self.cli(*commit)), output)
        self.assertEqual(json.loads(self.cli('inspect', operation)), output)
        self.assertEqual([e['request_id'] for e in self.query('utils', 'debug', 'request', 'pending',
                         '--session-id', 'ordered', '--output', 'json')['entries']], [e['requestId'] for e in now])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_queue_move_dialog_on_real_issuer(self):
        self.move_dialog('direct')

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_queue_move_lost_reply_recovers_exact_issuer_receipt(self):
        self.move_dialog('lost')

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_queue_move_lost_inspection_keeps_manual_receipt(self):
        self.move_dialog('unknown')

    def move_dialog(self, mode):
        active, scope, submit = self.busy_session(edits=True)
        pair = {submit('left'), submit('right')}
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--gents-move', json.dumps(owner), self.cli('gents', 'show', scope), mode],
               cwd=self.root, env=env, timeout=30, check=True)
        history = json.loads(self.cli('gents', 'requests', scope))['requests']
        self.assertEqual({r['requestId'] for r in history if r['lifecycle'] == 'superseded'}, pair)
        self.assertEqual([r['requestId'] for r in history if r['requestId'] == active and r['lifecycle'] == 'processing'], [active])
        self.assertEqual(sum(r['lifecycle'] == 'pending' for r in history), 2)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_queue_reservation_survives_disconnect_and_unknown_dispatch(self):
        _, scope, submit = self.busy_session(edits=True)
        submit('right')
        submit('left')
        def plan():
            return self.queue_plan(json.loads(self.cli('gents', 'queue', scope)), 1, 0)
        def pause_dispatch(review):
            child = sp.Popen([self.bin / 'gentrix', *self.queue_commit(review)], cwd=self.root, env=self.env,
                             stdout=sp.PIPE, stderr=sp.DEVNULL)
            self.addCleanup(runtime.stop, child)
            fd = self.stopped_reader(b'reorder-pending')
            pending, = json.loads(self.cli('pending'))['pending']
            self.assertEqual(pending['operation'], review['request']['operation'])
            self.cli('inspect', pending['operation'], failure='Unknown')
            self.cli(*self.queue_commit(review), failure='Unknown')
            return child, fd
        first = plan()
        rival = plan()
        viewer, fd = pause_dispatch(first)
        self.cli(*self.queue_commit(rival), failure='Busy')
        self.cli('inspect', rival['request']['operation'], failure='Missing')
        runtime.stop(viewer)
        signal.pidfd_send_signal(fd, signal.SIGCONT)
        self.assertEqual(select.select([fd], [], [], 5)[0], [fd])
        deadline = time.monotonic() + 3
        while json.loads(self.cli('pending'))['pending']:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.01)
        applied = json.loads(self.cli('inspect', first['request']['operation']))
        self.assertIn('gents_reordered', applied)
        self.cli(*self.queue_commit(rival), failure='Stale')
        second = plan()
        viewer, fd = pause_dispatch(second)
        signal.pidfd_send_signal(fd, signal.SIGKILL)
        self.assertEqual(json.loads(viewer.communicate(timeout=5)[0]), {'refused': 'unknown'})
        self.configure(CLI)
        self.cli('inspect', second['request']['operation'], failure='Unknown')
        self.cli(*self.queue_commit(second), failure='Unknown')
        pending, = json.loads(self.cli('pending'))['pending']
        self.assertEqual(pending['operation'], second['request']['operation'])
        self.assertEqual(json.loads(self.cli(*self.queue_commit(first))), applied)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_GENTS_MODEL'), 'requires pinned llama.cpp and Qwen')
    def test_queue_move_storage_blocked_before_confirmation(self):
        _, scope, submit = self.busy_session(edits=True)
        submit('right')
        submit('left')
        before = json.loads(self.cli('gents', 'queue', scope))
        plan = self.queue_plan(before, 0, 1)
        runtime.stop(self.node)
        catalog = self.root / 'state/gentrix/catalog'
        catalog.chmod(0o750)
        self.configure(CLI)
        self.cli(*self.queue_commit(plan), failure='StorageBlocked')
        self.assertEqual(json.loads(self.cli('gents', 'queue', scope))['entries'], before['entries'])
        catalog.chmod(0o700)
        self.configure(CLI)
        self.cli('inspect', plan['request']['operation'], failure='Missing')

    def stopped_reader(self, verb=None):
        threads = Path(f'/proc/{self.node.pid}/task')
        deadline = time.monotonic() + 4
        while True:
            children = []
            for path in threads.glob('*/children'):
                try:
                    children.extend(path.read_text().split())
                except (FileNotFoundError, ProcessLookupError):
                    continue
            try:
                if children and Path(f'/proc/{children[0]}/exe').samefile(CLI):
                    if not verb or verb in Path(f'/proc/{children[0]}/cmdline').read_bytes().split(b'\0'):
                        break
            except (FileNotFoundError, ProcessLookupError):
                pass
            self.assertLess(time.monotonic(), deadline, 'Gents command not started')
            time.sleep(.002 if verb else .01)
        reader, = children
        fd = os.pidfd_open(int(reader))
        self.addCleanup(os.close, fd)
        self.assertTrue(Path(f'/proc/{reader}/exe').samefile(CLI))
        signal.pidfd_send_signal(fd, signal.SIGSTOP)
        return fd

    def test_disconnected_history_view_releases_the_reader_before_its_deadline(self):
        self.configure(CLI)
        self.query('utils', 'debug', 'request', 'submit', '--session-id', 'one', '--no-wait', '--content', 'private')
        session, = json.loads(self.cli('gents', 'list'))['sessions']
        args = ['gents', 'requests', json.dumps(session['scope'])]
        self.server.send_signal(signal.SIGSTOP)
        _, status = os.waitpid(self.server.pid, os.WUNTRACED)
        self.assertTrue(os.WIFSTOPPED(status))
        try:
            child = sp.Popen([self.bin / 'gentrix', *args], env=self.env, cwd=self.root, stdout=sp.DEVNULL)
            self.addCleanup(runtime.stop, child)
            fd = self.stopped_reader()
            runtime.stop(child)
            self.assertEqual(select.select([fd], [], [], 1)[0], [fd])
        finally:
            self.server.send_signal(signal.SIGCONT)
        self.assertEqual(json.loads(self.cli(*args))['sessionCount'], '1')

    def test_stall_does_not_block_terminal_or_start_more_readers(self):
        self.configure(CLI)
        pane = self.cli('open', '--', '/bin/cat')
        self.cli('gents', 'list')
        self.server.send_signal(signal.SIGSTOP)
        _, status = os.waitpid(self.server.pid, os.WUNTRACED)
        self.assertTrue(os.WIFSTOPPED(status))
        try:
            reads = [sp.Popen([self.bin / 'gentrix', 'gents', 'list'], cwd=self.root, env=self.env,
                              stdout=sp.PIPE, stderr=sp.DEVNULL) for _ in range(2)]
            for child in reads:
                self.addCleanup(runtime.stop, child)
            ready, _, _ = select.select([child.stdout for child in reads], [], [], 2)
            self.assertEqual(len(ready), 1)
            self.assertEqual(json.load(ready[0]), {'refused': 'busy'})
            # rc8 can time out a suspended server itself. Suspend the exact
            # reader as well to exercise Gentrix's own deadline and reaping.
            fd = self.stopped_reader()
            self.cli('gents', 'adapter', failure='Busy')
            self.cli('send', pane, data=b'still-responsive\n')
            self.cli('wait-output', pane, '2', '--screen', 'still-responsive')
            waiting = next(c for c in reads if c.stdout != ready[0])
            self.assertIsNone(waiting.poll())
            self.assertEqual(json.loads(waiting.communicate(timeout=8)[0]), {'refused': 'timed_out'})
            self.assertEqual(select.select([fd], [], [], 0)[0], [fd])
        finally:
            self.server.send_signal(signal.SIGCONT)
        self.assertEqual(json.loads(self.cli('gents', 'list'))['sessions'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
