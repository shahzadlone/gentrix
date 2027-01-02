"""Private disposable workloads only. Never exhaust memory or change host policy."""
import json
import os
from pathlib import Path
import select
import signal
import subprocess as sp
import unittest

import events
import layout
from storage import interrupt_before_dispatch
from runtime import BIN, LocalDesk, OP, stop, until


def interrupted(desk, pane):
    origin = json.loads(desk.cli('address', pane))
    serial = json.loads(desk.cli('saved'))['checkpoint']['serial']
    stop(desk.node)
    stop(desk.keeper)
    desk.keeper = desk.service('gentrix-keeper')
    desk.node = desk.service('gentrix-node')
    owner = json.loads(desk.cli('tabs'))['layout']['instance']
    return (('task:' + origin['task'], serial),
            ('--target', json.dumps(origin['target']), '--instance', owner['boot'], owner['keeper']))


class Placement(LocalDesk):
    def test_directory_review_binds_limits_and_unavailable_scopes_never_open_an_ordinary_shell(self):
        anchor = self.cli('open', '--', '/bin/cat')
        desk = json.loads(self.cli('tabs'))['layout']
        peer, space = desk['instance'], desk['space']
        review = ('directory-review', space)
        allocate = ('allocate', peer['boot'], peer['keeper'], space, desk['revision'])
        source = ('--cwd', self.root)
        cap = ('--managed', '64', '96', '0')
        other = ('--managed', '64', '96', '1')
        self.cli(*review, '--managed', '96', '96', '0', *source, failure='HIGH_MIB')
        self.cli(*review, '--managed', '64', '96', '-1', *source, failure='whole MiB')
        ordinary = json.loads(self.cli(*review, *source))
        proposed = json.loads(self.cli(*review, *cap, *source))
        self.assertEqual(proposed['budget'], dict(high=str(64 << 20), max=str(96 << 20), swap='0'))
        for opts, token in [((), proposed), (other, proposed), (cap, ordinary), ((*cap, anchor, 'right', '1'), proposed)]:
            self.cli(*allocate, *opts, *source, '--review', token['review'], failure='Review again')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.cli(*allocate, *cap, *source, '--review', proposed['review'], failure='LaunchFailed')
        ticket, = json.loads(self.cli('reminders'))['reminders']
        self.assertEqual(ticket['budget'], proposed['budget'])
        self.cli('inspect', ticket['operation'], failure='LaunchFailed')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], desk)
        self.cli('space-new', 'Moved on')
        self.cli(*allocate, *cap, *source, '--review', proposed['review'], failure='Stale desktop placement')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def test_project_review_cannot_be_redirected_unbound_or_retried_without_limits(self):
        roots = [self.root / label / 'work' for label in ('saved', 'other')]
        for root in roots:
            root.mkdir(parents=True)
        project, other = [self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
                          for root in roots]
        desk = json.loads(self.cli('tabs'))['layout']
        peer, space = desk['instance'], desk['space']
        pane = self.cli('project-open', project, space)
        desk = json.loads(self.cli('tabs'))['layout']
        place = (pane, 'right', '1')
        launch = ('allocate', peer['boot'], peer['keeper'], space, desk['revision'])
        cap = ('--managed', '64', '96', '0')
        source = ('--project', project)
        review = ('directory-review', space, *cap)
        self.cli(*review, *place, '--project', other, failure='different project')
        self.cli(*review, *place, '--cwd', roots[0], failure='project root')
        tab = json.loads(self.cli(*review, *source))
        self.assertEqual((tab['project'], tab['cwd']), (project, str(roots[0])))
        for substitute in [('--cwd', roots[0]), ('--project', other), (*place, *source)]:
            self.cli(*launch, *cap, *substitute, '--review', tab['review'], failure='Review again')
        plan = json.loads(self.cli(*review, *place, *source))
        self.assertEqual(plan['placement']['anchor']['pane'], pane)
        for changed in [(*cap[:-1], '1', *place), (*cap, pane, 'below', '1'), cap]:
            self.cli(*launch, *changed, *source, '--review', plan['review'], failure='Review again')
        original = roots[0].rename(self.root / 'original')
        roots[0].mkdir()
        self.cli(*launch, *cap, *place, *source, '--review', plan['review'], failure='Stale')
        self.cli(*review, *source, failure='Stale')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        roots[0].rmdir()
        original.rename(roots[0])
        self.cli(*launch, *cap, *place, *source, '--review', plan['review'], failure='LaunchFailed')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], desk)
        self.assertEqual([s['target']['pane'] for s in json.loads(self.cli('list'))], [pane])

    def test_independent_limit_is_reviewed_and_systemd_failure_never_retries_uncapped(self):
        source, guard = interrupted(self, self.cli('open', '--', '/bin/cat'))
        cap = ('--managed', '64', '96', '0')
        plain = json.loads(self.cli('recovery-review', *source, *guard))
        self.assertNotIn('budget', plain)
        self.cli('recovery-review', *source, '--managed', '96', '96', '0', *guard, failure='HIGH_MIB')
        plan = json.loads(self.cli('recovery-review', *source, *cap, *guard))
        self.assertEqual(plan['budget'], dict(high=str(64 << 20), max=str(96 << 20), swap='0'))
        for approved, args in [(plain, cap), (plan, ()), (plan, (*cap[:-1], '1'))]:
            self.cli('recovery-shell', *source, approved['operation'], approved['review'], *args, *guard, failure='Stale')
            self.cli('inspect', approved['operation'], failure='Missing')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.cli('recovery-shell', *source, plan['operation'], plan['review'], *cap, *guard, failure='LaunchFailed')
        self.cli('inspect', plan['operation'], failure='LaunchFailed')
        self.assertEqual(self.cli('list'), '[]')

    def test_no_implicit_program_or_unverified_fallback(self):
        cmd = ('--', '/bin/sh', '-c', 'touch ran')
        self.cli('managed', '64', '96', '0', failure='Gentrix · local runtime')
        self.cli('managed', '96', '64', '0', *cmd, failure='HIGH_MIB')
        self.cli('managed', '64', '96', '0', '--operation', OP, *cmd, failure='LaunchFailed')
        self.cli('inspect', OP, failure='LaunchFailed')
        self.assertFalse((self.root / 'ran').exists())
        self.assertEqual(self.cli('list'), '[]')
        pane = self.cli('open', '--', '/bin/cat')
        self.assertNotIn('managed', json.loads(self.cli('memory', pane)))
        self.cli('send', pane, data=b'ordinary\n')
        self.cli('wait-output', pane, '3', '--screen', 'ordinary')


def leaf(pid):
    group = Path(f'/proc/{pid}/cgroup').read_text().strip().removeprefix('0::')
    return Path('/sys/fs/cgroup' + group)


