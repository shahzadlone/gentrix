"""Whole-tab lifecycle on real PTYs. No synthetic keeper clocks or test endpoints."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import pty
import shlex
import socket
import subprocess as sp
import time
import unittest

from runtime import BIN, LocalDesk, OP, stop, until


def transfer_args(request):
    instance, source = request['instance'], request['source']
    destination = request['destination']
    if 'new' in destination:
        placement = ('new', destination['new']['tab'])
    else:
        beside = destination['beside']
        placement = ('beside', beside['tab']['tab'], beside['tab']['revision'],
                     beside['anchor'], beside['side'])
    return ('move-pane', instance['boot'], instance['keeper'], request['layout'],
            source['tab'], source['revision'], request['pane'],
            'retire' if request['retire'] else 'keep', *placement, '--operation', request['operation'])


class Layout(LocalDesk):
    def tabs(self, name='tabs'):
        return json.loads(self.cli(name))['layout']['tabs']

    def test_shell_reviews_escape_direction_marks_without_changing_the_program(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        program = self.root / 'shell\u202e\\u202e\nDirectory: other'
        self.env['SHELL'] = program

        def check(*args, key=None, failure=None):
            raw = self.cli(*args, failure=failure)
            self.assertNotIn('\u202e', raw)
            self.assertNotIn('\n', raw)
            data = json.loads(raw)
            plan = data[key] if key else data
            self.assertEqual(plan['program'], str(program))
            return plan

        check('desk', '--workspace-ui', '--remember', key='initialShell')
        program.symlink_to('/bin/sh')
        self.cli('open', '--', '/bin/cat')
        plan = check('space-plan')
        check('space-new', '--review', '0' * 64, 'Wrong', key='plan', failure='review again')
        check('directory-review', json.loads(self.cli('tabs'))['layout']['space'], '--cwd', self.root)
        check('desk', '--cwd', self.root, key='directory')
        self.assertEqual(plan['shell']['status'], 'executable')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def test_only_an_unset_shell_uses_the_default_and_explicit_argv_remains_literal(self):
        for invalid in ('', 'bin/sh', b'/bin/\xff'):
            self.env['SHELL'] = invalid
            self.cli('open', failure='absolute UTF-8')
            blocked = json.loads(self.cli('desk', '--workspace-ui', '--remember'))
            self.assertTrue(blocked['initialBlocked'])
            self.assertEqual(blocked['initialShell']['shell']['status'], 'invalid')
            self.assertIsNone(blocked['initialShell']['program'])
            self.assertNotIn('allocation', blocked)
        self.assertEqual(json.loads(self.cli('list')), [])
        actual = self.cli('open', '--', '/usr/bin/printf', '%s', 'literal; $HOME *')
        self.cli('wait', actual, '3')
        self.assertEqual(self.cli('capture', actual), 'literal; $HOME *')
        live = self.cli('open', '--', '/bin/cat')
        target = self.status(live)['target']
        owner = target['instance']
        space = json.loads(self.cli('address', live))['space']
        folder = ('--cwd', self.root)
        def check():
            return json.loads(self.cli('directory-review', space, *folder))
        for program, status in ((b'/bin/\xff', 'invalid'), (self.root / 'missing', 'missing'),
                                (self.root, 'notExecutable')):
            self.env['SHELL'] = program
            view = json.loads(self.cli('desk', *folder))['directory']
            self.assertEqual(view['matches'], [target])
            self.assertEqual(view['shell']['status'], status)
            self.assertIsNone(view['review'])
            self.assertIsNone(check()['review'])
        del self.env['SHELL']
        plan = check()
        self.assertEqual((plan['program'], plan['shell']['source']), ('/bin/sh', 'default'))
        self.assertIs(plan['shell']['loginRequested'], False)
        self.env['SHELL'] = '/bin/sh'
        scope = ('allocate', owner['boot'], owner['keeper'], space, plan['layout'], *folder, '--review')
        self.cli(*scope, plan['review'], failure='Review again')
        program = self.root / 'my shell'
        program.write_text('#!/bin/sh\necho should-not-run > ran\n')
        self.env['SHELL'] = program
        program.chmod(0o600)
        self.assertEqual(check()['shell']['status'], 'notExecutable')
        program.chmod(0o700)
        executable = check()
        self.assertEqual(executable['shell']['status'], 'executable')
        program.unlink()
        self.cli(*scope, executable['review'], failure='Review again')
        self.assertFalse((self.root / 'ran').exists())
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.assertEqual(len(json.loads(self.cli('list'))), 2)

    def test_inherit_verified_process_folder_and_never_fall_back(self):
        space = self.cli('space-new', 'Working')
        root = self.root / 'actual cwd'
        root.mkdir()
        pane, peer = [self.cli('open', '--space', space, '--', '/bin/sh', '-i') for _ in range(2)]
        address = json.loads(self.cli('address', pane))
        owner = address['target']['instance']
        source = ['--from', 'task:' + address['task'], '--target', json.dumps(address['target'])]
        args = ['directory-review', space, *source, '--instance', owner['boot'], owner['keeper']]
        # Two equal shells and a lying OSC directory do not select a source.
        fd, _ = self.attach(pane)
        until(fd, b'gx-ready>')
        os.write(fd, b"cd 'actual cwd'; printf '\\033]7;file://localhost/tmp\\007'; echo ready-$$\n")
        pid = self.status(pane)['pid']
        until(fd, f'ready-{pid}'.encode())
        grant = self.status(pane)['grants']
        preview = json.loads(self.cli(*args))
        self.assertEqual((preview['cwd'], preview['leader']['pid'], preview['spaceName']), (str(root), pid, 'Working'))
        self.assertEqual(preview['leader']['target'], address['target'])
        base = ['allocate', owner['boot'], owner['keeper'], space, preview['layout']]
        proof = ['--review', preview['review']]
        self.cli(*base, '--cwd', root, *proof, failure='Review again')
        other = json.loads(self.cli('address', peer))
        self.cli(*base, *source[:-1], json.dumps(other['target']), *proof, failure='no longer live')
        self.cli(*args[:-1], 'f' * 32, failure='Stale')
        home = json.loads(self.cli('tabs'))['layout']['space']
        self.cli('directory-review', home, *source, failure='no longer live')
        self.env['SHELL'] = '/bin/false'
        self.cli(*base, *source, *proof, failure='Review again')
        self.env['SHELL'] = '/bin/sh'
        os.write(fd, b'cd ..; echo moved-$$\n')
        until(fd, f'moved-{pid}'.encode())
        self.cli(*base, *source, *proof, failure='Review again')
        root.rename(self.root / 'old')
        root.mkdir()
        os.write(fd, b"cd 'actual cwd'; echo replaced-$$\n")
        until(fd, f'replaced-{pid}'.encode())
        self.cli(*base, *source, *proof, failure='Review again')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        fresh = json.loads(self.cli(*args))
        os.write(fd, b'echo kept')
        until(fd, b'echo kept')
        result = json.loads(self.cli(*base, *source, '--review', fresh['review']))
        child = result['target']['pane']
        self.assertEqual(os.readlink(f"/proc/{self.status(child)['pid']}/cwd"), str(root))
        self.assertEqual(json.loads(self.cli('address', child))['space'], space)
        self.assertEqual(self.status(pane)['grants'], grant)
        self.assertEqual(self.status(child)['grants']['writer']['generation'], '0')
        self.assertEqual(json.loads(self.cli('inspect', result['operation']))['opened'], result['target'])
        reminder, = json.loads(self.cli('reminders'))['reminders']
        self.assertTrue(reminder['needsDirectory'])
        self.assertNotIn(bytes(root), (self.root / 'state/gentrix-desktop/reminders').read_bytes())
        self.cli(*base, *source, '--review', fresh['review'], failure='Stale')
        os.write(fd, b'-intact > proof; exit\n')
        self.cli('wait', pane, '3')
        self.assertEqual((root / 'proof').read_text(), 'kept-intact\n')
        self.cli(*args, failure='no longer live')
        self.cli('park', other['tab'], '1', 'unlimited')
        self.cli('directory-review', space, '--from', 'task:' + other['task'], '--target', json.dumps(other['target']), failure='no longer live')
        root.rename(self.root / 'away')
        self.cli('directory-review', space, '--cwd', root, failure='Starting folder unavailable')
        self.assertEqual(len(json.loads(self.cli('list'))), 3)

    def test_foreground_leader_folder_is_distinct_and_cannot_follow_a_replacement_job(self):
        folder = self.root / 'foreground tool'
        folder.mkdir()
        pane = self.cli('open', '--', '/bin/sh', '-i')
        address = json.loads(self.cli('address', pane))
        space = address['space']
        boot = address['target']['instance']
        pin = ('task:' + address['task'], '--target', json.dumps(address['target']))
        original, tool = ('--from', *pin), ('--foreground', *pin)
        check = ('directory-review', space)
        fd, _ = self.attach(pane)
        until(fd, b'gx-ready>')
        leader = self.status(pane)['pid']
        self.cli(*check, *tool, failure='No separate foreground')
        def start():
            os.write(fd, b'''/bin/sh -c 'cd "foreground tool"; printf "\\033]7;file://remote/untrusted\\007"; echo tool"-ready"-$$; read next; cd ..; echo moved-$$; read done'\n''')
            until(fd, b'tool-ready-')
            return self.status(pane)['foreground']
        pid = start()
        first = json.loads(self.cli(*check, *original))
        self.assertEqual(first['cwd'], str(self.root))
        self.assertEqual(first['otherProcess'], dict(cwd=str(folder), pid=pid))
        plan = json.loads(self.cli(*check, *tool))
        self.assertNotIn('untrusted', json.dumps(plan))
        self.assertEqual((plan['cwd'], plan['leader']['pid'], plan['leader']['foreground']['pid']),
                         (str(folder), leader, pid))
        self.assertEqual(plan['otherProcess'], dict(cwd=str(self.root), pid=leader))
        self.assertNotEqual(pid, leader)
        submit = ('allocate', boot['boot'], boot['keeper'], space, plan['layout'])
        token = ('--review', plan['review'])
        self.cli(*submit, *original, *token, failure='Review again')
        self.cli(*submit, '--cwd', folder, *token, failure='Review again')
        self.cli(*submit, *tool, '--review', first['review'], failure='Review again')
        os.write(fd, b'next\n')
        until(fd, f'moved-{pid}'.encode())
        self.cli(*submit, *tool, *token, failure='Review again')
        os.write(fd, b'done\n')
        until(fd, b'gx-ready>')
        self.cli(*submit, *tool, *token, failure='No separate foreground')
        replacement = start()
        self.assertNotEqual(replacement, pid)
        self.cli(*submit, *tool, *token, failure='Review again')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        side = (pane, 'right', '1')
        fresh = json.loads(self.cli(*check, *side, *tool))
        self.assertEqual(fresh['leader']['foreground']['pid'], replacement)
        creation = json.loads(self.cli(*submit, *side, *tool, '--review', fresh['review']))
        child = self.status(creation['target']['pane'])
        self.assertEqual(os.readlink(f"/proc/{child['pid']}/cwd"), str(folder))
        self.assertNotIn(bytes(folder), (self.root / 'state/gentrix-desktop/reminders').read_bytes())
        self.assertEqual(self.status(pane)['foreground'], replacement)
        self.assertEqual(child['grants']['writer']['generation'], '0')

    def test_preferred_folder_pins_revision_identity_and_budget_but_not_explicit_overrides(self):
        pane = self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        owner, space = layout['instance'], layout['space']
        place = (pane, 'below', '1')
        allocate = ('allocate', owner['boot'], owner['keeper'], space, layout['revision'])
        review = ('directory-review', space)
        root = self.root / 'private default'
        root.mkdir()
        def prefer(*args):
            rev = json.loads(self.cli('starting-folder'))['revision']
            token = json.loads(self.cli('starting-folder', 'review', rev, *args))['review']
            return json.loads(self.cli('starting-folder', 'save', rev, *args, '--review', token))['revision']
        self.cli(*review, '--preferred', 'none', failure='current pane')
        home = prefer('home')
        self.assertEqual(json.loads(self.cli(*review, '--preferred', home))['cwd'], str(self.root))
        rev = prefer('fixed', root)
        args = ('--preferred', rev)
        first = json.loads(self.cli(*review, *args))
        self.assertEqual((first['preference'], first['cwd']), (rev, str(root)))
        self.cli(*allocate, '--cwd', root, '--review', first['review'], failure='Review again')
        cap = ('--managed', '64', '96', '0')
        managed = json.loads(self.cli(*review, *cap, *place, *args))
        self.cli(*allocate, *place, *args, '--review', managed['review'], failure='Review again')
        self.cli(*allocate, *cap, *args, '--review', managed['review'], failure='Review again')
        explicit = json.loads(self.cli(*review, '--cwd', self.root))
        prefer('pane')
        new = prefer('fixed', root)
        self.cli(*allocate, *args, '--review', first['review'], failure='Starting folder changed')
        self.cli(*allocate, '--preferred', new, '--review', first['review'], failure='Review again')
        root.rename(self.root / 'moved')
        self.cli(*review, '--preferred', new, failure='Starting folder unavailable')
        root.mkdir()
        self.cli(*review, '--preferred', new, failure='Starting folder changed')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        launched = json.loads(self.cli(*allocate, '--cwd', self.root, '--review', explicit['review']))
        child = self.status(launched['target']['pane'])
        self.assertEqual(os.readlink(f"/proc/{child['pid']}/cwd"), str(self.root))
        self.assertNotIn(str(root), self.cli('footprint', '--device'))
        records = json.loads(self.cli('footprint', '--device'))['desktop']['records']
        self.assertEqual(next(row for row in records if row['name'] == 'starting-folder')['state'], 'measured')

    def test_explicit_directory_review_is_bound_to_destination_and_resolved_alias(self):
        left = self.cli('space-new', 'One')
        right = self.cli('space-new', 'Two')
        directory = self.root / 'here'
        directory.mkdir()
        alias = self.root / 'there'
        alias.symlink_to(directory)
        command = ['directory-review', left, '--cwd', alias]
        preview = json.loads(self.cli(*command))
        self.assertIsNone(preview['leader'])
        owner = preview['instance']
        def submit(space, failure=None):
            return self.cli('allocate', owner['boot'], owner['keeper'], space, preview['layout'], '--cwd', alias,
                            '--review', preview['review'], failure=failure)
        submit(right, failure='Review again')
        alias.unlink()
        alias.symlink_to(self.root)
        submit(left, failure='Review again')
        self.assertEqual(json.loads(self.cli('list')), [])
        alias.unlink()
        alias.symlink_to(directory)
        pane = json.loads(submit(left))['target']['pane']
        self.assertEqual(os.readlink(f"/proc/{self.status(pane)['pid']}/cwd"), str(directory))
        self.assertEqual(json.loads(self.cli('address', pane))['space'], left)
        self.assertEqual(json.loads(self.cli('projects')), [])

    def test_split_inherits_only_the_reviewed_anchor_cwd_and_keeps_draft(self):
        folder = self.root / 'working folder'
        folder.mkdir()
        peer = self.cli('open', '--', '/bin/sh', '-i')
        pane = self.cli('split', peer, 'right', '1', '--', '/bin/sh', '-i')
        layout = json.loads(self.cli('tabs'))['layout']
        tab, = layout['tabs']
        owner, space = layout['instance'], layout['space']
        place = (pane, 'above', tab['revision'])
        review = ('directory-review', space, *place)
        allocate = ('allocate', owner['boot'], owner['keeper'], space, layout['revision'], *place)

        def source(key):
            address = json.loads(self.cli('address', key))
            return ('--from', 'task:' + address['task'], '--target', json.dumps(address['target']))

        current, wrong = source(pane), source(peer)
        fd, _ = self.attach(pane)
        until(fd, b'gx-ready>')
        pid = self.status(pane)['pid']
        os.write(fd, b"cd 'working folder'; echo ready-$$\n")
        until(fd, f'ready-{pid}'.encode())
        grants = self.status(pane)['grants']
        self.cli(*review, *wrong, failure='Stale')
        preview = json.loads(self.cli(*review, *current, '--instance', owner['boot'], owner['keeper']))
        anchor = tab['splits'][0]['target']
        self.assertEqual(preview['placement'], dict(tab=tab['id'], anchor=anchor, expected='2', side='above'))
        self.assertEqual((preview['leader']['target'], preview['leader']['pid'], preview['cwd']),
                         (anchor, pid, str(folder)))
        proof = ('--review', preview['review'])
        self.cli(*allocate, *wrong, *proof, failure='Stale')
        os.write(fd, b'cd ..; echo moved-$$\n')
        until(fd, f'moved-{pid}'.encode())
        self.cli(*allocate, *current, *proof, failure='Review again')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        os.write(fd, b"cd 'working folder'; echo back-$$\n")
        until(fd, f'back-{pid}'.encode())
        os.write(fd, b'echo $$ private-dra')
        until(fd, b'private-dra')
        fresh = json.loads(self.cli(*review, *current))
        child = json.loads(self.cli(*allocate, *current, '--review', fresh['review']))['target']
        updated, = self.tabs()
        self.assertEqual(updated['splits'], tab['splits'] + [dict(anchor=pane, side='above', target=child)])
        self.assertEqual(len(json.loads(self.cli('list'))), 3)
        status = self.status(child['pane'])
        self.assertEqual(os.readlink(f"/proc/{status['pid']}/cwd"), str(folder))
        self.assertEqual(status['grants']['writer']['generation'], '0')
        self.assertEqual(self.status(pane)['grants'], grants)
        os.write(fd, b'ft > proof; exit\n')
        self.cli('wait', pane, '3')
        self.assertEqual((folder / 'proof').read_text(), f'{pid} private-draft\n')

    def test_split_directory_review_binds_alias_placement_and_desk(self):
        folder = self.root / 'chosen folder'
        folder.mkdir()
        alias = self.root / 'shortcut'
        alias.symlink_to(folder)
        pane = self.cli('open', '--', '/bin/cat')
        peer = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        tab, = layout['tabs']
        owner, space = layout['instance'], layout['space']
        review = ('directory-review', space)
        place = (pane, 'left', '2')
        source = ('--cwd', alias)
        self.cli(*review, pane, 'left', '1', *source, failure='Stale')
        preview = json.loads(self.cli(*review, *place, *source))
        self.assertIsNone(preview['leader'])
        self.assertEqual(preview['cwd'], str(folder))
        self.assertEqual(preview['placement'], dict(tab=tab['id'], anchor=tab['root'], expected='2', side='left'))
        new = json.loads(self.cli(*review, *source))
        self.assertNotIn('placement', new)
        scope = ('allocate', owner['boot'], owner['keeper'], space)
        base = (*scope, preview['layout'])
        proof = (*source, '--review', preview['review'])
        self.cli(*base, *place, *source, '--review', new['review'], failure='Review again')
        self.cli(*base, *proof, failure='Review again')
        self.cli(*base, peer, 'left', '2', *proof, failure='Review again')
        self.cli(*base, pane, 'below', '2', *proof, failure='Review again')
        self.cli(*base, pane, 'left', '1', *proof, failure='Stale')
        alias.unlink()
        alias.symlink_to(self.root)
        self.cli(*base, *place, *proof, failure='Review again')
        alias.unlink()
        alias.symlink_to(folder)
        self.cli('space-new', 'Desk changed')
        self.cli(*base, *place, *proof, failure='Stale')
        self.assertEqual(self.tabs(), [tab])
        self.assertEqual(len(json.loads(self.cli('list'))), 2)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        fresh = json.loads(self.cli(*review, *place, *source))
        child = json.loads(self.cli(*scope, fresh['layout'], *place, *source, '--review', fresh['review']))['target']
        updated, = self.tabs()
        self.assertEqual(updated['splits'], tab['splits'] + [dict(anchor=pane, side='left', target=child)])
        status = self.status(child['pane'])
        self.assertEqual(os.readlink(f"/proc/{status['pid']}/cwd"), str(folder))
        self.assertEqual(status['grants']['writer']['generation'], '0')

    def test_project_split_refuses_directory_override(self):
        root = self.root / 'project'
        root.mkdir()
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        space = json.loads(self.cli('tabs'))['layout']['space']
        pane = self.cli('project-open', project, space)
        address = json.loads(self.cli('address', pane))
        owner = address['target']['instance']
        layout = json.loads(self.cli('tabs'))['layout']
        place = (pane, 'below', '1')
        review = ('directory-review', space, *place)
        self.cli(*review, '--from', 'task:' + address['task'], '--target', json.dumps(address['target']),
                 failure='project root')
        folder = ('--cwd', self.root)
        self.cli(*review, *folder, failure='project root')
        token = json.loads(self.cli('directory-review', space, *folder))['review']
        allocate = ('allocate', owner['boot'], owner['keeper'], space, layout['revision'], *place)
        self.cli(*allocate, *folder, '--review', token, failure='project root')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        child = json.loads(self.cli(*allocate))['target']['pane']
        self.assertEqual(json.loads(self.cli('address', child))['project'], project)
        self.assertEqual(os.readlink(f"/proc/{self.status(child)['pid']}/cwd"), str(root))
        check = ('split-review', address['tab'], '2', child, 'above')
        # Placement is independent of project availability and contains no paths.
        root.rename(self.root / 'unmounted')
        sample = self.cli(*check)
        self.assertNotIn(str(root), sample)
        self.assertEqual(json.loads(sample)['project'], project)
        launch = ('split', '--placement', json.dumps(json.loads(sample)['placement']))
        (self.root / 'unmounted').rename(root)
        self.cli(*launch, *folder, failure='project root')
        new_pane = self.cli(*launch, '--', '/bin/cat')
        self.assertEqual(json.loads(self.cli('address', new_pane))['project'], project)
        self.assertEqual(os.readlink(f"/proc/{self.status(new_pane)['pid']}/cwd"), str(root))

    def test_desktop_folder_pins_alias_and_offers_existing_leaders_without_adoption(self):
        path = self.root / 'local work'
        alias = self.root / 'shortcut'
        self.cli('desk', '--remember', '--cwd', path, failure='Starting folder unavailable')
        path.mkdir()
        (path / 'secret').touch()
        self.cli('desk', '--cwd', path / 'secret', failure='Starting folder unavailable')
        self.assertEqual(json.loads(self.cli('list')), [])
        alias.symlink_to(path)
        result = json.loads(self.cli('desk', '--remember', '--cwd', alias.name))
        first = result['allocation']['target']
        pane = first['pane']
        self.assertEqual(result['layout']['tabs'][0]['root'], first)
        self.assertEqual(os.readlink(f"/proc/{self.status(pane)['pid']}/cwd"), str(path))
        self.assertNotIn(bytes(path), (self.root / 'state/gentrix-desktop/reminders').read_bytes())
        self.assertEqual(json.loads(self.cli('projects')), [])
        self.assertNotIn('directory', json.loads(self.cli('desk')))
        other = self.cli('open', '--cwd', path, '--', '/bin/cat')
        away = self.cli('open', '--', '/bin/cat')
        dead = self.cli('open', '--cwd', path, '--', '/bin/true')
        self.cli('wait', dead, '3')
        warm = json.loads(self.cli('desk', '--remember', '--cwd', alias))
        self.assertNotIn('allocation', warm)
        folder, layout = warm['directory'], warm['layout']
        self.assertEqual((folder['cwd'], folder['source'], folder['program']), (str(path), str(alias), '/bin/sh'))
        self.assertCountEqual(folder['matches'], [first, self.status(other)['target']])
        self.assertEqual(self.status(away)['grants']['writer']['generation'], '0')
        args = ('allocate', layout['instance']['boot'], layout['instance']['keeper'], layout['space'], layout['revision'],
                '--cwd', alias, '--review', folder['review'])
        alias.unlink()
        alias.symlink_to(self.root)
        self.cli(*args, failure='Review again')
        alias.unlink()
        alias.symlink_to(path)
        old = path.rename(self.root / 'original')
        path.mkdir()
        self.cli(*args, failure='Review again')
        path.rmdir()
        old.rename(path)
        self.env['SHELL'] = '/bin/false'
        self.cli(*args, failure='Review again')
        self.env['SHELL'] = '/bin/sh'
        self.assertEqual(len(json.loads(self.cli('reminders'))['reminders']), 1)
        new = json.loads(self.cli(*args))['target']['pane']
        self.assertEqual(os.readlink(f"/proc/{self.status(new)['pid']}/cwd"), str(path))
        self.assertNotEqual(new, pane)
        self.cli(*args, failure='Stale')
        self.assertEqual(len(self.tabs()), 5)
        self.cli('send', pane, data=b'cd ..; echo changed > moved\n')
        self.cli('wait-output', pane, '3', '--screen', 'gx-ready> ')
        self.cli('send', pane, data=b'echo marker-$$\n')
        self.cli('wait-output', pane, '3', '--screen', f"marker-{self.status(pane)['pid']}")
        self.assertNotIn(first, json.loads(self.cli('desk', '--cwd', path))['directory']['matches'])
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        cold = json.loads(self.cli('desk', '--remember', '--cwd', path))
        self.assertIn('interrupted', cold)
        self.assertIsNone(cold['directory']['review'])
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_no_launch_never_initializes_or_replays_work_and_preserves_normal_first_launch(self):
        for args in (('--no-launch', '--remember'), ('--remember', '--no-launch'),
                     ('--no-launch', '--cwd', '.'), ('--no-launch', '--no-launch')):
            self.cli('desk', *args, failure='Gentrix · local runtime')
        with ThreadPoolExecutor(3) as workers:
            reports = list(workers.map(lambda flags: json.loads(self.cli('desk', *flags, '--no-launch')),
                                       [[], ['--local-font'], ['--workspace-ui']]))
        for report in reports:
            self.assertEqual(report['layout']['tabs'], [])
            self.assertNotIn('allocation', report)
            self.assertNotIn('directory', report)
        self.assertNotIn('builtinKeyboard', reports[0])
        self.assertTrue(reports[2]['builtinKeyboard'])
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        tab, = json.loads(self.cli('desk'))['layout']['tabs']
        live = json.loads(self.cli('list'))
        self.assertEqual(json.loads(self.cli('desk', '--no-launch'))['layout']['tabs'], [tab])
        self.assertEqual(json.loads(self.cli('list')), live)
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        cold = json.loads(self.cli('desk', '--workspace-ui', '--no-launch'))
        self.assertEqual(cold['interrupted']['layout']['tabs'], [tab])
        self.assertEqual(cold['layout']['tabs'], [])
        self.assertNotIn('allocation', cold)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def test_clean_desk_once_and_no_cold_relaunch(self):
        self.assertNotIn('interrupted', json.loads(self.cli('tabs')))
        self.assertEqual(json.loads(self.cli('list')), [])
        with ThreadPoolExecutor(4) as workers:
            reports = list(workers.map(lambda _: json.loads(self.cli('desk')), range(4)))
        for report in reports:
            self.assertNotIn('interrupted', report)
        tab, = self.tabs()
        row, = json.loads(self.cli('list'))
        self.assertEqual(row['target'], tab['root'])
        self.assertEqual(json.loads(self.cli('desk'))['layout']['tabs'], [tab])
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        cold = json.loads(self.cli('desk'))
        self.assertEqual(cold['layout']['tabs'], [])
        self.assertEqual(cold['interrupted']['layout']['tabs'], [tab])
        self.assertEqual(json.loads(self.cli('tabs'))['interrupted'], cold['interrupted'])
        self.assertNotIn('interrupted', json.loads(self.cli('parked')))
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_workspace_skips_unavailable_first_shell_without_announce_or_reminder(self):
        path = self.root / 'missing program'
        program = self.root / 'not executable'
        program.write_text('not a shell')
        for target, reason in [(path, 'missing'), (program, 'notExecutable'), (self.root, 'notExecutable')]:
            self.env['SHELL'] = target
            for flags in ([], ['--cwd', self.root]):
                result = sp.run([self.bin / 'gentrix', 'desk', '--workspace-ui', '--remember', '--announce', *flags],
                                cwd=self.root, env=self.env, capture_output=True, timeout=5, check=True)
                self.assertEqual(result.stderr, b'')
                view = json.loads(result.stdout)
                self.assertTrue(view['initialBlocked'] and view['hostAllowed'])
                self.assertEqual(view['initialShell']['program'], str(target))
                self.assertEqual(view['initialShell']['shell']['status'], reason)
                if flags:
                    self.assertIsNone(view['directory']['review'])
                self.assertNotIn('allocation', view)
                self.assertEqual(view['layout']['tabs'], [])
        self.env['SHELL'] = path
        path.symlink_to('/bin/sh')
        self.assertNotIn('initialShell', json.loads(self.cli('tabs', '--workspace-ui')))
        self.assertNotIn('initialShell', json.loads(self.cli('desk', '--workspace-ui', '--no-launch')))
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def test_announce_initial_only_when_requesting_a_workspace_shell(self):
        args = ('desk', '--workspace-ui', '--remember', '--announce')
        for flags in [('--announce',), ('--remember', '--announce'),
                      ('--local-font', '--remember', '--announce'), ('--workspace-ui', '--announce'),
                      ('--workspace-ui', '--announce', '--remember'), (*args[1:], '--announce'),
                      (*args[1:], '--no-launch'), ('--workspace-ui', '--no-launch', '--announce')]:
            self.cli('desk', *flags, failure='Gentrix · local runtime')
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

        folder = self.root / 'private initial folder'
        folder.mkdir()
        cmd = [self.bin / 'gentrix', *args, '--cwd', folder]
        first = sp.run(cmd, env=self.env, cwd=self.root, capture_output=True, check=True, timeout=5)
        report = json.loads(first.stdout)
        ticket, = json.loads(self.cli('reminders'))['reminders']
        target = report['layout']['tabs'][0]['root']
        self.assertEqual(report['allocation'], dict(operation=ticket['operation'], target=target))
        self.assertEqual(ticket['instance'], target['instance'])
        self.assertEqual(ticket['space'], report['layout']['space'])
        self.assertTrue(ticket['needsDirectory'])
        self.assertEqual(first.stderr.count(b'\n'), 1)
        self.assertEqual(json.loads(first.stderr), dict(launchPending=dict(
            operation=ticket['operation'], instance=ticket['instance'], space=ticket['space'], kind='initial')))
        self.assertEqual(json.loads(self.cli('inspect', ticket['operation'])), dict(opened=target))
        self.assertEqual(self.status(target['pane'])['grants']['writer']['generation'], '0')

        warm = sp.run(cmd, env=self.env, cwd=self.root, capture_output=True, check=True, timeout=5)
        self.assertEqual(warm.stderr, b'')
        self.assertNotIn('allocation', json.loads(warm.stdout))
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])
        self.assertEqual(len(self.tabs()), 1)

    def test_remember_only_the_first_shell_not_racing_windows(self):
        with ThreadPoolExecutor(4) as workers:
            reports = list(workers.map(lambda _: json.loads(self.cli('desk', '--remember')), range(4)))
        winner, = [r['allocation'] for r in reports if 'allocation' in r]
        tab, = self.tabs()
        self.assertEqual(winner['target'], tab['root'])
        ticket, = json.loads(self.cli('reminders'))['reminders']
        self.assertEqual(ticket['operation'], winner['operation'])
        self.assertEqual(ticket['instance'], tab['root']['instance'])
        self.assertEqual(ticket['space'], reports[0]['layout']['space'])
        self.assertEqual(json.loads(self.cli('inspect', ticket['operation']))['opened'], tab['root'])
        self.assertNotIn('allocation', json.loads(self.cli('desk', '--remember')))
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        cold = json.loads(self.cli('desk', '--remember'))
        self.assertNotIn('allocation', cold)
        self.assertEqual(cold['interrupted']['layout']['tabs'], [tab])
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_initial_reminder_failure_and_definitive_noop(self):
        root = self.root / 'state/gentrix-desktop'
        root.mkdir(mode=0o700)
        file = root / 'reminders'
        file.write_bytes(b'torn')
        file.chmod(0o600)
        self.cli('desk', '--remember', failure='No shell requested')
        self.assertEqual(file.read_bytes(), b'torn')
        self.assertEqual(json.loads(self.cli('list')), [])
        file.unlink()
        self.env['SHELL'] = '/missing-shell'
        self.cli('desk', '--remember', failure='LaunchFailed')
        failed, = json.loads(self.cli('reminders'))['reminders']
        self.env['SHELL'] = '/bin/sh'
        report = json.loads(self.cli('desk', '--remember'))
        self.assertNotIn('allocation', report)
        self.assertEqual(report['layout']['tabs'], [])
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [failed])
        self.cli('inspect', failed['operation'], failure='LaunchFailed')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_no_host_substitution_on_unavailable_startup(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=1\n[workspace]\nenvironment="Bay"\n')
        self.cli('desk', failure='not supported')
        for source, manual in [('schema=1\n[workspace]\nenvironment="Bay"', False),
                               ('schema=1\n[workspace]\nstartup="Browser"\nauto_start=true', True),
                               ('schema=2', False)]:
            path.write_text(source)
            blocked = json.loads(self.cli('desk', '--workspace-ui', '--remember'))
            self.assertTrue(blocked['initialBlocked'])
            self.assertIs(blocked['hostAllowed'], manual)
            self.assertNotIn('allocation', blocked)
            self.assertEqual(blocked['layout']['tabs'], [])
            self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.assertEqual(json.loads(self.cli('list')), [])
        path.write_text('schema=1\n[workspace]\nstartup="Plain shell"\nenvironment="Host"\n')
        self.cli('desk')
        self.assertEqual(len(self.tabs()), 1)

    def test_pinned_hold_commands_reject_another_keeper_before_reservation(self):
        pane = self.cli('open', '--', '/bin/cat')
        owner = self.status(pane)['target']['instance']
        pin = ('--instance', owner['boot'], owner['keeper'])
        wrong = ('--instance', owner['boot'], 'a' * 32)
        layout = json.loads(self.cli('tabs', *pin))['layout']
        tab, = layout['tabs']
        for command in ('tabs', 'parked'):
            self.cli(command, *wrong, failure='Stale')
            self.cli(command, '--instance', 'b' * 32, owner['keeper'], failure='Stale')
        park = ('park', tab['id'], '1', '--operation', OP, 'unlimited')
        self.cli(*park, *wrong, failure='Stale')
        self.cli('inspect', OP, *pin, failure='Missing')
        self.assertEqual(json.loads(self.cli('tabs', *pin))['layout'], layout)
        held = json.loads(self.cli(*park, *pin))
        self.assertEqual(held, json.loads(self.cli('inspect', OP, *pin)))
        recover = ('recover', tab['id'], '2', '--operation', '4' * 32, OP)
        self.cli(*recover, *wrong, failure='Stale')
        self.cli('inspect', '4' * 32, *pin, failure='Missing')
        only, = json.loads(self.cli('parked', *pin))['layout']['tabs']
        self.assertEqual(only['hold'], held['changed']['hold'])
        restored = json.loads(self.cli(*recover, *pin))
        self.assertEqual(restored, json.loads(self.cli('inspect', '4' * 32, *pin)))
        self.assertIsNone(restored['changed']['hold'])
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')

    def test_reviewed_split_never_follows_an_anchor_to_an_equal_revision_and_replays_once(self):
        first = self.cli('open', '--', '/bin/cat')
        anchor = self.cli('split', first, 'above', '1', '--', '/bin/cat')
        peer = self.cli('open', '--', '/bin/cat')
        source, dest = self.tabs()
        owner = source['root']['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        original = json.loads(self.cli('split-review', source['id'], '2', anchor, 'left', *guard))['placement']
        def launch(pin, failure=None):
            return self.cli('split', '--placement', json.dumps(pin), '--operation', OP, '--', '/bin/sh', '-c',
                            'echo once >> launches; echo ready; exec cat', failure=failure)
        for field in ('occupant', 'instance'):
            changed = dict(original['anchor'])
            changed[field] = '2' if field == 'occupant' else dict(owner, keeper='9' * 32)
            launch(dict(original, anchor=changed), failure='Stale')
        move = json.loads(self.cli('move-pane-review', source['id'], '2', anchor, 'beside',
                                   dest['id'], '1', peer, 'right'))
        self.cli(*transfer_args(move['request']))
        current = json.loads(self.cli('address', anchor))
        self.assertEqual((current['tab'], current['target'], current['tabRevision']),
                         (dest['id'], original['anchor'], original['expected']))
        stale = ('split', '--placement', json.dumps(original), '--', '/bin/touch', 'wrong')
        self.cli(*stale, failure='Stale')
        self.assertFalse((self.root / 'wrong').exists())
        self.assertEqual(len(json.loads(self.cli('list'))), 3)
        checked = json.loads(self.cli('split-review', dest['id'], '2', anchor, 'below', *guard))
        pin = checked['placement']
        prior = self.status(anchor)['grants']
        child = launch(pin)
        self.cli('wait-output', child, '3', '--screen', 'ready')
        after = self.tabs()[1]
        self.assertEqual(after['revision'], checked['after']['revision'])
        self.assertEqual(after['splits'][-1], dict(anchor=anchor, side='below', fork='3', target=self.status(child)['target']))
        self.assertEqual(self.status(anchor)['grants'], prior)
        self.assertEqual(self.status(child)['grants']['writer']['generation'], '0')
        again = json.loads(self.cli('move-pane-review', dest['id'], '3', anchor, 'new'))
        self.cli(*transfer_args(again['request']))
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(launch(pin), child)
        launch(dict(pin, side='right'), failure='Conflict')
        self.assertEqual((self.root / 'launches').read_text(), 'once\n')
        self.assertEqual(self.status(anchor)['grants'], prior)

    def test_split_park_restart_recover(self):
        left = self.cli('open', '--', '/bin/sh', '-i')
        args = ('split', left, 'right', '1', '--operation', OP, '--', '/bin/sh', '-c',
                'echo once >> launches; read dummy < pulse; echo live; exec cat')
        os.mkfifo(self.root / 'pulse')
        right = self.cli(*args)
        self.assertEqual(self.cli(*args), right)
        self.cli('split', left, 'below', '1', '--', '/bin/true', failure='Stale')
        tab, = self.tabs()
        self.assertEqual(tab['revision'], '2')
        split, = tab['splits']
        self.assertEqual((split['anchor'], split['side'], split['target']['pane']), (left, 'right', right))
        self.assertEqual((self.root / 'launches').read_text(), 'once\n')
        original = self.status(left)
        self.cli('send', left, data=b'echo $$ mid')
        fd, writer = self.attach(right)
        until(fd, b'\x1b[?1049h')
        self.cli('park', tab['id'], '2', failure='Conflict')
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=3), 0)
        park = ('park', tab['id'], '2', '--operation', '2' * 32)
        record = json.loads(self.cli(*park))['changed']
        hold = record['hold']
        self.assertEqual(hold['seconds'], 600)
        self.assertEqual(int(hold['deadlineMs'])-int(hold['acceptedMs']), 600_000)
        self.assertEqual(self.tabs('parked')[0]['hold'], hold)
        stop(self.node)
        with (self.root / 'pulse').open('w') as pulse:
            pulse.write('continue\n')
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli(*park))['changed'], record)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout']['tabs'], self.tabs())
        self.assertIn('live', self.cli('capture', right))
        self.cli('send', left, data=b'wrong', failure='Busy')
        self.cli('resize', right, '90', '30', failure='Busy')
        self.cli('recover', tab['id'], '3', OP, failure='Conflict')
        self.cli('recover', tab['id'], '3', hold['operation'])
        self.assertEqual(self.tabs('parked'), [])
        self.cli('send', left, data=b'point > result; exit 17\n')
        self.assertEqual(json.loads(self.cli('wait', left, '3'))['exit'], 17)
        self.assertEqual((self.root / 'result').read_text(), f"{original['pid']} midpoint\n")
        self.cli('send', right, data=b'writing\n')
        self.assertEqual(len(json.loads(self.cli('list'))), 2)

    def test_arrange_live_tree_and_replay(self):
        from events import Events

        a = self.cli('open', '--', '/bin/sh', '-i')
        b = self.cli('split', a, 'right', '1', '--', '/bin/cat')
        c = self.cli('split', b, 'below', '2', '--', '/bin/cat')
        initial = json.loads(self.cli('tabs'))['layout']
        tab, = initial['tabs']
        key = tab['id']
        root = tab['root']
        middle, last = (branch['target'] for branch in tab['splits'])
        task = 'task:' + json.loads(self.cli('address', b))['task']

        fd, writer = self.attach(a)
        until(fd, b'gx-ready>')
        os.write(fd, b'echo $$ private-dra')
        until(fd, b'private-dra')
        rpc = Events.connect(self, ['view.attach', 'terminal.resize'])
        view = rpc(attach=dict(target=middle))['attached']['view']
        rpc(grant=dict(view=view, right='size', expected='0'))

        def live():
            return {s['target']['pane']: (s['target'], s['pid'], s['grants'])
                    for s in json.loads(self.cli('list'))}

        jobs = live()
        self.assertIsNotNone(jobs[a][2]['writer']['owner'])
        self.assertEqual(jobs[b][2]['size']['owner'], view)

        def apply(before, after, *action, operation=()):
            args = (key, before['revision'])
            budget = self.cli('journal')
            preview = self.cli('arrange-review', *args, *action)
            self.assertNotIn('private-dra', preview)
            self.assertEqual(json.loads(preview), dict(before=before, after=after))
            self.assertEqual(self.tabs(), [before])
            self.assertEqual(self.cli('journal'), budget)
            self.assertEqual(live(), jobs)
            result = json.loads(self.cli('arrange', *args, *operation, *action))
            self.assertEqual(result['changed']['revision'], after['revision'])
            self.assertEqual(self.tabs(), [after])
            self.assertEqual(live(), jobs)
            return result

        for rev, (first, second) in enumerate([('below', 'left'), ('left', 'above'),
                                               ('above', 'right'), ('right', 'below')], 4):
            rotated = dict(tab, revision=str(rev), splits=[
                dict(anchor=a, side=first, target=middle, fork='2'),
                dict(anchor=b, side=second, target=last, fork='3')])
            apply(tab, rotated, 'rotate')
            tab = rotated

        swapped = dict(tab, revision='8', root=middle, splits=[
            dict(anchor=b, side='right', target=root, fork='2'),
            dict(anchor=a, side='below', target=last, fork='3')])
        receipt = apply(tab, swapped, 'swap', a, task, operation=('--operation', OP))
        retry = ('arrange', key, '7', '--operation', OP, 'swap', a, b)
        self.assertEqual(json.loads(self.cli(*retry)), receipt)
        self.cli('arrange', key, '7', '--operation', OP, 'rotate', failure='Conflict')
        # Removing the root promotes its sibling's entire subtree, not just its leaf.
        placed = dict(swapped, revision='9', root=root, splits=[
            dict(anchor=a, side='below', target=last, fork='3'),
            dict(anchor=c, side='left', target=middle, fork='9')])
        apply(swapped, placed, 'place', task, 'left', c)
        self.assertEqual(json.loads(self.cli('address', task))['target'], middle)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'],
                         dict(initial, revision='9', tabs=[placed]))
        os.write(fd, b'ft > result && echo saved-$$\n')
        until(fd, f'saved-{jobs[a][1]}'.encode())
        self.assertEqual((self.root / 'result').read_text(), f'{jobs[a][1]} private-draft\n')
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=4), 0)
        rpc(detach=dict(view=view))

        d = self.cli('split', task, 'above', '9', '--', '/bin/cat')
        branch = dict(anchor=b, side='above', target=self.status(d)['target'], fork='10')
        expected = dict(placed, revision='10', splits=[*placed['splits'], branch])
        current = json.loads(self.cli('tabs'))['layout']
        self.assertEqual(current['tabs'], [expected])
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], current)
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli(*retry)), receipt)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], current)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], current)
        self.assertEqual(self.status(a)['pid'], jobs[a][1])

    def discard_reply(self, owner, methods, action):
        # Disconnect with the response waiting in the socket, before consuming a byte.
        with socket.socket(socket.AF_UNIX) as stream:
            stream.settimeout(5)
            stream.connect(str(self.root / 'gentrix/gentrix-node.sock'))

            def send(record):
                payload = json.dumps(record).encode()
                stream.sendall(len(payload).to_bytes(4, 'big') + payload)

            send(dict(min=1, max=1, platform='linux', role='client', required=methods,
                      optional=[], limits=dict(control=65536, input=1024, outstanding=1)))
            with stream.makefile('rb') as reader:
                welcome = json.loads(reader.read(int.from_bytes(reader.read(4), 'big')))['welcome']
                self.assertEqual(welcome['instance'], owner)
                send(dict(callId='1', action=action))
                self.assertTrue(stream.recv(1, socket.MSG_PEEK))

    def test_group_placement_interleaved_subtrees_lost_reply_and_live_history(self):
        a = self.cli('open', '--', '/bin/sh', '-i')
        b = self.cli('split', a, 'right', '1', '--', '/bin/cat')
        c = self.cli('split', b, 'below', '2', '--', '/bin/cat')
        d = self.cli('split', a, 'above', '3', '--', '/bin/cat')
        e = self.cli('split', c, 'left', '4', '--', '/bin/cat')
        original, = self.tabs()
        tab, owner = original['id'], original['root']['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        address = json.loads(self.cli('address', a))
        task = 'task:' + address['task']
        first, group, parent, nested = original['splits']
        fd, writer = self.attach(a)
        until(fd, b'gx-ready>')
        os.write(fd, b'echo $$ private-dra')
        until(fd, b'private-dra')

        def jobs():
            return {s['target']['pane']: (s['target'], s['pid'], s['grants']) for s in json.loads(self.cli('list'))}
        live = jobs()
        self.assertIsNotNone(live[a][2]['writer']['owner'])
        journal = self.cli('journal')
        cursor = json.loads(self.cli('events', '--tab', tab))['resume']
        examples = json.loads(self.cli('describe', '--examples', task, '--target', json.dumps(address['target'])))
        sample = examples['examples']['pane.arrange_group']
        self.assertEqual(sample['request']['preview'], dict(kind='placeGroup', revision='5', pane=a, fork='5', side='right'))
        self.assertEqual(self.cli(*shlex.split(sample['command'])[1:]), self.cli('observe', data=json.dumps(sample['request']).encode()))
        for side in ('left', 'right', 'below', 'above'):
            preview = dict(kind='placeGroup', pane=a, side=side, revision='5', fork='3')
            read = json.dumps(dict(sample['request'], preview=preview)).encode()
            proposed = dict(original, revision='6', root=parent['target'], splits=[
                dict(first, anchor=d, fork='2'), dict(anchor=b, side=side, target=original['root'], fork='6'),
                dict(group, fork='3'), dict(nested, fork='5')])
            review = self.cli('arrange-review', tab, '5', 'group', task, side, '3', *guard)
            self.assertNotIn('private-dra', review)
            self.assertEqual(json.loads(review), dict(before=original, after=proposed))
            self.assertEqual(self.cli('observe', data=read), review)
        self.assertEqual(self.cli('journal'), journal)
        self.assertEqual(self.tabs(), [original])
        for pane in (b, c, e):
            self.cli('arrange-review', tab, '5', 'group', pane, 'left', '3', failure='Invalid')
        for fork in ('0', '1', '03', '+3', '18446744073709551616', 'x'):
            self.cli('arrange-review', tab, '5', 'group', a, 'left', fork, failure='ACTION')
        edit = dict(instance=owner, tab=tab, expected='5', operation=OP,
                    change=dict(arrange=dict(place_group=dict(pane=a, side='above', fork='3'))))
        self.discard_reply(owner, ['pane.arrange', 'pane.arrange_group'], dict(edit=edit))
        self.assertEqual(self.tabs(), [proposed])
        self.assertEqual(jobs(), live)
        self.cli('observe', data=read, failure='Stale')
        self.cli('arrange', tab, '5', 'group', a, 'below', '3', failure='Stale')
        self.cli('arrange', tab, '6', 'group', a, 'above', '3', failure='Invalid')
        self.cli('arrange', tab, '6', 'group', a, 'left', '4', failure='Stale')
        event, = json.loads(self.cli('events', '--after', cursor))['events']
        self.assertEqual(event['activity'], {'rearranged': dict(operation=OP, revision='6')})
        os.write(fd, b'ft > proof; echo saved-$$\n')
        until(fd, f'saved-{live[a][1]}'.encode())
        self.assertEqual((self.root / 'proof').read_text(), f'{live[a][1]} private-draft\n')
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=4), 0)
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout']['tabs'], [proposed])
        receipt = self.cli('inspect', OP, *guard)
        retry = ('arrange', tab, '5', '--operation', OP, 'group', task, 'above', '3', *guard)
        self.assertEqual(self.cli(*retry), receipt)
        self.cli('arrange', tab, '5', '--operation', OP, 'group', task, 'above', '5', failure='Conflict')
        self.cli('arrange', tab, '6', 'undo', OP)
        self.assertEqual(self.tabs(), [dict(original, revision='7', splits=[dict(s, fork=str(i)) for i, s in enumerate(original['splits'], 2)])])
        self.cli('arrange', tab, '7', 'redo', OP)
        self.assertEqual(self.tabs(), [dict(proposed, revision='8')])
        # Same fork ID, now at a different replay position. Take a child group,
        # retaining the two ancestors and wrapping only c and e.
        self.cli('arrange', tab, '8', 'group', a, 'below', '5')
        self.assertEqual(self.tabs(), [dict(proposed, revision='9', splits=[proposed['splits'][0], dict(group, fork='3'),
            dict(anchor=c, side='below', target=original['root'], fork='9'), dict(nested, fork='5')])])
        self.assertEqual(self.cli(*retry), receipt)
        self.assertEqual(self.status(a)['pid'], live[a][1])

    def test_arrange_history_live_round_trip(self):
        from events import Events

        a = self.cli('open', '--', '/bin/sh', '-i')
        b = self.cli('split', a, 'right', '1', '--', '/bin/cat')
        c = self.cli('split', b, 'below', '2', '--', '/bin/cat')
        tab, = self.tabs()
        key = tab['id']
        # Undo must recover the removed root fork, not renumber the promoted subtree.
        states = [dict(tab, splits=[dict(s, fork=str(i)) for i, s in enumerate(tab['splits'], 2)])]
        sources = [OP, '2' * 32, '3' * 32]
        actions = [('place', a, 'left', c), ('swap', b, c), ('rotate',)]
        for revision, (source, action) in enumerate(zip(sources, actions), 3):
            self.cli('arrange', key, str(revision), '--operation', source, *action)
            states.append(self.tabs()[0])
        self.assertEqual(states[1], dict(tab, revision='4', root=tab['splits'][0]['target'], splits=[
            dict(tab['splits'][1], fork='3'), dict(anchor=c, side='left', target=tab['root'], fork='4')]))

        fd, _ = self.attach(a)
        until(fd, b'gx-ready>')
        os.write(fd, b'echo $$ private-dra')
        until(fd, b'private-dra')
        rpc = Events.connect(self, ['view.attach', 'terminal.resize'])
        view = rpc(attach=dict(target=tab['splits'][0]['target']))['attached']['view']
        rpc(grant=dict(view=view, right='size', expected='0'))

        def jobs():
            return {s['target']['pane']: (s['pid'], s['grants']) for s in json.loads(self.cli('list'))}

        live = jobs()
        self.assertIsNotNone(live[a][1]['writer']['owner'])
        self.assertEqual(live[b][1]['size']['owner'], view)
        before, depth = states[-1], len(sources)
        for next_depth in (2, 1, 0, 1, 2, 3):
            direction = 'undo' if next_depth < depth else 'redo'
            source = sources[min(depth, next_depth)]
            revision = before['revision']
            after = dict(states[next_depth], revision=str(int(revision) + 1))
            budget = self.cli('journal')
            review = json.loads(self.cli('arrange-review', key, revision, direction))
            self.assertEqual(review, dict(before=before, after=after, source=source, direction=direction,
                                          undoDepth=depth, redoDepth=len(sources) - depth))
            self.assertEqual(self.cli('journal'), budget)
            self.assertEqual(self.tabs(), [before])
            self.assertEqual(jobs(), live)
            result = json.loads(self.cli('arrange', key, revision, direction, source))
            self.assertEqual(result['changed']['revision'], after['revision'])
            self.assertEqual(self.tabs(), [after])
            self.assertEqual(jobs(), live)
            before, depth = after, next_depth

        os.write(fd, b'ft > proof; echo saved-$$\n')
        until(fd, f'saved-{live[a][0]}'.encode())
        self.assertEqual((self.root / 'proof').read_text(), f'{live[a][0]} private-draft\n')
        rpc(detach=dict(view=view))

    def test_arrange_history_replay_and_branch_per_tab(self):
        a, b = [self.cli('open', '--', '/bin/cat') for _ in range(2)]
        c = self.cli('split', a, 'right', '1', '--', '/bin/cat')
        self.cli('split', b, 'below', '1', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        first, second = (t['id'] for t in layout['tabs'])
        owner = layout['instance']
        pin = ('--instance', owner['boot'], owner['keeper'])
        other, apply, branch = '2' * 32, '3' * 32, '4' * 32
        self.cli('arrange', first, '2', '--operation', OP, 'rotate')
        self.cli('arrange', second, '2', '--operation', other, 'rotate')
        before = self.tabs()
        self.cli('arrange-review', first, '2', 'undo', failure='Stale')
        self.cli('arrange', first, '2', 'undo', OP, failure='Stale')
        self.cli('arrange', first, '3', 'undo', other, failure='Stale')
        self.assertEqual(self.tabs(), before)
        undo = ('arrange', first, '3', '--operation', apply, 'undo', OP, *pin)
        receipt = self.cli(*undo)
        self.cli('arrange', second, '3', 'undo', other)
        redo = ('arrange-review', second, '4', 'redo', *pin)
        preview = json.loads(self.cli(*redo))
        self.assertEqual(preview['source'], other)
        current = json.loads(self.cli('tabs'))['layout']
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(self.cli(*undo), receipt)
        self.cli('arrange', first, '3', '--operation', apply, 'undo', other, failure='Conflict')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], current)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], current)

        self.assertEqual(json.loads(self.cli('arrange-review', first, '4', 'redo'))['source'], OP)
        self.cli('arrange', first, '4', '--operation', branch, 'swap', a, c)
        self.cli('arrange-review', first, '5', 'redo', failure='Missing')
        self.cli('arrange', first, '5', 'redo', OP, failure='Missing')
        self.assertEqual(json.loads(self.cli(*redo)), preview)
        self.cli('arrange', second, '4', 'redo', apply, failure='Stale')
        self.cli('arrange', second, '4', 'redo', other, *pin)
        self.assertEqual(self.tabs()[1], preview['after'])
        self.cli('arrange', first, '5', 'undo', branch)
        self.assertEqual(self.tabs()[0], dict(current['tabs'][0], revision='6'))
        self.assertEqual(self.cli('inspect', apply), receipt)
        saved = json.loads(self.cli('tabs'))['layout']
        self.assertEqual(saved['revision'], str(int(current['revision']) + 3))
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.cli('arrange-review', first, '6', 'redo', *pin, failure='Stale')
        self.cli('arrange', first, '6', 'redo', branch, *pin, failure='Stale')
        self.assertEqual(self.tabs(), [])
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], saved)

    def test_arrange_history_revision_barriers(self):
        a, b = [self.cli('open', '--', '/bin/cat') for _ in range(2)]
        for pane in (a, b):
            self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        first, second = (t['id'] for t in self.tabs())
        self.cli('arrange', first, '2', '--operation', OP, 'rotate')
        self.cli('arrange', second, '2', '--operation', '2' * 32, 'rotate')
        moved = self.cli('split', a, 'below', '3', '--', '/bin/cat')
        self.cli('arrange-review', first, '4', 'undo', failure='Missing')
        self.cli('arrange', first, '4', 'undo', OP, failure='Missing')
        self.cli('arrange', first, '4', '--operation', '3' * 32, 'rotate')
        self.cli('arrange', second, '3', 'undo', '2' * 32)
        request = json.loads(self.cli('move-pane-review', first, '5', moved, 'beside',
                                      second, '4', b, 'left'))['request']
        self.cli(*transfer_args(request))
        self.cli('arrange', first, '6', 'undo', '3' * 32, failure='Missing')
        self.cli('arrange', second, '5', 'redo', '2' * 32, failure='Missing')

        self.cli('arrange', first, '6', '--operation', '4' * 32, 'rotate')
        hold = json.loads(self.cli('park', first, '7', 'unlimited'))['changed']['hold']
        held = self.tabs()
        self.cli('arrange-review', first, '8', 'undo', failure='Conflict')
        self.cli('arrange', first, '8', 'undo', '4' * 32, failure='Conflict')
        self.assertEqual(self.tabs(), held)
        self.cli('recover', first, '8', hold['operation'])
        self.cli('arrange-review', first, '9', 'undo', failure='Missing')
        self.cli('arrange', first, '9', 'undo', '4' * 32, failure='Missing')

        dest = self.cli('space-new', 'Away')
        self.cli('arrange', second, '5', '--operation', '5' * 32, 'rotate')
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        self.cli('move-tabs', owner['boot'], owner['keeper'], layout['space'], dest,
                 layout['revision'], first, '9', second, '6')
        self.cli('arrange', second, '7', 'undo', '5' * 32, failure='Missing')

    def test_arrange_history_keeps_last_sixteen(self):
        pane = self.cli('open', '--', '/bin/cat')
        self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        key = self.tabs()[0]['id']
        sources = [f'{i:032x}' for i in range(1, 18)]
        for revision, source in enumerate(sources, 2):
            self.cli('arrange', key, str(revision), '--operation', source, 'rotate')
        review = json.loads(self.cli('arrange-review', key, '19', 'undo'))
        self.assertEqual((review['source'], review['undoDepth']), (sources[-1], 16))
        for revision, source in enumerate(reversed(sources[1:]), 19):
            self.cli('arrange', key, str(revision), 'undo', source)
        self.cli('arrange-review', key, '35', 'undo', failure='Missing')
        self.cli('arrange', key, '35', 'undo', sources[0], failure='Missing')
        review = json.loads(self.cli('arrange-review', key, '35', 'redo'))
        self.assertEqual((review['source'], review['undoDepth'], review['redoDepth']), (sources[1], 0, 16))

    def test_arrange_rejects_stale_foreign_and_held_panes(self):
        a = self.cli('open', '--purpose', 'first', '--', '/bin/cat')
        key = self.tabs()[0]['id']
        b = self.cli('split', a, 'left', '1', '--', '/bin/cat')
        other = self.cli('open', '--', '/bin/cat')
        before = self.tabs()
        for cmd in ('arrange-review', 'arrange'):
            self.cli(cmd, key, '1', 'rotate', failure='Stale')
            self.cli(cmd, key, '2', 'swap', a, other, failure='Stale')
            self.cli(cmd, key, '2', 'place', other, 'below', b, failure='Stale')
            self.cli(cmd, key, '2', 'group', other, 'below', '2', failure='Stale')
            self.cli(cmd, key, '2', 'group', a, 'below', '2', failure='Invalid')
            self.cli(cmd, key, '2', 'place', a, 'above', other, failure='Stale')
            self.cli(cmd, key, '2', 'swap', a, a, failure='Invalid')
            self.cli(cmd, key, '2', 'place', a, 'right', a, failure='Invalid')
            self.cli(cmd, key, '2', 'swap', 'label:first', b, failure='address first')
        self.cli('arrange-review', key, '2', '--operation', OP, 'rotate', failure='ACTION')
        self.assertEqual(self.tabs(), before)
        self.cli('park', key, '2', '--operation', OP, 'unlimited')
        held = self.tabs()
        for cmd in ('arrange-review', 'arrange'):
            self.cli(cmd, key, '3', 'rotate', failure='Conflict')
            self.cli(cmd, key, '3', 'group', a, 'below', '2', failure='Conflict')
        self.assertEqual(self.tabs(), held)
        self.cli('recover', key, '3', OP)
        self.cli('arrange', key, '4', 'rotate')
        self.assertEqual(next(t for t in self.tabs() if t['id'] == key)['revision'], '5')

    def test_arrange_review_requires_storage(self):
        pane = self.cli('open', '--', '/bin/cat')
        self.cli('split', pane, 'above', '1', '--', '/bin/cat')
        self.cli('arrange', self.tabs()[0]['id'], '2', '--operation', OP, 'rotate')
        tab, = self.tabs()
        args = ('move-pane-review', tab['id'], '3', pane, 'new')
        request = json.loads(self.cli(*args))['request']
        stop(self.node)
        (self.root / 'state/gentrix').rename(self.root / 'held')
        self.node = self.service('gentrix-node')
        self.cli('arrange-review', tab['id'], '3', 'rotate', failure='Storage blocked')
        self.cli('arrange', tab['id'], '3', 'rotate', failure='StorageBlocked')
        self.cli('arrange-review', tab['id'], '3', 'undo', failure='Storage')
        self.cli('arrange', tab['id'], '3', 'undo', OP, failure='StorageBlocked')
        self.cli(*args, failure='Storage blocked')
        self.cli(*transfer_args(request), failure='StorageBlocked')
        self.assertEqual(self.tabs(), [tab])

    def test_arrange_revision_race(self):
        a = self.cli('open', '--', '/bin/cat')
        b = self.cli('split', a, 'right', '1', '--', '/bin/cat')
        key = self.tabs()[0]['id']
        actions = [('rotate',), ('swap', a, b)]
        previews = [json.loads(self.cli('arrange-review', key, '2', *action))['after']
                    for action in actions]

        def race(revision, edits):
            def submit(action):
                return sp.run([BIN / 'gentrix', 'arrange', key, revision, *action],
                              cwd=self.root, env=self.env, capture_output=True, timeout=10)

            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(submit, edits))
            winner, = [i for i, result in enumerate(results) if not result.returncode]
            self.assertRegex(results[1 - winner].stderr, b'Stale|Conflict')
            self.assertEqual(json.loads(results[winner].stdout)['changed']['revision'], str(int(revision) + 1))
            return winner

        winner = race('2', actions)
        self.assertEqual(self.tabs(), [previews[winner]])
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout']['tabs'], self.tabs())

        undo = json.loads(self.cli('arrange-review', key, '3', 'undo'))
        rotate = json.loads(self.cli('arrange-review', key, '3', 'rotate'))
        winner = race('3', [('undo', undo['source']), ('--operation', OP, 'rotate')])
        self.assertEqual(self.tabs(), [(rotate if winner else undo)['after']])
        reverse = json.loads(self.cli('arrange-review', key, '4', 'undo' if winner else 'redo'))
        self.assertEqual(reverse['source'], OP if winner else undo['source'])
        self.assertEqual((reverse['undoDepth'], reverse['redoDepth']), (2, 0) if winner else (0, 1))
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout']['tabs'], self.tabs())

    def test_transfer_nested_root_to_new_tab_keeps_writer_and_changes_park_scope(self):
        from events import Events

        space = self.cli('space-new', 'Work')
        root = self.root / 'project'
        (root / 'sub').mkdir(parents=True)
        token = json.loads(self.cli('project-review', root))['review']
        project = self.cli('project-add', root, token)
        shell = self.cli('project-open', project, space)
        middle = self.cli('split', shell, 'right', '1', '--', '/bin/cat')
        last = self.cli('split', middle, 'below', '2', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        tab, = layout['tabs']
        address = json.loads(self.cli('address', shell))
        task = 'task:' + address['task']
        fd, writer = self.attach(task)
        until(fd, b'gx-ready>')
        os.write(fd, b'cd sub\necho $$ private-dra')
        until(fd, b'private-dra')
        rpc = Events.connect(self, ['view.attach', 'terminal.resize'])
        view = rpc(attach=dict(target=tab['root']))['attached']['view']
        rpc(grant=dict(view=view, right='size', expected='0'))
        original = self.status(shell)
        self.assertEqual(original['grants']['size']['owner'], view)
        self.assertIsNotNone(original['grants']['writer']['owner'])

        args = ('move-pane-review', tab['id'], '3', task, 'new')
        budget = self.cli('journal')
        preview = json.loads(self.cli(*args))
        request = preview['request']
        fresh = request['destination']['new']['tab']
        again = json.loads(self.cli(*args))['request']
        self.assertNotEqual(request['operation'], again['operation'])
        self.assertNotEqual(fresh, again['destination']['new']['tab'])
        source = dict(tab, revision='4', root=tab['splits'][0]['target'],
                      splits=[dict(tab['splits'][1], fork='3')])
        destination = dict(tab, id=fresh, revision='1', splits=[])
        self.assertEqual(preview, dict(
            request=dict(operation=request['operation'], instance=layout['instance'],
                         layout=layout['revision'], source=dict(tab=tab['id'], revision='3'),
                         pane=shell, retire=False, destination=dict(new=dict(tab=fresh))),
            before=dict(source=tab, destination=None), after=dict(source=source, destination=destination),
            space=space, spaceName='Work', project=dict(id=project, root=str(root))))
        self.assertEqual(self.cli('journal'), budget)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(self.status(shell)['grants'], original['grants'])
        commit = transfer_args(request)
        self.cli(*commit[:-2], failure='--operation')
        self.cli('inspect', request['operation'], failure='Missing')
        receipt = self.cli(*commit)
        self.assertEqual(json.loads(receipt)['transferred_pane'], dict(
            request=request, layout=str(int(layout['revision']) + 2),
            source=dict(tab=tab['id'], revision='4'), destination=dict(tab=fresh, revision='1')))
        self.assertEqual(self.tabs(), [source, destination])
        self.assertEqual(json.loads(self.cli('address', task)), dict(address, tab=fresh, tabRevision='1'))
        current = self.status(shell)
        for key in ('target', 'pid', 'size', 'grants'):
            self.assertEqual(current[key], original[key])

        # A live writer and size controller belong only to the new tab now.
        self.cli('park', tab['id'], '4', '--operation', OP)
        self.cli('park', fresh, '1', failure='Conflict')
        impact = self.cli('health', '--impact')
        self.assertNotIn('private-dra', impact)
        self.assertNotIn(str(root), impact)
        rows = {row['target']['pane']: row for row in json.loads(impact)['tasks']}
        self.assertEqual(set(rows), {middle, last, shell})
        for pane in (middle, last):
            self.assertEqual((rows[pane]['state'], rows[pane]['tab'], rows[pane]['tabRevision']), ('parked', tab['id'], '5'))
        self.assertEqual((rows[shell]['task'], rows[shell]['tab'], rows[shell]['space'], rows[shell]['state']),
                         (address['task'], fresh, space, 'open'))
        self.assertEqual(self.status(shell)['grants'], original['grants'])
        for pane in (middle, last):
            self.cli('send', pane, data=b'blocked', failure='Busy')
        os.write(fd, b'ft > proof; echo saved-$$\n')
        until(fd, f"saved-{original['pid']}".encode())
        self.assertEqual((root / 'sub/proof').read_text(), f"{original['pid']} private-draft\n")
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=4), 0)
        rpc(detach=dict(view=view))
        self.cli('send', task, data=b'echo still-live\n')
        self.cli('park', fresh, '1')
        self.cli('recover', tab['id'], '5', OP)
        self.cli('send', middle, data=b'live\n')
        self.cli('send', task, data=b'blocked', failure='Busy')
        self.cli('resize', shell, '90', '30', failure='Busy')
        self.assertEqual(self.cli(*commit), receipt)
        self.assertEqual(self.tabs('parked')[0]['id'], fresh)

    def test_transfer_split_then_retire_source_lost_reply_and_node_restart(self):
        first = self.cli('open', '--', '/bin/cat')
        split = self.cli('split', first, 'left', '1', '--', '/bin/cat')
        root = self.cli('open', '--', '/bin/cat')
        anchor = self.cli('split', root, 'right', '1', '--', '/bin/cat')
        before = json.loads(self.cli('tabs'))['layout']
        source, dest = before['tabs']
        owner = before['instance']
        jobs = {s['target']['pane']: (s['target'], s['pid']) for s in json.loads(self.cli('list'))}
        preview = json.loads(self.cli('move-pane-review', source['id'], '2', split, 'beside',
                                      dest['id'], '2', anchor, 'left'))
        self.assertEqual((preview['space'], preview['spaceName']), (before['space'], 'Home'))
        self.assertNotIn('project', preview)
        self.assertEqual(preview['before'], dict(source=source, destination=dest))
        surviving = dict(source, revision='3', splits=[])
        joined = dict(dest, revision='3', splits=[
            dict(dest['splits'][0], fork='2'),
            dict(anchor=anchor, side='left', target=source['splits'][0]['target'], fork='3')])
        self.assertEqual(preview['after'], dict(source=surviving, destination=joined))
        move = transfer_args(preview['request'])
        receipt = self.cli(*move)
        self.assertEqual(self.tabs(), [surviving, joined])
        self.cli(*move[:-3], 'right', *move[-2:], failure='Conflict')

        merge = json.loads(self.cli('move-pane-review', source['id'], '3', first, 'beside',
                                    dest['id'], '3', split, 'above'))
        request = merge['request']
        self.assertTrue(request['retire'])
        merged = dict(joined, revision='4', splits=[*joined['splits'],
                      dict(anchor=split, side='above', target=source['root'], fork='4')])
        self.assertEqual(merge['after'], dict(source=None, destination=merged))
        remaining = json.loads(self.cli('journal'))['journal']['ordinaryRemaining']
        self.discard_reply(owner, ['pane.transfer'], dict(transfer_pane=request))
        retired = dict(tab=source['id'], revision='4')
        after = dict(before, revision=str(int(before['revision']) + 4), tabs=[merged], retired=[retired])
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], after)
        stop(self.node)
        self.node = self.service('gentrix-node')
        result = self.cli('inspect', request['operation'], '--instance', owner['boot'], owner['keeper'])
        self.assertEqual(json.loads(result), dict(transferred_pane=dict(
            request=request, layout=after['revision'], source=retired,
            destination=dict(tab=dest['id'], revision='4'))))
        self.assertEqual(self.cli(*transfer_args(request)), result)
        self.assertEqual(self.cli(*move), receipt)
        self.assertEqual(json.loads(self.cli('journal'))['journal']['ordinaryRemaining'], remaining - 1)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], after)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], after)
        self.assertEqual({s['target']['pane']: (s['target'], s['pid'])
                          for s in json.loads(self.cli('list'))}, jobs)
        for binding in before['tasks']:
            location = json.loads(self.cli('address', 'task:' + binding['task']))
            self.assertEqual((location['tab'], location['target']['run']), (dest['id'], binding['run']))
        self.cli('move-pane', owner['boot'], owner['keeper'], after['revision'], dest['id'], '4',
                 first, 'keep', 'new', source['id'], '--operation', OP, failure='Conflict')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], after)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], after)

    def test_transfer_refuses_unreviewed_retirement_stale_parked_and_foreign_targets(self):
        pane = self.cli('open', '--', '/bin/cat')
        split = self.cli('split', pane, 'below', '1', '--', '/bin/cat')
        anchor = self.cli('open', '--', '/bin/cat')
        parked = self.cli('open', '--', '/bin/cat')
        home = json.loads(self.cli('tabs'))['layout']['space']
        away = self.cli('space-new', 'Away')
        foreign = self.cli('open', '--space', away, '--', '/bin/cat')
        root = self.root / 'project'
        root.mkdir()
        token = json.loads(self.cli('project-review', root))['review']
        project = self.cli('project-add', root, token)
        bound = self.cli('project-open', project, home)
        source, dest, held, other, project_tab = [t['id'] for t in self.tabs()]
        args = (source, '2', pane, 'beside', dest, '1', anchor, 'right')
        review = json.loads(self.cli('move-pane-review', *args))
        self.cli('park', held, '1')
        before = json.loads(self.cli('tabs'))['layout']
        owner = before['instance']
        prefix = ('move-pane', owner['boot'], owner['keeper'], before['revision'])
        current = dict(review['request'], layout=before['revision'])
        self.cli(*transfer_args(review['request']), failure='Stale')
        for field in ('boot', 'keeper'):
            stale = dict(current, instance=dict(owner, **{field: 'f' * 32}), operation=OP)
            self.cli(*transfer_args(stale), failure='Stale')
        self.cli('inspect', OP, failure='Missing')

        # Explicit keep/retire is a precondition, not an instruction to
        # discard the other panes or leave an empty tab behind.
        self.cli(*prefix, source, '2', pane, 'retire', 'beside', dest, '1', anchor,
                 'right', '--operation', OP, failure='Conflict')
        self.cli(*prefix, dest, '1', anchor, 'keep', 'beside', source, '2', pane,
                 'below', '--operation', '2' * 32, failure='Conflict')
        self.cli('move-pane-review', dest, '1', anchor, 'new', failure='Invalid')
        self.cli(*prefix, dest, '1', anchor, 'retire', 'new', '4' * 32,
                 '--operation', '3' * 32, failure='Invalid')
        self.cli(*prefix, source, '2', pane, 'keep', 'new', dest,
                 '--operation', '4' * 32, failure='Conflict')

        cases = [
            (source, '1', pane, 'keep', dest, '1', anchor, 'Stale'),
            (source, '2', pane, 'keep', dest, '2', anchor, 'Stale'),
            (source, '2', pane, 'keep', dest, '1', split, 'Stale'),
            (source, '2', foreign, 'keep', dest, '1', anchor, 'Stale'),
            (source, '2', pane, 'keep', source, '2', split, 'Invalid'),
            (source, '2', pane, 'keep', held, '2', parked, 'Conflict'),
            (held, '2', parked, 'retire', dest, '1', anchor, 'Conflict'),
            (source, '2', pane, 'keep', other, '1', foreign, 'Conflict'),
            (source, '2', pane, 'keep', project_tab, '1', bound, 'Conflict'),
        ]
        for i, (tab, rev, target, mode, to, expected, beside, error) in enumerate(cases, 5):
            with self.subTest(tab=tab, rev=rev, target=target, to=to, beside=beside):
                placement = ('beside', to, expected, beside, 'left')
                self.cli('move-pane-review', tab, rev, target, *placement, failure=error)
                refusal = self.cli(*prefix, tab, rev, target, mode, *placement,
                                   '--operation', f'{i:032x}', failure=error)
                self.assertEqual(json.loads(refusal), dict(refused=error.lower()))
                self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], before)
        self.cli('send', parked, data=b'blocked', failure='Busy')
        self.cli('send', pane, data=b'live\n')
        self.cli('send', anchor, data=b'live\n')

    def test_competing_transfers_change_only_the_winning_pair(self):
        pane = self.cli('open', '--', '/bin/cat')
        self.cli('split', pane, 'below', '1', '--', '/bin/cat')
        for _ in range(2):
            self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        source, *others = layout['tabs']
        reviews = [json.loads(self.cli('move-pane-review', source['id'], '2', pane,
                                       'beside', t['id'], '1', t['root']['pane'], 'right'))
                   for t in others]

        def submit(review):
            return sp.run([BIN / 'gentrix', *transfer_args(review['request'])],
                          cwd=self.root, env=self.env, capture_output=True, timeout=10)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(submit, reviews))
        winner, = [i for i, result in enumerate(results) if not result.returncode]
        self.assertEqual(json.loads(results[winner].stdout)['transferred_pane']['request'],
                         reviews[winner]['request'])
        self.assertIn(json.loads(results[1 - winner].stdout)['refused'], ('stale', 'conflict'))
        changed = reviews[winner]['after']
        others[winner] = changed['destination']
        expected = dict(layout, revision=str(int(layout['revision']) + 2),
                        tabs=[changed['source'], *others], retired=[])
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], expected)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], expected)

    def test_park_review_preserves_writers_and_private_input(self):
        left = self.cli('open', '--', '/usr/bin/python3', '-c', '''
import os, subprocess
os.environ['SECRET'] = 'private-env'
with subprocess.Popen(['/bin/sleep', '60']) as child:
    print('ready', flush=True)
    child.wait()
''', 'private-arg')
        right = self.cli('split', left, 'below', '1', '--', '/bin/sh', '-c', 'exit 23')
        self.cli('wait', right, '3')
        tab, = self.tabs()
        fd, _ = self.attach(left)
        until(fd, b'ready')
        os.write(fd, b'private-draft')
        until(fd, b'private-draft')
        before = self.status(left)
        self.assertIsNotNone(before['grants']['writer']['owner'])
        raw = self.cli('park-review', tab['id'], '2')
        self.assertNotIn('private-', raw)
        self.assertNotIn(before['grants']['writer']['owner'], raw)
        review = json.loads(raw)
        self.assertEqual((review['tab'], review['revision']), (tab['id'], '2'))
        live, exited = review['members']
        self.assertEqual((live['pane'], live['pid'], live['writer']), (left, before['pid'], True))
        self.assertEqual(live['program'], os.path.basename(os.readlink(f"/proc/{before['pid']}/exe")))
        self.assertFalse(live['incomplete'])
        self.assertEqual(live['descendants'], 1)
        child, = live['children']
        self.assertEqual(child['program'], 'sleep')
        self.assertEqual((exited['pane'], exited['exit']), (right, 23))
        self.assertIsNone(exited['program'])
        self.assertEqual(self.tabs(), [tab])
        self.assertEqual(self.status(left)['grants'], before['grants'])
        os.write(fd, b'-continued')
        until(fd, b'private-draft-continued')

    def test_park_review_requires_current_visible_tab_and_profile(self):
        pane = self.cli('open', '--', '/bin/cat')
        tab = self.tabs()[0]['id']
        self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        self.cli('park-review', tab, '1', failure='Stale')
        self.cli('park-review', 'f' * 32, '2', failure='unknown tab')
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=2\n')
        self.cli('park-review', tab, '2', failure='check the profile')
        path.unlink()
        source = b'schema=1\n[navigation]\npark_seconds=77\n'
        plan = json.loads(self.cli('config', 'plan', '-', data=source))['plan']
        self.cli('config', 'apply', '-', plan, data=source)
        path.write_text('schema=2\n')
        fallback = sp.run([BIN / 'gentrix', 'park-review', tab, '2'], capture_output=True,
                          env=self.env, cwd=self.root, check=True, timeout=10)
        self.assertIn(b'last approved', fallback.stderr)
        self.assertEqual(json.loads(fallback.stdout)['seconds'], 77)
        path.write_text('schema=1\n[navigation]\npark_seconds="unlimited"\n')
        self.assertIsNone(json.loads(self.cli('park-review', tab, '2'))['seconds'])
        self.cli('park', tab, '2', '2m')
        self.cli('park-review', tab, '3', failure='already parked')

    def test_park_review_does_not_release_size_or_clear_interrupted_paste(self):
        from events import Events

        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, signal, tty
tty.setraw(0)
os.write(1, b'\x1b[?2004h\x1b[6n')
while os.read(0, 1) != b'R': pass
print('ready', flush=True)
signal.pause()
''')
        other = self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        tab, free = layout['tabs']
        owner = layout['instance']
        pairs = (free['id'], '1', tab['id'], '1')
        park = ('park-tabs', owner['boot'], owner['keeper'], layout['space'],
                layout['revision'], 'unlimited', *pairs)
        fd, _ = self.attach(pane, '--read-only')
        until(fd, b'ready')
        rpc = Events.connect(self, ['view.attach', 'terminal.resize'])
        view = rpc(attach=dict(target=tab['root']))['attached']['view']
        rpc(grant=dict(view=view, right='size', expected='0'))
        self.cli('park-review', tab['id'], '1', failure='size control')
        self.cli('park-tabs-review', *pairs, failure='size control')
        self.cli(*park, failure='Conflict')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.cli('send', other, data=b'size still held\n')
        self.assertEqual(self.status(pane)['grants']['size']['owner'], view)
        rpc(detach=dict(view=view))
        self.cli('paste', pane, '--bracketed', data=b'x' * 65536, failure='paste stopped after')
        receipt = self.cli('paste-status', pane)
        self.cli('park-review', tab['id'], '1', failure='interrupted paste')
        self.cli('park-tabs-review', *pairs, failure='interrupted paste')
        self.cli(*park, failure='Conflict')
        self.assertEqual(self.cli('paste-status', pane), receipt)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.cli('send', other, data=b'paste still interrupted\n')

    def test_park_tabs_shared_hold_replay_and_independent_recovery(self):
        source = self.cli('space-new', 'Work')
        shell = self.cli('open', '--space', source, '--', '/bin/sh', '-i')
        split = self.cli('split', shell, 'right', '1', '--', '/bin/cat')
        other = self.cli('open', '--space', source, '--', '/bin/cat')
        before = json.loads(self.cli('tabs'))['layout']
        first, second = before['tabs']
        owner = before['instance']
        pairs = (second['id'], '1', first['id'], '2')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[navigation]\npark_seconds=77\n')
        fd, writer = self.attach(shell)
        until(fd, b'gx-ready>')
        os.write(fd, b'echo $$ private-draft')
        until(fd, b'private-draft')
        original = [self.status(p) for p in (shell, split, other)]
        grants = original[0]['grants']
        budget = self.cli('journal')
        raw = self.cli('park-tabs-review', *pairs)
        self.assertNotIn('private-draft', raw)
        self.assertNotIn(grants['writer']['owner'], raw)
        preview = json.loads(raw)
        members = []
        for tab in (second, first):
            single = json.loads(self.cli('park-review', tab['id'], tab['revision']))
            self.assertEqual(single.pop('seconds'), 77)
            members.append(single)
        self.assertEqual(preview, dict(instance=owner, source=source, layout=before['revision'],
                                       seconds=77, emptiesSource=True, tabs=members))
        self.assertTrue(members[1]['members'][0]['writer'])
        self.assertEqual(self.cli('journal'), budget)
        park = ('park-tabs', owner['boot'], owner['keeper'], source, preview['layout'])
        self.cli(*park, '77', *pairs, failure='Conflict')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(self.status(shell)['grants'], grants)
        self.cli('send', other, data=b'not parked\n')
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=4), 0)

        profile.write_text('schema=1\n[navigation]\npark_seconds="unlimited"\n')
        args = (*park, str(preview['seconds']), '--operation', OP)
        remaining = json.loads(self.cli('journal'))['journal']['ordinaryRemaining']
        result = self.cli(*args, *pairs)
        receipt = json.loads(result)['parked_tabs']
        hold = receipt['hold']
        self.assertEqual((hold['operation'], hold['seconds']), (OP, 77))
        self.assertEqual(int(hold['deadlineMs']) - int(hold['acceptedMs']), 77_000)
        revision = str(int(before['revision']) + 2)
        self.assertEqual(receipt, dict(instance=owner, source=source, layout=revision, hold=hold,
                                       tabs=[dict(tab=second['id'], revision='2'),
                                             dict(tab=first['id'], revision='3')]))
        parked = dict(before, revision=revision, tabs=[
            dict(first, revision='3', hold=hold), dict(second, revision='2', hold=hold)])
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], parked)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], parked)
        for pane in (shell, split, other):
            self.cli('send', pane, data=b'wrong', failure='Busy')
            self.cli('resize', pane, '92', '25', failure='Busy')
        for restart in (False, True):
            if restart:
                stop(self.node)
                self.node = self.service('gentrix-node')
            self.assertEqual(self.cli('inspect', OP), result)
            self.assertEqual(self.cli(*args, *pairs), result)
            self.cli(*args, *pairs[2:], *pairs[:2], failure='Conflict')
            self.cli(*park, 'unlimited', '--operation', OP, *pairs, failure='Conflict')
            self.assertEqual(json.loads(self.cli('tabs'))['layout'], parked)
            self.assertEqual(json.loads(self.cli('journal'))['journal']['ordinaryRemaining'],
                             remaining - 1)
        self.cli('recover', first['id'], '3', '2' * 32, failure='Conflict')
        self.cli('recover', first['id'], '3', OP)
        self.assertEqual(self.tabs('parked'), [parked['tabs'][1]])
        self.cli('send', other, data=b'wrong', failure='Busy')
        self.assertEqual(self.cli(*args, *pairs), result)
        self.cli('recover', second['id'], '2', OP)
        self.assertEqual(self.tabs('parked'), [])
        for prior in original:
            current = self.status(prior['target']['pane'])
            for key in ('target', 'pid', 'size'):
                self.assertEqual(current[key], prior[key])
        self.cli('send', shell, data=b'-continued > receipt; exit 17\n')
        self.assertEqual(json.loads(self.cli('wait', shell, '3'))['exit'], 17)
        self.assertEqual((self.root / 'receipt').read_text(),
                         f"{original[0]['pid']} private-draft-continued\n")
        self.cli('send', split, data=b'live\n')
        self.cli('send', other, data=b'live\n')

    def test_park_tabs_refuses_invalid_or_stale_set_atomically(self):
        other = self.cli('space-new', 'Other')
        for _ in range(4):
            self.cli('open', '--', '/bin/cat')
        self.cli('open', '--space', other, '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        first, second, held, ended, mixed = [t['id'] for t in layout['tabs']]
        pairs = (first, '1', second, '1')
        preview = json.loads(self.cli('park-tabs-review', *pairs))
        self.assertFalse(preview['emptiesSource'])
        home, owner = layout['space'], layout['instance']
        park = ('park-tabs', owner['boot'], owner['keeper'], home)
        self.cli(*park, preview['layout'], 'unlimited', '--operation', OP, held, '1', ended, '1')
        active, closing = self.tabs('parked')
        self.assertEqual(active['hold'], closing['hold'])
        self.assertIsNone(active['hold']['deadlineMs'])
        self.assertIsNone(active['hold']['seconds'])
        fd, proc, _ = self.review(closing, OP)
        os.write(fd, f'end {ended}\n'.encode())
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(self.tabs('parked'), [active])
        before = json.loads(self.cli('tabs'))['layout']
        self.assertTrue(json.loads(self.cli('park-tabs-review', *pairs))['emptiesSource'])
        revision = before['revision']
        unknown = 'f' * 32
        self.cli(*park, preview['layout'], '10', *pairs, failure='Stale')
        self.cli('park-tabs', owner['boot'], unknown, home, revision, '10', *pairs, failure='Stale')
        self.cli('park-tabs', unknown, owner['keeper'], home, revision, '10', *pairs, failure='Stale')
        self.cli('park-tabs', owner['boot'], owner['keeper'], other, revision, '10', *pairs,
                 failure='Stale')
        for value in ('0', '2147483648'):
            self.cli(*park, revision, value, *pairs, failure='expected')
        for args, review_error, commit_error in [
            ((first, '1'), 'Invalid', 'Invalid'),
            ((first, '1', first, '1'), 'Invalid', 'Invalid'),
            ((first, '1', second, '0'), 'Invalid', 'Invalid'),
            ((first, '1', second, '2'), 'Stale', 'Stale'),
            ((first, '1', held, '2'), 'parked', 'Conflict'),
            ((first, '1', ended, '3'), 'ended', 'Exited'),
            ((first, '1', mixed, '1'), 'same source', 'Stale'),
            ((first, '1', unknown, '1'), 'unknown tab', 'Stale'),
        ]:
            with self.subTest(args=args):
                self.cli('park-tabs-review', *args, failure=review_error)
                self.cli(*park, revision, '10', *args, failure=commit_error)
                self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], before)
        stop(self.node)
        (self.root / 'state/gentrix').rename(self.root / 'held')
        self.node = self.service('gentrix-node')
        self.cli('park-tabs-review', *pairs, failure='Storage blocked')
        self.cli(*park, revision, '10', *pairs, failure='StorageBlocked')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)

    def test_competing_park_tabs_leave_losing_remainder_live(self):
        for _ in range(3):
            self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        first, common, last = layout['tabs']

        def attempt(tab):
            return sp.run([BIN / 'gentrix', 'park-tabs', owner['boot'], owner['keeper'],
                           layout['space'], layout['revision'], '2147483647',
                           tab['id'], '1', common['id'], '1'],
                          cwd=self.root, env=self.env, capture_output=True, text=True, timeout=10)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(attempt, (first, last)))
        winner, = [p for p in results if not p.returncode]
        loser, = [p for p in results if p.returncode]
        self.assertRegex(loser.stderr, 'Stale|Conflict')
        receipt = json.loads(winner.stdout)['parked_tabs']
        hold = receipt['hold']
        self.assertIn('operation ' + hold['operation'], winner.stderr)
        self.assertRegex(loser.stderr, r'operation [0-9a-f]{32}\n')
        self.assertEqual(hold['seconds'], 2147483647)
        remaining = last if winner is results[0] else first
        expected = [t if t == remaining else dict(t, revision='2', hold=hold) for t in layout['tabs']]
        after = dict(layout, tabs=expected, revision=str(int(layout['revision']) + 2))
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], after)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], after)
        self.cli('send', remaining['root']['pane'], data=b'still live\n')

    def test_custom_profile_and_cold_evidence(self):
        self.assertEqual(json.loads(self.cli('saved'))['evidence'], 'absent')
        pane = self.cli('open', '--', '/bin/cat')
        tab = self.tabs()[0]['id']
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=1\n[navigation]\npark_seconds="unlimited"\n')
        self.cli('park', tab, '1')
        first = self.tabs()[0]['hold']
        self.assertIsNone(first['deadlineMs'])
        path.write_text('schema=1\n[navigation]\npark_seconds=15\n')
        self.assertEqual(self.tabs()[0]['hold'], first)
        self.cli('recover', tab, '2', first['operation'])
        for bad in ('0','2147483648','3.5','-1','1193047h'):
            self.cli('park',tab,'3',bad,failure='expected')
        for revision, options, seconds in [(3,['2h'],7200),(5,['5m'],300),(7,[],15),(9,['2147483647'],2147483647)]:
            self.cli('park',tab,str(revision),*options)
            hold = self.tabs()[0]['hold']
            self.assertEqual(hold['seconds'], seconds)
            self.cli('recover',tab,str(revision+1),hold['operation'])
        self.cli('park', tab, '11', '1s')
        last = self.tabs()[0]
        self.cli('recover', tab, '12', first['operation'], failure='Conflict')
        time.sleep(1.01)
        self.assertEqual(json.loads(self.cli('parked'))['needsReview'], [tab])
        self.assertIsNone(self.status(pane)['exit'])
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.assertEqual(self.tabs(), [])
        saved = json.loads(self.cli('saved'))
        self.assertEqual(saved['evidence'], 'interrupted')
        self.assertTrue(saved['readOnly'])
        self.assertEqual(saved['checkpoint']['layout']['tabs'], [last])
        self.cli('inspect', last['hold']['operation'], failure='Stale')
        self.assertEqual(json.loads(self.cli('list')), [])

    def review(self, tab, scope, prompt=b'[Cancel]', command='end', options=()):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        placement = [tab['id'], tab['revision']] if tab else []
        proc = sp.Popen([BIN / 'gentrix', command, *placement, *options, scope],
                        stdin=slave, stderr=slave, stdout=sp.PIPE, env=self.env, cwd=self.root)
        os.close(slave)
        self.addCleanup(stop, proc)
        message = until(master, prompt)
        return master, proc, message

    def test_emergency_fences_concurrent_reviews_even_when_handler_is_silent(self):
        os.mkfifo(self.root / 'observed')
        events = os.open(self.root / 'observed', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, events)
        job = self.cli('open', '--', '/usr/bin/python3', '-c', '''
import signal
def record(*_):
    with open('signals', 'a') as f: f.write('x')
    with open('observed', 'w') as f: f.write('x')
signal.signal(signal.SIGTERM, record)
print('ready', flush=True)
while True: signal.pause()
''')
        self.cli('wait-output', job, '3', '--screen', 'ready')
        tab, = self.tabs()
        target = self.status(job)['target']
        keeper = target['instance']['keeper']
        budget = self.cli('journal')
        self.cli('emergency-stop', tab['id'], '1', job, failure='interactive')
        fd, cancelled, text = self.review(tab, job, command='emergency-stop')
        self.assertIn(b'Only the latest emergency receipt', text)
        os.write(fd, f'stop {job}\n'.encode())
        self.assertNotEqual(cancelled.wait(timeout=3), 0)
        self.assertFalse((self.root / 'signals').exists())
        fd, stale, _ = self.review(tab, job, command='emergency-stop')
        # A round trip through a fresh writer must invalidate the review
        # even when it submits no bytes and produces no new output.
        master, writer = self.attach(job)
        until(master, b'ready')
        os.write(master, b'\x1d')
        self.assertEqual(writer.wait(timeout=3), 0)
        os.write(fd, f'emergency {job}\n'.encode())
        self.assertNotEqual(stale.wait(timeout=3), 0)
        self.assertEqual(self.cli('journal'), budget)
        normal, old, _ = self.review(tab, job, command='stop')
        slow, second, _ = self.review(tab, job, command='emergency-stop')
        fd, winner, _ = self.review(tab, job, command='emergency-stop')
        os.write(fd, f'emergency {job}\n'.encode())
        receipt = json.loads(winner.communicate(timeout=4)[0])
        self.assertEqual(receipt['emergency']['state'], 'requested')
        until(events, b'x')
        self.assertFalse(receipt['emergency']['durable'])
        self.assertEqual(self.cli('journal'), budget)
        for channel, proc, command in [(normal, old, 'stop'), (slow, second, 'emergency')]:
            os.write(channel, f'{command} {job}\n'.encode())
            self.assertNotEqual(proc.wait(timeout=3), 0)
        self.assertEqual(self.tabs(), [tab])
        key = receipt['emergency']['review']
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('emergency-inspect', keeper, job, key)), receipt)
        self.cli('emergency-inspect', OP, job, key, failure='Stale')
        self.cli('emergency-inspect', keeper, job, OP, failure='Missing')
        self.cli('inspect', key, failure='Missing')
        self.assertEqual((self.root / 'signals').read_text(), 'x')
        self.assertIsNone(self.status(job)['exit'])
        fd, proc, _ = self.review(tab, job, command='emergency-stop')
        stop(self.node)
        os.write(fd, f'emergency {job}\n'.encode())
        self.assertNotEqual(proc.wait(timeout=3), 0)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('emergency-inspect', keeper, job, key)), receipt)
        self.assertEqual((self.root / 'signals').read_text(), 'x')

    def test_completed_turn_follows_park_and_removal_without_marking_its_neighbor(self):
        script = r'printf "\033]7501;state=working\007\033]7501;state=done\007"'
        done = self.cli('open', '--', '/bin/sh', '-c', script)
        self.cli('wait', done, '3')
        side = self.cli('split', done, 'right', '1', '--', '/bin/sh', '-c', script + '; printf ready; read draft')
        self.cli('wait-output', side, '3', '--screen', 'ready')
        before = self.status(side)
        tab, = self.tabs()
        owner = before['target']['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        def inspect(state, unread):
            result = json.loads(self.cli('completed', *guard))
            self.assertEqual((result['scanned'], result['unread']), (2, unread))
            rows = {r['target']['pane']: r for r in result['runs']}
            self.assertEqual(set(rows), {done, side})
            self.assertEqual(rows[done]['state'], state)
            self.assertFalse(rows[side]['items'][0]['read'])
            return rows[done]
        def pin(run):
            item, = run['items']
            return json.dumps(dict(task=run['task'], target=run['target'], **{
                key:item[key] for key in ('turn', 'sequence', 'change', 'revision')})).encode()
        open_pin = pin(inspect('open', 2))
        hold = json.loads(self.cli('park', tab['id'], '2', 'unlimited'))['changed']['hold']
        self.assertEqual(pin(inspect('parked', 2)), open_pin)
        self.cli('completed', 'open', '--stdin', *guard, data=open_pin)
        read = pin(inspect('parked', 1))
        self.cli('recover', tab['id'], '3', hold['operation'])
        active, = self.tabs()
        review, proc, _ = self.review(active, done, command='close-pane')
        os.write(review, f'close {done}\n'.encode())
        self.assertEqual(json.loads(proc.communicate(timeout=5)[0])['changed']['closed'], done)
        self.assertEqual(pin(inspect('removed', 1)), read)
        self.cli('completed', 'unread', '--stdin', *guard, data=read)
        self.assertNotEqual(pin(inspect('removed', 2)), open_pin)
        self.assertEqual(self.status(side)['grants'], before['grants'])

    def test_close_finished_root_keeps_draft_history_and_receipt_after_retirement(self):
        from events import Events
        done = self.cli('open', '--', '/bin/sh', '-c', 'echo final; exit 19')
        self.cli('wait', done, '3')
        _, sole, _ = self.review(self.tabs()[0], done, b'Stale', 'close-pane')
        self.assertNotEqual(sole.wait(timeout=3), 0)
        sibling = self.cli('split', done, 'right', '1', '--', '/bin/sh', '-i')
        other = self.cli('open', '--', '/bin/cat')
        tab, dest = self.tabs()
        location = json.loads(self.cli('address', done))
        task = 'task:' + location['task']
        self.cli('wait-close', '--pane', done, '0', failure='timed out')
        self.cli('wait-close', '--pane', OP, '0', failure='Missing')
        self.cli('close-pane', tab['id'], '2', done, data=f'close {done}\n'.encode(), failure='interactive')
        fd, writer = self.attach(sibling)
        until(fd, b'gx-ready>')
        os.write(fd, b'echo original')
        until(fd, b'original')
        grant = self.status(sibling)['grants']
        review, proc, text = self.review(tab, done, command='close-pane')
        self.assertNotIn(sibling.encode(), text)
        self.assertIn(b'No signal', text)
        os.write(review, f'stop {done}\n'.encode())
        self.assertNotEqual(proc.wait(timeout=4), 0)
        self.assertEqual(self.tabs(), [tab, dest])
        legacy = Events.connect(self, ['tab.inspect', 'events.subscribe', 'run.inspect', 'pane.arrange'])
        cursor = legacy(observe=dict(tab=tab['id']))['observation']['cursor']
        snap = json.loads(self.cli('events', '--tab', tab['id']))
        wait = sp.Popen([BIN / 'gentrix', 'wait-close', '--pane', done, '5'], env=self.env, cwd=self.root, stdout=sp.PIPE)
        self.addCleanup(stop, wait)
        review, proc, _ = self.review(tab, done, command='close-pane', options=['--operation', OP])
        os.write(review, f'close {done}\n'.encode())
        receipt = json.loads(proc.communicate(timeout=4)[0])
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(receipt['changed'], dict(instance=location['target']['instance'], tab=tab['id'],
                                                  revision='3', closed=done, hold=None))
        expected = dict(tab=tab['id'], pane=done, closed=OP)
        self.assertEqual(json.loads(wait.communicate(timeout=5)[0]), expected)
        self.cli('wait-close', '--pane', sibling, '0', failure='timed out')
        self.cli('wait-close', tab['id'], '0', failure='timed out')
        self.assertEqual(self.tabs(), [dict(tab, revision='3', root=tab['splits'][0]['target'], splits=[]), dest])
        closed = dict(target=tab['root'], tab=tab['id'], revision='3', space=location['space'], operation=OP, exit=19)
        self.assertEqual(json.loads(self.cli('events', '--tab', tab['id']))['snapshot']['layout']['closed'], [closed])
        self.assertNotIn('closed', json.loads(self.cli('events', '--tab', dest['id']))['snapshot']['layout'])
        batch = json.loads(self.cli('events', '--after', snap['resume']))['events']
        self.assertEqual([e['activity'] for e in batch], [dict(closed=dict(pane=done, revision='3', operation=OP))])
        self.assertEqual(legacy(events=dict(after=cursor, millis=0)), {'refused': 'unsupported'})
        self.assertEqual(legacy(tabs={}), {'refused': 'unsupported'})
        self.assertEqual(legacy(inspect=dict(operation=OP)), {'refused': 'unsupported'})
        self.assertEqual(self.status(sibling)['grants'], grant)
        os.write(fd, b'-draft > proof\n')
        until(fd, b'gx-ready>')
        self.assertEqual((self.root / 'proof').read_text(), 'original-draft\n')
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=3), 0)
        request = json.loads(self.cli('move-pane-review', tab['id'], '3', sibling, 'beside', dest['id'], '1', other, 'left'))['request']
        self.cli(*transfer_args(request))
        self.assertEqual(len(self.tabs()), 1)
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('inspect', OP)), receipt)
        self.assertEqual(json.loads(self.cli('wait-close', '--pane', done, '0')), expected)
        observed = json.loads(self.cli('wait-close', '--observe', '--pane', task, '0'))
        self.assertEqual((observed['closure'], observed['operation'], observed['tab']), ('removed', OP, tab['id']))
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout']['closed'], [closed])
        self.assertEqual(json.loads(self.cli('address', task)), dict(location, tabRevision='3', closed=OP))
        removed = json.loads(self.cli('address', '--explain', task))
        self.assertEqual(removed['status'], 'unique')
        self.assertEqual(removed['candidates'], [dict(task=location['task'], target=location['target'], space=location['space'],
                                                     tab=tab['id'], tabRevision='3', state='removed')])
        for key in ['tab:' + tab['id'], 'pane:' + done, 'run:' + location['target']['run']]:
            self.assertEqual(json.loads(self.cli('address', '--explain', key)), removed)
        recorded = next(t for t in json.loads(self.cli('resources'))['tasks'] if t['task'] == location['task'])
        self.assertEqual((recorded['state'], recorded['exit'], recorded['eof']), ('removed', 19, True))
        limits = json.loads(self.cli('health', '--limits'))
        self.assertEqual((limits['tabs'], limits['tasks'], limits['removed'], limits['panes']['used']), (1, 3, 1, 3))
        impact = json.loads(self.cli('health', '--impact'))
        self.assertEqual(impact['programs'], 3)
        self.assertEqual({t['target']['pane'] for t in impact['tasks']}, {sibling, other})
        self.assertEqual((recorded['tab'], recorded['target']), (tab['id'], location['target']))
        pin = json.dumps(location['target'])
        owner = location['target']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        for selector in (task, done):
            poll = ['wait-close', '--pane', selector, '0', '--target']
            self.assertEqual(json.loads(self.cli(*poll, pin, *guard)), expected)
            self.cli(*poll, json.dumps(dict(location['target'], occupant='2')), *guard, failure='Stale')
            self.cli(*poll, pin, *guard[:-1], '7' * 32, failure='Stale')
        self.cli('wait-close', '--pane', 'label:done', '0', failure='resolve the label')
        sample = json.loads(self.cli('describe', '--examples', task, '--target', pin))
        scope = sample['scope']
        self.assertEqual(scope['inactive'], {'removed': OP})
        self.assertFalse(scope['active'] or scope['split'])
        self.assertEqual((scope['tab'], scope['tabRevision'], scope['space']), (tab['id'], '3', location['space']))
        self.assertEqual(scope['target'], location['target'])
        self.assertNotIn('final', json.dumps(scope))
        self.assertNotIn(sibling, json.dumps(sample['examples']))
        self.assertTrue({'events.subscribe', 'tab.inspect', 'pane.transfer'}.isdisjoint(sample['examples']))
        self.assertIn('pane.capture', sample['examples'])
        for name, example in sample['examples'].items():
            _, *command = shlex.split(example['command'])
            if '--target' in command:
                self.assertEqual(json.loads(command[command.index('--target') + 1]), location['target'])
                self.cli(*command, failure='Missing' if name in ('gents.link', 'layout.folder') else None)
        self.cli('describe', '--examples', task, '--target', json.dumps(self.status(sibling)['target']), failure='Stale')
        self.assertEqual(self.cli('capture', task), 'final')
        cut = json.loads(self.cli('evidence', task, '--target', json.dumps(location['target'])))
        self.assertEqual((cut['closed'], cut['exit'], cut['eof'], cut['finished']), (OP, 19, True, True))
        self.assertEqual(cut['text'].strip(), 'final')
        self.assertEqual(json.loads(self.cli('wait', done, '0'))['exit'], 19)
        self.cli('send', done, data=b'no', failure='Busy')

    def test_close_wait_follows_moves_and_rejects_stale_and_parked_reviews(self):
        live = self.cli('open', '--', '/bin/cat')
        opening = '2' * 32
        done = self.cli('split', live, 'below', '1', '--operation', opening, '--', '/bin/true')
        target = self.cli('open', '--', '/bin/cat')
        self.cli('wait', done, '3')
        tab, dest = self.tabs()
        _, blocked, _ = self.review(tab, live, b'Busy', 'close-pane')
        self.assertNotEqual(blocked.wait(timeout=4), 0)
        address = json.loads(self.cli('address', done))
        key = 'task:' + address['task']
        self.cli('wait-close', '--pane', key, '0', '--target', json.dumps(tab['root']), failure='Stale')
        wait = sp.Popen([BIN / 'gentrix', 'wait-close', '--observe', '--pane', key, '6', '--target', json.dumps(address['target'])],
                        env=self.env, cwd=self.root, stdout=sp.PIPE)
        self.addCleanup(stop, wait)
        owner = address['target']['instance']
        launch = ['wait-close', '--observe', '--pane', 'operation:' + opening]
        guard = ['--instance', owner['boot'], owner['keeper']]
        following = sp.Popen([BIN / 'gentrix', *launch, '6', *guard], env=self.env, cwd=self.root, stdout=sp.PIPE)
        self.addCleanup(stop, following)
        session, proc, _ = self.review(tab, done, command='close-pane')
        request = json.loads(self.cli('move-pane-review', tab['id'], '2', done, 'beside', dest['id'], '1', target, 'left'))['request']
        self.cli(*transfer_args(request))
        os.write(session, f'close {done}\n'.encode())
        self.assertNotEqual(proc.wait(timeout=4), 0)
        self.cli('park', dest['id'], '2', 'unlimited')
        held, = self.tabs('parked')
        _, denied, _ = self.review(held, done, b'Stale', 'close-pane')
        self.assertNotEqual(denied.wait(timeout=4), 0)
        self.cli('recover', dest['id'], '3', held['hold']['operation'])
        self.assertIsNone(wait.poll())
        self.assertIsNone(following.poll())
        session, proc, _ = self.review(self.tabs()[1], done, command='close-pane', options=['--operation', OP])
        os.write(session, f'close {done}\n'.encode())
        self.assertEqual(proc.wait(timeout=4), 0)
        query = dict(version=1, capability='operation.receipt', scope=dict(operation=dict(instance=owner, id=OP)))
        observed = dict(until='pane', observed=True, target=address['target'], tab=dest['id'],
                        instance=owner, operation=OP, closure='removed', receipt=query)
        self.assertEqual(json.loads(wait.communicate(timeout=5)[0]), observed)
        self.assertEqual(json.loads(following.communicate(timeout=5)[0]), observed)
        pin = ['--target', json.dumps(address['target'])]
        self.assertEqual(json.loads(self.cli(*launch, '0', *pin, *guard)), observed)
        self.assertEqual(json.loads(self.cli('wait-close', '--observe', '--pane', key, '0', *pin)), observed)
        self.assertEqual(json.loads(self.cli('wait-close', '--pane', key, '0', *pin)),
                         dict(tab=dest['id'], pane=done, closed=OP))
        refused = self.cli('wait-close', '--observe', '--pane', key, '0', '--target', json.dumps(tab['root']), failure='Stale')
        self.assertEqual(json.loads(refused), {'refused': 'stale'})
        self.assertIsNone(self.status(live)['exit'])
        self.assertIsNone(self.status(target)['exit'])
        new = self.cli('split', target, 'right', '5', '--', '/bin/cat')
        branch, = self.tabs()[1]['splits']
        self.assertEqual((branch['fork'], branch['target']['pane']), ('6', new))

    def test_close_needs_both_exit_and_eof(self):
        shell = self.cli('open', '--', '/bin/cat')
        os.mkfifo(self.root / 'release')
        fd = os.open(self.root / 'release', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        pane = self.cli('split', shell, 'left', '1', '--', '/usr/bin/python3', '-c', '''
import os, select, signal
signal.signal(signal.SIGHUP, signal.SIG_IGN)
with open('release') as gate:
    if os.fork(): os._exit(7)
    select.select([gate], [], [], 20)
    print('final bytes')
''')
        tab, = self.tabs()
        try:
            result = json.loads(self.cli('wait', pane, '3', '--exit'))
            self.assertEqual((result['exit'], result['eof']), (7, False))
            target = result['target']
            impact = json.loads(self.cli('health', '--impact'))
            leader = next(t for t in impact['tasks'] if t['target'] == target)
            self.assertEqual((leader['exit'], leader['eof'], leader['ownerUnavailable']), (7, False, False))
            owner = target['instance']
            key = 'task:' + json.loads(self.cli('address', pane))['task']
            pin = ['--target', json.dumps(target), '--instance', owner['boot'], owner['keeper']]
            self.assertEqual(json.loads(self.cli('wait', '--observe', key, '0', '--exit', *pin)),
                             dict(until='exit', observed=True, target=target, exit=7, eof=False))
            self.assertEqual(json.loads(self.cli('wait', '--observe', key, '0', *pin)),
                             dict(until='drain', observed=False, target=target, exit=7, eof=False))
            refused = self.cli('wait', '--observe', shell, '0', *pin, failure='Stale')
            self.assertEqual(json.loads(refused), {'refused': 'stale'})
            self.cli('wait', key, '0', *pin, failure='timed out')
            self.assertEqual(json.loads(self.cli('wait-close', '--observe', tab['id'], '0')),
                             dict(until='tab', observed=False, tab=tab['id'], instance=owner, target=None, operation=None, closure=None))
            _, proc, _ = self.review(tab, pane, b'Busy', 'close-pane')
            self.assertNotEqual(proc.wait(timeout=3), 0)
        finally:
            os.write(fd, b'done\n')
        self.assertEqual(json.loads(self.cli('wait', '--observe', key, '3', *pin)),
                         dict(until='drain', observed=True, target=target, exit=7, eof=True))
        remaining, = json.loads(self.cli('health', '--impact'))['tasks']
        self.assertEqual(remaining['target']['pane'], shell)
        self.assertEqual(self.cli('capture', pane), 'final bytes')
        self.assertEqual(self.tabs(), [tab])
        self.cli('wait-close', '--pane', pane, '0', failure='timed out')

    def test_stop_scope_survives_exit_and_preserves_the_other_writer(self):
        from events import Events
        first = self.cli('open', '--', '/bin/sh', '-i')
        job = self.cli('split', first, 'right', '1', '--', '/bin/cat')
        self.cli('send', job, data=b'kept')
        self.cli('wait-output', job, '3', '--screen', 'kept')
        tab, = self.tabs()
        master, user = self.attach(first)
        until(master, b'gx-ready>')
        os.write(master, b'echo sibling')
        until(master, b'sibling')
        grants = self.status(first)['grants']
        confirm = f'stop {job}\n'.encode()
        self.cli('stop', tab['id'], tab['revision'], job, data=confirm, failure='interactive')
        _, owned, _ = self.review(tab, first, b'Conflict', 'stop')
        self.assertNotEqual(owned.wait(timeout=3), 0)
        for text in [b'\n', f'stop {first}\n'.encode(), f"end {tab['id']}\n".encode()]:
            fd, proc, msg = self.review(tab, job, command='stop')
            self.assertIn(job.encode(), msg)
            self.assertNotIn(first.encode(), msg)
            self.assertIn(b'pane stays open', msg)
            os.write(fd, text)
            self.assertNotEqual(proc.wait(timeout=3), 0)
            self.assertIsNone(self.status(job)['exit'])
        before = json.loads(self.cli('events', '--tab', tab['id']))['resume']
        legacy = Events.connect(self, ['tab.inspect', 'events.subscribe'])
        cursor = legacy(observe=dict(tab=tab['id']))['observation']['cursor']
        fd, proc, _ = self.review(tab, job, command='stop', options=['--operation', OP])
        os.write(fd, confirm)
        out = proc.communicate(timeout=4)[0]
        self.assertEqual(proc.returncode, 0)
        receipt = json.loads(out)
        result = dict(pane=job, state='requested')
        self.assertEqual(receipt['changed']['stops'], [result])
        self.assertEqual(self.status(first)['grants'], grants)
        os.write(master, b'-after > proof\n')
        until(master, b'gx-ready>')
        self.assertEqual((self.root / 'proof').read_text(), 'sibling-after\n')
        os.write(master, b'\x1d')
        self.assertEqual(user.wait(timeout=3), 0)
        self.assertEqual(json.loads(self.cli('wait', job, '3'))['exit'], -15)
        self.assertEqual(self.cli('capture', job), 'kept')
        self.assertEqual(self.tabs(), [dict(tab, revision='3')])
        self.cli('wait-close', tab['id'], '0', failure='timed out')
        self.assertEqual(legacy(events=dict(after=cursor, millis=0)), {'refused': 'unsupported'})
        batch = json.loads(self.cli('events', '--after', before))['events']
        signals = [e['activity']['signal'] for e in batch if 'signal' in e['activity']]
        self.assertEqual(signals, [dict(operation=OP, revision='3', stop=result)])
        _, exited, _ = self.review(self.tabs()[0], job, b'Exited', 'stop')
        self.assertNotEqual(exited.wait(timeout=3), 0)
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('inspect', OP)), receipt)
        self.assertEqual(self.tabs(), [dict(tab, revision='3')])

    def test_stop_rechecks_membership_output_grants_and_hold(self):
        left = self.cli('open', '--', '/bin/cat')
        right = self.cli('split', left, 'below', '1', '--', '/bin/cat')
        foreign = self.cli('open', '--', '/bin/cat')
        tab = self.tabs()[0]
        _, wrong, _ = self.review(tab, foreign, b'Stale', 'stop')
        self.assertNotEqual(wrong.wait(timeout=3), 0)
        for action in ['output', 'authority', 'park']:
            fd, proc, _ = self.review(tab, right, command='stop')
            if action == 'output':
                self.cli('send', right, data=b'changed')
                self.cli('wait-output', right, '3', '--screen', 'changed')
            elif action == 'authority':
                self.cli('resize', right, '101', '36')
            else:
                self.cli('park', tab['id'], '2', 'unlimited')
            os.write(fd, f'stop {right}\n'.encode())
            self.assertNotEqual(proc.wait(timeout=3), 0)
            self.assertTrue(all(s['exit'] is None for s in json.loads(self.cli('list'))))
        held, = self.tabs('parked')
        _, proc, _ = self.review(held, right, b'Stale', 'stop')
        self.assertNotEqual(proc.wait(timeout=3), 0)
        self.assertEqual(self.tabs('parked'), [held])

    def test_stop_signal_receipt_is_not_exit_or_permission_to_repeat(self):
        job = self.cli('open', '--', '/usr/bin/python3', '-c', '''
import signal
def record(*_):
    with open('signals', 'a') as f: f.write('x')
    print('handled', flush=True)
signal.signal(signal.SIGTERM, record)
print('ready', flush=True)
while True: signal.pause()
''')
        self.cli('wait-output', job, '3', '--screen', 'ready')
        tab, = self.tabs()
        fd, proc, _ = self.review(tab, job, command='stop', options=['--operation', OP])
        os.write(fd, f'stop {job}\n'.encode())
        result = json.loads(proc.communicate(timeout=4)[0])
        self.assertEqual(result['changed']['stops'], [dict(pane=job, state='requested')])
        self.cli('wait-output', job, '3', '--screen', 'handled')
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('inspect', OP)), result)
        fd, proc, _ = self.review(self.tabs()[0], job, command='stop', options=['--operation', OP])
        os.write(fd, f'stop {job}\n'.encode())
        self.assertNotEqual(proc.wait(timeout=3), 0)
        self.assertEqual((self.root / 'signals').read_text(), 'x')
        self.assertIsNone(self.status(job)['exit'])
        self.assertEqual(self.tabs(), [dict(tab, revision='2')])

    def test_end_is_reviewed_and_signal_is_not_exit(self):
        left = self.cli('open', '--operation', OP, '--', '/bin/cat')
        right = self.cli('split', left, 'below', '1', '--', '/bin/sh', '-c', 'echo final; exit 23')
        self.cli('wait', right, '3')
        tab, = self.tabs()
        self.cli('park', tab['id'], '2', 'unlimited')
        tab, = self.tabs()
        hold = tab['hold']['operation']
        confirm = f"end {tab['id']}\n".encode()
        self.cli('end', tab['id'], '3', hold, data=confirm, failure='interactive')
        fd, proc, msg = self.review(tab, hold)
        self.assertIn(left.encode(), msg)
        self.assertIn(right.encode(), msg)
        os.write(fd, b'\n')
        self.assertNotEqual(proc.wait(timeout=4), 0)
        self.assertIsNone(self.status(left)['exit'])
        fd, proc, _ = self.review(tab, hold)
        self.cli('recover', tab['id'], '3', hold)
        os.write(fd, confirm)
        self.assertNotEqual(proc.wait(timeout=4), 0)
        self.assertIsNone(self.status(left)['exit'])
        self.cli('park', tab['id'], '4', 'unlimited')
        tab, = self.tabs()
        fd, proc, _ = self.review(tab, tab['hold']['operation'])
        watcher = sp.Popen([BIN / 'gentrix', 'wait-close', tab['id'], '4'], stdout=sp.PIPE, cwd=self.root, env=self.env)
        self.addCleanup(stop, watcher)
        os.write(fd, confirm)
        out, _ = proc.communicate(timeout=5)
        closed, _ = watcher.communicate(timeout=5)
        self.assertEqual(watcher.returncode, 0)
        self.assertEqual(json.loads(closed), dict(tab=tab['id'], end=self.tabs()[0]['end']))
        observed = json.loads(self.cli('wait-close', '--observe', tab['id'], '0'))
        self.assertEqual(json.loads(self.cli('observe', data=json.dumps(observed.pop('receipt')).encode())),
                         dict(instance=tab['root']['instance'], operation=json.loads(closed)['end'],
                              state='published', outcome=json.loads(out)))
        self.assertEqual(observed, dict(until='tab', observed=True, tab=tab['id'], instance=tab['root']['instance'],
                                        target=None, operation=json.loads(closed)['end'], closure='ended'))
        scan = json.loads(self.cli('search-output', '--state', 'ended', data=b'final'))
        self.assertEqual(scan['scanned'], 2)
        ended, = scan['results']
        self.assertEqual((ended['tab'], ended['state'], ended['target']['pane']), (tab['id'], 'ended', right))
        self.assertEqual(json.loads(self.cli('search-output', '--state', 'open', data=b'final'))['eligible'], 0)
        self.assertEqual(self.cli('wait-close', tab['id'], '0'), closed.decode().strip())
        for pane in (left, right):
            observed = json.loads(self.cli('wait-close', '--observe', '--pane', pane, '0'))
            self.assertEqual((observed['closure'], observed['operation']), ('ended', json.loads(closed)['end']))
            if pane == left:
                owner = tab['root']['instance']
                self.assertEqual(json.loads(self.cli('wait-close', '--observe', '--pane', 'operation:' + OP, '0',
                                                     '--instance', owner['boot'], owner['keeper'])), observed)
            self.assertEqual(json.loads(self.cli('wait-close', '--pane', pane, '0')),
                             dict(pane=pane, tab=tab['id'], closed=self.tabs()[0]['end']))
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(out)['changed']['stops'],
                         [{'pane': left, 'state': 'requested'}, {'pane': right, 'state': 'exited'}])
        self.assertEqual(json.loads(self.cli('wait', left, '3'))['exit'], -15)
        self.assertEqual(json.loads(self.cli('wait', '--observe', left, '0', '--exit')),
                         dict(until='exit', observed=True, target=tab['root'], exit=-15, eof=True))
        self.assertEqual(self.status(right)['exit'], 23)
        self.assertEqual(self.cli('capture', right), 'final')
        address = json.loads(self.cli('address', right))
        sample = json.loads(self.cli('describe', '--examples', 'task:' + address['task'], '--target', json.dumps(address['target'])))
        self.assertEqual(sample['scope']['inactive'], {'ended': self.tabs()[0]['end']})
        counts = json.loads(self.cli('spaces', '--explain', address['space'], '--layout', sample['scope']['layoutRevision']))
        self.assertEqual((counts['open'], counts['parked'], counts['ended']), (0, 0, 1))
        samples = json.loads(self.cli('resources'))['tasks']
        self.assertCountEqual([(t['state'], t['exit']) for t in samples], [('ended', -15), ('ended', 23)])
        self.assertFalse(sample['scope']['active'])
        self.assertNotIn('pane.transfer', sample['examples'])
        self.assertEqual(self.tabs('parked'), [])
        self.cli('recover', tab['id'], '6', tab['hold']['operation'], failure='Exited')
        saved = json.loads(self.cli('saved'))['checkpoint']
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        facts = json.loads(self.cli('recovery-evidence', 'task:' + address['task'], saved['serial'],
                                    '--target', json.dumps(address['target']), '--instance', owner['boot'], owner['keeper']))
        self.assertEqual(facts['evidence']['placement'], {'ended': saved['layout']['tabs'][0]['end']})
        self.assertNotIn('exit', facts['evidence'])
        self.assertIsNone(facts['rootState'])
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_new_descendant_blocks_all_members(self):
        left = self.cli('open', '--', '/bin/cat')
        os.mkfifo(self.root / 'trigger')
        right = self.cli('split', left, 'left', '1', '--', '/bin/sh', '-c',
                         'read start < trigger; sleep 30 & echo child-ready; wait')
        tab, = self.tabs()
        self.cli('park', tab['id'], '2')
        tab, = self.tabs()
        hold = tab['hold']['operation']
        fd, proc, _ = self.review(tab, hold)
        watcher, _ = self.attach(right, '--read-only')
        with (self.root / 'trigger').open('w') as trigger:
            trigger.write('go\n')
        until(watcher, b'child-ready')
        os.write(fd, f"end {tab['id']}\n".encode())
        self.assertNotEqual(proc.wait(timeout=4), 0)
        _, denied, _ = self.review(tab, hold, b'review unavailable')
        self.assertNotEqual(denied.wait(timeout=4), 0)
        self.assertIsNone(self.status(left)['exit'])
        self.assertIsNone(self.status(right)['exit'])
        self.assertEqual(self.tabs('parked'), [tab])
        self.cli('recover', tab['id'], '3', hold)
        self.cli('send', left, data=b'still alive\n')
        _, blocked, _ = self.review(self.tabs()[0], right, b'Denied', 'stop')
        self.assertNotEqual(blocked.wait(timeout=4), 0)
        self.assertIsNone(self.status(right)['exit'])

    def test_revision_race(self):
        self.cli('open', '--', '/bin/cat')
        tab = self.tabs()[0]['id']
        def park(n):
            try:
                return json.loads(self.cli('park',tab,'1','--operation',str(n)*32,'unlimited'))['changed']
            except AssertionError as e:
                self.assertRegex(str(e), 'Conflict|Stale')
                return None
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(park, (1,2)))
        winner, = [r for r in results if r]
        self.assertEqual(self.tabs()[0]['hold'], winner['hold'])
        self.assertEqual(self.tabs()[0]['revision'], '2')


if __name__ == '__main__':
    unittest.main(verbosity=2)
