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

    def test_startup_requires_review_and_a_fresh_creation(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        plan = lambda: json.loads(self.cli('space-plan'))
        empty = plan()
        self.assertEqual(empty['mode'], 'empty')
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        shell = plan()
        self.assertEqual((shell['mode'], shell['program'], shell['cwd']), ('shell', '/bin/sh', str(self.root)))
        self.cli('space-new', '--review', empty['review'], 'Stale', failure='settings changed')
        self.env['SHELL'] = '/bin/bash'
        self.cli('space-new', '--review', shell['review'], 'Stale', failure='settings changed')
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
        self.env['SHELL'] = '/missing-shell'
        broken = ('space-new', '--review', plan()['review'], 'Partial')
        self.cli(*broken, failure='Shell not confirmed')
        self.cli(*broken, failure='Conflict')
        self.assertEqual([s['name'] for s in self.layout()['spaces']], ['Reviewed', 'Manual', 'Partial'])
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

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