@unittest.skipUnless(os.environ.get('GENTRIX_TEST_SYSTEMD') == '1', 'needs a live user systemd manager')
class Managed(LocalDesk):
    def setUp(self):
        super().setUp()
        self.start_managed_keeper()
        self.node = self.service('gentrix-node')

    def start_managed_keeper(self):
        manager = self.root / 'systemd'
        manager.mkdir(mode=0o700)
        (manager / 'private').symlink_to(Path(os.environ['XDG_RUNTIME_DIR']) / 'systemd/private')
        self.env['DBUS_SESSION_BUS_ADDRESS'] = os.environ['DBUS_SESSION_BUS_ADDRESS']
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')

    def launch(self, *args):
        return self.cli('managed', '64', '96', '0', *args)

    def check_shell(self, target, folder):
        status = self.status(target['pane'])
        self.assertEqual(os.readlink(f"/proc/{status['pid']}/cwd"), str(folder))
        task = json.loads(self.cli('address', target['pane']))['task']
        paths = json.loads(self.cli('jobs', 'task:' + task, '--folders', '--target', json.dumps(target)))
        self.assertEqual(paths['starting'], str(folder))
        self.assertEqual(paths['leader']['cwd'], str(folder))
        sample = json.loads(self.cli('memory', target['pane']))
        self.assertNotEqual(leaf(status['pid']), leaf(sample['managed']['ownerPid']))
        expected = dict(high=str(64 << 20), max=str(96 << 20), swap='0')
        self.assertEqual(sample['managed']['requested'], expected)
        for key, value in expected.items():
            self.assertEqual(sample['scope']['groups'][0]['swapMax' if key == 'swap' else key], {'bytes': value})

    def test_reviewed_folder_and_split_start_only_the_capped_shell_from_the_desktop(self):
        path = self.root / 'independent folder'
        path.mkdir()
        pane = self.cli('open', '--cwd', path, '--', '/bin/sh', '-i')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--split-folder', pane, path, 'managed'], cwd=self.root,
               env=env, check=True, timeout=30)
        tab, = layout.Layout.tabs(self)
        split, = tab['splits']
        self.assertEqual((split['anchor'], split['side']), (pane, 'right'))
        self.assertEqual((path / 'new-tab').read_text(), str(path) + '\n')
        self.assertIn('echo original-draft', self.cli('capture', pane))
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.check_shell(split['target'], path)

    def test_project_tab_preserves_the_selected_adoption_and_original_input(self):
        from desktop import Desktop
        target, root = Desktop.project_adoption(self, 'managed')
        self.check_shell(target, root)

    def test_project_split_from_the_desktop_keeps_dock_share_and_limits_at_the_adopted_root(self):
        root = self.root / 'project with spaces'
        root.mkdir()
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        space = json.loads(self.cli('tabs'))['layout']['space']
        pane = self.cli('project-open', project, space)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--split-folder', pane, root, 'project'], cwd=self.root,
               env=env, check=True, timeout=30)
        tab, = layout.Layout.tabs(self)
        split, = tab['splits']
        self.assertEqual((split['anchor'], split['side']), (pane, 'right'))
        self.assertEqual(json.loads(self.cli('address', split['target']['pane']))['project'], project)
        self.assertEqual((root / 'new-tab').read_text(), str(root) + '\n')
        self.assertIn('echo original-draft', self.cli('capture', pane))
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.check_shell(split['target'], root)

    def test_interrupted_project_split_can_only_finish_at_the_original_pinned_root(self):
        root = self.root / 'saved project'
        root.mkdir()
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        space = json.loads(self.cli('tabs'))['layout']['space']
        pane = self.cli('project-open', project, space)
        desk = json.loads(self.cli('tabs'))['layout']
        peer = desk['instance']
        args = ('--managed', '64', '96', '0', pane, 'left', '1', '--project', project)
        plan = json.loads(self.cli('directory-review', space, *args))
        ticket = interrupt_before_dispatch(self, 'allocate', peer['boot'], peer['keeper'], space,
                                           desk['revision'], *args, '--review', plan['review'])
        op = ticket['operation']
        self.assertEqual((ticket['budget'], ticket['project'], ticket['placement']),
                         (plan['budget'], project, plan['placement']))
        self.assertNotIn('needsDirectory', ticket)
        self.assertNotIn(bytes(root), (self.root / 'state/gentrix-desktop/reminders').read_bytes())
        stop(self.node)
        self.node = self.service('gentrix-node')
        preview = json.loads(self.cli('finish-review', op))
        self.assertEqual(preview['budget'], plan['budget'])
        original = root.rename(self.root / 'original')
        root.mkdir()
        self.cli('finish', op, preview['review'], failure='Stale')
        self.cli('inspect', op, failure='Missing')
        root.rmdir()
        original.rename(root)
        target = json.loads(self.cli('finish', op, preview['review']))['opened']
        self.assertEqual(self.status(target['pane'])['grants']['writer']['generation'], '0')
        self.assertEqual(json.loads(self.cli('address', target['pane']))['project'], project)
        self.check_shell(target, root)
        tab, = layout.Layout.tabs(self)
        self.assertEqual(tab['splits'], [dict(anchor=pane, side='left', target=target)])
        self.cli('finish', op, preview['review'], failure='Conflict')

    def test_managed_folder_finish_preserves_budget_after_loss_before_dispatch(self):
        anchor = self.cli('open', '--', '/bin/sh', '-i')
        folder = self.root / 'private folder'
        folder.mkdir()
        desk = json.loads(self.cli('tabs'))['layout']
        peer, space = desk['instance'], desk['space']
        args = ('--managed', '64', '96', '0', '--cwd', folder)
        review = json.loads(self.cli('directory-review', space, *args))
        ticket = interrupt_before_dispatch(self, 'allocate', peer['boot'], peer['keeper'], space,
                                           desk['revision'], *args, '--review', review['review'])
        op = ticket['operation']
        self.assertEqual(ticket['budget'], review['budget'])
        self.assertTrue(ticket['needsDirectory'])
        self.assertNotIn(bytes(folder), (self.root / 'state/gentrix-desktop/reminders').read_bytes())
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.cli('finish-review', op, failure='--cwd PATH')
        self.cli('finish-review', op, '--cwd', self.root, failure='Stale')
        plan = json.loads(self.cli('finish-review', op, '--cwd', folder))
        self.assertEqual(plan['budget'], review['budget'])
        self.cli('finish', op, review['review'], '--cwd', folder, failure='Stale')
        self.cli('inspect', op, failure='Missing')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--finish', anchor, op, 'managed', folder], cwd=self.root,
               env=env, timeout=30, check=True)
        target = json.loads(self.cli('inspect', op))['opened']
        self.assertEqual(self.status(target['pane'])['grants']['writer']['generation'], '0')
        self.assertEqual((self.root / 'proof').read_text(), 'before-after\n')
        self.check_shell(target, folder)
        self.cli('finish', op, plan['review'], '--cwd', folder, failure='Conflict')
        self.assertEqual(len(json.loads(self.cli('list'))), 2)

    def test_capped_independent_desktop_keeps_receipt_and_limits_after_reply_loss(self):
        from desktop import Desktop
        Desktop.independent_shell(self, 'managed')
        job, = json.loads(self.cli('list'))
        self.check_shell(job['target'], self.root)

    def test_independent_project_finish_keeps_original_cap_and_adoption(self):
        root = self.root / 'adopted project'
        root.mkdir()
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        pane = self.cli('project-open', project, json.loads(self.cli('tabs'))['layout']['space'])
        source, guard = interrupted(self, pane)
        cap = ('--managed', '64', '96', '0')
        plan = json.loads(self.cli('recovery-review', *source, *cap, *guard))
        self.assertEqual((plan['project'], plan['cwd']), (project, str(root)))
        op = plan['operation']
        ticket = interrupt_before_dispatch(self, 'recovery-shell', *source, op, plan['review'], *cap, *guard)
        self.assertNotIn('needsDirectory', ticket)
        self.assertEqual(ticket['budget'], plan['budget'])
        self.assertEqual('task:' + ticket['recoveryTask'], source[0])
        self.assertNotIn(bytes(root), (self.root / 'state/gentrix-desktop/reminders').read_bytes())
        stop(self.node)
        self.node = self.service('gentrix-node')
        current = json.loads(self.cli('finish-review', op))
        self.assertEqual(current['budget'], plan['budget'])
        moved = self.root / 'moved'
        root.rename(moved)
        root.mkdir()
        self.cli('finish', op, current['review'], failure='not verified')
        self.cli('inspect', op, failure='Missing')
        root.rmdir()
        moved.rename(root)
        target = json.loads(self.cli('finish', op, current['review']))['opened']
        self.assertEqual(json.loads(self.cli('address', target['pane']))['project'], project)
        self.check_shell(target, root)
        self.assertEqual(self.status(target['pane'])['grants']['writer']['generation'], '0')

    def test_independent_saved_folder_finish_rechecks_location_without_uncapped_substitution(self):
        root = self.root / 'recorded working folder'
        root.mkdir()
        pane = self.cli('open', '--cwd', root, '--', '/bin/cat')
        addr = json.loads(self.cli('address', pane))
        owner = addr['target']['instance']
        scope = ('--instance', owner['boot'], owner['keeper'])
        link = json.loads(self.cli('recovery-folder', 'review', 'task:' + addr['task'],
                                   '--target', json.dumps(addr['target']), *scope))
        self.cli('recovery-folder', 'save', link['review'], *scope, data=json.dumps(link['request']).encode())
        source, guard = interrupted(self, pane)
        cap = ('--managed', '64', '96', '0')
        plan = json.loads(self.cli('recovery-review', *source, *cap, *guard))
        self.assertEqual((plan['folderState'], plan['cwd']), ('available', str(root)))
        op = plan['operation']
        ticket = interrupt_before_dispatch(self, 'recovery-shell', *source, op, plan['review'], *cap, *guard)
        self.assertEqual(ticket['budget'], plan['budget'])
        self.assertEqual(ticket['recoveryTask'], addr['task'])
        self.assertTrue(ticket['needsDirectory'])
        self.cli('finish-review', op, failure='--cwd PATH')
        self.cli('finish-review', op, '--cwd', self.root, failure='Stale')
        check = json.loads(self.cli('finish-review', op, '--cwd', root))
        self.assertEqual(check['budget'], plan['budget'])
        other = json.loads(self.cli('recovery-review', *source, *guard))
        target = json.loads(self.cli('finish', op, check['review'], '--cwd', root))['opened']
        self.cli('recovery-shell', *source, other['operation'], other['review'], *guard, failure='Stale')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        self.check_shell(target, root)

    def test_managed_launch_wait_reports_status_without_falling_back_on_owner_loss(self):
        args = [BIN / 'gentrix', 'managed', '64', '96', '0', '--wait', '20', '--']
        done = sp.run([*args, '/bin/sh', '-c', 'exit 37'], env=self.env, cwd=self.root, capture_output=True, timeout=5)
        self.assertEqual(done.returncode, 37, done.stderr)
        opening, final = map(json.loads, done.stdout.splitlines())
        self.assertEqual((final['target'], final['exit'], final['observed']), (opening['opened'], 37, True))
        proc = sp.Popen([*args, '/bin/cat'], cwd=self.root, env=self.env, stdout=sp.PIPE, stderr=sp.PIPE)
        self.addCleanup(stop, proc)
        self.assertTrue(select.select([proc.stdout], [], [], 4)[0])
        opening = json.loads(proc.stdout.readline())
        target = opening['opened']
        owner = json.loads(self.cli('memory', target['pane']))['managed']['ownerPid']
        self.kill_unit('owner', target, [owner])
        output, error = proc.communicate(timeout=3)
        self.assertEqual(output, b'')
        self.assertIn(b'Offline', error)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(json.loads(self.cli('inspect', opening['operation']))['opened'], target)
        owner = target['instance']
        result = self.cli('wait', '--status', 'operation:' + opening['operation'], '3', '--exit',
                          '--instance', owner['boot'], owner['keeper'], failure='Offline')
        self.assertEqual(json.loads(result), {'refused':'offline'})

    def test_exec_failure_and_fast_exit(self):
        self.cli('managed', '64', '96', '0', '--operation', OP, '--', '/nonexistent/gentrix', failure='LaunchFailed')
        self.cli('inspect', OP, failure='LaunchFailed')
        pane = self.launch('--', '/bin/sh', '-c', 'printf hello; exit 127')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 127)
        self.assertEqual(self.cli('capture', pane), 'hello')
        self.assertIsNone(json.loads(self.cli('memory', pane))['scope'])

    def test_bell_wait_wakes_on_managed_parser_progress_and_owner_loss(self):
        pane = self.launch('--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'ready')
assert os.read(0, 1) == b'a'
os.write(1, b'\x1b]2;title\x07\x07')
os.read(0, 1)
''')
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        target = self.status(pane)['target']
        owner = json.loads(self.cli('memory', pane))['managed']['ownerPid']
        def waiting(mark):
            proc = sp.Popen([BIN / 'gentrix', 'wait-output', '--observe', pane, '10', '--after-bell', mark],
                            env=self.env, cwd=self.root, stdout=sp.PIPE, stderr=sp.DEVNULL)
            self.addCleanup(stop, proc)
            self.assertFalse(select.select([proc.stdout], [], [], .12)[0])
            return proc
        mark = json.loads(self.cli('output-cursor', pane, '--bells'))
        self.assertEqual(mark['bells'], '0')
        first = waiting(mark['resume'])
        self.cli('send', pane, data=b'a')
        seen = json.loads(first.communicate(timeout=3)[0])
        self.assertEqual((first.returncode, seen['bells'], seen['newBells'], seen['outcome']), (0, '1', '1', 'match'))
        lost = waiting(seen['resume'])
        self.kill_unit('owner', target, [owner])
        self.assertEqual(json.loads(lost.communicate(timeout=3)[0]), {'refused':'offline'})
        self.assertNotEqual(lost.returncode, 0)

    def test_real_terminal_grants_replay_park_and_stop(self):
        space = self.cli('space-new', 'Managed')
        cwd = self.root / 'working directory'
        cwd.mkdir()
        args = ('--operation', OP, '--grid', '90x25', '--space', space, '--purpose', 'Owner', '--cwd', cwd,
                '--', '/bin/sh', '-c', 'stty size; printf "%s\\n" "$1" "$GENTRIX_TASK" > receipt; exec /bin/cat', 'cmd', '$HOME *')
        pane = self.launch(*args)
        self.cli('wait-output', pane, '3', '--screen', '25 90')
        first = self.status(pane)
        address = json.loads(self.cli('address', pane))
        self.assertEqual(address['space'], space)
        self.assertEqual((cwd / 'receipt').read_text().splitlines(), ['$HOME *', 'task:' + address['task']])
        tab, = layout.Layout.tabs(self)
        fd, writer = self.attach(pane)
        until(fd, b'25 90')
        self.cli('send', pane, data=b'wrong', failure='Busy')
        sample = json.loads(self.cli('controls', pane, '--target', json.dumps(first['target'])))
        self.assertFalse(sample['modes']['bracketedPaste'])
        self.assertEqual(sample['size'], dict(cols=90, rows=25))
        self.assertIsNotNone(sample['grants']['writer']['owner'])
        self.cli('park', tab['id'], '1', failure='Conflict')
        os.write(fd, b'line-before')
        until(fd, b'line-before')
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=3), 0)
        hold = json.loads(self.cli('park', tab['id'], '1', 'unlimited'))['changed']['hold']
        self.cli('resize', pane, '92', '26', failure='Busy')
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(self.launch(*args), pane)
        self.cli('managed', '63', '96', '0', *args, failure='Conflict')
        self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], first['target'])
        self.cli('recover', tab['id'], '2', hold['operation'])
        self.cli('resize', pane, '92', '26')
        self.cli('send', pane, data=b'-after\n')
        self.cli('wait-output', pane, '3', '--screen', 'line-before-after')
        self.assertEqual(self.status(pane)['pid'], first['pid'])
        tab, = layout.Layout.tabs(self)
        fd, review, _ = layout.Layout.review(self, tab, pane, command='stop')
        os.write(fd, f'stop {pane}\n'.encode())
        receipt = json.loads(review.communicate(timeout=4)[0])
        self.assertEqual(receipt['changed']['stops'], [dict(pane=pane, state='requested')])
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], -signal.SIGTERM)
        self.assertGreaterEqual(self.cli('capture', pane).count('line-before-after'), 2)
        program, = json.loads(self.cli('events'))['snapshot']['programs']
        self.assertEqual((program['size'], program['exit'], program['eof']), (dict(cols=92, rows=26), -15, True))

    def kill_unit(self, kind, target, pids, build=None):
        group = leaf(pids[0])
        self.assertEqual(group.parent.name, 'gentrix.slice')
        suffix = '' if build is None else '-' + build
        self.assertEqual(group.name, f"gentrix-{kind}-{target['run']}{suffix}.scope")
        for pid in (os.getpid(), self.node.pid, self.keeper.pid):
            self.assertNotEqual(leaf(pid), group)
        handles = []
        for pid in pids:
            self.assertEqual(leaf(pid), group)
            handle = os.pidfd_open(pid)
            self.addCleanup(os.close, handle)
            handles.append(handle)
        self.assertEqual((group / 'cgroup.stat').read_text().splitlines()[0], 'nr_descendants 0')
        self.assertEqual(set(map(int, (group / 'cgroup.procs').read_text().split())), set(pids))
        self.assertFalse(select.select(handles, [], [], 0)[0])
        sp.run(['systemctl', '--user', 'kill', '--kill-whom=all', '--signal=SIGKILL', group.name], check=True, timeout=3)
        for fd in handles:
            self.assertEqual(select.select([fd], [], [], 2)[0], [fd])

    def test_workload_loss_preserves_neighbor_and_owner(self):
        (self.root / 'agent.py').write_text('''
import os, signal, subprocess, sys
from pathlib import Path
signal.alarm(20)
assert os.getsid(0) == os.getpid() == os.tcgetpgrp(0)
assert all(os.isatty(fd) for fd in (0, 1, 2))
assert not any(int(p.name) > 2 and p.exists() for p in Path('/proc/self/fd').iterdir())
child = os.fork()
if not child:
    signal.alarm(20)
    signal.pause()
Path(sys.argv[1]).write_text(str(child))
print('ready-' + sys.argv[1], flush=True)
for line in sys.stdin:
    if line.strip() == 'build':
        code = subprocess.call([sys.argv[2], 'build', '32', '48', '0', '--', '/usr/bin/python3', 'build.py'])
        print('finished:' + str(code), flush=True)
    else:
        print(str(os.getpid()) + ':' + line.strip()[::-1], flush=True)
''')
        (self.root / 'build.py').write_text('''
import os, time
from pathlib import Path
Path('builder').write_text(str(os.getpid()))
print('build-running', flush=True)
time.sleep(15)
''')
        a, b = [self.launch('--', '/usr/bin/python3', 'agent.py', name, BIN / 'gentrix') for name in ('session-a', 'session-b')]
        entries = []
        for name, pane in [('session-a', a), ('session-b', b)]:
            self.cli('wait-output', pane, '3', '--screen', 'ready-' + name)
            before = self.status(pane)
            target, pid = before['target'], before['pid']
            child = int((self.root / name).read_text())
            sample = json.loads(self.cli('memory', pane))
            origin = sample['managed']
            owner = origin['ownerPid']
            self.assertEqual(leaf(owner).name, 'gentrix-owner-' + target['run'] + '.scope')
            self.assertEqual(leaf(child), leaf(pid))
            self.assertEqual(origin['inode'], str(leaf(pid).stat().st_ino))
            self.assertEqual(origin['ownerInode'], str(leaf(owner).stat().st_ino))
            self.assertFalse(sample['scope']['keeperInLeaf'])
            self.assertEqual(origin['requested'], dict(high=str(64 << 20), max=str(96 << 20), swap='0'))
            for key, value in origin['requested'].items():
                self.assertEqual(sample['scope']['groups'][0]['swapMax' if key == 'swap' else key], {'bytes': value})
            legacy = events.Events.connect(self, ['run.memory'])
            self.assertNotIn('managed', legacy(memory={'target': target})['memory'])
            jobs = json.loads(self.cli('jobs', pane, '--resources'))
            self.assertFalse(jobs['incomplete'])
            self.assertEqual({p['pid']: p['parent'] for p in jobs['processes']}, {pid: owner, child: pid})
            entries.append((target, owner, pid, child))
        self.assertEqual(len({leaf(pid) for _, owner, pid, _ in entries for pid in (owner, pid)}), 4)
        target, owner, leader, child = entries[0]
        self.cli('send', a, data=b'build\n')
        self.cli('wait-output', a, '3', '--screen', 'build-running')
        build, = json.loads(self.cli('memory', a))['builds']
        self.assertEqual(build['origin']['run'], target['run'])
        self.assertEqual(build['groups'][0]['max'], {'bytes': str(48 << 20)})
        self.kill_unit('build', target, [int((self.root / 'builder').read_text())], build['origin']['build'])
        self.cli('wait-output', a, '3', '--screen', 'finished:-9')
        self.cli('send', a, data=b'still-interactive\n')
        self.cli('wait-output', a, '3', '--screen', str(leader) + ':evitcaretni-llits')
        self.kill_unit('work', target, [leader, child])
        result = json.loads(self.cli('wait', a, '3'))
        self.assertEqual((result['exit'], result['eof']), (-9, True))
        self.assertIn('ready-session-a', self.cli('capture', a))
        self.assertEqual(leaf(owner).name, 'gentrix-owner-' + target['run'] + '.scope')
        self.cli('send', b, data=b'fresh-proof\n')
        self.cli('wait-output', b, '3', '--screen', str(entries[1][2]) + ':foorp-hserf')
        self.assertEqual(self.status(b)['pid'], entries[1][2])

    def lose_owner(self):
        a = self.launch('--', '/bin/cat')
        b = self.launch('--', '/usr/bin/python3', '-c', 'print(input()[::-1], flush=True); input()')
        first, second = self.status(a), self.status(b)
        owner = json.loads(self.cli('memory', a))['managed']['ownerPid']
        self.kill_unit('owner', first['target'], [owner])
        return first, second

    def test_output_search_counts_owner_loss_without_hiding_later_verified_frames(self):
        script = r'printf "\033]133;A\007$ \033]133;B\007show-cut\n\033]133;C\007same-cut\n\033]133;D;0\007"; exec /bin/cat'
        first = self.launch('--', '/bin/sh', '-c', script)
        second = self.cli('open', '--', '/bin/sh', '-c', script)
        for pane in (first, second):
            self.cli('wait-output', pane, '3', '--screen', 'same-cut')
        lost, live = (json.loads(self.cli('address', p)) for p in (first, second))
        before = self.status(second)
        layout = json.loads(self.cli('tabs'))['layout']
        guard = ['--layout', layout['revision'], '--instance', layout['instance']['boot'], layout['instance']['keeper']]
        def scan(*args, query=b'same-cut'):
            data = json.loads(self.cli('search-output', *args, *guard, data=query))
            self.assertFalse(data['limited'])
            return (data['eligible'], data['scanned'], data['unavailable'], [hit['target'] for hit in data['results']])
        self.assertEqual(scan(), (2, 2, 0, [lost['target'], live['target']]))
        owner = json.loads(self.cli('memory', first))['managed']['ownerPid']
        self.kill_unit('owner', lost['target'], [owner])
        for args, text in (([], b'same-cut'), (['--recent', '64'], b'same-cut'),
                           (['--command'], b'show-cut'), (['--output'], b'same-cut')):
            self.assertEqual(scan(*args, query=text), (2, 1, 1, [live['target']]))
            self.assertEqual(scan(*args, '--tab', lost['tab'], query=text), (1, 0, 1, []))
            self.assertEqual(scan(*args, '--tab', live['tab'], query=text), (1, 1, 0, [live['target']]))
        self.assertEqual(scan(query=b'absent'), (2, 1, 1, []))
        survivor, = json.loads(self.cli('list'))['partial_inventory']['live']
        self.assertEqual((survivor['target'], survivor['grants']), (live['target'], before['grants']))
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)

    def test_reporter_lives_at_the_managed_owner_until_loss_without_trusting_the_name(self):
        pane = self.launch('--', '/usr/bin/python3', '-c', r'''
import json, subprocess, sys
cli = sys.argv[1]
print('ready', flush=True)
input()
head = json.loads(subprocess.check_output([cli, 'report', '--caller']))
source = None
for i in range(17):
    change = (dict(session=dict(adapter='native', sessionId='private-session')) if not i else
              dict(status=dict(app='assistant', state='blocked', kind='question', title='"'*128, message='\\'*512)))
    update = dict(target=head['target'], source=source, after=head['sequence'], change=change)
    head = json.loads(subprocess.check_output([cli, 'report', '--stdin'], input=json.dumps(update).encode()))
    source = head['source']
print('published', flush=True)
input()
''', BIN / 'gentrix')
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        before = self.status(pane)
        target = before['target']
        self.cli('send', pane, data=b'\n')
        self.cli('wait-output', pane, '6', '--screen', 'published')
        args = ('reports', pane, '--reporter', '--target', json.dumps(target))
        sample = json.loads(self.cli(*args))
        self.assertEqual(sample['active']['session']['sessionId'], 'private-session')
        self.assertEqual((sample['evicted'], sample['sequence'], sample['active']['source']), (True, '17', '1'))
        self.assertEqual([e['sequence'] for e in sample['events']], [str(i) for i in range(17, 1, -1)])
        self.assertEqual(sample['events'][-1]['change']['status']['message'], '\\'*512)
        self.assertEqual(json.loads(self.cli('reports', pane))['osc7501'], [])
        self.assertEqual(json.loads(self.cli('completed'))['runs'], [])
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli(*args))['active'], sample['active'])
        self.assertNotIn('private-session', self.cli('saved'))
        explain = ('reports', pane, '--explain', '--screen', '--target', json.dumps(target))
        evidence = json.loads(self.cli(*explain))
        self.assertEqual((evidence['state'], evidence['source'], evidence['sessionClaim'], evidence['screen']['status']),
                         ('blocked', 'reporter', True, 'reported'))
        self.assertNotIn('private-session', json.dumps(evidence))
        self.assertEqual(self.status(pane)['grants']['writer']['owner'], before['grants']['writer']['owner'])
        owner = json.loads(self.cli('memory', pane))['managed']['ownerPid']
        cursor = json.loads(self.cli('events'))['resume']
        self.kill_unit('owner', target, [owner])
        lost, = json.loads(self.cli('events', '--after', cursor, '--wait', '3000'))['events']
        self.assertIn('ownerLoss', lost['activity']['program'])
        self.cli(*args, failure='Offline')
        self.cli(*explain, failure='Offline')

    def test_blocked_scan_distinguishes_missing_owner_from_no_claim(self):
        group = self.cli('space-new', 'Separate')
        pane = self.launch('--', '/bin/sh', '-c', r"printf '\033]7501;state=blocked\007ready'; exec /bin/cat")
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        self.cli('open', '--', '/bin/cat')
        target = self.status(pane)['target']
        timeline = ('reports', pane, '--timeline', '--target', json.dumps(target))
        step, = json.loads(self.cli(*timeline))['steps']
        self.assertEqual((step['change'], step['turn']), ('blocked', step['sequence']))
        observed = json.loads(self.cli('search-blocked', group))
        self.assertEqual((observed['scanned'], observed['unavailable']), (2, 0))
        self.assertEqual([r['target'] for r in observed['results']], [target])
        owner = json.loads(self.cli('memory', pane))['managed']['ownerPid']
        cursor = json.loads(self.cli('events'))['resume']
        self.kill_unit('owner', target, [owner])
        lost, = json.loads(self.cli('events', '--after', cursor, '--wait', '3000'))['events']
        self.assertIn('ownerLoss', lost['activity']['program'])
        self.cli(*timeline, failure='Offline')
        completed = json.loads(self.cli('completed'))
        self.assertEqual((completed['eligible'], completed['scanned'], completed['unavailable'], completed['runs']), (2, 1, 1, []))
        missing = json.loads(self.cli('search-blocked', group))
        self.assertEqual((missing['scanned'], missing['unavailable'], missing['results']), (1, 1, []))
        opened = json.loads(self.cli('search-blocked', '--open', '--project', 'unbound'))
        self.assertEqual((opened['eligible'], opened['scanned'], opened['unavailable'], opened['results']), (2, 1, 1, []))

    @unittest.skipUnless(os.environ.get('GENTRIX_QT_CAPTURE'), 'requires native Qt test binary')
    def test_warm_mark_distinguishes_lost_owner_from_healthy_split_and_parked_tab(self):
        home = self.cli('open', '--purpose', 'Twin', '--', '/bin/cat')
        space = self.cli('space-new', 'Other')
        root = self.launch('--space', space, '--purpose', 'Twin', '--', '/bin/cat')
        neighbor = self.cli('split', root, 'left', '1', '--purpose', 'Twin', '--', '/bin/cat')
        parked = self.launch('--purpose', 'Twin', '--', '/bin/cat')
        owner_pids = {p: json.loads(self.cli('memory', p))['managed']['ownerPid'] for p in (root, parked)}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_QT_CAPTURE=str(Path(os.environ['GENTRIX_QT_CAPTURE']).resolve()))
        def mark(pane, revision):
            address = json.loads(self.cli('address', pane))
            self.cli('recovery-focus', 'save', revision, 'task:' + address['task'], '--target',
                     json.dumps(address['target']), '--track-output')
            return address
        revision = 'none'
        for pane, mode in ((root, 'lost-open'), (parked, 'lost-parked')):
            address = mark(pane, revision)
            if pane == parked:
                self.cli('park', address['tab'], address['tabRevision'], 'unlimited')
            saved = self.cli('recovery-focus')
            before = json.loads(self.cli('tabs'))['layout']
            cursor = json.loads(self.cli('events'))['resume']
            self.kill_unit('owner', address['target'], [owner_pids[pane]])
            event, = json.loads(self.cli('events', '--after', cursor, '--wait', '3000'))['events']
            self.assertEqual(event['activity']['program']['target'], address['target'])
            result = json.loads(self.cli('desk', '--remember'))['recoveryFocus']
            expected = dict(task=address['task'], target=address['target'], ownerUnavailable=True,
                            state='open' if pane == root else 'parked')
            if pane == root:
                expected['outputSinceSave'] = None
            self.assertEqual(result, expected)
            sp.run([BIN / 'gentrix-qt-test', '--recovery-focus', mode, pane, address['task']],
                   cwd=self.root, env=env, timeout=15, check=True)
            self.assertEqual(self.cli('recovery-focus'), saved)
            self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
            revision = json.loads(saved)['focus']['revision']
            if pane == root:
                live = mark(neighbor, revision)
                healthy = json.loads(self.cli('desk', '--remember'))['recoveryFocus']
                self.assertEqual(healthy, dict(state='open', task=live['task'], target=live['target'],
                                               outputSinceSave=dict(newBytes='0', eof=False)))
                revision = json.loads(self.cli('recovery-focus'))['focus']['revision']
        survivors = json.loads(self.cli('list'))['partial_inventory']['live']
        self.assertCountEqual([s['target']['pane'] for s in survivors], [home, neighbor])
        self.assertTrue(all(s['grants']['writer']['generation'] == '0' for s in survivors))
        for p in (home, neighbor):
            self.assertEqual(self.cli('capture', p), '')

    def test_interruptions_survive_node_restart_without_rewriting_layout(self):
        pane = self.launch('--', '/bin/cat')
        other = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        owner = json.loads(self.cli('memory', pane))['managed']['ownerPid']
        tab, neighbor = [json.loads(self.cli('address', p))['tab'] for p in (pane, other)]
        current = json.loads(self.cli('events', '--tab', tab))
        sibling = json.loads(self.cli('events', '--tab', neighbor))
        address = json.loads(self.cli('address', pane))
        self.cli('recovery-focus', 'save', 'none', 'task:' + address['task'], '--target', json.dumps(before['target']))
        checkpoint = json.loads(self.cli('saved'))
        old = events.Events.connect(self, ['tab.inspect', 'events.subscribe'])
        self.kill_unit('owner', before['target'], [owner])
        page = json.loads(self.cli('events', '--after', current['resume'], '--wait', '3000', '--explain'))
        event, = page['events']
        self.assertEqual(event['tab'], tab)
        observation = event['activity']['program']
        self.assertEqual(observation['target'], before['target'])
        self.assertIsNone(observation['exit'])
        self.assertFalse(observation['eof'])
        live = json.loads(self.cli('health', '--redacted'))
        self.assertEqual((live['programs'], live['exited'], live['drained']), (2, 0, 0))
        self.assertEqual(live['ownerLosses'], dict(total=1, withoutExit=1, withoutDrain=1))
        self.assertNotIn('interruptedOwnerLosses', live)
        risk = {job['target']['pane']: job for job in json.loads(self.cli('health', '--impact'))['tasks']}
        self.assertEqual((risk[pane]['exit'], risk[pane]['eof'], risk[pane]['ownerUnavailable']), (None, False, True))
        self.assertFalse(risk[other]['ownerUnavailable'])
        self.assertNotIn(pane, str(live))
        loss = observation['ownerLoss']
        self.assertLessEqual(int(loss['lastContactMs']), int(loss['observedMs']))
        explanation, = page['explanations']
        self.assertIn('owner unavailable', explanation['title'])
        self.assertIn('Output unknown', explanation['scope'])
        self.assertEqual(json.loads(self.cli('events', '--after', sibling['resume']))['events'], [])
        self.assertNotIn('unavailable', old(tabs={})['tabs'])
        legacy = events.Events.connect(self, ['task.search', 'run.interruptions'])
        self.assertNotIn('unavailable', legacy(destinations={})['destinations'])
        aware = events.Events.connect(self, ['task.search', 'task.search_losses'])
        destinations = aware(destinations={})['destinations']
        self.assertEqual(destinations['unavailable'], [before['target']['run']])
        self.assertNotIn('ownerLoss', str(destinations))
        found = {r['target']['pane']: r for r in json.loads(self.cli('search'))['results']}
        self.assertTrue(found[pane]['ownerUnavailable'])
        self.assertFalse(found[pane]['ended'] or found[pane]['parked'])
        self.assertNotIn('ownerUnavailable', found[other])
        picker, process = self.terminal('browse', pane)
        self.assertIn(b'lost', until(picker, b'q Quit'))
        os.write(picker, b'g')
        until(picker, b'q Quit')
        os.write(picker, b'\r')
        self.assertNotIn(b'Reading screen', until(picker, b'Terminal owner unavailable. i for IDs.'))
        os.write(picker, b'i')
        page_text = until(picker, b'i Back | q Quit')
        self.assertIn(b'Tab state: open', page_text)
        self.assertIn(b'Terminal owner unavailable', page_text)
        self.assertIn(before['target']['run'].encode(), page_text)
        os.write(picker, b'q')
        self.assertEqual(process.wait(timeout=3), 0)
        self.assertEqual(old(observe={'tab': tab}), {'refused': 'unsupported'})
        self.assertEqual(old(events=dict(after=current['snapshot']['cursor'], millis=0)), {'refused': 'unsupported'})
        stop(self.node)
        self.node = self.service('gentrix-node')
        after = json.loads(self.cli('events', '--tab', tab))
        self.assertEqual(after['snapshot']['layout'], current['snapshot']['layout'])
        self.assertEqual(after['snapshot']['programs'], [observation])
        self.assertEqual(json.loads(self.cli('tabs'))['unavailable'], [observation])
        self.assertEqual(json.loads(self.cli('search', pane))['results'], [found[pane]])
        self.assertEqual(json.loads(self.cli('desk', '--remember'))['recoveryFocus'],
                         dict(state='open', ownerUnavailable=True, task=address['task'], target=before['target']))
        self.assertEqual(json.loads(self.cli('saved')), checkpoint)
        self.assertEqual(json.loads(self.cli('events', '--after', page['resume']))['events'], [])
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        desk = json.loads(self.cli('desk', '--remember'))
        self.assertEqual(desk['recoveryFocus']['state'], 'owner_unavailable')
        record = dict(target=before['target'], drained=False, ownerLoss=loss)
        self.assertEqual(desk['interrupted'], dict(checkpoint['checkpoint'], observedLosses=[record]))
        instance = desk['layout']['instance']
        cold = json.loads(self.cli('health', '--redacted'))
        self.assertEqual(cold['ownerLosses'], dict(total=0, withoutExit=0, withoutDrain=0))
        self.assertEqual(cold['interruptedOwnerLosses'], live['ownerLosses'])
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_QT_CAPTURE=str(Path(capture).resolve()))
            sp.run([BIN / 'gentrix-qt-test', '--health-loss', json.dumps(instance)], cwd=self.root, env=env, check=True, timeout=15)
        key = ('task:' + address['task'], desk['interrupted']['serial'], '--target', json.dumps(before['target']),
               '--instance', instance['boot'], instance['keeper'])
        evidence = json.loads(self.cli('recovery-evidence', *key))['evidence']
        self.assertEqual(evidence['observedLoss'], record)
        self.assertNotIn('observedExit', evidence)
        old = events.Events.connect(self, ['layout.saved', 'layout.interrupted', 'layout.exits', 'layout.later', 'task.resolve'])
        self.assertEqual(old(saved={}), {'refused': 'unsupported'})
        self.assertEqual(old(interrupted=evidence['key']), {'refused': 'unsupported'})
        self.cli('recovery-review', *key, failure='Stale')
        self.cli('recovery-shell', *key[:2], '2'*32, '3'*64, *key[2:], failure='Stale')
        self.assertEqual(self.cli('list'), '[]')

    def test_kernel_oom_is_specific_to_the_managed_workload_not_a_signal_or_a_neighbor(self):
        # Only this disposable group has a 24 MiB hard cap; never drive the
        # host, keeper, terminal owner or another task towards exhaustion.
        # Minimize throttling before reaching the hard cap.
        args = ('managed', '23', '24', '0', '--', '/usr/bin/python3', '-c', '''
import os
print(os.environ.get('INVOCATION_ID', 'missing'), flush=True)
input()
x = bytearray(40 * 1024 * 1024)
''')
        pane = self.cli(*args)
        neighbor = self.launch('--', '/bin/cat')
        target = self.status(pane)['target']
        other = self.status(neighbor)['target']
        unit = leaf(self.status(pane)['pid'])
        invocation = sp.check_output(['systemctl', '--user', 'show', unit.name, '-p', 'InvocationID', '--value'], text=True, timeout=3).strip()
        self.assertEqual(len(invocation), 32)
        self.cli('wait-output', pane, '3', '--screen', invocation)
        self.assertEqual((unit / 'memory.max').read_text().strip(), str(24 << 20))
        self.assertEqual((unit / 'memory.swap.max').read_text().strip(), '0')
        meta = unit.stat()
        cut = json.loads(self.cli('events'))
        self.cli('send', pane, data=b'go\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '5'))['exit'], -signal.SIGKILL)
        prior = cut['resume']
        def latest():
            return {p['target']['pane']: p for p in json.loads(self.cli('events'))['snapshot']['programs']}
        page = json.loads(self.cli('events', '--after', prior, '--wait', '3000', '--explain'))
        records = latest()
        if not records[pane]['eof'] or records[pane]['exit'] is None:
            page = json.loads(self.cli('events', '--after', page['resume'], '--wait', '3000', '--explain'))
            records = latest()
        fact = records[pane]['workloadOom']
        self.assertEqual((fact['device'], fact['inode'], fact['invocation']), (str(meta.st_dev), str(meta.st_ino), invocation))
        self.assertGreaterEqual(int(fact['kills']), 1)
        self.assertLessEqual(int(fact['sinceMs']), int(fact['observedMs']))
        self.assertNotIn('ownerLoss', records[pane])
        explanation = json.loads(self.cli('events', '--after', prior, '--explain'))['explanations']
        self.assertTrue(any('Kernel OOM kills' in e['scope'] and invocation in e['scope'] for e in explanation))
        self.assertNotIn('workloadOom', records[neighbor])
        self.cli('send', neighbor, data=b'live-neighbor\n')
        self.cli('wait-output', neighbor, '3', '--screen', 'live-neighbor')
        self.kill_unit('work', other, [self.status(neighbor)['pid']])
        self.assertEqual(json.loads(self.cli('wait', neighbor, '3'))['exit'], -signal.SIGKILL)
        self.assertNotIn('workloadOom', latest()[neighbor])
        previous = events.Events.connect(self, ['events.subscribe', 'run.managed'])
        for prog in previous(observe={'tab': None})['observation']['programs']:
            self.assertNotIn('workloadOom', prog)
        self.cli('journal')
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        cold, unclassified = json.loads(self.cli('saved'))['checkpoint']['observedExits']
        self.assertEqual((cold['target'], cold['workloadOom']), (target, fact))
        self.assertEqual((unclassified['target'], unclassified['code']), (other, -signal.SIGKILL))
        self.assertNotIn('workloadOom', unclassified)
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_QT_CAPTURE=str(Path(capture).resolve()))
            sp.run([BIN / 'gentrix-qt-test', '--managed-oom', invocation], cwd=self.root, env=env, check=True, timeout=20)
            self.assertEqual(self.cli('list'), '[]')

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_PRIVATE_MOUNTS') == '1', 'requires private user/mount namespaces and dbus-python')
    def test_oomd_report_requires_the_bus_owner_a_broadcast_and_the_exact_live_scope(self):
        import ctypes
        import dbus
        import time
        if not self.private_mount_child(__file__):
            return
        stop(self.node)
        stop(self.keeper)
        socket = self.root / 'private-bus'
        bus = sp.Popen(['dbus-daemon', '--session', '--nofork', '--print-address=1',
                        '--address=unix:path=' + str(socket)], env=self.env, cwd=self.root,
                       stdin=sp.DEVNULL, stdout=sp.PIPE)
        self.addCleanup(stop, bus)
        address = bus.stdout.readline().decode().strip()
        self.assertTrue(address.startswith('unix:path=' + str(socket)))
        issuer, unrelated = (dbus.bus.BusConnection(address) for _ in range(2))
        for peer in (issuer, unrelated):
            self.addCleanup(peer.close)
        name = 'org.freedesktop.oom1'
        self.assertEqual(issuer.request_name(name), dbus.bus.REQUEST_NAME_REPLY_PRIMARY_OWNER)
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.mount(os.fsencode(socket), b'/run/dbus/system_bus_socket', None, 4096, None):
            raise OSError(ctypes.get_errno(), 'private bus bind mount')
        self.env['DBUS_SYSTEM_BUS_ADDRESS'] = 'unix:path=/nonexistent/ignored'
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        panes = [self.launch('--', '/bin/cat') for _ in range(3)]
        jobs = [self.status(pane) for pane in panes]
        owner = json.loads(self.cli('memory', panes[2]))['managed']['ownerPid']
        groups = [leaf(job['pid']) for job in jobs[:2]] + [leaf(owner)]
        paths = ['/' + str(unit.relative_to('/sys/fs/cgroup')) for unit in groups]
        invocations = [sp.check_output(['systemctl', '--user', 'show', unit.name, '-p', 'InvocationID', '--value'], text=True, timeout=3).strip()
                       for unit in groups]
        daemon = dbus.Interface(issuer.get_object('org.freedesktop.DBus', '/org/freedesktop/DBus', introspect=False), 'org.freedesktop.DBus')
        monitors = [client for client in daemon.ListNames() if client.startswith(':') and daemon.GetConnectionUnixProcessID(client) == self.keeper.pid]
        self.assertEqual(len(monitors), 1)
        monitor, = monitors
        def emit(peer, path, reason='memory-pressure', directed=False):
            signal = dbus.lowlevel.SignalMessage('/org/freedesktop/oom1', 'org.freedesktop.oom1.Manager', 'Killed')
            if directed:
                signal.set_destination(monitor)
            signal.append(path, reason, signature='ss')
            peer.send_message(signal)
            peer.flush()
        def barrier(peer):
            peer.call_blocking(monitor, '/org/freedesktop/oom1', 'org.freedesktop.DBus.Peer', 'Ping', '', (), timeout=3)
        prior = json.loads(self.cli('events'))['resume']
        # The broker filters the wrong sender on broadcast. Unicasts bypass
        # that rule. Even the genuine owner must broadcast with a known reason.
        barrier(issuer)
        emit(unrelated, paths[1])
        emit(unrelated, paths[1], directed=True)
        barrier(unrelated)
        emit(issuer, paths[1], directed=True)
        emit(issuer, paths[1], 'unknown')
        emit(issuer, paths[1] + '/child')
        emit(issuer, paths[1].rsplit('/', 1)[0])
        emit(issuer, '/another/' + groups[1].name)
        emit(issuer, paths[0], 'memory-used')
        barrier(issuer)
        # The broker binding, not the first issuer's unique name, governs
        # subsequent receipts. Only the latest report for a survivor applies.
        issuer.release_name(name)
        self.assertEqual(unrelated.request_name(name), dbus.bus.REQUEST_NAME_REPLY_PRIMARY_OWNER)
        issuer, unrelated = unrelated, issuer
        emit(unrelated, paths[1])
        barrier(unrelated)
        before = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        emit(issuer, paths[0])
        emit(issuer, paths[2], 'memory-used')
        barrier(issuer)
        self.assertTrue(all(p['exit'] is None and 'workloadOom' not in p for p in json.loads(self.cli('events'))['snapshot']['programs']))
        for pane, job in zip(panes[:2], jobs):
            self.kill_unit('work', job['target'], [job['pid']])
            self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], -signal.SIGKILL)
        # Once the workload is gone, no report may upgrade its unknown signal.
        emit(issuer, paths[1])
        barrier(issuer)
        cut = json.loads(self.cli('events'))
        self.kill_unit('owner', jobs[2]['target'], [owner])
        self.cli('events', '--after', cut['resume'], '--wait', '3000')
        now = {p['target']['pane']: p for p in json.loads(self.cli('events'))['snapshot']['programs']}
        self.assertNotIn('workloadOom', now[panes[1]])
        self.assertIsNone(now[panes[2]]['exit'])
        self.assertNotIn('workloadOom', now[panes[2]])
        workload = now[panes[0]]['workloadOom']
        terminal = now[panes[2]]['ownerLoss']['ownerOom']
        for fact, index, reason in [(workload, 0, 'memory-pressure'), (terminal, 2, 'memory-used')]:
            self.assertEqual(fact['invocation'], invocations[index])
            self.assertEqual(fact['oomd']['reason'], reason)
            self.assertGreaterEqual(int(fact['oomd']['receivedMs']), before)
            self.assertLessEqual(int(fact['oomd']['receivedMs']), int(fact['observedMs']))
            self.assertNotIn('kills', fact)
        explained = json.loads(self.cli('events', '--after', prior, '--explain'))['explanations']
        for reason in ('memory pressure', 'memory and swap use'):
            self.assertTrue(any('Targeted by systemd-oomd (' + reason + ')' in e['scope'] for e in explained))
        legacy = events.Events.connect(self, ['events.subscribe', 'run.oom', 'run.managed', 'run.interruptions'])
        self.assertNotIn('oomd', json.dumps(legacy(observe={'tab': None})['observation']['programs']))
        self.cli('journal')
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        saved = json.loads(self.cli('saved'))['checkpoint']
        first, second = saved['observedExits']
        lost, = saved['observedLosses']
        self.assertEqual(lost, dict(target=jobs[2]['target'], ownerLoss=now[panes[2]]['ownerLoss'], drained=False))
        limited = events.Events.connect(self, ['layout.saved', 'layout.exits', 'layout.losses', 'run.oom'])
        summary = limited(saved={})['saved']
        self.assertNotIn('ownerOom', summary['observedLosses'][0]['ownerLoss'])
        self.assertNotIn('workloadOom', summary['observedExits'][0])
        self.assertEqual(first['workloadOom'], workload)
        self.assertNotIn('workloadOom', second)
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_QT_CAPTURE=str(Path(capture).resolve()))
            sp.run([BIN / 'gentrix-qt-test', '--oomd-report', invocations[0], invocations[2]], cwd=self.root, env=env, check=True, timeout=20)
            self.assertEqual(self.cli('list'), '[]')

    def test_loss_after_exit_keeps_observed_result(self):
        pane = self.launch('--', '/bin/sh', '-c', 'exit 22')
        final = json.loads(self.cli('wait', pane, '3'))
        mark = json.loads(self.cli('output-cursor', pane))['resume']
        owner = json.loads(self.cli('memory', pane))['managed']['ownerPid']
        snap = json.loads(self.cli('events'))
        self.kill_unit('owner', final['target'], [owner])
        event, = json.loads(self.cli('events', '--after', snap['resume'], '--wait', '3000'))['events']
        last = event['activity']['program']
        self.assertEqual((last['exit'], last['eof']), (22, True))
        target = last['target']
        owner = target['instance']
        task = json.loads(self.cli('address', pane))['task']
        self.cli('task-state', 'none', '--instance', owner['boot'], owner['keeper'],
                 data=json.dumps(dict(task=task, target=target, state='settled')).encode(), failure='Denied')
        answer = self.cli('wait-output', '--observe', pane, '0', '--after', mark, failure='Offline')
        self.assertEqual(json.loads(answer), {'refused': 'offline'})
        self.assertIn('ownerLoss', last)
        for extra in ([], ['--exit']):
            answer = self.cli('wait', '--observe', pane, '0', *extra, failure='Offline')
            self.assertEqual(json.loads(answer), {'refused': 'offline'})
        live = json.loads(self.cli('health', '--redacted'))
        self.assertEqual(live['ownerLosses'], dict(total=1, withoutExit=0, withoutDrain=0))
        self.assertEqual(json.loads(self.cli('health', '--impact'))['tasks'], [])
        self.assertEqual((live['exited'], live['drained']), (1, 1))
        self.cli('journal')
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        saved = json.loads(self.cli('saved'))['checkpoint']
        self.assertEqual(saved['observedExits'], [dict(target=final['target'], code=22, drained=True)])
        self.assertEqual(saved['observedLosses'], [dict(target=final['target'], drained=True, ownerLoss=last['ownerLoss'])])
        cold = json.loads(self.cli('health', '--redacted'))
        self.assertEqual(cold['interruptedOwnerLosses'], live['ownerLosses'])
        self.assertEqual(cold['programs'], 0)

    @unittest.skipUnless(os.environ.get('GENTRIX_QT_CAPTURE'), 'requires native Qt test binary')
    def test_search_projection_and_project_jump_do_not_replace_a_lost_owner(self):
        self.interrupted_visit('--owner-jump')

    @unittest.skipUnless(os.environ.get('GENTRIX_QT_CAPTURE'), 'requires native Qt test binary')
    def test_lost_owner_return_points_and_task_positions_show_evidence_without_switching(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+j"="task.next"\n"alt+1"="task.1"\n"alt+2"="task.2"\n')
        self.interrupted_visit('--owner-history')

    def interrupted_visit(self, mode):
        origin = self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Other')
        pane = self.launch('--space', space, '--purpose', 'Twin', '--', '/bin/cat')
        sibling = self.cli('split', pane, 'right', '1', '--purpose', 'Twin', '--', '/bin/sh', '-c', 'echo surviving-cut; exec /bin/cat')
        self.cli('wait-output', sibling, '3', '--screen', 'surviving-cut')
        address, live = [json.loads(self.cli('address', p)) for p in (pane, sibling)]
        owner = json.loads(self.cli('memory', pane))['managed']['ownerPid']
        before = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_QT_CAPTURE=str(Path(os.environ['GENTRIX_QT_CAPTURE']).resolve()))
        ui = sp.Popen([BIN / 'gentrix-qt-test', mode, origin, json.dumps(address), live['task']],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(stop, ui)
        until(ui.stdout.fileno(), b'jump-reviewed')
        cursor = json.loads(self.cli('events'))['resume']
        self.kill_unit('owner', address['target'], [owner])
        event, = json.loads(self.cli('events', '--after', cursor, '--wait', '3000'))['events']
        self.assertIn('ownerLoss', event['activity']['program'])
        for entry in (address, live):
            scope = json.loads(self.cli('describe', '--examples', 'task:' + entry['task'],
                                        '--target', json.dumps(entry['target'])))['scope']
            self.assertEqual(scope['target'], entry['target'])
            self.assertTrue(scope['active'])
            self.assertEqual(scope['layoutRevision'], before['revision'])
            self.assertEqual(scope.get('ownerUnavailable', False), entry == address)
            self.assertNotIn('exit', scope)
        scan = json.loads(self.cli('processes', 'cat'))
        self.assertTrue(scan['incomplete'])
        self.assertEqual(scan['unavailable'], [address['task']])
        self.assertCountEqual([r['target']['pane'] for r in scan['results']], [origin, sibling])
        self.assertEqual((scan['eligible'], scan['scanned']), (3, 2))
        local = json.loads(self.cli('processes', '--space', before['space'], '--state', 'open'))
        self.assertFalse(local['incomplete'] or local.get('unavailable'))
        self.assertEqual((local['eligible'], local['scanned'], local['observed']), (1, 1, 1))
        self.assertEqual(local['results'][0]['target']['pane'], origin)
        (self.root / 'loss-observed').touch()
        result = ui.communicate(timeout=20)[0]
        self.assertEqual(ui.returncode, 0, result.decode())
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(self.cli('capture', origin), 'draft-intact')
        survivors = json.loads(self.cli('list'))['partial_inventory']['live']
        neighbor, = [s for s in survivors if s['target'] == live['target']]
        self.assertEqual(neighbor['grants']['writer']['generation'], '0')

    @unittest.skipUnless(os.environ.get('GENTRIX_QT_CAPTURE'), 'requires native Qt test binary')
    def test_removed_pane_wait_keeps_its_operation_when_the_owner_is_lost(self):
        done = self.launch('--', '/bin/sh', '-c', 'exit 19')
        final = json.loads(self.cli('wait', done, '3'))
        owner = json.loads(self.cli('memory', done))['managed']['ownerPid']
        live = self.cli('split', done, 'right', '1', '--', '/bin/cat')
        tab, = layout.Layout.tabs(self)
        fd, review, _ = layout.Layout.review(self, tab, done, command='close-pane', options=['--operation', OP])
        os.write(fd, f'close {done}\n'.encode())
        receipt = json.loads(review.communicate(timeout=4)[0])
        self.assertEqual(receipt['changed']['closed'], done)
        address = json.loads(self.cli('address', done))
        before = self.status(live)
        cut = json.loads(self.cli('events'))['resume']
        self.kill_unit('owner', final['target'], [owner])
        event, = json.loads(self.cli('events', '--after', cut, '--wait', '3000'))['events']
        self.assertIn('ownerLoss', event['activity']['program'])
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_QT_CAPTURE=str(Path(os.environ['GENTRIX_QT_CAPTURE']).resolve()))
        sp.run([BIN / 'gentrix-qt-test', '--removed-owner', json.dumps(address), live, OP],
               cwd=self.root, env=env, timeout=20, check=True)
        lookup = (self.root / 'removal-receipt').read_bytes()
        self.assertEqual(json.loads(self.cli('observe', data=lookup)),
                         dict(instance=final['target']['instance'], operation=OP, state='published', outcome=receipt))
        survivor, = json.loads(self.cli('list'))['partial_inventory']['live']
        self.assertEqual((survivor['target'], survivor['grants']), (before['target'], before['grants']))
        self.assertEqual(json.loads(self.cli('address', done)), address)

    @unittest.skipUnless(os.environ.get('GENTRIX_QT_CAPTURE'), 'requires native Qt test binary')
    def test_original_pane_keeps_recovery_and_neighbor_draft(self):
        self.owner_card(False)

    @unittest.skipUnless(os.environ.get('GENTRIX_QT_CAPTURE') and os.environ.get('GENTRIX_TEST_KEYRING'),
                         'requires native Qt test binary and an isolated test keyring')
    def test_lost_owner_card_keeps_only_checked_snapshot_metadata_separate_from_folder_identity(self):
        self.owner_card(True)

    @unittest.skipUnless(os.environ.get('GENTRIX_QT_CAPTURE') and os.environ.get('GENTRIX_TEST_KEYRING'),
                         'requires native Qt test binary and an isolated test keyring')
    def test_lost_owner_can_still_read_encrypted_text_when_focus_is_damaged(self):
        self.owner_card(True, damaged=True)

    def owner_card(self, protected, damaged=False):
        folder = self.root / 'original location'
        folder.mkdir()
        if not protected:
            (folder / 'proof.txt').write_text('private evidence')
            (self.root / 'separate copy').write_text('private evidence')
        pane = self.launch('--cwd', folder, '--', '/bin/sh', '-c', 'echo ready-to-interrupt; exec /bin/cat')
        neighbor = self.cli('split', pane, 'right', '1', '--', '/usr/bin/python3', '-c',
                            'print(input()[::-1], flush=True); input()')
        address = json.loads(self.cli('address', pane))
        owner = json.loads(self.cli('memory', pane))['managed']['ownerPid']
        other = self.status(neighbor)
        target = address['target']
        scope = ('task:' + address['task'], '--target', json.dumps(target))
        guard = ('--instance', target['instance']['boot'], target['instance']['keeper'])
        link = json.loads(self.cli('recovery-folder', 'review', *scope, *guard))
        self.cli('recovery-folder', 'save', link['review'], *guard, data=json.dumps(link['request']).encode())
        if protected:
            from archive import isolated_keyring
            isolated_keyring(self)
            self.cli('wait-output', pane, '3', '--screen', 'ready-to-interrupt')
            plan = json.loads(self.cli('archive', 'review', *scope))
            saved = json.loads(self.cli('archive', 'save', *scope, data=plan['review'].encode()))['id']
            row = plan['text']['screen'].split('\n').index('ready-to-interrupt')
            point = dict(frame=plan['text']['cut']['frame'], start=[9, row], end=[18, row], top=0, left=0)
            plan = json.loads(self.cli('archive', 'export', 'review', saved, self.root))
            self.cli('archive', 'export', 'save', saved, self.root, data=plan['review'].encode())
            self.cli('send', pane, data=b'later-frame\n')
            self.cli('wait-output', pane, '3', '--screen', 'later-frame')
            later = json.loads(self.cli('archive', 'review', *scope))
            second = json.loads(self.cli('archive', 'save', *scope, data=later['review'].encode()))['id']
            copy = self.root / 'later'
            copy.mkdir(mode=0o700)
            delta = int(later['text']['cut']['parsed']) - int(plan['cut']['parsed'])
            self.assertGreater(delta, 0)
            self.env['GENTRIX_TEST_DELTA'] = str(delta)
            export = json.loads(self.cli('archive', 'export', 'review', second, copy))
            self.cli('archive', 'export', 'save', second, copy, data=export['review'].encode())
            self.env['GENTRIX_TEST_DIRECT'] = saved
            if damaged:
                self.env['GENTRIX_TEST_DAMAGED_FOCUS'] = '1'
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_QT_CAPTURE=str(Path(os.environ['GENTRIX_QT_CAPTURE']).resolve()))
        ui = sp.Popen([BIN / 'gentrix-qt-test', '--owner-loss', json.dumps(address), neighbor],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(stop, ui)
        until(ui.stdout.fileno(), b'owner-visible')
        if protected:
            # The mark did not exist at startup. A live card needs the device's
            # current choice, not whatever this window restored on first launch.
            self.cli('recovery-focus', 'save', 'none', *scope, '--position', json.dumps(point))
            focus = self.root / 'state/gentrix-desktop/recovery-focus'
            if damaged:
                focus.write_bytes(b'torn')
            original = focus.read_bytes()
        folder.rename(self.root / 'moved')
        folder.mkdir()
        self.kill_unit('owner', address['target'], [owner])
        output = ui.communicate(timeout=20)[0]
        self.assertEqual(ui.returncode, 0, output.decode())
        if not protected:
            self.assertEqual((folder / 'proof.txt').read_text(), 'private evidence')
            self.assertEqual((self.root / 'separate copy').read_text(), 'private evidence')
            self.assertEqual(list((self.root / 'replacement').iterdir()), [])
        else:
            self.assertEqual(list(folder.iterdir()), [])
            self.assertCountEqual([e['id'] for e in json.loads(self.cli('archive', 'list'))['entries']], [saved, second])
            self.assertEqual(focus.read_bytes(), original)
        survivor, = json.loads(self.cli('list'))['partial_inventory']['live']
        self.assertEqual((other['pid'], other['target']), (survivor['pid'], survivor['target']))

    @unittest.skipUnless(os.environ.get('GENTRIX_QT_CAPTURE'), 'requires native Qt test binary')
    def test_loss_group_survives_empty_inventory_and_dismissal_never_hides_a_new_loss(self):
        space = self.cli('space-new', 'Other')
        writer = self.launch('--', '/usr/bin/python3', '-c', 'print(input()[::-1], flush=True); input()')
        panes = [writer, *(self.launch('--space', space, '--', '/bin/cat') for _ in range(3))]
        completed = self.launch('--space', space, '--', '/bin/true')
        self.assertEqual(json.loads(self.cli('wait', completed, '3'))['exit'], 0)
        panes.append(completed)
        placed = [json.loads(self.cli('address', pane)) for pane in panes]
        self.cli('park', placed[2]['tab'], '1', 'unlimited')
        owners = [json.loads(self.cli('memory', pane))['managed']['ownerPid'] for pane in panes]
        before = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_QT_CAPTURE=str(Path(os.environ['GENTRIX_QT_CAPTURE']).resolve()))
        def lose(index):
            self.kill_unit('owner', placed[index]['target'], [owners[index]])
        def start(mode):
            child = sp.Popen([BIN / 'gentrix-qt-test', '--grouped-recovery', mode, json.dumps(placed)],
                             cwd=self.root, env=env, stdout=sp.PIPE)
            self.addCleanup(stop, child)
            return child
        def done(child):
            output = child.communicate(timeout=20)[0]
            self.assertEqual(child.returncode, 0, output.decode())
        lose(4)  # A completed and drained terminal is evidence, not a new interruption.
        ui = start('live')
        until(ui.stdout.fileno(), b'writer-ready')
        lose(1)
        lose(2)
        until(ui.stdout.fileno(), b'snapshot-ready')
        lose(3)
        (self.root / 'third-lost').touch()
        done(ui)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        lose(0)
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('list'))['partial_inventory']['live'], [])
        done(start('reopened'))
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout'], before)

    def test_owner_loss_never_invents_an_exit(self):
        first, second = self.lose_owner()
        a, b = [s['target']['pane'] for s in (first, second)]
        self.assertTrue(json.loads(self.cli('resources'))['incomplete'])
        report = json.loads(self.cli('list'))['partial_inventory']
        self.assertEqual(report['unavailable'], [first['target']])
        self.assertEqual(report['live'][0]['pid'], second['pid'])
        self.assertEqual(events.Events.connect(self, ['run.inspect'])(list={}), {'refused': 'unsupported'})
        self.assertEqual(self.cli('wait', a, '3', failure='Offline'), '')
        self.assertEqual(self.cli('controls', a, failure='Offline'), '')
        self.assertEqual(json.loads(self.cli('controls', b))['target'], second['target'])
        task = json.loads(self.cli('address', a))['task']
        paths = json.loads(self.cli('jobs', 'task:' + task, '--folders', '--target', json.dumps(first['target'])))
        self.assertEqual(paths['starting'], str(self.root))
        for role in ('leader', 'foreground'):
            self.assertEqual(paths[role], {'state': 'unavailable'})
        for condition in (['--screen', 'absent'], ['--recent', '4', 'absent']):
            answer = self.cli('wait-output', '--observe', a, '0', *condition, failure='Offline')
            self.assertEqual(json.loads(answer), {'refused': 'offline'})
        for extra in ([], ['--exit']):
            answer = self.cli('wait', '--observe', a, '3', *extra, failure='Offline')
            self.assertEqual(json.loads(answer), {'refused': 'offline'})
        report = json.loads(self.cli('resources'))
        self.assertTrue(report['incomplete'])
        lost = next(t for t in report['tasks'] if t['target'] == first['target'])
        self.assertEqual(lost['unavailable'], 'owner')
        self.assertNotIn('exit', lost)
        self.assertNotIn('eof', lost)
        self.assertEqual(len(json.loads(self.cli('saved'))['checkpoint']['layout']['tabs']), 2)
        self.cli('send', b, data=b'live-input\n')
        self.cli('wait-output', b, '3', '--screen', 'tupni-evil')
        survivor, = json.loads(self.cli('list'))['partial_inventory']['live']
        self.assertEqual((survivor['pid'], survivor['target'], survivor['exit']), (second['pid'], second['target'], None))

    @unittest.skipUnless(os.environ.get('GENTRIX_QT_CAPTURE'), 'requires native Qt test binary')
    def test_native_coverage(self):
        first, second = self.lose_owner()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_QT_CAPTURE=str(Path(os.environ['GENTRIX_QT_CAPTURE']).resolve()))
        sp.run([BIN / 'gentrix-qt-test', '--managed-resources', json.dumps(first['target']), json.dumps(second['target'])],
               cwd=self.root, env=env, check=True, timeout=15)


if __name__ == '__main__':
    unittest.main()
