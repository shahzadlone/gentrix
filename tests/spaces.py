"""Space membership through the public CLI, with live terminals and real checkpoints."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess as sp
import unittest

from runtime import BIN, LocalDesk, OP, stop, until


class Spaces(LocalDesk):
    def layout(self):
        return json.loads(self.cli('tabs'))['layout']

    def test_full_space_pool_still_admits_tabs_and_replays_existing_decisions(self):
        from events import Events
        rpc = Events.connect(self, ['host.capacity', 'space.create'])
        def read():
            return rpc(keeper_capacity={})['keeper_capacity']
        before = read()
        instance = before['instance']
        for i in range(before['spaces']['limit'] - before['spaces']['used']):
            request = dict(instance=instance, operation=f'{i + 1:032x}', name=f'Private {i}')
            result = rpc(create_space=request)
            self.assertIn('created_space', result)
        full = read()
        self.assertEqual(full['spaces']['used'], full['spaces']['limit'])
        self.assertEqual(full['revision'], self.layout()['revision'])
        self.assertEqual(rpc(create_space=request), result)
        self.assertEqual(read(), full)
        self.cli('space-new', 'One more', failure='Exhausted')
        failed = read()
        self.assertEqual(failed['operations']['used'], full['operations']['used'] + 1)
        self.assertEqual(failed['spaces'], full['spaces'])
        space = self.layout()['spaces'][-1]['id']
        self.cli('space-rename', instance['boot'], instance['keeper'], space, full['revision'],
                 data=b'New name at capacity')
        self.assertEqual(self.layout()['spaces'][-1], dict(id=space, name='New name at capacity'))
        self.assertEqual(read()['spaces'], full['spaces'])
        self.cli('open', '--cwd', 'absent', '--', '/bin/sh', failure='LaunchFailed')
        self.assertEqual(read()['panes'], full['panes'])
        pane = self.cli('open', '--', '/bin/cat')
        tab, = self.layout()['tabs']
        self.cli('park', tab['id'], '1', 'unlimited')
        charged = read()
        self.assertEqual((charged['tabs'], charged['tasks'], charged['panes']['used'], charged['launching']), (1, 1, 1, 0))
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('health', '--limits')), charged)
        self.assertIsNone(self.status(pane)['exit'])

    def test_empty_desk_creation_replay_and_names(self):
        first = self.layout()
        self.assertNotIn('spaces', first)
        home = dict(id=first['space'], name='Home', tabs=[])
        self.assertEqual(json.loads(self.cli('spaces')), dict(instance=first['instance'],
                         revision=first['revision'], spaces=[home]))
        create = ('space-new', '--operation', OP, 'Équipe A')
        space = self.cli(*create)
        self.assertRegex(space, '^[0-9a-f]{32}$')
        self.assertNotEqual(space, home['id'])
        self.assertEqual(self.cli(*create), space)
        self.cli('space-new', '--operation', OP, 'Another', failure='Conflict')
        for name in ('Home', 'hOmE', 'Équipe A', 'éQUIPE a'):
            self.cli('space-new', name, failure='Conflict')
        for name in ('', ' ', ' leading', 'trailing\u2003', 'a\nb', 'a\x7fb', 'é' * 48 + 'x'):
            self.cli('space-new', name, failure='Invalid')
        revision = str(int(first['revision']) + 1)
        entry = dict(id=space, name='Équipe A')
        desk = json.loads(self.cli('desk'))
        self.assertNotIn('interrupted', desk)
        self.assertEqual(desk['layout'], dict(first, revision=revision, spaces=[entry]))
        self.assertEqual(json.loads(self.cli('spaces')), dict(instance=first['instance'],
                         revision=revision, spaces=[home, dict(entry, tabs=[])]))
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], desk['layout'])
        longest = 'é' * 48
        other = self.cli('space-new', longest)
        self.assertIn(dict(id=other, name=longest), self.layout()['spaces'])

    def test_rename_preserves_live_and_parked_work_across_node_restart(self):
        space = self.cli('space-new', 'Work')
        shell = self.cli('open', '--space', space, '--purpose', 'Live', '--', '/bin/sh', '-i')
        held = self.cli('open', '--space', space, '--purpose', 'Later', '--', '/bin/cat')
        tab = json.loads(self.cli('address', held))['tab']
        self.cli('park', tab, '1', 'unlimited')
        before = self.layout()
        self.assertNotIn('renames', before)
        locations = [json.loads(self.cli('address', pane)) for pane in (shell, held)]
        self.assertTrue(locations[1]['parked'])
        fd, client = self.attach(shell)
        until(fd, b'gx-ready>')
        os.write(fd, b'echo $$ private-draft')
        until(fd, b'private-draft')

        def runs():
            return [{k: status[k] for k in ('target', 'pid', 'grants', 'size', 'exit')}
                    for status in (self.status(shell), self.status(held))]

        active = runs()
        self.assertIsNotNone(active[0]['grants']['writer']['owner'])
        owner = before['instance']
        args = ('space-rename', owner['boot'], owner['keeper'], space, before['revision'])
        rename = (*args, '--operation', OP)
        name = 'Équipe privée'
        revision = str(int(before['revision']) + 1)
        after = dict(before, revision=revision, renames='1', spaces=[dict(id=space, name=name)])
        receipt = dict(renamed_space=dict(operation=OP, instance=owner, space=space, revision=revision))
        self.assertEqual(json.loads(self.cli(*rename, data=name.encode())), receipt)
        self.assertEqual(self.layout(), after)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], after)
        self.assertEqual(runs(), active)
        self.cli('send', shell, data=b'wrong', failure='Busy')
        stale = (*args, '--operation', '2' * 32)
        self.cli(*stale, data=b'Obsolete', failure='Stale')
        os.write(fd, b'\x1d')
        self.assertEqual(client.wait(timeout=4), 0)
        detached = runs()
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('inspect', OP)), receipt)
        self.assertEqual(json.loads(self.cli(*rename, data=name.encode())), receipt)
        self.cli(*rename, data=b'Different', failure='Conflict')
        self.cli(*stale, data=b'Obsolete', failure='Stale')
        self.cli(*stale, data=b'Different', failure='Conflict')
        self.assertEqual(self.layout(), after)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], after)
        self.assertEqual(runs(), detached)
        for loc in locations:
            self.assertEqual(json.loads(self.cli('address', 'task:' + loc['task'])), loc)
        self.cli('send', shell, data=b'-continued > receipt; exit 17\n')
        self.assertEqual(json.loads(self.cli('wait', shell, '3'))['exit'], 17)
        self.assertEqual((self.root / 'receipt').read_text(), f"{active[0]['pid']} private-draft-continued\n")

    def test_rename_enforces_identity_name_and_byte_bounds(self):
        space = self.cli('space-new', 'Work')
        other = self.cli('space-new', 'Équipe')
        before = self.layout()
        owner, revision = before['instance'], before['revision']
        args = ('space-rename', owner['boot'], owner['keeper'])
        self.cli(*args, before['space'], revision, data=b'Not Home', failure='Invalid')
        self.cli(*args, 'f' * 32, revision, data=b'Unknown', failure='Missing')
        for boot, keeper in [('a' * 32, owner['keeper']), (owner['boot'], 'b' * 32)]:
            self.cli('space-rename', boot, keeper, space, revision, data=b'Wrong host', failure='Stale')
        for data in (b'', b'Work', b' leading', 'trailing\u2003'.encode(), b'name\n', b'a\x00b',
                     b'a\x7fb', b'\xff', ('é' * 48 + 'x').encode()):
            with self.subTest(data=data):
                self.cli(*args, space, revision, data=data, failure='Invalid')
        for name in ('hOmE', 'éQUIPE'):
            self.cli(*args, space, revision, data=name.encode(), failure='Conflict')
        self.assertEqual(self.layout(), before)
        for count, name in enumerate(('wORK', 'é' * 48, 'X'), 1):
            self.cli(*args, space, revision, data=name.encode())
            revision = str(int(revision) + 1)
            self.assertEqual(self.layout(), dict(before, revision=revision, renames=str(count),
                             spaces=[dict(id=space, name=name), dict(id=other, name='Équipe')]))

    def test_rename_private_global_event_and_legacy_negotiation(self):
        from events import Events
        space = self.cli('space-new', 'Old private name')
        self.cli('open', '--space', space, '--', '/bin/cat')
        caps = ['events.subscribe', 'tab.inspect', 'layout.saved', 'space.list', 'run.inspect', 'operation.receipt']
        legacy = Events.connect(self, caps)
        rpc = Events.connect(self, caps + ['space.rename'])
        before = legacy(tabs={})['tabs']['layout']
        tab = before['tabs'][0]['id']
        cut = Events.events(self)
        scoped = Events.events(self, '--tab', tab)['resume']
        owner = before['instance']
        request = dict(operation=OP, instance=owner, space=space, expected=before['revision'], name='New private name')
        revision = str(int(before['revision']) + 1)
        activity = dict(operation=OP, space=space, revision=revision)
        receipt = dict(renamed_space=dict(activity, instance=owner))
        self.assertEqual(rpc(rename_space=request), receipt)
        self.assertEqual(rpc(rename_space=request), receipt)
        self.assertEqual(rpc(inspect=dict(operation=OP)), receipt)
        record = json.loads(self.cli('receipt', OP, '--instance', owner['boot'], owner['keeper']))
        self.assertEqual(record['outcome'], receipt)
        event, = Events.events(self, '--after', cut['resume'])['events']
        self.assertIsNone(event['tab'])
        self.assertEqual(event['activity'], dict(space_renamed=activity))
        for name in ('Old private name', request['name']):
            self.assertNotIn(name, str(event))
            self.assertNotIn(name, str(record))
        self.assertEqual(Events.events(self, '--after', scoped)['events'], [])
        for response in (legacy(tabs={}), legacy(saved={}), legacy(observe=dict(tab=None)),
                         legacy(inspect=dict(operation=OP)), legacy(receipt=dict(operation=OP)),
                         legacy(events=dict(after=cut['snapshot']['cursor'], millis=0))):
            self.assertEqual(response, {'refused': 'unsupported'})

    def test_competing_renames_commit_once_without_disclosing_names(self):
        space = self.cli('space-new', 'Private original')
        before = self.layout()
        owner = before['instance']
        choices = ['Private first', 'Private second']

        def attempt(name):
            return sp.run([BIN / 'gentrix', 'space-rename', owner['boot'], owner['keeper'],
                           space, before['revision']], input=name, text=True, capture_output=True,
                          env=self.env, cwd=self.root, timeout=10)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(attempt, choices))
        winner, = [name for name, p in zip(choices, results) if not p.returncode]
        loser, = [p for p in results if p.returncode]
        self.assertIn('Stale', loser.stderr)
        for result in results:
            self.assertRegex(result.stderr, r'operation [0-9a-f]{32}\n')
            self.assertNotIn('Private', result.stderr + result.stdout)
        self.assertEqual(self.layout(), dict(before, revision=str(int(before['revision']) + 1),
                         renames='1', spaces=[dict(id=space, name=winner)]))

    def submit(self, plan, instance, name):
        result = json.loads(self.cli('space-submit', plan['review'], '--instance',
                                     instance['boot'], instance['keeper'], data=name.encode()))
        self.assertRegex(result['operation'], '^[0-9a-f]{32}$')
        self.assertEqual((result['instance'], result['name']), (instance, name))
        return result

    def drafts(self):
        return json.loads(self.cli('space-drafts'))['entries']

    def check_draft(self, entry):
        owner = entry['instance']
        checked = self.cli('space-drafts', 'check', entry['operation'], '--instance',
                           owner['boot'], owner['keeper'])
        self.assertEqual(json.loads(checked), entry)

    def test_background_competing_names_and_offline_history(self):
        instance = self.layout()['instance']
        plan = json.loads(self.cli('space-plan'))
        names = ['Équipe', 'éQUIPE', '--remember']
        with ThreadPoolExecutor(len(names)) as pool:
            entries = list(pool.map(lambda name: self.submit(plan, instance, name), names))
        self.assertEqual(len({entry['operation'] for entry in entries}), len(entries))
        self.assertCountEqual(self.drafts(), entries)
        self.assertEqual(entries[2]['state'], 'created')
        loser, = [entry for entry in entries if entry['state'] == 'refused']
        created = []
        for entry in entries:
            failed = entry == loser
            self.assertEqual(entry, dict(instance=instance, operation=entry['operation'],
                             name=entry['name'], mode='empty', startupOperation=None, target=None,
                             space=None if failed else entry['space'],
                             state='refused' if failed else 'created', reason='conflict' if failed else None))
            if not failed:
                self.assertRegex(entry['space'], '^[0-9a-f]{32}$')
                created.append(dict(id=entry['space'], name=entry['name']))
        before = self.layout()
        self.assertCountEqual(before['spaces'], created)
        stop(self.node)
        self.node = self.service('gentrix-node')
        for entry in entries:
            self.check_draft(entry)
        self.assertEqual(self.layout(), before)
        history = self.drafts()
        stop(self.node)
        stop(self.keeper)
        self.assertEqual(self.drafts(), history)
        op = loser['operation']
        self.assertEqual(json.loads(self.cli('space-drafts', 'dismiss', op)), dict(dismissed=op))
        remaining = [entry for entry in history if entry != loser]
        self.assertEqual(self.drafts(), remaining)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        current = self.layout()['instance']
        self.assertNotEqual(current, instance)
        for owner in (instance, current):
            refused = self.cli('space-drafts', 'check', remaining[0]['operation'], '--instance',
                               owner['boot'], owner['keeper'], failure='Stale')
            self.assertEqual(json.loads(refused), dict(refused='stale'))
        self.assertEqual(self.drafts(), remaining)

    def test_background_review_drift_and_independent_shell_reminder(self):
        before = self.layout()
        owner = before['instance']
        empty = json.loads(self.cli('space-plan'))
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        shell = json.loads(self.cli('space-plan'))
        drift = self.submit(empty, owner, 'Studio')
        self.assertEqual(drift['state'], 'startup_changed')
        self.assertIsNone(drift['space'])
        self.assertIsNone(drift['target'])
        self.assertEqual(self.layout(), before)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

        started = self.submit(shell, owner, 'Studio')
        self.assertEqual((started['state'], started['mode'], started['reason']), ('started', 'shell', None))
        self.assertEqual(self.drafts(), [started, drift])
        book = self.root / 'state/gentrix-desktop/space-drafts'
        raw = book.read_bytes()
        self.assertEqual(book.stat().st_mode & 0o777, 0o600)
        for secret in (shell['program'], shell['cwd'], shell['review'], empty['review']):
            self.assertNotIn(secret.encode(), raw)
        ticket, = json.loads(self.cli('reminders'))['reminders']
        self.assertEqual((ticket['operation'], ticket['instance'], ticket['space']),
                         (started['startupOperation'], owner, started['space']))
        self.assertNotEqual(ticket['operation'], started['operation'])
        tab, = self.layout()['tabs']
        self.assertEqual((tab['space'], tab['root']), (started['space'], started['target']))
        child, = json.loads(self.cli('list'))
        self.assertEqual(child['target'], started['target'])
        self.assertEqual(child['grants']['writer']['generation'], '0')
        self.assertIsNone(child['grants']['writer']['owner'])
        self.check_draft(started)
        self.cli('space-drafts', 'dismiss', started['operation'])
        self.assertEqual(self.drafts(), [drift])
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])
        after, = json.loads(self.cli('list'))
        self.assertEqual((after['target'], after['grants']), (child['target'], child['grants']))

    def test_background_invalid_input_and_blocked_storage_never_dispatch(self):
        before = self.layout()
        owner = before['instance']
        plan = json.loads(self.cli('space-plan'))
        guard = ('--instance', owner['boot'], owner['keeper'])

        def reject(review, data):
            result = sp.run([BIN / 'gentrix', 'space-submit', review, *guard], input=data,
                            capture_output=True, env=self.env, cwd=self.root, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            response = json.loads(result.stdout)
            self.assertEqual(set(response), {'refused'})
            self.assertRegex(response['refused'], '^[a-z_]+$')
            return response['refused']

        for data in (b'', b' leading', b'trailing ', b'name\n', b'a\x00b', b'\xff', ('é' * 48 + 'x').encode()):
            with self.subTest(data=data):
                self.assertEqual(reject(plan['review'], data), 'invalid')
        self.assertEqual(reject('not-a-review', b'Invalid review'), 'invalid')
        self.assertEqual(self.drafts(), [])
        self.assertEqual(self.layout(), before)
        book = self.root / 'state/gentrix-desktop/space-drafts'
        book.mkdir(parents=True)
        reject(plan['review'], b'Blocked')
        self.assertEqual(self.layout(), before)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        book.rmdir()
        longest = self.submit(plan, owner, 'é' * 48)
        self.assertEqual(longest['state'], 'created')
        self.assertEqual(self.drafts(), [longest])

    def test_background_full_history_preserves_unresolved_attempts(self):
        owner = self.layout()['instance']
        plan = json.loads(self.cli('space-plan'))
        oldest = self.submit(plan, owner, 'Home')
        self.assertEqual(oldest['state'], 'refused')
        confirmed = self.submit(plan, owner, 'Confirmed')
        self.assertEqual(confirmed['state'], 'created')
        conflicts = [self.submit(plan, owner, 'Home') for _ in range(63)]
        expected = [*reversed(conflicts), oldest]
        self.assertEqual(self.drafts(), expected)
        before = self.layout()
        result = sp.run([BIN / 'gentrix', 'space-submit', plan['review'], '--instance',
                         owner['boot'], owner['keeper']], input=b'No room', capture_output=True,
                        env=self.env, cwd=self.root, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('refused', json.loads(result.stdout))
        self.assertEqual(self.drafts(), expected)
        self.assertEqual(self.layout(), before)

    def test_background_shell_exec_refusal_keeps_created_space(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        launcher = self.root / 'private-launcher'
        launcher.write_text('#!/missing-interpreter\n')
        launcher.chmod(0o700)
        self.env['SHELL'] = str(launcher)
        plan = json.loads(self.cli('space-plan'))
        entry = self.submit(plan, self.layout()['instance'], 'Partial')
        self.assertEqual((entry['state'], entry['reason']), ('shell_not_started', 'launch_failed'))
        self.assertIsNone(entry['target'])
        self.assertEqual(self.layout()['spaces'], [dict(id=entry['space'], name='Partial')])
        self.env['SHELL'] = '/bin/sh'
        self.check_draft(entry)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertNotIn(bytes(launcher), (self.root / 'state/gentrix-desktop/space-drafts').read_bytes())

    def test_explicit_startup_is_bound_to_the_review_not_the_profile_default(self):
        owner = self.layout()['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        enabled = 'schema=1\n[workspace]\nauto_start=true\n'
        profile.write_text(enabled)
        def plan(mode):
            return json.loads(self.cli('space-plan', '--startup', mode, *guard))
        empty, shell = plan('empty'), plan('shell')
        automatic = json.loads(self.cli('space-plan'))
        self.assertEqual((empty['mode'], shell['mode']), ('empty', 'shell'))
        self.assertEqual((shell['cwd'], shell['program']), (str(self.root), '/bin/sh'))
        self.assertNotIn('program', empty)
        self.assertNotEqual(shell['review'], automatic['review'])
        self.cli('space-plan', '--startup', 'unsupported', failure='gentrix space-plan')
        # Neither stripping nor changing the choice can authorize a shell.
        for review in (shell['review'].split(':')[1], 'shell:' + empty['review'].split(':')[1]):
            self.cli('space-new', '--review', review, 'Rewritten', *guard, failure='settings changed')
        self.assertNotIn('spaces', self.layout())
        created = json.loads(self.cli('space-new', '--review', empty['review'], '--remember', 'No shell', *guard))
        self.assertNotIn('startupOperation', created)
        self.assertEqual(self.submit(empty, owner, 'Quiet')['state'], 'created')
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(profile.read_text(), enabled)
        profile.write_text('schema=1\n')
        self.assertEqual(json.loads(self.cli('space-plan'))['mode'], 'empty')
        self.assertEqual(plan('shell'), shell)
        requested = self.submit(shell, owner, 'One manual shell')
        self.assertEqual(requested['state'], 'started')
        self.check_draft(requested)
        child, = json.loads(self.cli('list'))
        self.assertEqual(child['target'], requested['target'])
        self.assertEqual(child['grants']['writer']['generation'], '0')
        self.assertEqual(profile.read_text(), 'schema=1\n')
        self.assertEqual(json.loads(self.cli('space-plan'))['mode'], 'empty')

    def test_explicit_shell_refuses_missing_changed_or_disallowed_host_without_empty_substitute(self):
        before = self.layout()
        instance = before['instance']
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        def plan():
            return json.loads(self.cli('space-plan', '--startup', 'shell'))
        original = plan()
        for source, program, mode in [('environment="Bay"', '/bin/sh', 'unavailable'),
                                      ('auto_start=]', '/bin/sh', 'rejected'),
                                      ('auto_start=false', '/missing/shell', 'unavailable'),
                                      ('auto_start=false', '/bin/bash', 'shell')]:
            profile.write_text('schema=1\n[workspace]\n' + source + '\n')
            self.env['SHELL'] = program
            now = plan()
            self.assertEqual(now['mode'], mode)
            self.assertEqual('review' in now, mode == 'shell')
            result = self.cli('space-new', '--review', original['review'], '--remember', 'Blocked', failure='settings changed')
            self.assertEqual(json.loads(result), dict(refused='startup_changed', plan=now))
            refused = self.submit(original, instance, 'Blocked')
            self.assertEqual(refused['state'], 'startup_changed')
            self.assertIsNone(refused['startupOperation'])
        self.assertEqual(self.layout(), before)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_startup_requires_review_and_a_fresh_creation(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        plan = lambda: json.loads(self.cli('space-plan'))
        empty = plan()
        self.assertEqual(empty['mode'], 'empty')
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        shell = plan()
        self.assertEqual((shell['mode'], shell['program'], shell['cwd']), ('shell', '/bin/sh', str(self.root)))
        def changed(prior):
            result = self.cli('space-new', '--review', prior['review'], '--remember', 'Stale', failure='settings changed')
            self.assertEqual(json.loads(result), dict(refused='startup_changed', plan=plan()))
            self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
            self.assertEqual(json.loads(self.cli('list')), [])
        changed(empty)
        self.env['SHELL'] = '/bin/bash'
        changed(shell)
        self.env['SHELL'] = '/bin/sh'
        self.assertNotIn('spaces', self.layout())
        args = ('space-new', '--review', shell['review'], 'Reviewed')
        created = json.loads(self.cli(*args))
        tab, = self.layout()['tabs']
        self.assertEqual((tab['space'], tab['root']['pane']), (created['space'], created['pane']))
        self.assertEqual(json.loads(self.cli('inspect', created['startupOperation']))['opened'], tab['root'])
        self.assertNotIn('allocation', created)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.assertEqual(self.cli('space-new', '--operation', created['operation'], 'Reviewed'), created['space'])
        self.cli(*args, failure='Conflict')
        self.cli('space-new', 'Manual')
        self.cli('park', tab['id'], '1')
        self.cli('desk')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        self.assertEqual(json.loads(self.cli('parked'))['layout']['tabs'][0]['id'], tab['id'])
        # An executable file can still fail at exec time. Space creation
        # remains independent of the unconfirmed shell.
        launcher = self.root / 'broken-interpreter'
        launcher.write_text('#!/missing-interpreter\n')
        launcher.chmod(0o700)
        self.env['SHELL'] = str(launcher)
        broken = ('space-new', '--review', plan()['review'], 'Partial')
        self.assertEqual(self.cli(*broken, failure='Shell not confirmed'), '')
        self.cli(*broken, failure='Conflict')
        self.assertEqual([s['name'] for s in self.layout()['spaces']], ['Reviewed', 'Manual', 'Partial'])
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def test_missing_host_program_requires_a_new_empty_space_review_without_dispatch(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        shell = json.loads(self.cli('space-plan'))
        self.assertEqual(shell['shell'], dict(source='SHELL', loginRequested=False, environment='Host', status='executable'))
        self.env['SHELL'] = str(self.root / 'missing shell')
        request = ('space-new', '--announce', '--review')
        refused = json.loads(self.cli(*request, shell['review'], '--remember', 'Cold', failure='settings changed'))
        plan = refused['plan']
        self.assertEqual((plan['mode'], plan['shell']['status'], plan['program']), ('unavailable', 'missing', self.env['SHELL']))
        self.assertNotIn('spaces', self.layout())
        self.env['SHELL'] = '/bin/sh'
        self.cli(*request, plan['review'], '--remember', 'Cold', failure='settings changed')
        self.env['SHELL'] = plan['program']
        result = json.loads(self.cli(*request, plan['review'], '--remember', 'Cold'))
        self.assertNotIn('startupOperation', result)
        self.assertEqual(self.layout()['spaces'], [dict(name='Cold', id=result['space'])])
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def test_unavailable_startup_never_substitutes_a_shell(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        for name, setting, mode in [
                ('Bay', 'auto_start=true\nenvironment="Bay"', 'unavailable'),
                ('Browser', 'auto_start=true\nstartup="Browser"', 'unavailable'),
                ('Agent', 'auto_start=true\nstartup="agent:OMP"', 'unavailable'),
                ('Disabled', 'auto_start=false\nstartup="Browser"', 'empty'),
                ('Invalid', 'auto_start=]', 'rejected')]:
            profile.write_text('schema=1\n[workspace]\n' + setting + '\n')
            plan = json.loads(self.cli('space-plan'))
            self.assertEqual(plan['mode'], mode)
            result = json.loads(self.cli('space-new', '--review', plan['review'], '--remember', name))
            self.assertNotIn('startupOperation', result)
            self.assertNotIn('allocation', result)
            self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
            self.assertEqual(self.layout()['spaces'][-1], dict(id=result['space'], name=name))
        self.assertEqual(json.loads(self.cli('desk'))['layout']['tabs'], [])
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_space_suggestion_checks_every_name_without_reserving_or_changing_case(self):
        before = self.layout()
        owner = before['instance']
        request = ('space-suggest', '--instance', owner['boot'], owner['keeper'])
        self.cli('space-suggest', failure='Invalid')
        self.cli(*request[:-1], '2' * 32, failure='Stale')
        def suggest(layout):
            proposal = json.loads(self.cli(*request))
            self.assertEqual(proposal, dict(name=proposal['name'], instance=owner, revision=layout['revision']))
            return proposal['name']
        first = suggest(before)
        self.assertEqual(first, suggest(before))
        self.assertEqual(self.layout(), before)
        self.assertEqual(json.loads(self.cli('health', '--limits'))['operations']['used'], 0)
        self.cli('space-new', first.swapcase())
        self.cli('space-new', first, failure='Conflict')
        names = {first.lower()}
        for _ in range(62):
            layout = self.layout()
            proposal = suggest(layout)
            self.assertNotIn(proposal.lower(), names)
            names.add(proposal.lower())
            self.cli('space-new', proposal)
        self.assertEqual(json.loads(self.cli(*request, failure='Exhausted')), dict(refused='exhausted'))
        self.assertEqual(self.layout()['spaces'][0]['name'], first.swapcase())
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(self.drafts(), [])

    def test_space_limit_includes_home(self):
        home = self.layout()['space']
        ids = [self.cli('space-new', f'Group {n}') for n in range(63)]
        self.cli('space-new', 'Overflow', failure='Exhausted')
        self.assertEqual([s['id'] for s in json.loads(self.cli('spaces'))['spaces']], [home, *ids])
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_move_preserves_split_writer_task_draft_and_live_directory(self):
        source = self.cli('space-new', 'Work')
        dest = self.cli('space-new', 'Review')
        session = self.root / 'work tree' / 'session'
        session.mkdir(parents=True)
        options = ('--purpose', 'Private task', '--cwd', 'work tree', '--', '/bin/sh', '-i')
        launch = ('open', '--operation', OP, '--space', source, *options)
        left = self.cli(*launch)
        self.assertEqual(self.cli(*launch), left)
        self.cli('open', '--operation', OP, '--space', dest, *options, failure='Conflict')
        self.cli('split', left, 'right', '1', '--space', dest, '--', '/bin/cat', failure='inherits')
        right = self.cli('split', left, 'right', '1', '--', '/bin/cat')
        layout = self.layout()
        tab, = layout['tabs']
        self.assertEqual(tab['space'], source)
        self.assertEqual(tab['splits'][0]['target']['pane'], right)
        locations = [json.loads(self.cli('address', p)) for p in (left, right)]
        for loc in locations:
            self.assertEqual((loc['tab'], loc['space']), (tab['id'], source))
        fd, _ = self.attach(left)
        until(fd, b'gx-ready>')
        os.write(fd, b'cd session; pwd\r')
        until(fd, str(session).encode())
        os.write(fd, b'echo $$ private-draft')
        until(fd, b'private-draft')
        before = [self.status(p) for p in (left, right)]
        self.assertIsNotNone(before[0]['grants']['writer']['owner'])
        review = json.loads(self.cli('move-review', tab['id'], '2', dest))
        self.assertEqual(review, dict(instance=layout['instance'], layout=layout['revision'],
                         tab=tab['id'], revision='2', source=source, destination=dest,
                         sourceName='Work', destinationName='Review', emptiesSource=True,
                         panes=[left, right]))
        self.assertEqual(self.layout(), layout)
        move = ('move', tab['id'], '2', source, dest, review['layout'], '--operation', '2' * 32)
        result = json.loads(self.cli(*move))
        self.assertEqual(result['changed']['destination'], dest)
        self.assertEqual(result['changed']['revision'], '3')
        self.assertEqual(json.loads(self.cli(*move)), result)
        self.cli('move', tab['id'], '2', source, layout['space'], review['layout'],
                 '--operation', '2' * 32, failure='Conflict')
        self.assertEqual(self.layout(), dict(layout, revision=str(int(layout['revision']) + 1),
                         tabs=[dict(tab, space=dest, revision='3')]))
        for loc, original in zip(locations, before):
            ref = 'task:' + loc['task']
            self.assertEqual(json.loads(self.cli('address', ref)), dict(loc, space=dest, tabRevision='3'))
            current = self.status(loc['target']['pane'])
            for key in ('target', 'pid', 'grants', 'size'):
                self.assertEqual(current[key], original[key])
        self.cli('send', left, data=b'wrong', failure='Busy')
        os.write(fd, b'-continued > receipt; exit 17\r')
        self.assertEqual(json.loads(self.cli('wait', left, '3'))['exit'], 17)
        self.assertEqual((session / 'receipt').read_text(), f"{before[0]['pid']} private-draft-continued\n")

    def test_observe_move_and_park_previews_require_the_original_space_and_ordered_versions(self):
        dest = self.cli('space-new', 'Next')
        panes = [self.cli('open', '--', '/bin/cat') for _ in range(3)]
        layout = self.layout()
        home, owner, revision = layout['space'], layout['instance'], layout['revision']
        first, skip, last = [dict(tab=t['id'], revision=t['revision']) for t in layout['tabs']]
        scope = dict(space=dict(id=home, instance=owner, layoutRevision=revision))
        pair = [last, first]
        move = dict(version=1, capability='tab.move_many', scope=scope,
                    preview=dict(kind='moveTabs', destination=dest, tabs=pair))
        park = dict(move, capability='tab.park_many', preview=dict(kind='parkTabs', tabs=pair))
        one = dict(move, capability='tab.move', scope=dict(tab=dict(instance=owner, id=first['tab'])),
                   preview=dict(kind='move', revision='1', destination=dest))
        def observe(req, failure=None):
            return self.cli('observe', data=json.dumps(req).encode(), failure=failure)
        before = self.cli('journal')
        self.assertEqual(observe(one), self.cli('move-review', first['tab'], '1', dest))
        cursor = json.loads(self.cli('events'))['resume']
        for request, args in [(move, ('move-tabs-review', dest)), (park, ('park-tabs-review',))]:
            pairs = (last['tab'], '1', first['tab'], '1')
            live = observe(request)
            self.assertEqual(live, self.cli(*args, '--source', home, revision, *pairs))
            self.assertEqual(live, self.cli(*args, *pairs))
            self.assertEqual([t['tab'] for t in json.loads(live)['tabs']], [last['tab'], first['tab']])
            self.assertFalse(json.loads(live)['emptiesSource'])
            observe(dict(request, scope=dict(space=dict(scope['space'], id=dest))), 'Stale')
            observe(dict(request, scope=dict(space=dict(scope['space'], instance=dict(owner, keeper='a'*32)))), 'Stale')
            observe(dict(request, preview=dict(request['preview'], tabs=[last, dict(first, revision='2')])), 'Stale')
            for invalid in [[], [first], [first, first], [first, dict(first, revision='2')],
                            [first, dict(last, revision='0')], [first, dict(last, revision=1)],
                            [first, dict(last, extra=None)], [first, [last['tab'], '1']]]:
                refused = observe(dict(request, preview=dict(request['preview'], tabs=invalid)), 'Invalid')
                self.assertEqual(json.loads(refused), {'refused': 'invalid'})
            for patch in [dict(scope=one['scope']), dict(scope=dict(host=owner)), dict(capability='tab.move'),
                          dict(preview=dict(request['preview'], operation=OP)), dict(wait=dict(until='tab', seconds=0))]:
                observe(dict(request, **patch), 'Invalid')
        self.assertEqual(json.loads(self.cli('events', '--after', cursor))['events'], [])
        self.assertEqual(self.cli('journal'), before)
        self.assertEqual(self.layout(), layout)
        self.assertEqual([self.status(p)['grants']['writer']['generation'] for p in panes], ['0'] * 3)
        self.cli('park', skip['tab'], '1', 'unlimited')
        new_scope = dict(space=dict(scope['space'], layoutRevision=self.layout()['revision']))
        for req in (move, park):
            observe(req, 'Stale')
            self.assertTrue(json.loads(observe(dict(req, scope=new_scope)))['emptiesSource'])
        self.assertEqual(observe(one), self.cli('move-review', first['tab'], '1', dest))
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('open', failure='StorageBlocked')
        for req in (one, move, park):
            self.assertEqual(json.loads(observe(req, 'StorageBlocked')), {'refused': 'storage_blocked'})

    def test_observe_full_tab_set_on_stdin_and_in_a_private_file_never_splits_the_selection(self):
        dest = self.cli('space-new', 'Entire group')
        for _ in range(128):
            self.cli('open', '--', '/bin/cat')
        layout = self.layout()
        tabs = [dict(tab=t['id'], revision=t['revision']) for t in reversed(layout['tabs'])]
        req = dict(version=1, capability='tab.move_many',
                   scope=dict(space=dict(id=layout['space'], instance=layout['instance'], layoutRevision=layout['revision'])),
                   preview=dict(kind='moveTabs', destination=dest, tabs=tabs))
        before = self.cli('journal')
        path = self.root / 'private selection'
        for method, fields in [('tab.move_many', req['preview']), ('tab.park_many', dict(kind='parkTabs', tabs=tabs))]:
            payload = json.dumps(dict(req, capability=method, preview=fields)).encode().ljust(16384)
            result = self.cli('observe', data=payload)
            data = json.loads(result)
            self.assertTrue(data['emptiesSource'])
            self.assertEqual([member['tab'] for member in data['tabs']], [t['tab'] for t in tabs])
            path.write_bytes(payload)
            path.chmod(0o600)
            self.assertEqual(self.cli('observe', '--file', path), result)
            path.write_bytes(payload + b' ')
            self.cli('observe', '--file', path, failure='Exhausted')
            self.cli('observe', data=payload + b' ', failure='Exhausted')
        extra = tabs + [dict(tab='f'*32, revision='1')]
        self.cli('observe', data=json.dumps(dict(req, preview=dict(req['preview'], tabs=extra))).encode(), failure='Invalid')
        self.assertEqual(self.layout(), layout)
        self.assertEqual(self.cli('journal'), before)

    def test_instance_pins_cover_creation_and_every_move_and_park_review(self):
        owner = self.layout()['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        plan = json.loads(self.cli('space-plan', *guard))
        dest = json.loads(self.cli('space-new', '--review', plan['review'], 'Target', *guard))['space']
        panes = [self.cli('open', '--', '/bin/cat') for _ in range(2)]
        layout = self.layout()
        first, second = layout['tabs']
        pairs = (first['id'], '1', second['id'], '1')
        checks = [('spaces',), ('space-plan',), ('move-review', first['id'], '1', dest),
                  ('move-tabs-review', dest, *pairs), ('park-review', first['id'], '1'), ('park-tabs-review', *pairs)]
        for command in checks:
            self.assertEqual(json.loads(self.cli(*command, *guard)), json.loads(self.cli(*command)))
        move = ('move', first['id'], '1', layout['space'], dest, layout['revision'], '--operation', OP)
        commands = [*checks, move, ('space-new', 'Other'), ('space-new', '--review', plan['review'], 'Other')]
        original = self.cli('journal')
        for column in (1, 2):
            mismatch = list(guard)
            mismatch[column] = 'a' * 32
            for command in commands:
                refusal = self.cli(*command, *mismatch, failure='Stale: local keeper changed')
                self.assertEqual(json.loads(refusal), {'refused': 'stale'})
        self.assertEqual(self.cli('journal'), original)
        self.assertEqual(self.layout(), layout)
        self.assertEqual([self.status(p)['grants']['writer']['generation'] for p in panes], ['0', '0'])
        accepted = json.loads(self.cli(*move, *guard))
        self.assertEqual(accepted['changed']['destination'], dest)
        self.assertEqual(json.loads(self.cli('inspect', OP, *guard)), accepted)
        stop(self.node)
        self.cli('space-new', 'Never start', *guard, failure='cannot connect')
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        replacement = self.layout()
        self.assertNotEqual(owner, replacement['instance'])
        for command in commands:
            self.cli(*command, *guard, failure='Stale: local keeper changed')
        self.assertEqual(self.layout(), replacement)
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_invalid_and_stale_membership_never_redirects(self):
        dest = self.cli('space-new', 'Work')
        other = self.cli('space-new', 'Other')
        unknown = 'f' * 32
        self.cli('open', '--space', unknown, '--', '/bin/cat', failure='Stale')
        self.cli('open', '--space', 'Work', '--', '/bin/cat', failure='invalid SpaceId')
        left = self.cli('open', '--', '/bin/cat')
        initial = self.layout()
        home = initial['space']
        tab = initial['tabs'][0]['id']
        self.assertNotIn('space', initial['tabs'][0])
        self.cli('move-review', tab, '1', home, failure='already in')
        self.cli('move-review', tab, '1', unknown, failure='unknown space')
        self.cli('move-review', unknown, '1', dest, failure='unknown tab')
        self.cli('move-review', tab, '2', dest, failure='Stale')
        revision = initial['revision']
        self.cli('move', tab, '1', home, home, revision, failure='Conflict')
        self.cli('move', tab, '1', other, dest, revision, failure='Stale')
        self.cli('move', tab, '1', home, unknown, revision, failure='Stale')
        self.cli('move', tab, '2', home, dest, revision, failure='Stale')
        self.cli('move', unknown, '1', home, dest, revision, failure='Stale')
        self.assertEqual(self.layout(), initial)
        self.assertEqual([s['target']['pane'] for s in json.loads(self.cli('list'))], [left])
        preview = json.loads(self.cli('move-review', tab, '1', dest))
        self.assertEqual(preview['sourceName'], 'Home')
        self.cli('open', '--space', home, '--', '/bin/cat')
        self.cli('move', tab, '1', home, dest, preview['layout'], failure='Stale')
        self.assertFalse(json.loads(self.cli('move-review', tab, '1', dest))['emptiesSource'])
        self.assertEqual(json.loads(self.cli('address', left))['space'], home)

    def test_parked_and_ended_tabs_do_not_keep_source_visible(self):
        from layout import Layout

        dest = self.cli('space-new', 'Next')
        self.cli('open', '--', '/bin/cat')
        self.cli('open', '--', '/bin/cat')
        initial = self.layout()
        visible, other = [t['id'] for t in initial['tabs']]
        home = initial['space']
        self.cli('park', other, '1', 'unlimited')
        parked = self.layout()
        self.cli('move-review', other, '2', dest, failure='already parked')
        self.cli('move', other, '2', home, dest, parked['revision'], failure='Conflict')
        self.assertTrue(json.loads(self.cli('move-review', visible, '1', dest))['emptiesSource'])
        tab, = json.loads(self.cli('parked'))['layout']['tabs']
        fd, proc, _ = Layout.review(self, tab, tab['hold']['operation'])
        os.write(fd, f'end {other}\n'.encode())
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0)
        after = self.layout()
        ended = next(t for t in after['tabs'] if t['id'] == other)
        self.cli('move-review', other, ended['revision'], dest, failure='ended')
        self.cli('move', other, ended['revision'], home, dest, after['revision'], failure='Exited')
        self.assertTrue(json.loads(self.cli('move-review', visible, '1', dest))['emptiesSource'])

    def test_recovery_restart_replay_and_cold_evidence(self):
        create = ('space-new', '--operation', OP, 'Archive')
        dest = self.cli(*create)
        pane = self.cli('open', '--', '/bin/cat')
        loc = json.loads(self.cli('address', pane))
        tab, home = loc['tab'], loc['space']
        ref = 'task:' + loc['task']
        move = ('move', tab, '1', home, dest, self.layout()['revision'], '--operation', '2' * 32)
        result = self.cli(*move)
        self.cli('park', tab, '2', 'unlimited')
        parked, = json.loads(self.cli('parked'))['layout']['tabs']
        self.assertEqual(parked['space'], dest)
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(self.cli(*create), dest)
        self.assertEqual(self.cli(*move), result)
        self.assertEqual(json.loads(self.cli('address', ref)), dict(loc, space=dest, tabRevision='3', parked=True))
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], self.layout())
        self.cli('recover', tab, '3', parked['hold']['operation'])
        self.assertEqual(json.loads(self.cli('address', ref)), dict(loc, space=dest, tabRevision='4'))
        back = json.loads(self.cli('move-review', tab, '4', home))
        self.assertEqual(back['destinationName'], 'Home')
        receipt = json.loads(self.cli('move', tab, '4', dest, home, back['layout']))
        self.assertEqual(receipt['changed']['destination'], home)
        self.assertNotIn('space', self.layout()['tabs'][0])
        self.cli('move', tab, '5', home, dest, self.layout()['revision'])
        final = self.layout()
        self.assertEqual(final['tabs'][0]['space'], dest)
        self.assertEqual(json.loads(self.cli('spaces'))['spaces'], [
            dict(id=home, name='Home', tabs=[]), dict(id=dest, name='Archive', tabs=[tab])])
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        cold = json.loads(self.cli('desk'))
        self.assertEqual(cold['interrupted']['layout'], final)
        self.assertEqual(cold['layout']['tabs'], [])
        self.assertNotIn('spaces', cold['layout'])
        saved = json.loads(self.cli('saved'))
        self.assertEqual(saved['evidence'], 'interrupted')
        self.assertTrue(saved['readOnly'])
        self.assertEqual(saved['checkpoint']['layout'], final)
        self.cli('address', ref, failure='Missing')
        self.cli('inspect', '2' * 32, failure='Stale')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_move_tabs_preserves_writer_and_replays_ordered_receipt_after_restart(self):
        dest = self.cli('space-new', 'Archive')
        home = self.layout()['space']
        shell = self.cli('open', '--', '/bin/sh', '-i')
        split = self.cli('split', shell, 'right', '1', '--', '/bin/cat')
        root = self.root / 'work tree'
        root.mkdir()
        token = json.loads(self.cli('project-review', root))['review']
        project = self.cli('project-add', root, token)
        pane = self.cli('project-open', project, home)
        layout = self.layout()
        first, second = layout['tabs']
        fd, _ = self.attach(shell)
        until(fd, b'gx-ready>')
        os.write(fd, b'echo $$ private-draft')
        until(fd, b'private-draft')
        before = [self.status(p) for p in (shell, split, pane)]
        self.assertIsNotNone(before[0]['grants']['writer']['owner'])

        pairs = (second['id'], '1', first['id'], '2')
        review = json.loads(self.cli('move-tabs-review', dest, *pairs))
        owner = layout['instance']
        self.assertEqual(review, dict(instance=owner, layout=layout['revision'],
                         source=home, destination=dest, sourceName='Home', destinationName='Archive',
                         emptiesSource=True, tabs=[
                             dict(tab=second['id'], revision='1', panes=[pane],
                                  project=dict(id=project, root=str(root))),
                             dict(tab=first['id'], revision='2', panes=[shell, split])]))
        self.assertEqual(self.layout(), layout)
        move = ('move-tabs', owner['boot'], owner['keeper'], home, dest, review['layout'],
                '--operation', OP)
        result = self.cli(*move, *pairs)
        revision = str(int(layout['revision']) + 2)
        self.assertEqual(json.loads(result), dict(moved_tabs=dict(
            instance=owner, source=home, destination=dest, layout=revision,
            tabs=[dict(tab=second['id'], revision='2'), dict(tab=first['id'], revision='3')])))
        after = dict(layout, revision=revision, tabs=[
            dict(first, space=dest, revision='3'), dict(second, space=dest, revision='2')])
        self.assertEqual(self.layout(), after)
        for original in before:
            current = self.status(original['target']['pane'])
            for key in ('target', 'pid', 'grants', 'size'):
                self.assertEqual(current[key], original[key])
        self.cli('send', shell, data=b'wrong', failure='Busy')
        os.write(fd, b'-continued > receipt; exit 17\r')
        self.assertEqual(json.loads(self.cli('wait', shell, '3'))['exit'], 17)
        self.assertEqual((self.root / 'receipt').read_text(), f"{before[0]['pid']} private-draft-continued\n")

        for restart in (False, True):
            if restart:
                stop(self.node)
                self.node = self.service('gentrix-node')
            self.assertEqual(self.cli('inspect', OP), result)
            self.assertEqual(self.cli(*move, *pairs), result)
            self.cli(*move, *pairs[2:], *pairs[:2], failure='Conflict')
            self.assertEqual(self.layout(), after)
            self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], after)

    def test_move_tabs_rejects_whole_invalid_selection(self):
        dest = self.cli('space-new', 'Next')
        other = self.cli('space-new', 'Other')
        for _ in range(3):
            self.cli('open', '--', '/bin/cat')
        self.cli('open', '--space', other, '--', '/bin/cat')
        layout = self.layout()
        first, second, held, mixed = [t['id'] for t in layout['tabs']]
        pairs = (first, '1', second, '1')
        review = json.loads(self.cli('move-tabs-review', dest, *pairs))
        self.assertFalse(review['emptiesSource'])
        self.cli('park', held, '1', 'unlimited')
        before = self.layout()
        self.assertTrue(json.loads(self.cli('move-tabs-review', dest, *pairs))['emptiesSource'])
        home, owner = layout['space'], layout['instance']
        unknown = 'f' * 32
        move = ('move-tabs', owner['boot'], owner['keeper'], home)
        self.cli(*move, dest, review['layout'], *pairs, failure='Stale')
        self.cli('move-tabs', owner['boot'], unknown, home, dest, before['revision'], *pairs, failure='Stale')
        for target, args, preview_error, commit_error in [
            (dest, (first, '1'), 'Invalid', 'Invalid'),
            (dest, (first, '1', first, '1'), 'Invalid', 'Invalid'),
            (dest, (first, '1', second, '0'), 'Invalid', 'Invalid'),
            (dest, (first, '1', second, '2'), 'Stale', 'Stale'),
            (dest, (first, '1', held, '2'), 'parked', 'Conflict'),
            (dest, (first, '1', mixed, '1'), 'same source', 'Stale'),
            (dest, (first, '1', unknown, '1'), 'unknown tab', 'Stale'),
            (unknown, pairs, 'unknown space', 'Stale'),
            (home, pairs, 'already in', 'Conflict'),
        ]:
            with self.subTest(target=target, args=args):
                self.cli('move-tabs-review', target, *args, failure=preview_error)
                self.cli(*move, target, before['revision'], *args, failure=commit_error)
                self.assertEqual(self.layout(), before)

        stop(self.node)
        (self.root / 'state/gentrix').rename(self.root / 'held')
        self.node = self.service('gentrix-node')
        self.cli('move-tabs-review', dest, *pairs, failure='Storage blocked')
        self.cli(*move, dest, before['revision'], *pairs, failure='StorageBlocked')
        self.assertEqual(self.layout(), before)

    def test_competing_overlapping_tab_sets_never_move_the_losing_remainder(self):
        destinations = [self.cli('space-new', name) for name in ('One', 'Two')]
        for _ in range(3):
            self.cli('open', '--', '/bin/cat')
        layout = self.layout()
        owner = layout['instance']
        first, common, last = [t['id'] for t in layout['tabs']]
        choices = [(destinations[0], first), (destinations[1], last)]

        def attempt(choice):
            dest, tab = choice
            return sp.run([BIN / 'gentrix', 'move-tabs', owner['boot'], owner['keeper'],
                           layout['space'], dest, layout['revision'], tab, '1', common, '1'],
                          cwd=self.root, env=self.env, capture_output=True, text=True, timeout=10)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(attempt, choices))
        (dest, tab), = [choice for choice, p in zip(choices, results) if not p.returncode]
        loser, = [p for p in results if p.returncode]
        self.assertIn('Stale', loser.stderr)
        for result in results:
            self.assertRegex(result.stderr, r'operation [0-9a-f]{32}\n')
        expected = [dict(t, revision='2', space=dest) if t['id'] in (common, tab) else t
                    for t in layout['tabs']]
        self.assertEqual(self.layout(), dict(layout, revision=str(int(layout['revision']) + 2),
                                             tabs=expected))

    def test_competing_moves_commit_exactly_one_destination(self):
        choices = [self.cli('space-new', name) for name in ('One', 'Two')]
        pane = self.cli('open', '--', '/bin/cat')
        layout = self.layout()
        tab, = layout['tabs']

        def attempt(dest):
            return sp.run([BIN / 'gentrix', 'move', tab['id'], '1', layout['space'], dest,
                           layout['revision']], cwd=self.root, env=self.env, capture_output=True, timeout=10)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(attempt, choices))
        winner, = [dest for dest, p in zip(choices, results) if not p.returncode]
        loser, = [p for p in results if p.returncode]
        self.assertRegex(loser.stderr.decode(), 'Stale|Conflict')
        for result in results:
            self.assertRegex(result.stderr.decode(), r'operation [0-9a-f]{32}\n')
        self.assertEqual(self.layout(), dict(layout, revision=str(int(layout['revision']) + 1),
                         tabs=[dict(tab, revision='2', space=winner)]))
        self.assertEqual(json.loads(self.cli('address', pane))['space'], winner)


if __name__ == '__main__':
    unittest.main(verbosity=2)
