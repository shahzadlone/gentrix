"""Loss of storage must not mean loss of a live terminal or a fresh install."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import ctypes as c
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import signal
import socket
import subprocess as sp
import tempfile
import time
import unittest

from runtime import BIN, LocalDesk, OP, stop, until


def no_space(*calls):
    # Kernel ENOSPC in this disposable node only. Do not fill a host
    # volume or alter the keeper, clients or parent runner.
    sec = c.CDLL('libseccomp.so.2')
    sec.seccomp_init.restype = c.c_void_p
    ctx = c.c_void_p(sec.seccomp_init(0x7fff0000))
    if not ctx.value:
        raise RuntimeError('cannot create filter')
    for name in calls:
        number = sec.seccomp_syscall_resolve_name(name)
        if sec.seccomp_rule_add(ctx, 0x50000 | errno.ENOSPC, number, 0):
            raise RuntimeError(f'cannot restrict {name!r}')
    if sec.seccomp_load(ctx):
        raise RuntimeError('cannot load filter')
    sec.seccomp_release(ctx)


@contextmanager
def blocked_dispatch(desk, *args, data=None):
    """Hold the real CLI at its operation announcement, after reminder publication."""
    directory = desk.root / 'state/gentrix-desktop'
    directory.mkdir(mode=0o700, exist_ok=True)
    libc = c.CDLL(None, use_errno=True)
    watch = libc.inotify_init1(os.O_CLOEXEC)
    desk.assertGreaterEqual(watch, 0)
    read, write = os.pipe()
    try:
        desk.assertGreaterEqual(libc.inotify_add_watch(watch, os.fsencode(directory), 0x80), 0)  # IN_MOVED_TO
        # New space announces its own creation first. Leave room for that
        # line, but not the separate shell operation which follows.
        free = len(b'operation ') + 32 + 1 if args[0] == 'space-new' else 0
        size = fcntl.fcntl(write, fcntl.F_GETPIPE_SZ) - free
        desk.assertEqual(os.write(write, b'x' * size), size)
        client = sp.Popen([desk.bin / 'gentrix', *args], cwd=desk.root, env=desk.env,
                          stdin=sp.PIPE if data is not None else sp.DEVNULL, stdout=sp.PIPE, stderr=write)
        try:
            if data is not None:
                with client.stdin:
                    client.stdin.write(data)
            desk.assertTrue(select.select([watch], [], [], 5)[0], args)
            desk.assertIn(b'reminders\0', os.read(watch, 4096))
            yield client, read, size
        finally:
            stop(client)
    finally:
        for fd in (watch, read, write):
            os.close(fd)


def interrupt_before_dispatch(desk, *args):
    with blocked_dispatch(desk, *args):
        ticket = json.loads(desk.cli('reminders'))['reminders'][-1]
    desk.cli('inspect', ticket['operation'], failure='Missing')
    return ticket


class ReceiptDesk(LocalDesk):
    def restricted_node(self, *calls):
        self.node = sp.Popen([BIN / 'gentrix-node'], stdin=sp.DEVNULL, stdout=sp.PIPE,
                             cwd=self.root, env=self.env, preexec_fn=lambda: no_space(*calls))
        self.addCleanup(stop, self.node)
        until(self.node.stdout.fileno(), b'gentrix-node ready')

    def unreceipted(self, operation, *placement):
        prior = {job['target']['pane'] for job in json.loads(self.cli('list'))}
        stop(self.node)
        # Keep the previous sealed generation. The kernel rejects publishing
        # the replacement seal, after the child has crossed exec.
        self.restricted_node(b'rename')
        self.cli('open', '--operation', operation, *placement, '--purpose', 'private purpose', '--',
                 '/bin/sh', '-c', 'echo $$ >> launches; export PS1="recovery> "; exec /bin/sh -i',
                 failure='Unknown')
        self.assertEqual(json.loads(self.cli('storage')), {'storage': {'fault': 'full'}})
        self.cli('pending', failure='StorageBlocked')
        self.cli('inspect', operation, failure='StorageBlocked')
        running = json.loads(self.cli('list'))
        new, = (job for job in running if job['target']['pane'] not in prior)
        self.cli('wait-output', new['target']['pane'], '3', '--screen', 'recovery>')
        return new


class Reminders(LocalDesk):
    def setUp(self):
        super().setUp()
        self.anchor = self.cli('open', '--purpose', 'not stored', '--', '/bin/cat')
        self.layout = json.loads(self.cli('tabs'))['layout']
        self.owner = self.layout['instance']
        self.scope = ('allocate', self.owner['boot'], self.owner['keeper'],
                      self.layout['space'], self.layout['revision'])
        self.path = self.root / 'state/gentrix-desktop/reminders'

    def test_announce_project_tab_and_split_match_private_and_published_operations(self):
        root = self.root / 'private project'
        root.mkdir()
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        space = self.layout['space']
        args = ('allocate', '--announce', self.owner['boot'], self.owner['keeper'], space)
        source = ('--project', project, root)
        for kind in ('tab', 'split'):
            revision = json.loads(self.cli('tabs'))['layout']['revision']
            cmd = [self.bin / 'gentrix', *args, revision, *source]
            result = sp.run(cmd, env=self.env, cwd=self.root, capture_output=True, check=True, timeout=5)
            allocation = json.loads(result.stdout)
            target = allocation['target']
            ticket = json.loads(self.cli('reminders'))['reminders'][-1]
            self.assertEqual(ticket['operation'], allocation['operation'])
            self.assertEqual((ticket['project'], ticket['instance'], ticket['space']), (project, self.owner, space))
            self.assertEqual(result.stderr.count(b'\n'), 1)
            self.assertEqual(json.loads(result.stderr), dict(launchPending=dict(
                operation=ticket['operation'], instance=self.owner, space=space, kind=kind)))
            self.assertEqual(json.loads(self.cli('inspect', ticket['operation'])), dict(opened=target))
            self.assertEqual(self.status(target['pane'])['grants']['writer']['generation'], '0')
            self.assertEqual(json.loads(self.cli('address', target['pane']))['project'], project)
            if kind == 'tab':
                self.assertIsNone(ticket['placement'])
                source = (target['pane'], 'right', '1')
            else:
                self.assertEqual(ticket['placement']['anchor']['pane'], source[0])
        self.assertNotIn(bytes(root), self.path.read_bytes())

    def test_announce_space_shell_not_creation_or_empty_space(self):
        guard = ('--instance', self.owner['boot'], self.owner['keeper'])

        def create(name, *flags):
            plan = json.loads(self.cli('space-plan'))
            args = ('space-new', *flags, '--review', plan['review'], '--remember', name, *guard)
            result = sp.run([self.bin / 'gentrix', *args], env=self.env, cwd=self.root,
                            capture_output=True, check=True, timeout=5)
            receipt = json.loads(result.stdout)
            creation, *lines = result.stderr.decode().splitlines()
            self.assertEqual(creation, 'operation ' + receipt['operation'])
            return receipt, lines

        empty, lines = create('Empty', '--announce')
        self.assertEqual(lines, [])
        self.assertNotIn('allocation', empty)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        receipt, (line,) = create('Private shell space', '--announce')
        op = receipt['startupOperation']
        self.assertNotEqual(op, receipt['operation'])
        self.assertEqual(json.loads(line), dict(launchPending=dict(
            operation=op, instance=self.owner, space=receipt['space'], kind='space')))
        ticket, = json.loads(self.cli('reminders'))['reminders']
        self.assertEqual((ticket['operation'], ticket['instance'], ticket['space']),
                         (op, self.owner, receipt['space']))
        target = json.loads(self.cli('inspect', op))['opened']
        self.assertEqual(receipt['allocation'], dict(operation=op, target=target))
        self.assertEqual(self.status(target['pane'])['grants']['writer']['generation'], '0')
        self.assertNotIn(b'Private shell space', self.path.read_bytes())
        ordinary, lines = create('--announce')
        self.assertEqual(lines, ['startup operation ' + ordinary['startupOperation']])
        self.assertEqual(json.loads(self.cli('spaces'))['spaces'][-1]['name'], '--announce')

    def test_announce_space_name_is_literal_without_a_prefix(self):
        space = self.cli('space-new', '--announce')
        created, = json.loads(self.cli('spaces'))['spaces'][1:]
        self.assertEqual(created, dict(id=space, name='--announce', tabs=[]))
        token = json.loads(self.cli('space-plan'))['review']
        self.cli('space-new', '--announce', '--review', token, '--remember', '--announce', failure='Conflict')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def test_announce_rejects_misplaced_flags_and_stale_scope_before_dispatch(self):
        token = json.loads(self.cli('space-plan'))['review']
        args = ('space-new', '--announce', '--review', token)
        for command in [('space-new', '--announce', 'Name'), (*args, 'Name'), (*args, '--remember'),
                        (*args, '--remember', 'Name', '--announce'), (*args, '--remember', '--announce', 'Name'),
                        ('space-new', '--review', token, '--remember', '--announce', 'Name'),
                        (*args, '--remember', 'Name', '--instance', self.owner['boot'], '2' * 32),
                        ('allocate', '--announce', '--announce', *self.scope[1:]), (*self.scope, '--announce'),
                        ('allocate', '--announce', *self.scope[1:-1], '0'),
                        ('allocate', '--announce', *self.scope[1:], self.anchor, 'below', '2')]:
            result = sp.run([self.bin / 'gentrix', *command], env=self.env, cwd=self.root,
                            capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0, command)
            self.assertNotIn(b'launchPending', result.stderr)
        failed = sp.run([self.bin / 'gentrix', 'allocate', '--announce', *self.scope[1:]],
                        env=self.env, cwd=self.root, capture_output=True, timeout=5,
                        preexec_fn=lambda: no_space(b'rename'))
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn(b'Cannot save private reminder', failed.stderr)
        self.assertNotIn(b'launchPending', failed.stderr)
        self.assertFalse(self.path.exists())
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)

    def test_program_tab_owner_rechecks_after_announcement_and_never_falls_back_to_sh(self):
        directory = self.root / 'private'
        directory.mkdir()
        program = self.root / 'program'
        interpreter = self.root / 'interpreter'
        source = json.dumps(dict(program=str(program), args=['private-argument'], cwd=str(directory))).encode()
        for changed in ['program', 'folder', 'interpreter', 'layout', 'bad elf', 'bad interpreter']:
            with self.subTest(changed=changed):
                script = b'#!/bin/sh\ntouch unexpected\n'
                bad_elf = b'\x7fELF\ntouch unexpected\n'
                if changed in ('interpreter', 'bad interpreter'):
                    interpreter.write_bytes(bad_elf if changed == 'bad interpreter' else script)
                    interpreter.chmod(0o700)
                    script = f'#!{interpreter} private-option\ntouch unexpected\n'.encode()
                program.write_bytes(bad_elf if changed == 'bad elf' else script)
                program.chmod(0o700)
                layout = json.loads(self.cli('tabs'))['layout']
                review = json.loads(self.cli('program-review', layout['space'], layout['revision'], '--stdin',
                                             '--instance', *self.scope[1:3], data=source))
                op = review['operation']
                with blocked_dispatch(self, 'allocate', '--announce', *self.scope[1:4], layout['revision'],
                                      '--program', op, '--review', review['review'], data=source) as (client, read, size):
                    if changed == 'program':
                        program.rename(self.root / 'old-program')
                        program.write_bytes(b'#!/bin/sh\ntouch replacement\n')
                        program.chmod(0o700)
                    elif changed == 'interpreter':
                        interpreter.write_bytes(b'#!/bin/sh\ntouch replacement\n')
                    elif changed == 'folder':
                        directory.rename(self.root / 'previous')
                        directory.mkdir()
                    elif changed == 'layout':
                        self.cli('space-new', 'Altered')
                        layout = json.loads(self.cli('tabs'))['layout']
                    self.assertEqual(len(os.read(read, size)), size)
                    self.assertNotEqual(client.wait(timeout=5), 0)
                    self.assertEqual(client.stdout.read(), b'')
                    os.set_blocking(read, False)
                    announcement = os.read(read, fcntl.fcntl(read, fcntl.F_GETPIPE_SZ))
                    self.assertIn(b'launchPending', announcement)
                self.cli('inspect', op, failure='Stale' if changed == 'layout' else 'LaunchFailed')
                for report in (announcement, self.path.read_bytes(), self.cli('events').encode()):
                    for secret in (bytes(self.root), b'private-argument', b'private-option'):
                        self.assertNotIn(secret, report)
                self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
                self.assertFalse(list(self.root.glob('*/unexpected')))
                self.assertFalse((directory / 'replacement').exists())

    def test_announce_interruption_keeps_only_the_undispatched_request(self):
        ticket = interrupt_before_dispatch(self, 'allocate', '--announce', *self.scope[1:],
                                           self.anchor, 'below', '1')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])
        plan = json.loads(self.cli('finish-review', ticket['operation']))
        self.assertEqual(plan['placement']['anchor']['pane'], self.anchor)

    def test_finish_competition_preserves_one_exact_split_and_no_writer(self):
        ticket = interrupt_before_dispatch(self, *self.scope, self.anchor, 'below', '1')
        op = ticket['operation']
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])
        self.assertEqual(json.loads(self.cli('list'))[0]['target']['pane'], self.anchor)
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.cli('finish-review', op, '--instance', self.owner['boot'], 'a' * 32, failure='Stale')
        plan = json.loads(self.cli('finish-review', op))
        for key, value in ticket.items():
            self.assertEqual(plan[key], value)
        self.assertEqual((plan['program'], plan['cwd']), ('/bin/sh', str(self.root)))
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.cli('finish', op, 'wrong-token', failure='Stale')
        self.env['SHELL'] = '/bin/false'
        self.cli('finish', op, plan['review'], failure='Stale')
        self.env['SHELL'] = '/bin/sh'
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nenvironment="Bay"\n')
        self.cli('finish', op, plan['review'], failure='policy changed')
        profile.unlink()
        self.assertEqual(json.loads(self.cli('list'))[0]['target']['pane'], self.anchor)
        self.cli('inspect', op, failure='Missing')
        with ThreadPoolExecutor(4) as workers:
            answers = list(workers.map(lambda _: sp.run(
                [self.bin / 'gentrix', 'finish', op, plan['review']], env=self.env,
                cwd=self.root, capture_output=True, timeout=5), range(4)))
        target = json.loads(self.cli('inspect', op))['opened']
        self.assertIn(target, [json.loads(p.stdout)['opened'] for p in answers if p.returncode == 0])
        for p in answers:
            if p.returncode:
                self.assertRegex(p.stderr.decode(), 'Conflict|Busy|Stale|Unknown')
            else:
                self.assertEqual(json.loads(p.stdout), {'opened': target})
        self.cli('finish-review', op, failure='Conflict')
        self.cli('finish', op, plan['review'], failure='Conflict')
        self.assertEqual(len(json.loads(self.cli('list'))), 2)
        self.assertEqual(self.status(target['pane'])['grants']['writer']['generation'], '0')
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(tab['splits'], [dict(anchor=self.anchor, side='below', target=target)])
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])

    def test_reviewed_program_cannot_change_at_the_same_path_or_reappear_in_finish(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        shell = self.root / 'private-shell'
        self.env['SHELL'] = shell
        shell.symlink_to('/bin/sh')
        space = self.layout['space']
        folder = ('--cwd', self.root)
        review = json.loads(self.cli('directory-review', space, *folder))
        desk = json.loads(self.cli('desk', *folder))['directory']
        self.assertEqual(desk['review'], review['review'])
        startup = json.loads(self.cli('space-plan'))
        script = self.root / 'other-shell'
        script.write_text('#!/bin/sh\ntouch ran\n')
        script.chmod(0o700)
        shell.unlink()
        shell.symlink_to(script)
        self.cli(*self.scope, *folder, '--review', review['review'], failure='Review again')
        self.cli('space-new', '--review', startup['review'], '--remember', 'Unwanted', failure='review again')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        place = (self.anchor, 'right', '1')
        plan = json.loads(self.cli('directory-review', space, *place, *folder))
        self.assertEqual(plan['shell'], review['shell'])
        ticket = interrupt_before_dispatch(self, *self.scope, *place, *folder, '--review', plan['review'])
        op = ticket['operation']
        approval = json.loads(self.cli('finish-review', op, *folder))
        self.assertNotIn(bytes(shell), self.path.read_bytes())
        script.rename(self.root / 'old-shell')
        script.write_text('#!/bin/sh\ntouch ran\n')
        script.chmod(0o700)
        self.cli('finish-review', op, *folder, failure='Stale')
        self.cli('finish', op, approval['review'], *folder, failure='Stale')
        self.cli('inspect', op, failure='Missing')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.assertFalse((self.root / 'ran').exists())

    def test_one_off_startup_finish_checks_host_but_does_not_require_auto_start(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        source = 'schema=1\n[workspace]\nauto_start=false\n'
        profile.write_text(source)
        token = json.loads(self.cli('space-plan', '--startup', 'shell'))['review']
        ticket = interrupt_before_dispatch(self, 'space-new', '--review', token, '--remember', 'Manual shell')
        op = ticket['operation']
        plan = json.loads(self.cli('finish-review', op))
        self.assertEqual(plan['origin'], 'manual')
        profile.write_text(source + 'environment="Bay"\n')
        self.cli('finish', op, plan['review'], failure='policy changed')
        self.cli('inspect', op, failure='Missing')
        self.assertEqual(json.loads(self.cli('spaces'))['spaces'][-1]['tabs'], [])
        profile.write_text(source)
        target = json.loads(self.cli('finish', op, plan['review']))['opened']
        self.assertEqual(json.loads(self.cli('address', target['pane']))['space'], ticket['space'])
        self.assertEqual(self.status(target['pane'])['grants']['writer']['generation'], '0')
        self.assertEqual(profile.read_text(), source)

    def test_space_startup_finish_requires_the_observed_shell_source(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        del self.env['SHELL']
        review = json.loads(self.cli('space-plan'))['review']
        ticket = interrupt_before_dispatch(self, 'space-new', '--review', review, '--remember', 'Created')
        op = ticket['operation']
        plan = json.loads(self.cli('finish-review', op))
        self.assertEqual(plan['program'], '/bin/sh')
        self.assertEqual(plan['shell'], dict(source='default', status='executable', loginRequested=False, environment='Host'))
        self.assertEqual(plan['args'], [])
        self.env['SHELL'] = '/bin/sh'
        self.cli('finish', op, plan['review'], failure='Stale')
        self.cli('inspect', op, failure='Missing')
        self.assertEqual(json.loads(self.cli('spaces'))['spaces'][-1]['tabs'], [])
        del self.env['SHELL']
        opened = json.loads(self.cli('finish', op, plan['review']))['opened']
        self.assertEqual(json.loads(self.cli('address', opened['pane']))['space'], ticket['space'])
        self.assertEqual(self.status(opened['pane'])['grants']['writer']['generation'], '0')

    def test_finish_scratch_preserves_the_same_origin_after_creation_history_is_gone(self):
        source = self.scratch_source(self.root)
        _, operation, path = source
        space = self.layout['space']
        plain = json.loads(self.cli('directory-review', space, '--cwd', path))
        plan = json.loads(self.cli('directory-review', space, *source))
        self.assertEqual(plan['scratch'], operation)
        self.cli(*self.scope, '--cwd', path, '--review', plan['review'], failure='Review again')
        self.cli(*self.scope, *source, '--review', plain['review'], failure='Review again')
        ticket = interrupt_before_dispatch(self, *self.scope, *source, '--review', plan['review'])
        self.assertTrue(ticket['needsDirectory'])
        self.assertEqual(ticket['scratch'], operation)
        self.assertNotIn(path.encode(), self.path.read_bytes())
        (self.root / 'state/gentrix-desktop/scratch-folders').unlink()
        op = ticket['operation']
        self.cli('finish-review', op, '--cwd', self.root, failure='Stale')
        original = json.loads(self.cli('finish-review', op, '--cwd', path))
        self.assertEqual(original['scratch'], operation)
        opened = json.loads(self.cli('finish', op, original['review'], '--cwd', path))['opened']
        only, = json.loads(self.cli('search-folders', '--scratch'))['results']
        self.assertEqual((only['operation'], only['starting'], only['target']), (operation, path, opened))
        self.cli('finish', op, original['review'], '--cwd', path, failure='Conflict')

    def test_finish_directory_split_reenters_folder_and_keeps_placement(self):
        folder = self.root / 'private split folder'
        folder.mkdir()
        tab, = self.layout['tabs']
        place = (self.anchor, 'left', tab['revision'])
        source = ('--cwd', folder)
        preview = json.loads(self.cli('directory-review', self.layout['space'], *place, *source))
        ticket = interrupt_before_dispatch(self, *self.scope, *place, *source, '--review', preview['review'])
        op = ticket['operation']
        self.assertTrue(ticket['needsDirectory'])
        self.assertEqual(ticket['placement'], dict(tab=tab['id'], anchor=tab['root'], expected='1', side='left'))
        self.assertNotIn(bytes(folder), self.path.read_bytes())
        self.cli('finish-review', op, failure='--cwd PATH')
        self.cli('finish-review', op, '--cwd', self.root, failure='Stale')
        plan = json.loads(self.cli('finish-review', op, *source))
        self.assertEqual((plan['placement'], plan['cwd']), (ticket['placement'], str(folder)))
        finish = ('finish', op, plan['review'])
        self.cli(*finish, '--cwd', self.root, failure='Stale')
        self.cli('inspect', op, failure='Missing')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        child = json.loads(self.cli(*finish, *source))['opened']
        self.cli(*finish, *source, failure='Conflict')
        self.assertEqual(json.loads(self.cli('inspect', op))['opened'], child)
        self.assertEqual(len(json.loads(self.cli('list'))), 2)
        updated, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(updated['splits'], [dict(anchor=self.anchor, side='left', target=child)])
        status = self.status(child['pane'])
        self.assertEqual(os.readlink(f"/proc/{status['pid']}/cwd"), str(folder))
        self.assertEqual(status['grants']['writer']['generation'], '0')

    def test_finish_rechecks_displaced_splits_dismissal_and_replaced_keeper(self):
        op = interrupt_before_dispatch(self, *self.scope)['operation']
        plan = json.loads(self.cli('finish-review', op))
        self.cli('reminders', 'dismiss', op, *self.scope[1:3])
        self.cli('finish', op, plan['review'], failure='No matching reminder')
        op = interrupt_before_dispatch(self, *self.scope, self.anchor, 'left', '1')['operation']
        plan = json.loads(self.cli('finish-review', op))
        self.cli('space-new', 'Changed')
        self.cli('finish', op, plan['review'], failure='Stale')
        self.cli('inspect', op, failure='Missing')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.cli('finish', op, plan['review'], failure='No matching reminder')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_finish_rechecks_project_identity_and_space_startup_policy(self):
        project = self.root / 'private project'
        project.mkdir()
        token = json.loads(self.cli('project-review', project))['review']
        key = self.cli('project-add', project, token)
        op = interrupt_before_dispatch(self, *self.scope, '--project', key)['operation']
        plan = json.loads(self.cli('finish-review', op))
        self.assertEqual((plan['cwd'], plan['project']), (str(project), key))
        self.assertNotIn(bytes(project), self.path.read_bytes())
        old = project.rename(self.root / 'moved')
        project.mkdir()
        self.cli('finish', op, plan['review'], failure='Stale')
        self.cli('inspect', op, failure='Missing')
        project.rmdir()
        old.rename(project)
        pane = json.loads(self.cli('finish', op, plan['review']))['opened']['pane']
        self.assertEqual(json.loads(self.cli('address', pane))['project'], key)
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        source = 'schema=1\n[workspace]\nauto_start=true\n'
        profile.write_text(source)
        review = json.loads(self.cli('space-plan'))['review']
        ticket = interrupt_before_dispatch(self, 'space-new', '--review', review, '--remember', 'Elsewhere')
        op = ticket['operation']
        plan = json.loads(self.cli('finish-review', op))
        self.assertEqual(plan['origin'], 'space_startup')
        profile.write_text('schema=1\n')
        self.cli('finish', op, plan['review'], failure='policy changed')
        profile.write_text(source)
        pane = json.loads(self.cli('finish', op, plan['review']))['opened']['pane']
        self.assertEqual(json.loads(self.cli('address', pane))['space'], ticket['space'])

    def test_private_scope_is_checked_before_dispatch(self):
        boot, keeper, space, rev = self.scope[1:]
        for args in [('2' * 32, keeper, space, rev), (boot, '2' * 32, space, rev),
                     (boot, keeper, '2' * 32, rev), (boot, keeper, space, '0'),
                     (*self.scope[1:], self.anchor, 'right', '2')]:
            self.cli('allocate', *args, failure='Stale')
        self.assertFalse(self.path.exists())
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.cli('send', self.anchor, data=b'secret-draft')
        launch = json.loads(self.cli(*self.scope, self.anchor, 'below', '1'))
        op = launch['operation']
        self.assertEqual(json.loads(self.cli('inspect', op))['opened'], launch['target'])
        self.cli('reminders', 'dismiss', op, boot, '2' * 32, failure='No matching reminder')
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        for value in [b'not stored', b'/bin/', b'secret-draft', bytes(self.root)]:
            self.assertNotIn(value, self.path.read_bytes())
        stop(self.node)
        self.assertEqual(json.loads(self.cli('reminders', 'count')), {'count': 1})
        saved, = json.loads(self.cli('reminders'))['reminders']
        tab, = self.layout['tabs']
        self.assertEqual(saved, dict(operation=op, instance=self.owner, space=space, layout=rev, project=None,
                                     placement=dict(tab=tab['id'], anchor=tab['root'], expected='1', side='below')))
        self.cli('reminders', 'dismiss', op, boot, keeper)
        self.assertEqual(json.loads(self.cli('reminders')), {'reminders': []})
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('inspect', op)), {'opened': launch['target']})
        self.assertEqual(len(json.loads(self.cli('list'))), 2)

    def test_private_failure_never_sends_an_untracked_request(self):
        for syscall in [b'fsync', b'rename']:
            failed = sp.run([BIN / 'gentrix', *self.scope], env=self.env, cwd=self.root, capture_output=True,
                            timeout=10, preexec_fn=lambda: no_space(syscall))
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn(b'Cannot save private reminder', failed.stderr)
            self.assertFalse(self.path.exists())
        self.path.symlink_to(self.root / 'unrelated')
        self.cli(*self.scope, failure='Cannot save private reminder')
        self.assertTrue(self.path.is_symlink())
        self.path.unlink()
        self.path.write_bytes(b'torn')
        self.path.chmod(0o600)
        self.cli('reminders', failure='damaged')
        self.cli('reminders', 'count', failure='damaged')
        self.cli(*self.scope, failure='damaged')
        self.assertEqual(self.path.read_bytes(), b'torn')
        self.path.unlink()
        self.path.parent.chmod(0o750)
        self.cli(*self.scope, failure='private directory')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.assertEqual(json.loads(self.cli('pending')), {'pending': []})

    def test_reviewed_space_keeps_creation_when_private_startup_fails(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        token = json.loads(self.cli('space-plan'))['review']
        cmd = ('space-new', '--review', token, '--remember', 'Private space')
        result = sp.run([BIN / 'gentrix', *cmd], env=self.env, cwd=self.root, capture_output=True,
                        timeout=10, preexec_fn=lambda: no_space(b'rename'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'created. Shell not started. Cannot save private reminder', result.stderr)
        self.assertNotIn(b'startup operation', result.stderr)
        self.assertFalse(self.path.exists())
        self.cli(*cmd, failure='Conflict')
        created, = json.loads(self.cli('spaces'))['spaces'][1:]
        self.assertEqual(created['name'], 'Private space')
        self.assertEqual(created['tabs'], [])
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        stop(self.node)
        self.cli(*cmd[:-1], 'Offline', failure='cannot connect')
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('spaces'))['spaces'][1:], [created])

    def test_full_private_book_never_evicts_or_replays(self):
        self.path.parent.mkdir(mode=0o700)
        entries = [dict(operation=f'{n:032x}', instance=self.owner, space=self.layout['space'],
                        layout=self.layout['revision'], placement=None, project=None) for n in range(1, 129)]
        body = json.dumps(dict(v1=entries)).encode()
        self.path.write_bytes(hashlib.sha256(body).digest() + body)
        self.path.chmod(0o600)
        self.cli(*self.scope, failure='reminders full')
        self.assertEqual(json.loads(self.cli('reminders', 'count')), {'count': 128})
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], entries)
        self.cli('finish-review', entries[0]['operation'], failure='inspection only')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.cli('reminders', 'dismiss', entries[0]['operation'], *self.scope[1:3])
        launch = json.loads(self.cli(*self.scope))
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'],
                         entries[1:] + [dict(entries[0], operation=launch['operation'])])
        self.assertEqual(len(json.loads(self.cli('list'))), 2)


class Storage(ReceiptDesk):
    def setUp(self):
        super().setUp()
        self.state = self.root / 'state/gentrix'
        self.layouts = self.state / 'layouts'
        self.catalog = self.state / 'catalog'

    def restart(self, cold=False):
        stop(self.node)
        if cold:
            stop(self.keeper)
            self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')

    def blocked(self, reason, *panes):
        self.assertEqual(json.loads(self.cli('storage')), {'storage': {'fault': reason}})
        desk = json.loads(self.cli('desk'))
        self.assertEqual(desk['storageFault'], reason)
        observer = json.loads(self.cli('tabs'))
        self.assertEqual(observer['storageFault'], reason)
        self.assertNotIn('interrupted', observer)
        self.assertEqual([t['root']['pane'] for t in desk['layout']['tabs']], list(panes))
        self.cli('open', '--', '/usr/bin/touch', 'unwanted', failure='StorageBlocked')
        self.cli('saved', failure='StorageBlocked')
        self.cli('journal', failure='StorageBlocked')
        self.cli('pending', failure='StorageBlocked')
        self.cli('inspect', OP, failure='StorageBlocked')
        self.assertFalse((self.root / 'unwanted').exists())
        self.assertCountEqual([j['target']['pane'] for j in json.loads(self.cli('list'))], panes)

    def test_recovery_focus_checks_exact_task_and_private_revision_without_replaying(self):
        left = self.cli('open', '--purpose', 'private-label', '--', '/bin/cat')
        right = self.cli('split', left, 'right', '1', '--purpose', 'private-label', '--', '/bin/cat')
        self.cli('send', right, data=b'private-draft')
        before = self.cli('saved')
        journal = self.cli('journal')
        one, two = (json.loads(self.cli('address', p)) for p in (left, right))
        command = 'recovery-focus'
        def save_args(expected, location):
            return command, 'save', expected, 'task:' + location['task'], '--target', json.dumps(location['target'])
        self.assertIsNone(json.loads(self.cli(command))['focus'])
        self.cli(*save_args('none', dict(one, target=two['target'])), failure='Stale')
        first = json.loads(self.cli(*save_args('none', one)))['focus']
        self.cli(*save_args('none', two), failure='focus changed')
        with ThreadPoolExecutor(max_workers=2) as pool:
            def replace(location):
                return sp.run([BIN / 'gentrix', *save_args(first['revision'], location)],
                              cwd=self.root, env=self.env, capture_output=True, timeout=5)
            contenders = list(pool.map(replace, [one, two]))
        winner, = [c for c in contenders if c.returncode == 0]
        rejected, = [c for c in contenders if c.returncode != 0]
        self.assertIn(b'focus changed', rejected.stderr)
        self.assertEqual(json.loads(self.cli(command)), json.loads(winner.stdout))
        revision = json.loads(winner.stdout)['focus']['revision']
        last = json.loads(self.cli(*save_args(revision, two)))['focus']
        self.cli(command, 'forget', revision, failure='focus changed')
        self.assertEqual(json.loads(self.cli('desk', '--remember'))['recoveryFocus'],
                         dict(state='open', task=two['task'], target=two['target']))
        self.assertNotIn('recoveryFocus', json.loads(self.cli('tabs')))
        self.assertNotIn('recoveryFocus', json.loads(self.cli('desk', '--remember', '--cwd', self.root)))
        self.assertEqual(self.cli('saved'), before)
        self.assertEqual(self.cli('journal'), journal)
        path = self.root / 'state/gentrix-desktop/recovery-focus'
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        original = path.read_bytes()
        for value in [b'private-', b'/bin/', b'grant', bytes(self.root), first['revision'].encode()]:
            self.assertNotIn(value, original)
        path.write_bytes(original[:-1])
        self.cli(*save_args(last['revision'], one), failure='damaged')
        self.assertEqual(json.loads(self.cli('desk', '--remember'))['recoveryFocus'], {'state':'unavailable'})
        self.assertEqual(path.read_bytes(), original[:-1])
        path.write_bytes(original)
        self.cli('park', two['tab'], two['tabRevision'], 'unlimited')
        self.cli(*save_args(last['revision'], one), failure='inactive')
        self.assertEqual(json.loads(self.cli('desk', '--remember'))['recoveryFocus']['state'], 'parked')
        self.restart(cold=True)
        cold = json.loads(self.cli('desk', '--remember'))
        self.assertEqual(cold['recoveryFocus'], dict(state='parked', task=two['task'], target=two['target']))
        self.assertEqual(json.loads(self.cli('list')), [])
        newer = self.cli('open', '--purpose', 'private-label', '--', '/bin/cat')
        self.assertEqual(json.loads(self.cli('desk', '--remember'))['recoveryFocus'], {'state':'missing'})
        self.assertEqual(self.status(newer)['grants']['writer']['generation'], '0')
        stop(self.node)
        self.assertEqual(json.loads(self.cli(command))['focus'], last)
        self.assertIsNone(json.loads(self.cli(command, 'forget', last['revision']))['focus'])
        self.assertNotIn(two['task'].encode(), path.read_bytes())
        self.cli('list', failure='cannot connect')

    def test_offline_position_discloses_only_coordinates_for_the_exact_saved_occupant(self):
        pane = self.cli('open', '--', '/bin/cat')
        other = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        a, b = (json.loads(self.cli('address', p)) for p in (pane, other))
        target = a['target']
        args = ('task:' + a['task'], '--target', json.dumps(target))
        def position(task=a['task'], exact=target):
            return json.loads(self.cli('recovery-focus', 'position', 'task:' + task, '--target', json.dumps(exact)))
        self.assertEqual(position(), dict(position=None))
        point = dict(frame='0', start=[5, -1], end=[0, 1], top=-2, left=4, rectangle=True)
        sizes = dict(tab=a['tab'], revision=a['tabRevision'], pairs=[dict(fork='2', incoming=4500)])
        mark = json.loads(self.cli('recovery-focus', 'save', 'none', *args, '--position', json.dumps(point),
                                   '--track-output', '--dividers', json.dumps(sizes)))['focus']
        stop(self.node)
        stop(self.keeper)
        self.assertEqual(position(), dict(position=point))
        self.assertEqual(position(task=b['task']), dict(position=None))
        for changed in (b['target'], dict(target, run=b['target']['run']), dict(target, pane=other),
                        dict(target, instance=dict(target['instance'], keeper='a' * 32))):
            self.assertEqual(position(exact=changed), dict(position=None))
        self.assertEqual(json.loads(self.cli('recovery-focus'))['focus'], mark)
        self.cli('recovery-focus', 'forget', mark['revision'])
        self.assertEqual(position(), dict(position=None))
        path = self.root / 'state/gentrix-desktop/recovery-focus'
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            busy = sp.run([BIN / 'gentrix', 'recovery-focus', 'position', *args],
                          cwd=self.root, env=self.env, capture_output=True, timeout=2)
            self.assertNotEqual(busy.returncode, 0)
            self.assertEqual(busy.stdout, b'')
        finally:
            os.close(directory)
        path.write_bytes(b'torn')
        self.cli('recovery-focus', 'position', *args, failure='damaged')
        self.assertEqual(path.read_bytes(), b'torn')

    def test_focus_dividers_require_the_complete_original_fork_order_and_tab_revision(self):
        pane = self.cli('open', '--', '/bin/cat')
        second = self.cli('split', pane, 'left', '1', '--', '/bin/cat')
        self.cli('split', second, 'above', '2', '--', '/bin/cat')
        place = json.loads(self.cli('address', pane))
        scope = ['task:' + place['task'], '--target', json.dumps(place['target'])]
        a, b = dict(fork='2', incoming=1), dict(fork='3', incoming=9999)
        cut = dict(tab=place['tab'], revision='3', pairs=[a, b])
        def save(expected, plan, **kwargs):
            return self.cli('recovery-focus', 'save', expected, *scope, '--dividers', json.dumps(plan), **kwargs)
        def projected():
            return json.loads(self.cli('desk', '--remember'))['recoveryFocus']
        mark = json.loads(save('none', cut))['focus']
        self.assertEqual(mark['dividers'], cut)
        self.cli('space-new', 'Unrelated')
        self.assertEqual(projected()['dividers'], cut)
        for changed in [dict(pairs=[]), dict(pairs=[b, b]), dict(pairs=[a, dict(b, incoming=0)]),
                        dict(pairs=[dict(a, fork='02'), b]), dict(pairs=[dict(a, incoming=10000), b]),
                        dict(pairs=[a, dict(b, incoming=0.5)]), dict(pairs=[a, dict(b, title='private')])]:
            save(mark['revision'], cut | changed, failure='Invalid divider proportions')
        for changed in [dict(tab=place['space']), dict(revision='2'), dict(pairs=[a]), dict(pairs=[b, a]),
                        dict(pairs=[a, dict(b, fork='4')])]:
            save(mark['revision'], cut | changed, failure='Stale divider proportions')
        self.cli('arrange', place['tab'], '3', 'rotate')
        save(mark['revision'], cut, failure='Stale divider proportions')
        self.assertEqual(json.loads(self.cli('recovery-focus'))['focus'], mark)
        self.assertEqual(projected(), dict(task=place['task'], target=place['target'], state='open', dividers=None))
        self.cli('recovery-focus', 'save', mark['revision'], *scope)
        self.assertNotIn('dividers', projected())
        self.assertEqual(self.status(pane)['grants']['size']['generation'], '0')

    def test_private_focus_rejects_invalid_reading_positions_without_overwriting_the_mark(self):
        pane = self.cli('open', '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        scope = ['task:' + address['task'], '--target', json.dumps(address['target'])]
        point = dict(frame='0', start=[5, -16384], end=[0, 255], top=-16384, left=0)
        mark = json.loads(self.cli('recovery-focus', 'save', 'none', *scope, '--position', json.dumps(point),
                                   '--track-output'))['focus']
        self.assertEqual(mark['position'], point)
        self.assertIn('parsed', mark)
        before = self.cli('saved'), self.cli('list')
        for invalid in [dict(frame='00'), dict(frame=1), dict(top=-16385), dict(left=-1), dict(start=[-1, 0]),
                        dict(start=[8, 0], end=[7, 0]), dict(start=[3, 1], end=[7, 0]), dict(end=[4, 256]),
                        dict(start=[65536, 0]), dict(query='do not store'), dict(end=[7, 0, 3]),
                        dict(rectangle=True, start=[512, 0]), dict(rectangle=True, end=[512, 0]),
                        dict(rectangle='true'), dict(rectangle=True, end=[7, -16385])]:
            with self.subTest(invalid=invalid):
                self.cli('recovery-focus', 'save', mark['revision'], *scope, '--position', json.dumps(point | invalid),
                         failure='Invalid reading position')
        self.assertEqual(json.loads(self.cli('recovery-focus'))['focus'], mark)
        self.assertEqual(json.loads(self.cli('desk', '--remember'))['recoveryFocus']['position'], point)
        self.assertEqual((self.cli('saved'), self.cli('list')), before)
        rectangle = dict(point, start=[511, 255], end=[0, -16384], rectangle=True)
        mark = json.loads(self.cli('recovery-focus', 'save', mark['revision'], *scope,
                                   '--position', json.dumps(rectangle)))['focus']
        self.assertEqual(json.loads(self.cli('desk', '--remember'))['recoveryFocus']['position'], rectangle)
        self.assertNotIn('position', json.loads(self.cli('recovery-focus', 'save', mark['revision'], *scope))['focus'])
        self.assertNotIn('position', json.loads(self.cli('desk', '--remember'))['recoveryFocus'])

    def test_recovery_output_counter_is_private_exact_and_never_treated_as_a_grant(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'ready')
assert os.read(0, 1) == b'a'
os.write(1, b'\x1b[31mprivate-output')
assert os.read(0, 1) == b'b'
os.write(1, b'finished')
''')
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        address = json.loads(self.cli('address', pane))
        task = 'task:' + address['task']
        pin = ['--target', json.dumps(address['target'])]
        def save(revision, *flags):
            return json.loads(self.cli('recovery-focus', 'save', revision, task, *pin, *flags))['focus']
        def warm():
            report = json.loads(self.cli('desk', '--remember'))['recoveryFocus']
            self.assertEqual(report['target'], address['target'])
            return report
        initial = save('none')
        self.assertNotIn('parsed', initial)
        self.assertNotIn('outputSinceSave', warm())
        tracked = save(initial['revision'], '--track-output')
        self.assertEqual(tracked['parsed'], '5')
        path = self.root / 'state/gentrix-desktop/recovery-focus'
        original = path.read_bytes()
        self.assertNotIn(b'ready', original)
        self.cli('resize', pane, '90', '29')
        self.assertEqual(warm()['outputSinceSave'], dict(newBytes='0', eof=False))
        self.cli('send', pane, data=b'a')
        self.cli('wait-output', pane, '3', '--screen', 'private-output')
        self.restart()
        before = self.status(pane)
        self.assertEqual(warm()['outputSinceSave'], dict(newBytes='19', eof=False))
        self.assertEqual(self.status(pane), before)
        self.assertEqual(path.read_bytes(), original)
        self.assertNotIn('recoveryFocus', json.loads(self.cli('tabs')))
        self.assertNotIn('recoveryFocus', json.loads(self.cli('desk', '--remember', '--cwd', self.root)))
        # A counter beyond the current cut must not wrap or report quiet.
        ahead = json.loads(original[32:])
        ahead['v1']['parsed'] = '18446744073709551615'
        body = json.dumps(ahead).encode()
        path.write_bytes(hashlib.sha256(body).digest() + body)
        self.assertIsNone(warm()['outputSinceSave'])
        path.write_bytes(original)
        plain = save(tracked['revision'])
        self.assertNotIn('outputSinceSave', warm())
        self.assertNotIn(b'parsed', path.read_bytes())
        updated = save(plain['revision'], '--track-output')
        self.assertEqual(updated['parsed'], '24')
        self.assertNotIn(b'private-output', path.read_bytes())
        self.cli('send', pane, data=b'b')
        self.cli('wait', pane, '3')
        self.assertEqual(warm()['outputSinceSave'], dict(newBytes='8', eof=True))
        self.restart(cold=True)
        self.assertNotIn('outputSinceSave', warm())
        self.assertEqual(json.loads(self.cli('list')), [])
        self.cli('recovery-focus', 'forget', updated['revision'])
        self.assertNotIn(b'parsed', path.read_bytes())

    def test_capacity_is_independent_of_file_walk_and_preserves_a_full_storage_fault(self):
        pane = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        owner = before['target']['instance']
        args = ('footprint', '--capacity', '--instance', owner['boot'], owner['keeper'])
        report = self.cli('health', '--redacted')
        trap = self.layouts / 'private-name'
        trap.symlink_to(self.root)
        self.cli('footprint', failure='Unknown')
        cap = json.loads(self.cli(*args))['capacity']
        self.assertEqual(set(cap), {'catalog', 'layouts'})
        for key, path in [('catalog', self.catalog), ('layouts', self.layouts)]:
            item = cap[key]
            stats = os.statvfs(path)
            self.assertEqual(set(item), {'readOnly', 'availableBytes', 'availableInodes'})
            self.assertEqual(item['readOnly'], bool(stats.f_flag & os.ST_RDONLY))
            self.assertLessEqual(int(item['availableBytes']), stats.f_blocks * stats.f_frsize)
            self.assertEqual(int(item['availableBytes']) % stats.f_frsize, 0)
            if stats.f_files and stats.f_files < 2**64 - 1 and stats.f_favail <= stats.f_files:
                self.assertLessEqual(int(item['availableInodes']), stats.f_files)
            else:
                self.assertIsNone(item['availableInodes'])
        self.assertEqual(trap.readlink(), self.root)
        trap.unlink()
        self.assertEqual(self.cli('health', '--redacted'), report)
        self.assertEqual(self.status(pane), before)
        self.unreceipted(OP)
        self.cli('footprint', failure='StorageBlocked')
        blocked = self.cli('health', '--redacted')
        self.assertIn('capacity', json.loads(self.cli(*args)))
        self.assertEqual(self.cli('health', '--redacted'), blocked)
        self.assertEqual(json.loads(self.cli('storage'))['storage']['fault'], 'full')
        self.cli('send', pane, data=b'still-live')
        self.cli('wait-output', pane, '3', '--screen', 'still-live')
        self.restart(cold=True)
        self.cli(*args, failure='Stale')
        stop(self.node)
        self.cli('footprint', '--capacity', failure='cannot connect')

    def test_footprint_counts_allocations_not_file_lengths_and_never_reports_partial_totals(self):
        pane = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        owner = before['target']['instance']
        pin = ('--instance', owner['boot'], owner['keeper'])
        report = self.cli('health', '--redacted')
        def usage(directory):
            stats = [p.stat() for p in directory.rglob('*') if p.is_file()]
            return dict(files=len(stats), logicalBytes=str(sum(s.st_size for s in stats)),
                        allocatedBytes=str(sum(s.st_blocks * 512 for s in stats)))
        private = self.catalog / 'private-sparse-name'
        with private.open('wb') as stream:
            stream.write(b'private-sample')
            stream.truncate(1 << 33)
        expected = dict(catalog=usage(self.catalog), layouts=usage(self.layouts))
        self.assertGreater(int(expected['catalog']['logicalBytes']), 1 << 33)
        self.assertEqual(json.loads(self.cli('footprint', *pin)), {'footprint': expected})
        self.assertEqual(self.cli('health', '--redacted'), report)
        suspect = self.catalog / 'unknown'
        suspect.symlink_to(self.root)
        self.cli('footprint', failure='Unknown')
        self.assertEqual(suspect.readlink(), self.root)
        suspect.unlink()
        os.mkfifo(suspect)
        self.cli('footprint', failure='Unknown')
        suspect.unlink()
        os.link(private, suspect)
        self.cli('footprint', failure='Unknown')
        suspect.unlink()
        (suspect / ('d/' * 8)).mkdir(parents=True)
        self.cli('footprint', failure='Unknown')
        shutil.rmtree(suspect)
        self.assertEqual(json.loads(self.cli('footprint')), {'footprint': expected})
        private.unlink()
        self.assertEqual(self.cli('health', '--redacted'), report)
        self.assertEqual(self.status(pane), before)
        self.restart(cold=True)
        self.cli('footprint', *pin, failure='Stale')
        stop(self.node)
        self.cli('footprint', failure='cannot connect')

    def test_offline_capacity_never_creates_a_store_or_waits_on_a_private_writer(self):
        stop(self.node)
        stop(self.keeper)
        state = self.root / 'independent-state'
        self.env['XDG_STATE_HOME'] = str(state)
        self.env.pop('DBUS_SESSION_BUS_ADDRESS', None)
        def check(*args):
            raw = self.cli('footprint', *(args or ('--device', '--capacity')))
            self.assertNotIn(str(state), raw)
            self.assertNotIn('vault', raw)
            return json.loads(raw)
        absent = dict(state='absent')
        unavailable = dict(state='unavailable')
        self.assertEqual(check(), dict(desktop=absent, savedText=absent))
        for args in [('--device', '--device'), ('--capacity', '--device', '--capacity'),
                     ('--device', '--capacity', '--instance', '1' * 32, '2' * 32), ('--device', '--unknown')]:
            self.cli('footprint', *args, failure='Gentrix')
        self.assertFalse(state.exists())
        desktop, output = state / 'gentrix-desktop', state / 'gentrix-output'
        output.mkdir(parents=True, mode=0o700)
        self.assertEqual(check('--capacity', '--device')['desktop'], absent)
        desktop.mkdir(mode=0o700)
        locked = os.open(output, os.O_DIRECTORY | os.O_RDONLY)
        self.addCleanup(os.close, locked)
        fcntl.flock(locked, fcntl.LOCK_EX)
        vault = output / 'vault'
        vault.write_bytes(b'private')
        vault.chmod(0o600)
        os.mkfifo(desktop / 'guide', 0o600)
        libc = c.CDLL(None)
        watch = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        self.assertGreaterEqual(watch, 0)
        self.addCleanup(os.close, watch)
        for path in (vault, desktop / 'guide'):
            self.assertGreaterEqual(libc.inotify_add_watch(watch, os.fsencode(path), 0x21), 0)  # OPEN or ACCESS
        report = check()
        for name, path in [('desktop', desktop), ('savedText', output)]:
            counters = report[name]
            self.assertEqual(set(counters), {'state', 'availableBytes', 'availableInodes', 'readOnly'})
            self.assertEqual(counters['state'], 'capacity')
            stats = os.statvfs(path)
            self.assertEqual(counters['readOnly'], bool(stats.f_flag & os.ST_RDONLY))
            self.assertLessEqual(int(counters['availableBytes']), stats.f_blocks * stats.f_frsize)
            self.assertEqual(int(counters['availableBytes']) % stats.f_frsize, 0)
            if stats.f_files and stats.f_files < 2**64 - 1 and stats.f_favail <= stats.f_files:
                self.assertLessEqual(int(counters['availableInodes']), stats.f_files)
            else:
                self.assertIsNone(counters['availableInodes'])
        self.assertEqual(json.loads(self.cli('footprint', '--device'))['savedText'], dict(state='busy'))
        desktop.chmod(0o750)
        report = check()
        self.assertEqual(report['desktop'], unavailable)
        self.assertEqual(report['savedText']['state'], 'capacity')
        output.rename(state / 'other')
        output.symlink_to(state / 'other')
        self.assertEqual(check(), dict(desktop=unavailable, savedText=unavailable))
        self.env['XDG_STATE_HOME'] = 'independent-state'
        self.assertEqual(check(), dict(desktop=unavailable, savedText=unavailable))
        with self.assertRaises(BlockingIOError):
            os.read(watch, 4096)
        self.assertIsNotNone(self.node.poll())
        self.assertIsNotNone(self.keeper.poll())

    def test_device_footprint_never_initializes_reads_or_waits_for_private_records(self):
        stop(self.node)
        stop(self.keeper)
        state = self.root / 'separate-state'
        self.env['XDG_STATE_HOME'] = str(state)
        def measure():
            raw = self.cli('footprint', '--device')
            for secret in ('secret', str(state), 'private-draft-text', 'foreign'):
                self.assertNotIn(secret, raw)
            return json.loads(raw)
        self.assertEqual(measure(), dict(desktop=dict(state='absent'), savedText=dict(state='absent')))
        self.assertFalse(state.exists())
        self.cli('guide', 'set', 'none', 'split')
        records = state / 'gentrix-desktop'
        output = state / 'gentrix-output'
        output.mkdir(mode=0o700)
        (records / 'foreign').write_text('secret and private-draft-text')
        guide = records / 'guide'
        os.utime(guide, ns=(1, 1))
        sparse = records / 'session-map'
        with sparse.open('wb') as file:
            os.fchmod(file.fileno(), 0o600)
            file.truncate((24 << 20) + 1)
        (records / 'route-bindings').symlink_to(guide)
        os.mkfifo(records / 'project-clones', 0o600)
        (records / 'question-snoozes').mkdir(mode=0o700)
        (records / 'recovery-focus').write_text('secret')
        (records / 'recovery-focus').chmod(0o640)
        header = output / 'vault'
        header.write_text('not a keyring')
        header.chmod(0o600)
        os.link(header, output / 'text-1')
        def by_name(area):
            self.assertEqual(area['state'], 'measured')
            return {record['name']: record for record in area['records']}
        baseline = measure()
        desktop = by_name(baseline['desktop'])
        self.assertEqual(desktop['guide']['logicalBytes'], str(guide.stat().st_size))
        self.assertEqual(guide.stat().st_atime_ns, 1)
        self.assertEqual(desktop['session-map'], dict(name='session-map', state='measured', overLimit=True,
            logicalBytes=str(sparse.stat().st_size), allocatedBytes=str(sparse.stat().st_blocks * 512), limitBytes=str(24 << 20)))
        self.assertNotIn('foreign', desktop)
        for name in ('route-bindings', 'project-clones', 'question-snoozes', 'recovery-focus'):
            self.assertEqual(desktop[name]['state'], 'unavailable')
            self.assertNotIn('logicalBytes', desktop[name])
        self.assertEqual(desktop['reminders']['state'], 'absent')
        sealed = by_name(baseline['savedText'])
        self.assertEqual(sealed['vault']['state'], 'unavailable')
        self.assertEqual(sealed['text-1']['state'], 'unavailable')
        self.assertEqual(sealed['text-8']['state'], 'absent')
        directory = os.open(output, os.O_DIRECTORY | os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            self.assertEqual(measure(), dict(baseline, savedText=dict(state='busy')))
        finally:
            os.close(directory)
        records.chmod(0o750)
        self.assertEqual(measure(), dict(baseline, desktop=dict(state='unavailable')))
        records.chmod(0o700)
        output.rename(state / 'hidden')
        output.symlink_to(state / 'hidden')
        self.assertEqual(measure(), dict(baseline, savedText=dict(state='unavailable')))
        self.env['XDG_STATE_HOME'] = 'separate-state'
        self.assertEqual(measure(), dict(desktop=dict(state='unavailable'), savedText=dict(state='unavailable')))
        self.assertIsNotNone(self.node.poll())
        self.assertIsNotNone(self.keeper.poll())

    def test_offline_investigation_keeps_separate_causes_unknowns_and_minimal_issue_text(self):
        pane = self.cli('open', '--purpose', 'secret-purpose', '--', '/bin/cat')
        local = self.cli('health')
        report = json.loads(local)['diagnostics']
        stop(self.node)
        stop(self.keeper)
        def analyze(**fields):
            raw = json.dumps(dict(report, **fields)).encode()
            result = self.cli('diagnostics', 'investigate', data=raw)
            for secret in [pane, 'secret-purpose', str(self.root), *json.loads(local)['instance'].values()]:
                self.assertNotIn(secret, result)
            return json.loads(result)['findings']
        self.assertEqual(analyze(), [])
        mixed, = analyze(keeperVersion='42.7.3')
        self.assertIn('Keeper 42.7.3', mixed['evidence'])
        self.assertIn('Do not restart', mixed['check'])
        self.assertNotIn('42.7.3', mixed['issue'])
        legacy = {k: v for k, v in report.items() if k not in ('nodeVersion', 'keeperVersion')}
        self.assertEqual(json.loads(self.cli('diagnostics', 'investigate', data=json.dumps(legacy).encode()))['findings'], [])
        cold = dict(checkpoint='interrupted', fallback=True, pending=2,
                    journal=dict(report['journal'], ordinaryRemaining=0),
                    interruptedOwnerLosses=dict(total=17, withoutExit=12, withoutDrain=11))
        loss, pending, capacity, fallback, earlier = analyze(**cold)
        self.assertIn('Earlier terminal owner loss', loss['title'])
        self.assertIn('Exit unknown: 12', loss['evidence'])
        self.assertIn('overlap', loss['evidence'])
        self.assertNotIn('12', loss['issue'])
        self.assertIn('without published receipts', pending['issue'])
        self.assertNotIn('owner loss', pending['issue'])
        self.assertIn('overlap', capacity['evidence'])
        self.assertIn('fallback', fallback['issue'])
        self.assertIn('another keeper', earlier['evidence'])
        for entry in [loss, pending, capacity, fallback, earlier]:
            self.assertNotIn(entry['check'], entry['issue'])
            self.assertNotIn('ordinaryRemaining', entry['issue'])
            self.assertIn('Cause and current state not verified', entry['issue'])
        for state in ['behind', 'different']:
            finding, = analyze(checkpoint=state)
            self.assertIn('separate reads', finding['evidence'])
        missing = dict(checkpoint='unavailable', saved=None, fallback=None, journal=None, pending=None)
        unknown, incomplete = analyze(**missing)
        self.assertIn('Unknown does not mean absent', unknown['check'])
        self.assertIn('No zero count inferred', incomplete['evidence'])
        for fault, stage, advice in [('access', 'request', 'permissions'), ('full', 'open', 'inodes'),
                                     ('damaged', 'open', 'Preserve'), ('locked', 'open', 'second writer'),
                                     ('unavailable', 'request_deadline', 'does not establish failure'),
                                     ('unavailable', 'runtime', 'installation'),
                                     ('unavailable', 'startup_deadline', 'does not establish corruption')]:
            blocked, = analyze(**missing, storageFault=fault, storageStage=stage)
            self.assertIn(advice, blocked['check'])
            self.assertIn(f'storage blocked ({fault}, stage: {stage})', blocked['issue'])
            self.assertNotIn('owner', blocked['issue'])
        for bad in [dict(storageFault='access'), dict(checkpoint='absent'), dict(pending='secret'),
                    dict(ownerLosses=dict(total=1, withoutExit=2, withoutDrain=1))]:
            self.cli('diagnostics', 'investigate', data=json.dumps(dict(report, **bad)).encode(), failure='Invalid')
        self.assertIsNotNone(self.node.poll())
        self.assertIsNotNone(self.keeper.poll())
        self.assertFalse((self.root / 'gentrix-diagnostics.json').exists())

    def test_saved_diagnostics_read_one_owner_only_copy_without_fallback_to_stdin(self):
        pane = self.cli('open', '--purpose', 'secret-name', '--', '/bin/cat')
        full = self.cli('health').encode()
        raw = self.cli('health', '--redacted').encode()
        stop(self.node)
        stop(self.keeper)
        path = self.root / 'private report'
        path.mkdir(mode=0o700)
        args = ['diagnostics', 'investigate', '--file']
        def refused(file, why):
            result = self.cli(*args, file, data=raw, failure=why)
            self.assertEqual(json.loads(result), {'refused': why.lower()})
        refused(path, 'Denied')
        file = path / 'gentrix-diagnostics.json'
        refused(file, 'Denied')
        check = json.loads(self.cli('diagnostics', 'review', path, data=raw))
        self.cli('diagnostics', 'save', path, check['review'], data=raw)
        self.assertEqual(self.cli(*args, file, data=full), self.cli('diagnostics', 'investigate', data=raw))
        alias = self.root / 'alias'
        alias.symlink_to(file)
        refused(alias, 'Denied')
        alias.unlink()
        alias.hardlink_to(file)
        refused(file, 'Denied')
        alias.unlink()
        os.mkfifo(alias, 0o600)
        refused(alias, 'Denied')
        file.chmod(0o640)
        refused(file, 'Denied')
        file.chmod(0o600)
        for data in [full, b'', b'broken', b'{"schema":1,' + raw[1:],
                     json.dumps(dict(json.loads(raw), path=str(file), pane=pane)).encode()]:
            file.write_bytes(data)
            refused(file, 'Invalid')
        file.write_bytes(raw.ljust(16384))
        self.assertEqual(json.loads(self.cli(*args, file)), {'findings': []})
        file.write_bytes(raw.ljust(16385))
        refused(file, 'Exhausted')
        self.assertEqual(file.read_bytes(), raw.ljust(16385))
        self.assertEqual(list(path.iterdir()), [file])

    def test_offline_diagnostics_bind_report_and_folder_before_private_publication(self):
        self.cli('open', '--purpose', 'private-purpose', '--', '/bin/cat')
        raw = (self.cli('health', '--redacted') + '\n').encode()
        different = raw.replace(b'\n', b'\r\n')
        full = self.cli('health').encode()
        stop(self.node)
        stop(self.keeper)
        path = self.root / 'support folder'
        path.mkdir(mode=0o700)
        link = self.root / 'alias'
        link.symlink_to(path)
        output = path / 'gentrix-diagnostics.json'
        def review(data, failure=None):
            return json.loads(self.cli('diagnostics', 'review', link, data=data, failure=failure))
        report = json.loads(raw)
        for data in [full, b'', b'{"schema":1,' + raw[1:], raw + b'junk',
                     json.dumps(dict(report, clientVersion='private-name')).encode(),
                     json.dumps(dict(report, keeperVersion='1.2.3+private')).encode(),
                     json.dumps(dict(report, nodeVersion='1.02.3')).encode(),
                     json.dumps(dict(report, keeperVersion='1.2.65536')).encode(),
                     json.dumps(dict(report, nodeVersion='1.2.3.4')).encode(),
                     json.dumps(dict(report, nodeUptimeSeconds='7')).encode(),
                     json.dumps(dict(report, negotiation=dict(negotiated=1, missing=[]))).encode(),
                     json.dumps({k: v for k, v in report.items() if k != 'nodeVersion'}).encode(),
                     json.dumps(dict(report, storageStage='private-path')).encode(),
                     json.dumps(dict(report, ownerLosses=dict(report['ownerLosses'], target='private'))).encode(),
                     json.dumps(dict(report, live=dict(report['live'], command='private'))).encode(),
                     json.dumps(dict(report, journal=dict(report['journal'], path='/private'))).encode(),
                     json.dumps(dict(report, protocol=99)).encode(),
                     json.dumps({k: v for k, v in report.items() if k != 'saved'}).encode()]:
            self.assertEqual(review(data, 'Invalid'), {'refused': 'invalid'})
            refused = self.cli('diagnostics', 'investigate', data=data, failure='Invalid')
            self.assertEqual(json.loads(refused), {'refused': 'invalid'})
        review(raw + b' ' * 16384, 'Exhausted')
        self.cli('diagnostics', 'investigate', data=raw + b' ' * 16384, failure='Exhausted')
        path.chmod(0o770)
        review(raw, 'Denied')
        path.chmod(0o700)
        plan = review(raw)
        self.assertEqual((plan['path'], plan['bytes']), (str(output), len(raw)))
        self.assertEqual(list(path.iterdir()), [])
        args = ('diagnostics', 'save', link, plan['review'])
        self.cli(*args, data=different, failure='Stale')
        self.cli('diagnostics', 'save', path, plan['review'], data=raw, failure='Stale')
        original = path.rename(self.root / 'old')
        path.mkdir(mode=0o700)
        self.cli(*args, data=raw, failure='Stale')
        self.assertFalse(any(path.iterdir()) or any(original.iterdir()))
        args = ('diagnostics', 'save', link, review(raw)['review'])
        victim = self.root / 'other'
        victim.write_bytes(b'preserve me')
        output.symlink_to(victim)
        self.cli(*args, data=raw, failure='Conflict')
        self.assertEqual(victim.read_bytes(), b'preserve me')
        self.assertTrue(output.is_symlink())
        output.unlink()
        for call in [b'fsync', b'linkat']:
            proc = sp.run([self.bin / 'gentrix', *args], input=raw, capture_output=True, env=self.env,
                          cwd=self.root, timeout=5, preexec_fn=lambda: no_space(call))
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(json.loads(proc.stdout), {'refused': 'storage_blocked'})
            self.assertEqual(list(path.iterdir()), [])
        with ThreadPoolExecutor(max_workers=2) as pool:
            def save(_):
                return sp.run([self.bin / 'gentrix', *args], input=raw, capture_output=True, env=self.env,
                              cwd=self.root, timeout=5)
            good, collision = sorted(pool.map(save, range(2)), key=lambda p: p.returncode)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(json.loads(good.stdout), dict(path=str(output), bytes=len(raw), saved=True))
        self.assertNotEqual(collision.returncode, 0)
        self.assertEqual(json.loads(collision.stdout), {'refused': 'conflict'})
        self.assertEqual(list(path.iterdir()), [output])
        self.assertEqual(output.stat().st_mode & 0o777, 0o600)
        self.assertEqual(output.read_bytes(), raw)
        review(raw, 'Conflict')
        self.cli('list', failure='cannot connect')

    def test_storage_reads_pin_the_live_keeper_not_the_saved_one(self):
        pane = self.cli('open', '--operation', OP, '--', '/bin/cat')
        original = self.status(pane)['target']['instance']
        guard = ('--instance', original['boot'], original['keeper'])
        reads = [('storage',), ('storage', '--explain'), ('saved',), ('journal',)]
        saved = json.loads(self.cli('saved'))
        self.assertEqual(saved['evidence'], 'same_keeper')
        self.restart()
        for args in reads:
            self.assertEqual(self.cli(*args, *guard), self.cli(*args))
            self.cli(*args, '--instance', '2' * 32, original['keeper'], failure='Stale')
        self.restart(cold=True)
        current = json.loads(self.cli('describe'))['instance']
        self.assertNotEqual(original, current)
        for args in reads:
            self.assertEqual(json.loads(self.cli(*args, *guard, failure='Stale')), {'refused': 'stale'})
        after = json.loads(self.cli('saved', '--instance', current['boot'], current['keeper']))
        self.assertEqual(after, dict(saved, evidence='interrupted'))
        self.assertEqual(json.loads(self.cli('list')), [])
        stop(self.node)
        for args in reads:
            self.cli(*args, *guard, failure='cannot connect')

    def test_health_comparison_and_redaction_never_rearm_or_identify_work(self):
        initial = json.loads(self.cli('health'))
        owner = initial['instance']
        pin = ('--instance', owner['boot'], owner['keeper'])
        self.assertEqual(initial['diagnostics']['checkpoint'], 'absent')
        self.assertIsNone(initial['savedUnixMs'])
        components = json.loads(self.cli('health', '--components', *pin))
        self.assertEqual(components['instance'], owner)
        self.assertEqual(components['transport'], 'local_unix')
        self.assertNotIn('diagnostics', components)
        for name in ('keeper', 'node'):
            service = components[name]
            self.assertEqual(service['protocol'], components['protocol'])
            self.assertEqual(service['version'], initial['diagnostics'][name + 'Version'])
            self.assertGreaterEqual(int(service['uptimeSeconds']), int(initial[name + 'UptimeSeconds']))
            self.assertNotIn(name + 'UptimeSeconds', initial['diagnostics'])
        self.assertNotIn('transport', initial['diagnostics'])
        self.assertNotIn('negotiation', initial['diagnostics'])
        self.assertEqual(components['negotiation'], initial['negotiation'])
        self.assertEqual(initial['negotiation']['missing'], [])
        space = self.cli('space-new', 'private-space')
        pane = self.cli('open', '--operation', OP, '--space', space, '--purpose', 'private-purpose', '--',
                        '/bin/sh', '-c', 'echo private-output; exit 37')
        self.cli('wait', pane, '3')
        self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.cli('park', tab['id'], '2', 'unlimited')
        state = self.cli('saved')
        checkpoint = json.loads(state)['checkpoint']
        live = self.cli('list')
        journal = self.cli('journal')
        local = json.loads(self.cli('health', *pin))
        self.assertEqual(local['savedUnixMs'], checkpoint['savedUnixMs'])
        self.assertEqual(local['serial'], checkpoint['serial'])
        self.assertEqual(local['revision'], local['savedRevision'])
        report = self.cli('health', '--redacted', *pin)
        hold = checkpoint['layout']['tabs'][0]['hold']['operation']
        for private in (*owner.values(), pane, OP, space, tab['id'], hold,
                        'private-', str(self.root), '/bin/', checkpoint['savedUnixMs']):
            self.assertNotIn(private, report)
        redacted = json.loads(report)
        self.assertEqual(redacted, local['diagnostics'])
        desk = dict(spaces=2, tabs=1, parked=1, ended=0, removed=0)
        self.assertEqual(redacted['live'], desk)
        self.assertEqual(redacted['saved'], desk)
        self.assertEqual(redacted['checkpoint'], 'matches')
        self.assertEqual((redacted['programs'], redacted['exited'], redacted['drained']), (2, 1, 1))
        self.assertEqual(redacted['ownerLosses'], dict(total=0, withoutExit=0, withoutDrain=0))
        self.assertNotIn('interruptedOwnerLosses', redacted)
        self.assertEqual(redacted['journal'], json.loads(journal)['journal'])
        self.assertEqual(redacted['pending'], 0)
        self.assertEqual(self.cli('list'), live)
        self.assertEqual(self.cli('journal'), journal)
        self.assertEqual(self.cli('saved'), state)
        self.restart(cold=True)
        self.cli('health', '--redacted', *pin, failure='Stale')
        self.cli('health', '--components', *pin, failure='Stale')
        self.cli('health', '--impact', *pin, failure='Stale')
        self.cli('health', '--limits', *pin, failure='Stale')
        empty = json.loads(self.cli('health', '--impact'))
        self.assertEqual((empty['programs'], empty['tasks'], empty['temporary']), (0, [], []))
        self.cli('health', '--redacted', '--impact', failure='Gentrix · local runtime')
        cold = json.loads(self.cli('health', '--redacted'))
        self.assertEqual((cold['programs'], cold['live']['tabs']), (0, 0))
        self.assertEqual(cold['checkpoint'], 'interrupted')
        self.assertEqual(cold['saved'], desk)
        self.assertEqual(cold['interruptedOwnerLosses'], dict(total=0, withoutExit=0, withoutDrain=0))
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint'], dict(checkpoint, observedExits=[
            dict(target=tab['root'], code=37, drained=True)]))
        stop(self.node)
        self.cli('health', '--components', failure='cannot connect')
        self.cli('health', '--impact', failure='cannot connect')
        self.cli('health', '--limits', failure='cannot connect')
        self.cli('health', failure='cannot connect')
        self.cli('list', failure='cannot connect')

    def test_older_manual_project_proof_cannot_authorize_an_interrupted_desk(self):
        path = self.root / 'project'
        path.mkdir()
        project = self.cli('project-add', path, json.loads(self.cli('project-review', path))['review'])
        self.cli('open', '--', '/bin/cat')
        self.restart(cold=True)
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        ticket = interrupt_before_dispatch(self, 'allocate', owner['boot'], owner['keeper'],
                                           layout['space'], layout['revision'], '--project', project)
        op = ticket['operation']
        plan = json.loads(self.cli('finish-review', op))
        self.assertNotIn('recoveryTask', plan)
        # Previous releases wrote just the allocation fingerprint for both
        # independent and regular project shells. Preserve the valid seal.
        book = self.root / 'state/gentrix-desktop/reminders'
        record = json.loads(book.read_bytes()[32:])
        record['v1'][0]['proof']['fingerprint'] = plan['review']
        body = json.dumps(record).encode()
        book.write_bytes(hashlib.sha256(body).digest() + body)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])
        self.cli('finish-review', op, failure='inspection only')
        self.cli('finish', op, plan['review'], failure='inspection only')
        self.cli('inspect', op, failure='Missing')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_recovery_reviews_the_shell_source_and_rejects_same_path_replacements_before_dispatch(self):
        pane = self.cli('open', '--', '/bin/cat')
        location = json.loads(self.cli('address', pane))
        source = ('task:' + location['task'], json.loads(self.cli('saved'))['checkpoint']['serial'])
        self.restart(cold=True)
        instance = json.loads(self.cli('tabs'))['layout']['instance']
        target = ('--target', json.dumps(location['target']), '--instance', instance['boot'], instance['keeper'])
        before = self.cli('saved'), self.cli('journal')

        def review():
            return json.loads(self.cli('recovery-review', *source, *target))

        def commit(plan):
            return ('recovery-shell', *source, plan['operation'], plan['review'], *target)

        del self.env['SHELL']
        default = review()
        self.assertEqual(default['program'], '/bin/sh')
        self.assertEqual(default['shell'], dict(source='default', status='executable', loginRequested=False, environment='Host'))
        self.env['SHELL'] = '/bin/sh'
        self.cli(*commit(default), failure='Stale')
        self.cli('inspect', default['operation'], failure='Missing')
        shell = self.root / 'shell with spaces'
        executable = '#!/bin/sh\ntouch ran\n'
        shell.write_text(executable)
        shell.chmod(0o600)
        loop = self.root / 'cycle'
        loop.symlink_to(loop)
        for program, status in [('', 'invalid'), ('sh', 'invalid'), (b'/invalid\xff', 'invalid'),
                                (self.root / 'absent', 'missing'), (self.root, 'notExecutable'),
                                (shell, 'notExecutable'), (loop, 'unavailable')]:
            self.env['SHELL'] = program
            blocked = review()
            self.assertEqual(blocked['shell']['status'], status)
            self.assertTrue(blocked['blocked'])
            self.assertNotIn('operation', blocked)
            self.assertNotIn('review', blocked)
            self.cli(*commit(default), failure='Nothing requested')
        self.env['SHELL'] = shell
        shell.chmod(0o700)
        first = review()
        self.assertEqual((first['shell']['source'], first['program']), ('SHELL', str(shell)))
        shell.rename(self.root / 'previous shell')
        shell.write_text(executable)
        shell.chmod(0o700)
        self.cli(*commit(first), failure='Stale')
        self.cli('inspect', first['operation'], failure='Missing')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        repaired = review()
        ticket = interrupt_before_dispatch(self, *commit(repaired))
        operation = ticket['operation']
        finish = json.loads(self.cli('finish-review', operation, '--cwd', self.root))
        shell.write_text('#!/bin/sh\necho changed > ran\n')
        self.cli('finish-review', operation, '--cwd', self.root, failure='Stale')
        self.cli('finish', operation, finish['review'], '--cwd', self.root, failure='Stale')
        shell.unlink()
        self.cli('finish-review', operation, '--cwd', self.root, failure='Host shell unavailable')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])
        self.cli('inspect', operation, failure='Missing')
        self.assertEqual((self.cli('saved'), self.cli('journal')), before)
        self.assertEqual(self.cli('list'), '[]')
        self.assertFalse((self.root / 'ran').exists())

    def test_independent_shell_finish_competes_with_a_second_review_and_recovers_the_lost_result(self):
        pane = self.cli('open', '--', '/bin/cat')
        location = json.loads(self.cli('address', pane))
        checkpoint = json.loads(self.cli('saved'))['checkpoint']
        self.restart(cold=True)
        instance = json.loads(self.cli('tabs'))['layout']['instance']
        guard = ('--instance', instance['boot'], instance['keeper'])
        source = ('task:' + location['task'], checkpoint['serial'])
        target = ('--target', json.dumps(location['target']), *guard)
        def reviewed():
            plan = json.loads(self.cli('recovery-review', *source, *target))
            return ('recovery-shell', *source, plan['operation'], plan['review'], *target)
        original, competitor = reviewed(), reviewed()
        ticket = interrupt_before_dispatch(self, *original)
        op = ticket['operation']
        self.assertNotEqual(op, competitor[3])
        self.assertEqual(ticket['recoveryTask'], location['task'])
        self.assertTrue(ticket['needsDirectory'])
        self.assertNotIn(bytes(self.root), (self.root / 'state/gentrix-desktop/reminders').read_bytes())
        self.cli('finish-review', op, failure='--cwd PATH')
        self.cli('finish-review', op, '--cwd', self.state, failure='Stale')
        folder = ('--cwd', self.root, *guard)
        plan = json.loads(self.cli('finish-review', op, *folder))
        self.assertEqual((plan['cwd'], plan['recoveryTask']), (str(self.root), location['task']))
        self.assertEqual(plan['shell'], dict(source='SHELL', status='executable', loginRequested=False, environment='Host'))
        self.assertEqual(plan['args'], [])
        command = ('finish', op, plan['review'], *folder)
        self.cli('finish', op, 'f' * 64, *folder, failure='Stale')
        self.cli('finish', op, plan['review'], '--cwd', self.state, *guard, failure='Stale')
        self.env['SHELL'] = '/bin/false'
        self.cli(*command, failure='Stale')
        self.env['SHELL'] = '/bin/sh'
        self.assertEqual(json.loads(self.cli('list')), [])
        self.restart()
        # Independent approvals, different IDs. Neither caller retains its
        # launch reply; only the original keeper can say which one started.
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda args: sp.run([self.bin / 'gentrix', *args], env=self.env, cwd=self.root,
                                                        stdout=sp.DEVNULL, stderr=sp.PIPE, timeout=8), (command, competitor)))
        self.assertEqual(sum(r.returncode == 0 for r in results), 1, results)
        self.restart()
        winner, loser = (op, competitor[3]) if not results[0].returncode else (competitor[3], op)
        self.assertEqual(json.loads(self.cli('inspect', winner, *guard))['opened'], json.loads(self.cli('list'))[0]['target'])
        self.cli(*command, failure='Stale')
        self.cli(*competitor, failure='Stale')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        self.assertEqual(json.loads(self.cli('list'))[0]['grants']['writer']['generation'], '0')
        rejected = sp.run([self.bin / 'gentrix', 'inspect', loser, *guard], env=self.env, cwd=self.root,
                          capture_output=True, timeout=5)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertNotIn(b'opened', rejected.stdout)

    def test_announce_initial_loser_dismisses_only_its_unreserved_request(self):
        args = ('desk', '--workspace-ui', '--remember', '--announce')
        with blocked_dispatch(self, *args) as (client, read, size):
            ticket, = json.loads(self.cli('reminders'))['reminders']
            self.assertEqual(json.loads(self.cli('list')), [])
            self.cli('inspect', ticket['operation'], failure='Missing')
            # A different request wins while the initial announcement cannot flush.
            owner = ticket['instance']
            winner = json.loads(self.cli('allocate', owner['boot'], owner['keeper'],
                                         ticket['space'], ticket['layout']))
            self.assertEqual(os.read(read, size), b'x' * size)
            stdout, _ = client.communicate(timeout=5)
            self.assertEqual(client.returncode, 0)
            self.assertTrue(select.select([read], [], [], 0)[0])
            line = os.read(read, 4096)
        self.assertEqual(json.loads(line), dict(launchPending=dict(
            operation=ticket['operation'], instance=ticket['instance'], space=ticket['space'], kind='initial')))
        report = json.loads(stdout)
        self.assertNotIn('allocation', report)
        tab, = report['layout']['tabs']
        self.assertEqual(tab['root'], winner['target'])
        remaining, = json.loads(self.cli('reminders'))['reminders']
        self.assertEqual(remaining['operation'], winner['operation'])
        self.cli('inspect', ticket['operation'], failure='Missing')

    def test_first_shell_finish_refuses_a_replaced_binary_without_automatically_starting_another(self):
        program = self.root / 'first shell'
        program.write_text('#!/bin/sh\ntouch ran\n')
        program.chmod(0o700)
        self.env['SHELL'] = program
        args = ('desk', '--workspace-ui', '--remember', '--announce')
        ticket = interrupt_before_dispatch(self, *args)
        op = ticket['operation']
        plan = json.loads(self.cli('finish-review', op))
        program.write_text('#!/bin/sh\necho replacement > ran\n')
        self.cli('finish', op, plan['review'], failure='Stale')
        self.cli('inspect', op, failure='Missing')
        self.assertNotIn('allocation', json.loads(self.cli(*args)))
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])
        self.assertEqual(self.cli('list'), '[]')
        self.assertFalse((self.root / 'ran').exists())

    def test_finish_initial_directory_requires_the_original_folder_not_a_reused_path(self):
        folder = self.root / 'private launch folder'
        folder.mkdir()
        ticket = interrupt_before_dispatch(self, 'desk', '--remember', '--cwd', folder)
        self.assertTrue(ticket['needsDirectory'])
        self.assertNotIn(bytes(folder), (self.root / 'state/gentrix-desktop/reminders').read_bytes())
        self.restart()
        op = ticket['operation']
        self.cli('finish-review', op, failure='--cwd PATH')
        self.cli('finish-review', op, '--cwd', self.root, failure='Stale')
        plan = json.loads(self.cli('finish-review', op, '--cwd', folder))
        self.assertEqual(plan['cwd'], str(folder))
        self.assertIsNone(plan['project'])
        old = folder.rename(self.root / 'original')
        folder.mkdir()
        self.cli('finish', op, plan['review'], '--cwd', folder, failure='Stale')
        self.assertEqual(json.loads(self.cli('list')), [])
        folder.rmdir()
        old.rename(folder)
        opened = json.loads(self.cli('finish', op, plan['review'], '--cwd', folder))['opened']
        self.assertEqual(os.readlink(f"/proc/{self.status(opened['pane'])['pid']}/cwd"), str(folder))
        self.cli('finish', op, plan['review'], '--cwd', folder, failure='Conflict')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def test_first_shell_reminder_blocks_automatic_replacement_until_review(self):
        ticket = interrupt_before_dispatch(self, 'desk', '--remember')
        self.restart()
        for command in [('desk', '--remember'), ('desk',)]:
            self.assertEqual(json.loads(self.cli(*command))['layout']['tabs'], [])
        op = ticket['operation']
        plan = json.loads(self.cli('finish-review', op))
        self.assertEqual(plan['origin'], 'initial')
        self.layouts.chmod(0o750)
        self.cli('finish', op, plan['review'], failure='StorageBlocked')
        self.assertEqual(json.loads(self.cli('list')), [])
        self.layouts.chmod(0o700)
        self.restart()
        pane = json.loads(self.cli('finish', op, plan['review']))['opened']
        self.assertEqual(json.loads(self.cli('desk'))['layout']['tabs'][0]['root'], pane)
        self.assertEqual(json.loads(self.cli('inspect', op)), {'opened': pane})

    def interrupt_publication(self):
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        stop(self.node)
        self.restricted_node(b'rename')
        self.cli('allocate', owner['boot'], owner['keeper'], layout['space'], layout['revision'], failure='Unknown')
        ticket, = json.loads(self.cli('reminders'))['reminders']
        self.restart()
        return ticket['operation']

    def test_finish_refuses_a_torn_first_checkpoint_even_with_a_live_job(self):
        op = self.interrupt_publication()
        self.assertEqual(json.loads(self.cli('storage'))['storage']['fault'], 'damaged')
        self.cli('finish-review', op, failure='StorageBlocked')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def test_finish_never_admits_a_reserved_launch_without_its_receipt(self):
        # Preserve a sealed generation from which the writer can reopen.
        self.cli('space-new', 'Existing')
        op = self.interrupt_publication()
        pending, = json.loads(self.cli('pending'))['pending']
        self.assertEqual(pending['operation'], op)
        self.cli('finish-review', op, failure='Conflict')
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [pending])
        child, = json.loads(self.cli('list'))
        self.assertEqual(json.loads(self.cli('inspect', op))['opened'], child['target'])
        self.cli('finish-review', op, failure='Conflict')

    def test_emergency_stop_survives_storage_loss_and_repair_without_a_durable_write(self):
        from layout import Layout
        root = self.cli('open', '--', '/bin/cat')
        other = self.cli('split', root, 'right', '1', '--', '/bin/cat')
        held = json.loads(self.cli('tabs'))['layout']['tabs'][0]
        self.cli('park', held['id'], '2', 'unlimited')
        saved = self.cli('saved')
        before = self.cli('journal')
        snap = json.loads(self.cli('events'))
        owner = snap['snapshot']['layout']['instance']
        tab, = snap['snapshot']['layout']['tabs']
        self.layouts.chmod(0o750)
        self.cli('saved', failure='StorageBlocked')
        temporary = json.loads(self.cli('temporary-open', owner['boot'], owner['keeper'], 'access', OP, 'Rescue'))
        health = json.loads(self.cli('health', '--redacted'))
        self.assertEqual((health['temporary'], health['programs'], health['live']['parked']), (1, 2, 1))
        self.assertEqual(health['storageFault'], 'access')
        self.assertNotIn('Rescue', str(health))
        address = 'temporary:' + temporary['target']['pane']
        self.cli('send', address, data=b'''exec /usr/bin/python3 -c 'import signal;signal.signal(15,signal.SIG_DFL);print(123*45,flush=True);signal.pause()'\n''')
        self.cli('wait-output', address, '3', '--screen', '5535')
        for scope, pane, key in [(None, temporary['target']['pane'], address), (tab, root, root)]:
            fd, proc, prompt = Layout.review(self, scope, key, command='emergency-stop')
            self.assertIn(b'hold' if scope else b'Temporary shell', prompt)
            os.write(fd, f'emergency {pane}\n'.encode())
            receipt = json.loads(proc.communicate(timeout=4)[0])['emergency']
            self.assertFalse(receipt['durable'])
            self.assertEqual(receipt['state'], 'requested')
            self.assertEqual(receipt['scope']['target']['pane'], pane)
            self.assertEqual(receipt['scope']['hold'], tab['hold']['operation'] if scope else None)
            self.assertEqual(json.loads(self.cli('wait', key, '3'))['exit'], -15)
            self.assertEqual(json.loads(self.cli('emergency-inspect', owner['keeper'], pane, receipt['review']))['emergency'], receipt)
        self.assertIsNone(self.status(other)['exit'])
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], snap['snapshot']['layout'])
        batch = json.loads(self.cli('events', '--after', snap['resume']))['events']
        actions = [e['activity']['emergency'] for e in batch if 'emergency' in e['activity']]
        self.assertEqual(actions, [dict(review=receipt['review'], stop=dict(pane=root, state='requested'))])
        details = json.loads(self.cli('events', '--after', snap['resume'], '--explain'))['explanations']
        emergency, = (row for row in details if row['inspect'])
        self.assertIn('No durable record', emergency['limit'])
        self.assertNotIn('receipt', emergency)
        self.assertEqual(json.loads(self.cli(*emergency['inspect'].split()[1:]))['emergency'], receipt)
        self.layouts.chmod(0o700)
        self.restart()
        self.assertEqual(self.cli('saved'), saved)
        self.assertEqual(self.cli('journal'), before)
        self.cli('recover', tab['id'], '3', tab['hold']['operation'])
        self.cli('send', other, data=b'survived\n')
        self.cli('wait-output', other, '3', '--screen', 'survived')

    def test_temporary_open_requires_reviewed_scope_profile_and_storage_fault(self):
        current = json.loads(self.cli('temporary'))
        owner = current['instance']
        self.assertIsNone(current['fault'])
        self.assertEqual(current['sessions'], [])
        prefix = ('temporary-open', owner['boot'], owner['keeper'])
        args = (*prefix, 'access', OP, 'Isolated recovery')
        self.cli(*args, failure='Stale')
        self.layouts.chmod(0o750)
        self.cli('saved', failure='StorageBlocked')
        self.cli(*prefix, 'full', OP, 'wrong fault', failure='Stale')
        self.cli('temporary-open', 'b' * 32, owner['keeper'], *args[3:], failure='Stale')
        self.cli('temporary-open', owner['boot'], 'b' * 32, *args[3:], failure='Stale')
        for name in ('', ' ', 'hidden\nname', 'x' * 257, 'trailing '):
            self.cli(*args[:-1], name, failure='Invalid')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        for source in ('schema=1\n[workspace]\nenvironment="Bay"\n', 'unreadable = ['):
            profile.write_text(source)
            self.assertEqual(json.loads(self.cli(*args, failure='Denied')), {'refused': 'denied'})
        self.assertEqual(json.loads(self.cli('temporary'))['sessions'], [])
        profile.unlink()
        self.env['SHELL'] = '/not-the-reviewed-shell'
        self.env['HOME'] = str(self.root / 'unrelated')
        session = json.loads(self.cli(*args))
        self.assertEqual(session['name'], args[-1])
        target = session['target']
        self.assertEqual(target['instance'], owner)
        address = 'temporary:' + target['pane']
        self.cli('send', address, data=b'pwd > verified; exit 31\n')
        self.assertEqual(json.loads(self.cli('wait', address, '3'))['exit'], 31)
        self.assertEqual((self.root / 'verified').read_text().strip(), str(self.root))
        self.assertEqual(json.loads(self.cli(*args)), session)
        self.cli(*args[:-1], 'Other', failure='Conflict')
        self.cli(*args[:-2], '2' * 32, args[-1], failure='Conflict')
        self.assertEqual(current['limit'], 4)
        for i in range(2, 5):
            self.cli(*args[:-2], str(i + 4) * 32, f'Recovery {i}')
        def sample():
            return json.loads(self.cli('health', '--limits', '--instance', owner['boot'], owner['keeper']))
        full = sample()
        self.assertEqual(full['temporary'], dict(used=4, limit=4))
        self.assertEqual((full['tasks'], full['tabs'], full['panes']['used'], full['temporaryLaunching']), (0, 0, 4, 0))
        self.assertGreater(full['panes']['limit'], full['panes']['used'])
        self.assertEqual(full['operations']['used'], 0)
        self.cli(*args[:-2], 'f' * 32, 'Over capacity', failure='Exhausted')
        refused = sample()
        self.assertEqual(refused['temporaryOperations']['used'], full['temporaryOperations']['used'] + 1)
        self.assertEqual(refused['panes'], full['panes'])
        self.cli(*args[:-2], 'f' * 32, 'Over capacity', failure='Exhausted')
        self.assertEqual(sample(), refused)
        self.assertEqual(len(json.loads(self.cli('temporary'))['sessions']), 4)
        self.assertEqual(json.loads(self.cli('list')), [])
        raw = self.cli('health', '--impact', '--instance', owner['boot'], owner['keeper'])
        self.assertNotIn('recovery', raw.lower())
        impact = json.loads(raw)
        self.assertEqual(impact['tasks'], [])
        records = {item['operation']: item for item in impact['temporary']}
        self.assertEqual(records.pop(OP), dict(operation=OP, target=target, status=dict(exit=31, eof=True)))
        self.assertEqual(set(records), {str(i) * 32 for i in range(6, 9)})
        for item in records.values():
            self.assertEqual(item['status'], dict(exit=None, eof=False))
        self.assertNotIn(target['pane'], self.cli('health', '--redacted'))
        comparison = json.loads(self.cli('resources', '--instance', owner['boot'], owner['keeper']))
        self.assertEqual(comparison['tasks'], [])
        self.assertEqual(comparison['instance'], owner)
        self.assertEqual(json.loads(self.cli('storage'))['storage']['fault'], 'access')

    def test_temporary_receipts_fence_concurrent_requests_and_missing_keeper_home(self):
        stop(self.node)
        stop(self.keeper)
        keeper_home = self.root / 'keeper-home'
        self.env['HOME'] = str(keeper_home)
        self.keeper = self.service('gentrix-keeper')
        self.env['HOME'] = str(self.root)
        self.layouts.chmod(0o750)
        self.node = self.service('gentrix-node')
        owner = json.loads(self.cli('temporary'))['instance']
        prefix = ('temporary-open', owner['boot'], owner['keeper'], 'access')
        args = (*prefix, OP, 'Only once')
        self.cli(*args, failure='Invalid')
        keeper_home.mkdir()
        self.cli(*args, failure='Invalid')
        self.cli(*prefix, OP, 'Changed', failure='Conflict')
        self.assertEqual(json.loads(self.cli('temporary'))['sessions'], [])

        def submit(operation):
            return sp.run([self.bin / 'gentrix', *prefix, operation, 'Only once'],
                          env=self.env, cwd=self.root, capture_output=True, timeout=5)

        with ThreadPoolExecutor(6) as workers:
            results = list(workers.map(submit, ['2' * 32, '3' * 32] * 3))
        single, = json.loads(self.cli('temporary'))['sessions']
        self.assertIn(single, [json.loads(p.stdout) for p in results if p.returncode == 0])
        for proc in results:
            if proc.returncode:
                self.assertIn(json.loads(proc.stdout)['refused'], ('busy', 'conflict'))
            else:
                self.assertEqual(json.loads(proc.stdout), single)
        self.assertEqual(json.loads(self.cli(*prefix, single['operation'], 'Only once')), single)

    def test_lost_temporary_reply_and_repair_keep_exact_job_outside_saved_layout(self):
        original = self.cli('open', '--operation', OP, '--', '/bin/cat')
        original_status = self.status(original)
        snapshot = json.loads(self.cli('events'))
        saved = json.loads(self.cli('saved'))
        stop(self.node)
        held = self.state.rename(self.root / 'held')
        self.restart()
        self.blocked('damaged', original)
        owner = original_status['target']['instance']
        # Lose the result after the coordinator answered, before the client
        # receives a single byte. No durable reminder or automatic retry.
        request = dict(instance=owner, operation=OP, fault='damaged', name='private-repair-Ω')
        with socket.socket(socket.AF_UNIX) as stream:
            stream.settimeout(5)
            stream.connect(str(self.root / 'gentrix/gentrix-node.sock'))

            def send(record):
                payload = json.dumps(record).encode()
                stream.sendall(len(payload).to_bytes(4, 'big') + payload)

            send(dict(min=1, max=1, platform='linux', role='client', required=['storage.temporary'],
                      optional=[], limits=dict(control=65536, input=1024, outstanding=1)))
            with stream.makefile('rb') as reader:
                self.assertIn('welcome', json.loads(reader.read(int.from_bytes(reader.read(4), 'big'))))
                send(dict(callId='1', action=dict(temporary_open=request)))
                self.assertTrue(stream.recv(1, socket.MSG_PEEK))
        session, = json.loads(self.cli('temporary'))['sessions']
        self.assertEqual((session['name'], session['operation']), (request['name'], OP))
        self.assertNotEqual(session['target'], original_status['target'])
        pane = session['target']['pane']
        address = 'temporary:' + pane
        self.cli('address', pane, failure='Missing')
        self.cli('capture', 'temporary:' + original, failure='Missing')
        self.cli('send', address, data=b'echo $$ continuing')
        self.cli('wait-output', address, '3', '--screen', 'continuing')
        self.restart()
        args = ('temporary-open', owner['boot'], owner['keeper'], 'damaged', OP, request['name'])
        self.assertEqual(json.loads(self.cli(*args)), session)
        self.assertFalse(self.state.exists())
        self.assertNotIn('allocation', json.loads(self.cli('desk', '--remember')))
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.assertEqual(self.status(original), original_status)
        stop(self.node)
        held.rename(self.state)
        self.restart()
        current = json.loads(self.cli('temporary'))
        self.assertIsNone(current['fault'])
        self.assertEqual(current['sessions'], [session])
        self.cli(*args, failure='Stale')
        self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], original_status['target'])
        self.assertEqual(json.loads(self.cli('saved')), saved)
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])
        watcher, _ = self.attach(address, '--read-only')
        until(watcher, b'continuing')
        self.cli('resize', address, '91', '28')
        self.cli('send', address, data=b'-once >> proof; stty size; exit 21\n')
        final = json.loads(self.cli('wait', address, '3'))
        self.assertEqual((final['exit'], final['eof']), (21, True))
        self.assertIn('28 91', self.cli('capture', address))
        self.assertEqual((self.root / 'proof').read_text(), f"{final['pid']} continuing-once\n")
        self.assertEqual(json.loads(self.cli('events')), snapshot)
        self.cli('open', '--', '/bin/cat')
        for file in self.state.rglob('*'):
            if file.is_file():
                contents = file.read_bytes()
                for secret in (request['name'], pane, session['target']['run']):
                    self.assertNotIn(secret.encode(), contents, str(file))
        self.restart(cold=True)
        self.assertEqual(json.loads(self.cli('temporary'))['sessions'], [])
        self.cli(*args, failure='Stale')
        self.cli('capture', address, failure='Missing')
        self.assertEqual(json.loads(self.cli('desk'))['layout']['tabs'], [])

    def test_journal_exhaustion_keeps_parked_jobs_and_receipts_reachable(self):
        from events import Events
        from layout import Layout
        first = self.cli('open', '--operation', OP, '--', '/bin/sh', '-i')
        other = self.cli('open', '--', '/bin/cat')
        original = self.status(first)
        self.cli('send', first, data=b'echo $$ pre')
        tab, end = json.loads(self.cli('tabs'))['layout']['tabs']
        for item in (tab, end):
            self.cli('park', item['id'], '1', 'unlimited')
        tab, end = json.loads(self.cli('parked'))['layout']['tabs']
        hold = tab['hold']['operation']
        for _ in range(2):
            self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        left, right = layout['tabs'][-2:]
        owner = layout['instance']
        group = 'b' * 32
        park = ('park-tabs', owner['boot'], owner['keeper'], layout['space'], layout['revision'],
                'unlimited', '--operation', group, right['id'], '1', left['id'], '1')
        receipt = self.cli(*park)
        rpc = Events.connect(self, ['journal.status', 'space.create'])
        before = rpc(journal={})['journal']
        # A legitimate rejected request still has a durable retry identity.
        # Use a single real client connection, without launching more jobs.
        for n in range(before['ordinaryRemaining']):
            conflict = dict(instance=original['target']['instance'], operation=f'{n+1:032x}', name='Home')
            self.assertEqual(rpc(create_space=conflict), {'refused': 'conflict'})
        full = json.loads(self.cli('journal'))['journal']
        self.assertEqual(full['ordinaryRemaining'], 0)
        health = json.loads(self.cli('health', '--redacted'))
        self.assertEqual(health['journal'], full)
        self.assertIsNone(health['storageFault'])
        self.assertTrue(health['emergencyStop'])
        self.assertGreater(full['recoverRemaining'], full['endRemaining'])
        self.assertEqual(rpc(create_space=conflict), {'refused': 'conflict'})
        self.cli('open', '--', '/usr/bin/touch', 'unwanted', failure='Exhausted')
        self.assertFalse((self.root / 'unwanted').exists())
        token = json.loads(self.cli('project-review', self.root))['review']
        self.cli('project-add', self.root, token, failure='Exhausted')
        self.cli('recover', tab['id'], '1', hold, failure='Stale')
        self.cli('recover', tab['id'], '2', OP, failure='Conflict')
        emergency_tab = json.loads(self.cli('tabs'))['layout']['tabs'][-1]
        job = emergency_tab['root']['pane']
        fd, proc, _ = Layout.review(self, emergency_tab, job, command='emergency-stop')
        os.write(fd, f'emergency {job}\n'.encode())
        emergency = json.loads(proc.communicate(timeout=4)[0])['emergency']
        self.assertFalse(emergency['durable'])
        self.assertEqual(emergency['scope']['hold'], group)
        self.assertEqual(json.loads(self.cli('wait', job, '3'))['exit'], -15)
        self.assertEqual(json.loads(self.cli('journal'))['journal'], full)
        self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], original['target'])
        self.assertEqual(self.cli('open', '--operation', OP, '--', '/bin/sh', '-i'), first)
        self.cli('open', '--operation', OP, '--', '/bin/cat', failure='Conflict')
        fd, proc, _ = Layout.review(self, end, end['hold']['operation'])
        os.write(fd, f"end {end['id']}\n".encode())
        self.assertEqual(proc.wait(timeout=4), 0)
        self.cli('wait', other, '3')
        recover = ('recover', tab['id'], '2', '--operation', 'a' * 32, hold)
        result = self.cli(*recover)
        _, denied, _ = Layout.review(self, dict(tab, revision='3'), first, b'Journal exhausted', 'stop')
        self.assertNotEqual(denied.wait(timeout=3), 0)
        self.restart()
        self.assertEqual(self.cli(*recover), result)
        self.assertEqual(json.loads(self.cli('inspect', 'a' * 32)), json.loads(result))
        self.assertEqual(json.loads(self.cli('journal'))['journal']['recoverRemaining'],
                         full['recoverRemaining'] - 2)

        # The first recovery commits in the keeper, but the old checkpoint
        # still lists both holds. Only its own slot is fenced after restart.
        stop(self.node)
        self.restricted_node(b'rename')
        left_recover = ('recover', left['id'], '2', '--operation', 'c' * 32, group)
        self.cli(*left_recover, failure='Unknown')
        self.restart()
        self.cli('recover', left['id'], '2', group, failure='Busy')
        right_recover = ('recover', right['id'], '2', '--operation', 'd' * 32, group)
        right_result = self.cli(*right_recover)
        left_result = self.cli('inspect', 'c' * 32)
        self.restart()
        self.assertEqual(self.cli('inspect', group), receipt)
        self.assertEqual(self.cli(*park), receipt)
        self.assertEqual(self.cli(*left_recover), left_result)
        self.assertEqual(self.cli(*right_recover), right_result)
        self.assertEqual(json.loads(self.cli('journal'))['journal']['recoverRemaining'],
                         full['recoverRemaining'] - 4)
        self.cli('park-review', tab['id'], '3', failure='Journal exhausted')
        self.cli('park', tab['id'], '3', failure='Exhausted')
        self.cli('send', first, data=b'served > record; exit 17\n')
        self.assertEqual(json.loads(self.cli('wait', first, '3'))['exit'], 17)
        self.assertEqual((self.root / 'record').read_text(), f"{original['pid']} preserved\n")

    def test_missing_live_state_does_not_seed_a_second_catalog(self):
        pane = self.cli('open', '--operation', OP, '--', '/bin/sh', '-i')
        original = self.status(pane)
        self.cli('send', pane, data=b'echo $$ par')
        stop(self.node)
        backup = self.state.rename(self.root / 'held')
        self.restart()
        self.blocked('damaged', pane)
        self.assertFalse(self.state.exists())
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.cli('park', tab['id'], tab['revision'], failure='StorageBlocked')
        observer, _ = self.attach(pane, '--read-only')
        until(observer, b'echo $$ par')
        self.cli('resize', pane, '109', '29')
        self.cli('send', pane, data=b'tial >> record; stty size\n')
        until(observer, b'29 109')
        self.assertEqual((self.root / 'record').read_text(), f"{original['pid']} partial\n")
        backup.rename(self.state)
        self.assertEqual(json.loads(self.cli('storage'))['storage']['fault'], 'damaged')
        self.restart()
        self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], original['target'])
        self.assertEqual(self.status(pane)['pid'], original['pid'])
        self.cli('open', '--', '/bin/true')

    def test_exclusive_writer_and_unsafe_permissions(self):
        pane = self.cli('open', '--', '/bin/cat')
        stop(self.node)
        fd = os.open(self.catalog, os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.restart()
            self.blocked('locked', pane)
            self.assertEqual(json.loads(self.cli('storage', '--explain'))['storage'], dict(fault='locked', stage='open'))
            owner = self.status(pane)['target']['instance']
            shell = json.loads(self.cli('temporary-open', owner['boot'], owner['keeper'], 'locked', OP, 'Locked'))
            self.assertEqual(json.loads(self.cli('list'))[0]['target']['pane'], pane)
        finally:
            os.close(fd)
        self.restart()
        self.assertEqual(json.loads(self.cli('temporary'))['sessions'], [shell])
        self.layouts.chmod(0o750)
        self.cli('open', '--', '/bin/true', failure='StorageBlocked')
        self.blocked('access', pane)
        self.assertEqual(self.layouts.stat().st_mode & 0o777, 0o750)
        self.cli('send', pane, data=b'still-live\n')
        watcher, _ = self.attach(pane, '--read-only')
        until(watcher, b'still-live\r\nstill-live')

    def test_replaced_directory_while_node_is_live(self):
        pane = self.cli('open', '--', '/bin/cat')
        self.layouts.rename(self.root / 'displaced')
        self.layouts.mkdir(mode=0o700)
        self.cli('footprint', failure='Unknown')
        self.cli('footprint', '--capacity', failure='Unknown')
        self.cli('open', '--', '/bin/true', failure='StorageBlocked')
        self.blocked('damaged', pane)
        self.cli('footprint', failure='StorageBlocked')
        self.cli('footprint', '--capacity', failure='Unknown')
        self.assertFalse(list(self.layouts.iterdir()))

    def test_rolled_back_catalog_and_checkpoints_with_live_witness(self):
        first = self.cli('open', '--operation', OP, '--', '/bin/cat')
        stop(self.node)
        older = shutil.copytree(self.state, self.root / 'older')
        self.restart()
        second = self.cli('open', '--', '/bin/cat')
        stop(self.node)
        self.state.rename(self.root / 'newer')
        older.rename(self.state)
        self.restart()
        self.blocked('damaged', first, second)
        # Without the independent witness the earlier generation is evidence
        # only. Neither launch is replayed, nor is the old receipt a live job.
        self.restart(cold=True)
        desk = json.loads(self.cli('desk'))
        self.assertEqual(desk['layout']['tabs'], [])
        old, = desk['interrupted']['layout']['tabs']
        self.assertEqual(old['root']['pane'], first)
        self.cli('inspect', OP, failure='Stale')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_cold_exits_follow_moved_tasks_without_replay_or_inventing_output_drain(self):
        from events import Events
        space = self.cli('space-new', 'Destination')
        args = ('open', '--operation', OP, '--', '/bin/sh', '-c', 'echo once >> launches; exit 0')
        done = self.cli(*args)
        self.cli('wait', done, '3')
        loc = json.loads(self.cli('address', done))
        review = json.loads(self.cli('move-review', loc['tab'], '1', space))
        self.cli('move', loc['tab'], '1', loc['space'], space, review['layout'])
        self.cli('recovery-focus', 'save', 'none', 'task:' + loc['task'], '--target', json.dumps(loc['target']))
        os.mkfifo(self.root / 'release')
        fd = os.open(self.root / 'release', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        held = self.cli('open', '--', '/usr/bin/python3', '-c', '''
import os, select, signal
signal.signal(signal.SIGHUP, signal.SIG_IGN)
with open('release') as f:
    if os.fork(): os._exit(21)
    select.select([f], [], [], 30)
''')
        pending = json.loads(self.cli('wait', held, '3', '--exit'))
        self.assertEqual((pending['exit'], pending['eof']), (21, False))
        live = self.cli('open', '--', '/bin/cat')
        tracked = [json.loads(self.cli('address', pane)) for pane in (done, held, live)]
        original = json.loads(self.cli('saved'))['checkpoint']
        self.assertNotIn('observedExits', original)
        self.restart()
        self.assertEqual(self.cli(*args), done)
        self.assertEqual(json.loads(self.cli('inspect', OP)), {'opened': loc['target']})
        before = self.cli('journal')
        self.restart(cold=True)
        os.write(fd, b'done')
        desk = json.loads(self.cli('desk', '--remember'))
        self.assertEqual(desk['recoveryFocus']['state'], 'exited')
        self.assertEqual(desk['interrupted']['layout']['tabs'][0]['space'], space)
        facts = [dict(target=loc['target'], code=0, drained=True), dict(target=pending['target'], code=21, drained=False)]
        self.assertEqual(desk['interrupted'], dict(original, observedExits=facts))
        owner = desk['layout']['instance']
        previous = Events.connect(self, ['layout.saved', 'layout.interrupted', 'task.resolve'])
        self.assertEqual(previous(saved={}), {'refused':'unsupported'})
        for i, address in enumerate(tracked):
            key = ('task:' + address['task'], original['serial'], '--target', json.dumps(address['target']),
                   '--instance', owner['boot'], owner['keeper'])
            data = json.loads(self.cli('recovery-evidence', *key))['evidence']
            if i < 2:
                self.assertEqual(data['observedExit'], facts[i])
                self.assertEqual(previous(interrupted=data['key']), {'refused':'unsupported'})
                self.cli('recovery-review', *key, failure='Stale')
                self.cli('recovery-shell', *key[:2], '2'*32, '3'*64, *key[2:], failure='Stale')
            else:
                self.assertNotIn('observedExit', data)
                self.assertIn('review', json.loads(self.cli('recovery-review', *key)))
        self.assertEqual(self.cli('list'), '[]')
        self.assertEqual((self.root / 'launches').read_text(), 'once\n')
        self.assertEqual(self.cli('journal'), before)

    def stale_selection(self, location, checkpoint, effect, state):
        from events import Events
        target, task = location['target'], 'task:' + location['task']
        desk = json.loads(self.cli('desk', '--remember'))
        self.assertEqual(desk['layout']['tabs'], [])
        self.assertEqual(desk['recoveryFocus'], dict(task=location['task'], target=target, state=state))
        decision = dict(operation=OP, effect=effect, target=target)
        self.assertEqual(desk['interrupted'], dict(checkpoint, later=[decision]))
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint'], desk['interrupted'])
        owner = desk['layout']['instance']
        route = (task, checkpoint['serial'])
        guard = ('--target', json.dumps(target), '--instance', owner['boot'], owner['keeper'])
        facts = json.loads(self.cli('recovery-evidence', *route, *guard))['evidence']
        self.assertEqual(facts['later'], decision)
        self.assertEqual(facts['key']['target'], target)
        self.cli('recovery-review', *route, *guard, failure='Stale')
        self.cli('recovery-shell', *route, '2' * 32, '3' * 64, *guard, failure='Stale')
        previous = Events.connect(self, ['layout.saved', 'layout.interrupted', 'task.resolve'])
        self.assertEqual(previous(saved={}), {'refused':'unsupported'})
        self.assertEqual(previous(interrupted=facts['key']), {'refused':'unsupported'})
        self.assertEqual(json.loads(self.cli('list')), [])
        return facts['placement']

    def cold_decision(self, action, lose_receipt=False):
        from layout import Layout
        removing = action == 'close-pane'
        if removing:
            pane = self.cli('open', '--', '/bin/sh', '-c', 'exit 19')
            self.cli('wait', pane, '3')
            peer = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        else:
            # A signal receipt alone must not create exit evidence.
            pane = self.cli('open', '--', '/usr/bin/python3', '-c', '''
import signal
signal.signal(signal.SIGTERM, lambda *_: print('handled', flush=True))
print('ready', flush=True)
while True: signal.pause()
''')
            self.cli('wait-output', pane, '3', '--screen', 'ready')
            peer = self.cli('open', '--', '/bin/cat')
        location = json.loads(self.cli('address', pane))
        neighbor = json.loads(self.cli('address', peer))
        self.cli('recovery-focus', 'save', 'none', 'task:' + location['task'], '--target', json.dumps(location['target']))
        if action == 'end':
            self.cli('park', location['tab'], '1', 'unlimited')
        checkpoint = json.loads(self.cli('saved'))['checkpoint']
        tab = checkpoint['layout']['tabs'][0]
        if lose_receipt:
            stop(self.node)
            self.restricted_node(b'rename')
        scope = tab['hold']['operation'] if action == 'end' else pane
        fd, request, _ = Layout.review(self, tab, scope, command=action, options=['--operation', OP])
        confirm = 'end ' + tab['id'] if action == 'end' else ('close ' if removing else 'stop ') + pane
        os.write(fd, (confirm + '\n').encode())
        raw = request.communicate(timeout=5)[0]
        if not removing:
            self.cli('wait-output', pane, '3', '--screen', 'handled')
            self.assertIsNone(self.status(pane)['exit'])
        if lose_receipt:
            self.assertNotEqual(request.returncode, 0)
            self.assertEqual(json.loads(self.cli('storage'))['storage']['fault'], 'full')
            self.assertEqual(json.loads(self.cli('tabs'))['layout']['tabs'][0]['end'], OP)
        else:
            self.assertEqual(request.returncode, 0)
            receipt = json.loads(raw)
            self.restart()
            self.assertEqual(json.loads(self.cli('inspect', OP)), receipt)
            head = json.loads(self.cli('saved'))['checkpoint']
            self.assertNotIn('later', head)
            stop(self.node)
            (self.layouts / ("v1-" + head['serial'] + ".seal")).write_bytes(b'torn')
        # A rejected seal rename also leaves a newer, incomplete generation.
        checkpoint['fallback'] = True
        if removing:
            checkpoint['observedExits'] = [dict(target=location['target'], code=19, drained=True)]
        self.restart(cold=True)
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        guard = ('--target', json.dumps(neighbor['target']), '--instance', owner['boot'], owner['keeper'])
        review = json.loads(self.cli('recovery-review', 'task:' + neighbor['task'], checkpoint['serial'], *guard))
        self.assertEqual(review['target'], neighbor['target'])
        self.assertIn('review', review)
        return location, checkpoint

    def test_confirmed_single_end_does_not_revive_a_parked_predecessor(self):
        location, checkpoint = self.cold_decision('end')
        self.assertEqual(self.stale_selection(location, checkpoint, 'ended', 'ended'),
                         dict(parked=checkpoint['layout']['tabs'][0]['hold']['operation']))

    def test_removed_split_has_a_later_drained_exit_without_closing_its_neighbor(self):
        location, checkpoint = self.cold_decision('close-pane')
        self.assertEqual(self.stale_selection(location, checkpoint, dict(removed=dict(exit=19)), 'removed'), 'open')

    def test_single_stop_is_not_an_end_or_an_exit_after_checkpoint_loss(self):
        location, checkpoint = self.cold_decision('stop')
        self.assertEqual(self.stale_selection(location, checkpoint, dict(signal='requested'), 'unresolved'), 'open')

    def test_lost_end_acknowledgement_remains_unresolved_without_the_keeper(self):
        location, checkpoint = self.cold_decision('end', lose_receipt=True)
        self.stale_selection(location, checkpoint, 'unresolved', 'unresolved')
        self.assertEqual(json.loads(self.cli('pending'))['pending'],
                         [dict(operation=OP, instance=location['target']['instance'], sameKeeper=False)])
        self.cli('inspect', OP, failure='Stale')

    def test_earlier_layouts_are_bounded_by_keeper_not_by_live_edits(self):
        from events import Events
        saved = []
        for n in range(10):
            self.cli('space-new', 'Same name')
            self.cli('open', '--purpose', 'private-label', '--', '/bin/cat')
            for i in range(3):
                self.cli('space-new', 'Other ' + str(i))
            self.restart(cold=True)
            saved.insert(0, json.loads(self.cli('saved'))['checkpoint'])
        current = self.cli('open', '--', '/bin/cat')
        self.restart()
        live = json.loads(self.cli('tabs'))
        owner = live['layout']['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        entries = live['earlierLayouts']['entries']
        self.assertEqual([e['serial'] for e in entries], [s['serial'] for s in saved[:8]])
        self.assertNotIn('private-label', str(live))
        self.assertNotIn('Same name', str(live))
        self.assertNotIn('earlierLayouts', json.loads(self.cli('parked')))
        self.assertFalse(live['earlierLayouts']['fallback'])
        self.assertNotIn('interrupted', live)
        self.assertEqual(Events.connect(self, ['layout.earlier'])(earlier_layouts={}), {'refused':'denied'})
        def ref(cut):
            return 'task:' + cut['layout']['tasks'][0]['task']
        self.assertEqual(Events.connect(self, ['layout.find_task'])(find_recovery=ref(saved[0])[5:]), {'refused':'denied'})
        lookup = {'pane': saved[0]['layout']['tabs'][0]['root']['pane']}
        self.assertEqual(Events.connect(self, ['layout.find_target'])(find_recovery_target=lookup), {'refused':'denied'})
        with self.assertRaises(EOFError):
            Events.connect(self, ['layout.find_task'])(find_recovery_target=lookup)
        with self.assertRaises(EOFError):
            Events.connect(self, ['layout.earlier'])(find_recovery=ref(saved[0])[5:])
        with self.assertRaises(EOFError):
            Events.connect(self, ['layout.saved', 'layout.interrupted'])(earlier_layouts={})
        def identity(cut):
            previous = cut['layout']['instance']
            return previous['boot'], previous['keeper']
        before = self.cli('saved'), self.cli('journal'), self.status(current)
        for cut in saved[:8]:
            result = json.loads(self.cli('recovery-history', cut['serial'], *identity(cut), *guard))
            self.assertEqual(result['checkpoint'], cut)
            self.assertTrue(result['readOnly'])
            self.assertEqual(result['instance'], owner)
            found = json.loads(self.cli('recovery-find', ref(cut), *guard))
            self.assertEqual(found['match'], dict(task=ref(cut)[5:], target=cut['layout']['tabs'][0]['root'], serial=cut['serial']))
            self.assertEqual(found['checkpoint'], cut)
            self.assertTrue(found['readOnly'] and found['earlier'] and not found['historyFallback'])
        for field in ['pane', 'run']:
            earliest = saved[7]['layout']['tabs'][0]['root']
            self.assertEqual(json.loads(self.cli('recovery-find', field + ':' + earliest[field], *guard)), found)
            self.cli('recovery-find', field + ':' + saved[8]['layout']['tabs'][0]['root'][field], *guard, failure='Missing')
            self.cli('recovery-find', field + ':' + self.status(current)['target'][field], *guard, failure='Stale')
            self.cli('recovery-find', field + ':' + earliest[field][:12], *guard, failure='invalid')
        self.cli('recovery-find', 'run:' + earliest['pane'], *guard, failure='Missing')
        self.cli('recovery-find', ref(saved[8]), *guard, failure='Missing')
        self.cli('recovery-find', 'task:' + json.loads(self.cli('address', current))['task'], *guard, failure='Stale')
        self.cli('recovery-find', ref(saved[0]), '--instance', *identity(saved[0]), failure='Stale')
        self.cli('recovery-find', 'label:private-label', *guard, failure='resolve the label')
        self.cli('recovery-history', saved[8]['serial'], *identity(saved[8]), *guard, failure='Stale')
        self.cli('recovery-history', saved[1]['serial'], *identity(saved[0]), *guard, failure='Stale')
        self.cli('recovery-history', saved[0]['serial'], *identity(saved[0]), '--instance', *identity(saved[0]), failure='Stale')
        self.assertEqual((self.cli('saved'), self.cli('journal'), self.status(current)), before)
        # Tear only the history store; the live checkpoint stays authoritative.
        stop(self.node)
        store = self.catalog / 'recovery'
        seals = sorted(store.glob('*.seal'), key=lambda p: int(p.stem.split('-')[1]))
        self.assertEqual(len(seals), 2)
        seals[-1].write_bytes(b'torn')
        self.node = self.service('gentrix-node')
        older = json.loads(self.cli('tabs'))['earlierLayouts']
        self.assertTrue(older['fallback'])
        self.assertEqual(older['entries'][0]['instance'], saved[1]['layout']['instance'])
        self.cli('recovery-find', ref(saved[0]), *guard, failure='Missing')
        self.assertTrue(json.loads(self.cli('recovery-find', ref(saved[1]), *guard))['historyFallback'])
        self.cli('recovery-history', saved[0]['serial'], *identity(saved[0]), *guard, failure='Stale')
        self.assertEqual(self.cli('saved'), before[0])
        stop(self.node)
        seals[0].write_bytes(b'torn')
        self.node = self.service('gentrix-node')
        self.blocked('damaged', current)
        self.cli('recovery-history', saved[1]['serial'], *identity(saved[1]), *guard, failure='StorageBlocked')
        self.cli('recovery-find', ref(saved[1]), *guard, failure='StorageBlocked')
        self.cli('recovery-find', 'pane:' + earliest['pane'], *guard, failure='StorageBlocked')
        self.assertTrue(all(p.read_bytes() == b'torn' for p in seals))

    def test_earlier_publication_is_idempotent_across_a_torn_live_cutover(self):
        original = self.cli('open', '--operation', OP, '--', '/bin/cat')
        location = json.loads(self.cli('address', original))
        self.cli('recovery-focus', 'save', 'none', 'task:' + location['task'], '--target', json.dumps(location['target']))
        self.restart(cold=True)
        prior = json.loads(self.cli('saved'))['checkpoint']
        self.cli('space-new', 'First replacement')
        stop(self.node)
        (self.layouts / 'v1-2.seal').write_bytes(b'torn')
        self.restart(cold=True)
        desk = json.loads(self.cli('desk'))
        self.assertEqual(desk['interrupted'], dict(prior, fallback=True))
        self.assertNotIn('earlierLayouts', desk)
        owner = desk['layout']['instance']
        found = json.loads(self.cli('recovery-find', 'task:' + location['task'], '--instance', owner['boot'], owner['keeper']))
        self.assertFalse(found['earlier'])
        self.assertEqual(found['match']['target'], location['target'])
        self.assertEqual(found['checkpoint'], desk['interrupted'])
        for field in ['pane', 'run']:
            result = self.cli('recovery-find', field + ':' + location['target'][field], '--instance', owner['boot'], owner['keeper'])
            self.assertEqual(json.loads(result), found)
        self.cli('space-new', 'Second replacement')
        self.restart()
        live = json.loads(self.cli('desk'))
        entry, = live['earlierLayouts']['entries']
        self.assertEqual(entry['serial'], prior['serial'])
        self.assertTrue(entry['fallback'])
        owner, old = live['layout']['instance'], entry['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        record = json.loads(self.cli('recovery-history', entry['serial'], old['boot'], old['keeper'], '--remember', *guard))
        self.assertEqual(record['checkpoint'], desk['interrupted'])
        self.assertEqual(record['recoveryFocus']['target'], location['target'])
        route = ('task:' + location['task'], entry['serial'])
        guard = ('--target', json.dumps(location['target']), *guard)
        facts = json.loads(self.cli('recovery-evidence', *route, '--earlier', *guard))['evidence']
        self.assertEqual(facts['launchOperation'], OP)
        self.assertTrue(facts['fallback'])
        self.cli('recovery-evidence', *route, *guard, failure='Stale')
        self.cli('recovery-review', *route, *guard, failure='Stale')
        self.assertEqual(self.cli('list'), '[]')

    def test_torn_generation_then_no_good_generation(self):
        first = self.cli('open', '--', '/bin/cat')
        self.cli('open', '--', '/bin/cat')
        stop(self.node)
        (self.layouts / 'v1-2.seal').write_bytes(b'torn')
        self.restart(cold=True)
        prior = json.loads(self.cli('desk'))['interrupted']
        self.assertTrue(prior['fallback'])
        report = json.loads(self.cli('health', '--redacted'))
        self.assertTrue(report['fallback'])
        self.assertEqual(report['checkpoint'], 'interrupted')
        tab, = prior['layout']['tabs']
        self.assertEqual(tab['root']['pane'], first)
        stop(self.node)
        (self.layouts / 'v1-1.seal').write_bytes(b'torn')
        self.restart()
        health = json.loads(self.cli('health'))
        self.assertEqual(health['diagnostics']['storageFault'], 'damaged')
        self.assertEqual(health['diagnostics']['checkpoint'], 'unavailable')
        for key in ('saved', 'journal', 'fallback', 'pending'):
            self.assertIsNone(health['diagnostics'][key])
        self.blocked('damaged')
        self.assertEqual((self.layouts / 'v1-2.seal').read_bytes(), b'torn')

    def test_missing_or_newer_half_on_cold_start(self):
        self.cli('open', '--', '/bin/cat')
        stop(self.node)
        backup = self.catalog.rename(self.root / 'catalog')
        self.restart(cold=True)
        self.blocked('damaged')
        self.assertFalse(self.catalog.exists())
        stop(self.node)
        backup.rename(self.catalog)
        (self.catalog / 'format').write_text('gentrix-catalog-v99\n')
        self.restart()
        self.blocked('damaged')
        self.assertEqual((self.catalog / 'format').read_text(), 'gentrix-catalog-v99\n')

    def test_slow_catalog_open_reports_the_deadline_and_never_rearms_on_late_completion(self):
        pane = self.cli('open', '--operation', OP, '--', '/bin/cat')
        original = self.status(pane)
        saved = self.cli('saved')
        stop(self.node)
        # Hold the marker's actual blocking open. The lease applies to this
        # private inode only; failure to obtain it is not a deadline result.
        prior = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGIO})
        try:
            with (self.catalog / 'format').open('r+b') as marker:
                fcntl.fcntl(marker, fcntl.F_SETLEASE, fcntl.F_WRLCK)
                self.node = self.service('gentrix-node')
                self.assertIsNotNone(signal.sigtimedwait({signal.SIGIO}, 1))
                self.blocked('unavailable', pane)
                diagnostic = json.loads(self.cli('health', '--redacted'))
                self.assertEqual(diagnostic['storageStage'], 'startup_deadline')
                self.assertEqual(diagnostic['checkpoint'], 'unavailable')
                self.assertNotIn(str(self.root), json.dumps(diagnostic))
                self.assertEqual(json.loads(self.cli('desk'))['storageStage'], 'startup_deadline')
                self.cli('send', pane, data=b'live-through-deadline\n')
                self.cli('wait-output', pane, '3', '--screen', 'live-through-deadline')
                fcntl.fcntl(marker, fcntl.F_SETLEASE, fcntl.F_UNLCK)
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, prior)
        # Reacquiring the catalog lock proves late admission has unwound.
        fd = os.open(self.catalog, os.O_DIRECTORY)
        try:
            deadline = time.monotonic() + 3
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(.01)
            self.assertEqual(json.loads(self.cli('storage', '--explain'))['storage'],
                             dict(fault='unavailable', stage='startup_deadline'))
            self.cli('open', '--', '/bin/true', failure='StorageBlocked')
        finally:
            os.close(fd)
        self.restart()
        self.assertEqual(json.loads(self.cli('storage', '--explain')), {'storage': {'fault': None}})
        self.assertEqual(self.cli('saved'), saved)
        self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], original['target'])
        self.assertEqual(self.status(pane)['pid'], original['pid'])

    def test_missing_or_invalid_runtime_cannot_turn_first_start_into_partial_state(self):
        stop(self.node)
        self.state.rename(self.root / 'held')
        # Use a real installed layout, never modify the kit used by other nodes.
        temporary = tempfile.TemporaryDirectory(dir=self.bin.parent)
        self.addCleanup(temporary.cleanup)
        install = Path(temporary.name)
        node = install / 'bin/gentrix-node'
        kit = install / 'native/defra/libdefra_ffi.so'
        node.parent.mkdir(parents=True)
        kit.parent.mkdir(parents=True)
        for name in ('gentrix', 'gentrix-node', 'gentrix-keeper'):
            (node.parent / name).hardlink_to(self.bin / name)
        source = self.bin.parent / 'native/defra/libdefra_ffi.so'
        for kind in ('missing', 'wrong digest', 'short', 'oversized', 'pipe'):
            with self.subTest(kind=kind):
                if kind == 'wrong digest':
                    shutil.copy2(source, kit)
                    with kit.open('r+b') as file:
                        file.write(b'broken')
                elif kind == 'pipe':
                    os.mkfifo(kit)
                if kind in ('short', 'oversized'):
                    with kit.open('xb') as file:
                        file.truncate(source.stat().st_size - 1 if kind == 'short' else 1 << 40)
                    # A sparse unrelated file must not consume the startup
                    # budget or leave a reader running after rescue begins.
                    libc = c.CDLL(None, use_errno=True)
                    watch = libc.inotify_init1(os.O_CLOEXEC)
                    self.assertGreaterEqual(watch, 0)
                    try:
                        self.assertGreaterEqual(libc.inotify_add_watch(watch, os.fsencode(kit), 1), 0)  # IN_ACCESS
                        self.node = self.service(node)
                        self.assertFalse(select.select([watch], [], [], 0)[0])
                    finally:
                        os.close(watch)
                else:
                    self.node = self.service(node)
                self.blocked('unavailable')
                self.assertEqual(json.loads(self.cli('storage', '--explain'))['storage'],
                                 dict(fault='unavailable', stage='runtime'))
                self.assertEqual(json.loads(self.cli('health', '--redacted'))['storageStage'], 'runtime')
                self.assertFalse(self.state.exists())
                stop(self.node)
                kit.unlink(missing_ok=True)
        shutil.copy2(source, kit)
        self.node = self.service(node)
        self.assertEqual(json.loads(self.cli('saved'))['evidence'], 'absent')
        pane = self.cli('open', '--operation', OP, '--', '/bin/cat')
        before = self.status(pane)
        checkpoint = self.cli('saved')
        stop(self.node)
        kit.unlink()
        self.node = self.service(node)
        self.blocked('unavailable', pane)
        self.cli('send', pane, data=b'kept\n')
        observer, _ = self.attach(pane, '--read-only')
        until(observer, b'kept\r\nkept')
        shutil.copy2(source, kit)
        self.assertEqual(json.loads(self.cli('storage'))['storage']['fault'], 'unavailable')
        stop(self.node)
        self.node = self.service(node)
        self.assertEqual(self.cli('saved'), checkpoint)
        self.assertEqual(self.status(pane)['pid'], before['pid'])
        self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], before['target'])

    def test_empty_halves_without_a_format_are_not_a_first_launch(self):
        stop(self.node)
        self.state.rename(self.root / 'held')
        self.state.mkdir(mode=0o700)
        for part in (self.layouts, self.catalog):
            part.mkdir(mode=0o700)
            self.restart()
            self.blocked('damaged')
            self.assertEqual(list(part.iterdir()), [])
            self.assertFalse((self.catalog / 'format').exists())
            stop(self.node)

    def test_no_space_on_first_open(self):
        stop(self.node)
        self.state.rename(self.root / 'held')
        self.restricted_node(b'mkdir', b'mkdirat')
        self.blocked('full')
        self.cli('footprint', '--capacity', failure='StorageBlocked')
        self.assertFalse(self.state.exists())
        owner = json.loads(self.cli('temporary'))['instance']
        session = json.loads(self.cli('temporary-open', owner['boot'], owner['keeper'], 'full', OP, 'First'))
        self.assertFalse(self.state.exists())
        stop(self.node)
        (self.root / 'held').rename(self.state)
        self.restart()
        desk = json.loads(self.cli('desk', '--remember'))
        self.assertIsNone(desk['storageFault'])
        self.assertNotIn('allocation', desk)
        self.assertEqual(desk['layout']['tabs'], [])
        self.assertEqual(json.loads(self.cli('temporary'))['sessions'], [session])
        self.assertEqual(json.loads(self.cli('saved'))['evidence'], 'absent')
        self.cli('open', '--', '/bin/cat')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def test_inspect_repairs_one_unpublished_park_set_without_replaying_it(self):
        for _ in range(2):
            self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        first, second = layout['tabs']
        owner = layout['instance']
        park = ('park-tabs', owner['boot'], owner['keeper'], layout['space'], layout['revision'],
                '600', '--operation', OP)
        pairs = (second['id'], '1', first['id'], '1')
        stop(self.node)
        self.restricted_node(b'rename')
        self.cli(*park, *pairs, failure='Unknown')
        after = json.loads(self.cli('tabs'))['layout']
        hold = after['tabs'][0]['hold']
        self.assertEqual(hold['operation'], OP)
        self.assertEqual(after, dict(layout, revision='4', tabs=[
            dict(t, revision='2', hold=hold) for t in layout['tabs']]))
        self.restart()
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], layout)
        self.assertEqual(json.loads(self.cli('pending'))['pending'],
                         [dict(operation=OP, instance=owner, sameKeeper=True)])
        result = self.cli('inspect', OP)
        self.assertEqual(json.loads(result), dict(parked_tabs=dict(
            instance=owner, source=layout['space'], layout='4', hold=hold,
            tabs=[dict(tab=t['id'], revision='2') for t in (second, first)])))
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], after)
        self.restart()
        self.assertEqual(self.cli('inspect', OP), result)
        self.assertEqual(self.cli(*park, *pairs), result)
        self.cli(*park, *pairs[2:], *pairs[:2], failure='Conflict')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], after)

    def test_unsealed_background_space_needs_original_receipt_not_a_matching_name(self):
        self.cli('open', '--', '/bin/cat')
        plan = json.loads(self.cli('space-plan'))
        owner = plan['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        stop(self.node)
        self.restricted_node(b'rename')
        sent = json.loads(self.cli('space-submit', plan['review'], *guard, data=b'Design'))
        self.assertEqual(sent['state'], 'unknown')
        self.assertIsNone(sent['space'])
        self.restart()
        active = json.loads(self.cli('tabs'))['layout']
        space, = active['spaces']
        check = ('space-drafts', 'check', sent['operation'], *guard)
        self.assertEqual(json.loads(self.cli(*check)), sent)
        self.assertEqual(json.loads(self.cli('pending'))['pending'],
                         [dict(operation=sent['operation'], instance=owner, sameKeeper=True)])
        self.cli('inspect', sent['operation'])
        self.cli('space-rename', owner['boot'], owner['keeper'], space['id'], active['revision'], data=b'Changed')
        replacement = self.cli('space-new', 'Design')
        self.assertNotEqual(space['id'], replacement)
        before = json.loads(self.cli('tabs'))['layout']
        resolved = json.loads(self.cli(*check))
        self.assertEqual(resolved, dict(sent, state='created', space=space['id'], reason=None))
        self.assertEqual(json.loads(self.cli('space-drafts'))['entries'], [resolved])
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def unsealed_space_rename(self):
        pane = self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Before')
        saved = json.loads(self.cli('saved'))['checkpoint']['layout']
        owner = saved['instance']
        command = ('space-rename', owner['boot'], owner['keeper'], space)
        stop(self.node)
        self.restricted_node(b'rename')
        self.cli(*command, saved['revision'], '--operation', OP, data=b'Not sealed', failure='Unknown')
        self.blocked('full', pane)
        live = json.loads(self.cli('tabs'))['layout']
        self.assertEqual(live, dict(saved, revision=str(int(saved['revision']) + 1),
                                    renames='1', spaces=[dict(id=space, name='Not sealed')]))
        self.cli(*command, live['revision'], data=b'No dispatch', failure='StorageBlocked')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], live)
        self.cli('send', pane, data=b'preserved')
        self.cli('wait-output', pane, '3', '--screen', 'preserved')
        self.assertEqual(self.cli('capture', pane), 'preserved')
        return command, saved, live

    def test_unsealed_rename_inspection_keeps_newer_live_name_and_never_replays(self):
        command, saved, live = self.unsealed_space_rename()
        self.restart()
        owner = live['instance']
        pending = dict(operation=OP, instance=owner, sameKeeper=True)
        receipt = ('receipt', OP, '--instance', owner['boot'], owner['keeper'])
        self.assertEqual(json.loads(self.cli(*receipt)),
                         dict(operation=OP, instance=owner, state='unpublished', outcome=None))
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [pending])
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], saved)
        cursor = json.loads(self.cli('events'))['resume']
        self.cli(*command, live['revision'], data=b'After')
        current = json.loads(self.cli('saved'))['checkpoint']
        self.assertEqual(current['layout']['spaces'], [dict(id=command[-1], name='After')])
        expected = dict(renamed_space=dict(operation=OP, instance=owner, space=command[-1], revision=live['revision']))
        self.assertEqual(json.loads(self.cli('inspect', OP)), expected)
        self.assertEqual(json.loads(self.cli(*receipt))['outcome'], expected)
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])
        self.restart()
        self.assertEqual(json.loads(self.cli(*command, saved['revision'], '--operation', OP, data=b'Not sealed')), expected)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint'], current)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], current['layout'])
        changes = [e['activity']['space_renamed'] for e in json.loads(self.cli('events', '--after', cursor))['events']
                   if 'space_renamed' in e['activity']]
        self.assertEqual([c['revision'] for c in changes], [current['layout']['revision']])

    def test_cold_rename_decision_never_substitutes_a_same_name_space(self):
        command, saved, live = self.unsealed_space_rename()
        self.restart(cold=True)
        pending = dict(operation=OP, instance=saved['instance'], sameKeeper=False)
        desk = json.loads(self.cli('desk'))
        self.assertEqual(desk['interrupted']['layout'], saved)
        replacement = self.cli('space-new', 'Before')
        self.assertNotEqual(replacement, command[-1])
        self.cli(*command, saved['revision'], '--operation', OP, data=b'Not sealed', failure='Stale')
        self.cli('inspect', OP, failure='Stale')
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [pending])
        now = json.loads(self.cli('tabs'))['layout']
        self.assertNotEqual(now['instance'], live['instance'])
        self.assertEqual(now['spaces'], [dict(id=replacement, name='Before')])
        self.assertNotIn('renames', now)
        self.assertEqual(now['tabs'], [])

    def test_inspect_repairs_receipt_only_on_the_original_keeper(self):
        first = self.cli('open', '--', '/bin/cat')
        self.assertEqual(json.loads(self.cli('pending')), {'pending': []})
        child = self.unreceipted(OP)
        target = child['target']
        pane = target['pane']
        self.cli('send', pane, data=b'echo pre')
        self.restart()
        initial = json.loads(self.cli('saved'))
        expected = {'pending': [dict(operation=OP, instance=target['instance'], sameKeeper=True)]}
        boot, keeper = target['instance']['boot'], target['instance']['keeper']
        for args in [('pending',), ('inspect', OP)]:
            self.cli(*args, '--instance', '2' * 32, keeper, failure='Stale')
            self.cli(*args, '--instance', boot, '2' * 32, failure='Stale')
            self.cli(*args, '--instance', 'bad', keeper, failure='invalid BootId')
            self.cli(*args, '--instance', boot, '0' * 32, failure='invalid KeeperId')
        reads = json.loads(self.cli('describe', '--examples', 'operation:' + OP, '--instance', boot, keeper))['examples']
        data = json.dumps(reads['operation.receipt']['request']).encode()
        wait = json.dumps(reads['program.exit']['request']).encode()
        self.assertEqual(json.loads(self.cli('observe', data=wait, failure='Unknown')), {'refused':'unknown'})
        for _ in range(2):
            self.assertEqual(json.loads(self.cli('observe', data=data)),
                             dict(operation=OP, instance=target['instance'], state='unpublished', outcome=None))
            self.assertEqual(json.loads(self.cli('pending')), expected)
        self.assertEqual(json.loads(self.cli('saved')), initial)
        self.assertEqual(json.loads(self.cli('inspect', OP)), {'opened': target})
        self.assertEqual(json.loads(self.cli('observe', data=wait)), dict(target=target, until='exit', exit=None, observed=False, eof=False))
        self.assertEqual(json.loads(self.cli('observe', data=data)),
                         dict(operation=OP, instance=target['instance'], state='published', outcome={'opened': target}))
        self.assertEqual(json.loads(self.cli('pending')), {'pending': []})
        self.restart()
        self.assertEqual(json.loads(self.cli('pending')), {'pending': []})
        self.assertEqual(json.loads(self.cli('inspect', OP)), {'opened': target})
        self.assertEqual(self.status(pane)['pid'], child['pid'])
        self.assertCountEqual([j['target']['pane'] for j in json.loads(self.cli('list'))], [first, pane])
        self.cli('send', pane, data=b'served >> proof; exit 17\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 17)
        self.assertEqual((self.root / 'proof').read_text(), 'preserved\n')
        self.assertEqual((self.root / 'launches').read_text(), f"{child['pid']}\n")

    def test_cold_unreceipted_launch_is_not_a_retry_ticket(self):
        self.cli('open', '--', '/bin/true')
        child = self.unreceipted(OP)
        self.restart(cold=True)
        expected = {'pending': [dict(operation=OP, instance=child['target']['instance'], sameKeeper=False)]}
        self.assertEqual(json.loads(self.cli('pending')), expected)
        self.assertEqual(json.loads(self.cli('desk'))['layout']['tabs'], [])
        self.cli('inspect', OP, failure='Stale')
        for owner in [child['target']['instance'], json.loads(self.cli('describe'))['instance']]:
            self.cli('receipt', OP, '--instance', owner['boot'], owner['keeper'], failure='Stale')
            self.cli('wait', '--observe', 'operation:' + OP, '0', '--instance', owner['boot'], owner['keeper'], failure='Stale')
        self.cli('open', '--operation', OP, '--', '/usr/bin/touch', 'unwanted', failure='Conflict')
        self.assertEqual(json.loads(self.cli('pending')), expected)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual((self.root / 'launches').read_text(), f"{child['pid']}\n")
        self.assertFalse((self.root / 'unwanted').exists())

    def test_pending_order_is_reservation_order_not_operation_sort(self):
        self.cli('open', '--', '/bin/cat')
        first = self.unreceipted('f' * 32)
        self.restart()
        other = self.unreceipted('1' * 32)
        self.restart()
        pending = json.loads(self.cli('pending'))['pending']
        self.assertEqual([row['operation'] for row in pending], ['f' * 32, '1' * 32])
        self.assertEqual(json.loads(self.cli('inspect', '1' * 32)), {'opened': other['target']})
        self.assertEqual(json.loads(self.cli('pending'))['pending'], pending[:1])
        self.assertEqual(json.loads(self.cli('inspect', 'f' * 32)), {'opened': first['target']})
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
