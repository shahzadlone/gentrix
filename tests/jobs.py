"""Observe Linux job control through the public CLI and independent child PIDs."""
import json
import os
from pathlib import Path
import subprocess
import time
import unittest

from runtime import LocalDesk, until


class Jobs(LocalDesk):
    def fifo(self, name):
        path = self.root / name
        os.mkfifo(path)
        fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        return fd

    def _program_fixture(self, native=False):
        self.space = self.cli('space-new', 'Programs')
        self.layout = json.loads(self.cli('tabs'))['layout']
        owner = self.layout['instance']
        self.guard = ('--instance', owner['boot'], owner['keeper'])
        self.preview = ('program-review', self.space, self.layout['revision'], '--stdin', *self.guard)
        self.folder = self.root / 'private working directory'
        self.folder.mkdir()
        (self.folder / 'glob match').touch()
        alias = self.root / 'private folder alias'
        alias.symlink_to(self.folder)
        self.record = self.root / 'launches'
        self.script = self.root / 'private reporter'
        self.script.write_text(f'''#!/usr/bin/python3
import json, os, sys
with open({str(self.record)!r}, 'a') as log:
    print(json.dumps([os.getpid(), os.getcwd(), sys.argv[1:]]), file=log)
print('reported-start', flush=True)
input()
''')
        self.script.chmod(0o700)
        self.program = self.root / 'private program alias'
        self.program.symlink_to('/usr/bin/python3' if native else self.script)
        self.arguments = ['', 'private-argument λ', ' "$HOME" ', '*', '$(touch expanded)', r'a\b', ';', '--review', '']
        args = [str(self.script), *self.arguments] if native else self.arguments
        self.source = dict(program=str(self.program), args=args, cwd=str(alias))
        self.body = json.dumps(self.source, ensure_ascii=False).encode()
        self.kind = 'native' if native else 'script'

    def _program_plan(self):
        plan = json.loads(self.cli(*self.preview, data=self.body))
        self.assertRegex(plan['operation'], r'^[0-9a-f]{32}$')
        self.assertRegex(plan['review'], r'^sha256:[0-9a-f]{64}$')
        self.assertEqual((plan['instance'], plan['space'], plan['spaceName'], plan['layout']),
                         (self.layout['instance'], self.space, 'Programs', self.layout['revision']))
        self.assertEqual(plan['source'], self.source)
        self.assertEqual((plan['executable'], plan['format'], plan['cwd']),
                         (str(self.program.resolve()), self.kind, str(self.folder)))
        return plan

    @staticmethod
    def _program_command(plan, *flags):
        owner = plan['instance']
        return ('allocate', *flags, owner['boot'], owner['keeper'], plan['space'], plan['layout'],
                '--program', plan['operation'], '--review', plan['review'])

    def _program_call(self, *args, data=b''):
        return subprocess.run([self.bin / 'gentrix', *args], input=data, capture_output=True,
                              cwd=self.root, env=self.env, timeout=10)

    def _program_denied(self, *args, data=b''):
        result = self._program_call(*args, data=data)
        self.assertGreater(result.returncode, 0, (args, result.stdout, result.stderr))
        return result

    def _no_program_started(self, layout):
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])
        self.assertFalse(self.record.exists())

    def _program_started(self, launch, anchor=None):
        target = launch['target']
        pane = target['pane']
        self.cli('wait-output', pane, '3', '--screen', 'reported-start')
        jobs = json.loads(self.cli('list'))
        if anchor is not None:
            original, = [job for job in jobs if job['target'] == anchor['target']]
            self.assertEqual(original['pid'], anchor['pid'])
            self.assertEqual(original['grants'], anchor['grants'])
            jobs.remove(original)
        status, = jobs
        self.assertEqual(status['target'], target)
        self.assertEqual(status['grants']['writer']['generation'], '0')
        address = json.loads(self.cli('address', pane))
        self.assertEqual(address['space'], self.space)
        folders = json.loads(self.cli('jobs', 'task:' + address['task'], '--folders', '--target', json.dumps(target)))
        self.assertEqual((folders['starting'], folders['leader']['cwd']), (str(self.folder), str(self.folder)))
        self.assertEqual([json.loads(line) for line in self.record.read_text().splitlines()],
                         [[status['pid'], str(self.folder), self.arguments]])
        self.assertFalse((self.folder / 'expanded').exists())

    def _program_private(self, *reports):
        for report in reports:
            for secret in (bytes(self.root), b'private-argument', b'private program alias', b'private folder alias'):
                self.assertNotIn(secret, report)

    def test_program_native_without_a_shell_starts_only_after_review(self):
        self._program_fixture(native=True)
        self.env['SHELL'] = str(self.root / 'missing shell')
        before = self.cli('journal'), self.cli('reminders')
        plan = self._program_plan()
        self.assertNotIn('interpreters', plan)
        self._no_program_started(self.layout)
        self.assertEqual((self.cli('journal'), self.cli('reminders')), before)
        self._program_denied('inspect', plan['operation'])
        launch = json.loads(self.cli(*self._program_command(plan), data=self.body))
        self.assertEqual(launch['operation'], plan['operation'])
        self._program_started(launch)

    def test_program_script_argv_receipt_and_announcement_are_bound_to_one_tab(self):
        self._program_fixture()
        self.env['SHELL'] = 'invalid relative shell'
        plan = self._program_plan()
        self._no_program_started(self.layout)
        result = self._program_call(*self._program_command(plan, '--announce'), data=self.body)
        self.assertEqual(result.returncode, 0, result.stderr)
        launch = json.loads(result.stdout)
        op = plan['operation']
        self.assertEqual(launch, dict(operation=op, target=launch['target']))
        self.assertEqual(json.loads(result.stderr), dict(launchPending=dict(
            operation=op, instance=plan['instance'], space=self.space, kind='tab')))
        self._program_started(launch)
        receipt = self.cli('receipt', op, *self.guard)
        outcome = dict(opened=launch['target'])
        self.assertEqual(json.loads(receipt)['outcome'], outcome)
        self.assertEqual(json.loads(self.cli('inspect', op)), outcome)
        reminders = self.cli('reminders')
        ticket, = json.loads(reminders)['reminders']
        self.assertEqual((ticket['operation'], ticket['instance'], ticket['space']), (op, plan['instance'], self.space))
        self._program_private(result.stdout, result.stderr, receipt.encode(), reminders.encode(),
                              (self.root / 'state/gentrix-desktop/reminders').read_bytes(),
                              self.cli('jobs', launch['target']['pane']).encode(), self.cli('events').encode())

    def _program_split_fixture(self, project=False):
        self._program_fixture()
        if project:
            token = json.loads(self.cli('project-review', self.folder))['review']
            key = self.cli('project-add', self.folder, token)
            pane = self.cli('project-open', key, self.space)
            del self.source['cwd']
            self.source['project'] = key
        else:
            pane = self.cli('open', '--space', self.space, '--', '/bin/cat')
        self.anchor = self.status(pane)
        self.layout = json.loads(self.cli('tabs'))['layout']
        tab, = self.layout['tabs']
        self.source['placement'] = dict(tab=tab['id'], anchor=self.anchor['target'],
                                        side='right', expected=tab['revision'])
        self.body = json.dumps(self.source).encode()
        self.preview = ('program-review', self.space, self.layout['revision'], '--stdin', *self.guard)

    def _program_split_ticket(self, plan):
        reminders = self.cli('reminders')
        ticket, = json.loads(reminders)['reminders']
        for key in ('operation', 'instance', 'space', 'layout'):
            self.assertEqual(ticket[key], plan[key])
        self.assertEqual(ticket['placement'], self.source['placement'])
        self.assertEqual(ticket.get('project'), self.source.get('project'))
        raw = (self.root / 'state/gentrix-desktop/reminders').read_bytes()
        self._program_private(reminders.encode(), raw)
        for report in (reminders.encode(), raw):
            self.assertNotIn(plan['review'].encode(), report)
        return reminders

    def _open_program_split(self):
        self.env['SHELL'] = 'invalid relative shell'
        plan = self._program_plan()
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.assertFalse(self.record.exists())
        result = self._program_call(*self._program_command(plan, '--announce'), data=self.body)
        self.assertEqual(result.returncode, 0, result.stderr)
        launch = json.loads(result.stdout)
        op = plan['operation']
        self.assertEqual(launch['operation'], op)
        self.assertEqual(json.loads(result.stderr), dict(launchPending=dict(
            operation=op, instance=plan['instance'], space=self.space, kind='split')))
        self._program_started(launch, self.anchor)
        target = launch['target']
        placement = self.source['placement']
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual((tab['id'], tab['root']), (placement['tab'], placement['anchor']))
        split, = tab['splits']
        self.assertEqual((split['anchor'], split['side'], split['target']),
                         (placement['anchor']['pane'], placement['side'], target))
        address = json.loads(self.cli('address', target['pane']))
        self.assertEqual(address.get('project'), self.source.get('project'))
        receipt = self.cli('receipt', op, *self.guard)
        self.assertEqual(json.loads(receipt)['outcome'], dict(opened=target))
        self.assertEqual(json.loads(self.cli('inspect', op)), dict(opened=target))
        self._program_private(result.stdout, result.stderr, receipt.encode())
        self._program_split_ticket(plan)

    def test_program_split_preserves_script_arguments_and_anchor(self):
        self._program_split_fixture()
        self._open_program_split()

    def test_program_project_split_requires_exact_binding_and_uses_root(self):
        other = self.root / 'other project'
        other.mkdir()
        key = self.cli('project-add', other, json.loads(self.cli('project-review', other))['review'])
        self._program_split_fixture(project=True)
        plan = self._program_plan()
        tab = dict(self.source, cwd=str(self.folder))
        del tab['placement']
        self._program_denied(*self.preview, data=json.dumps(tab).encode())
        unbound = self.source.copy()
        del unbound['project']
        for source in (unbound, dict(unbound, cwd=str(self.folder)), dict(self.source, project=key),
                       dict(self.source, project=None), dict(self.source, cwd=str(self.folder)),
                       dict(self.source, cwd=None)):
            with self.subTest(source=source):
                body = json.dumps(source).encode()
                self._program_denied(*self.preview, data=body)
                self._program_denied(*self._program_command(plan), data=body)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self._open_program_split()

    def test_program_split_refuses_invalid_or_changed_placement_and_stale_review(self):
        self._program_split_fixture()
        plan = self._program_plan()
        place = self.source['placement']
        anchor = place['anchor']
        for placement in (None, [], {}, dict(place, extra=True), dict(place, expected=1),
                          dict(place, anchor=None), dict(place, side='top'), dict(place, tab=None),
                          dict(place, anchor=dict(anchor, run='f' * 32)), dict(place, expected='2')):
            with self.subTest(placement=placement):
                body = json.dumps(dict(self.source, placement=placement)).encode()
                self._program_denied(*self.preview, data=body)
                self._program_denied(*self._program_command(plan), data=body)
        tab = self.source.copy()
        del tab['placement']
        for source in (dict(self.source, project=None),
                       {k: v for k, v in self.source.items() if k != 'cwd'}):
            self._program_denied(*self.preview, data=json.dumps(source).encode())
        for source in (tab, dict(self.source, placement=dict(place, side='left')),
                       dict(self.source, cwd=str(self.root))):
            self._program_denied(*self._program_command(plan), data=json.dumps(source).encode())
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.cli('space-new', 'Changed layout')
        current = json.loads(self.cli('tabs'))['layout']
        self._program_denied(*self.preview, data=self.body)
        for revision in (plan['layout'], current['revision']):
            self._program_denied(*self._program_command(dict(plan, layout=revision)), data=self.body)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], current)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.assertFalse(self.record.exists())

    def test_program_split_owner_refuses_a_replaced_project_root_after_announcement(self):
        from storage import blocked_dispatch
        self._program_split_fixture(project=True)
        plan = self._program_plan()
        with blocked_dispatch(self, *self._program_command(plan, '--announce'), data=self.body) as (client, read, size):
            self.folder.rename(self.root / 'previous')
            self.folder.mkdir()
            self.assertEqual(len(os.read(read, size)), size)
            self.assertNotEqual(client.wait(timeout=5), 0)
            self.assertEqual(client.stdout.read(), b'')
            self.assertIn(b'launchPending', os.read(read, size))
        self._program_denied('inspect', plan['operation'])
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.assertEqual([job['target'] for job in json.loads(self.cli('list'))], [self.anchor['target']])
        self.assertFalse(self.record.exists())

    def test_program_undispatched_project_split_cannot_finish_as_shell(self):
        from storage import blocked_dispatch
        self._program_split_fixture(project=True)
        plan = self._program_plan()
        op = plan['operation']
        with blocked_dispatch(self, *self._program_command(plan, '--announce'), data=self.body):
            reminders = self._program_split_ticket(plan)
        for folder in [(), ('--cwd', self.folder)]:
            self._program_denied('finish-review', op, *folder)
            self._program_denied('finish', op, plan['review'], *folder)
        self._program_denied('inspect', op)
        self.assertEqual(self.cli('reminders'), reminders)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.assertFalse(self.record.exists())

    def test_program_env_reviews_the_wrapper_not_its_delegate(self):
        self._program_fixture()
        self.script.write_text(self.script.read_text().replace('#!/usr/bin/python3', '#!/usr/bin/env python3'))
        plan = self._program_plan()
        self.assertEqual(plan['interpreters'], [
            dict(program='/usr/bin/env', executable=str(Path('/usr/bin/env').resolve()), argument='python3')])
        self._program_started(json.loads(self.cli(*self._program_command(plan), data=self.body)))

    def test_program_four_scripts_preserve_each_filename_and_literal_argument(self):
        self._program_fixture()
        first, second, reporter = (self.root / name for name in ('first', 'second', 'reporter'))
        alias = self.root / 'alias'
        alias.symlink_to(second)
        scripts = [self.script, first, second, reporter]
        arguments = ['outer  word\tend', None, 'inner\t two  words', '-B']
        chain = []
        for script, interpreter, argument in zip(scripts, [first, alias, reporter, Path('/usr/bin/python3')],
                                                 arguments, strict=True):
            script.write_text(f'#! \t{interpreter}\t {argument or ""} \t\n')
            script.chmod(0o700)
            chain.append(dict(program=str(interpreter), executable=str(interpreter.resolve()), argument=argument))
        with reporter.open('a') as out:
            out.write(f'''import json, os, sys
with open({str(self.record)!r}, 'w') as log:
    json.dump([sys.argv, [os.path.realpath(sys.argv[i]) for i in (0, 2, 3, 5)], sys.dont_write_bytecode], log)
print('reported-start', flush=True)
input()
''')
        plan = self._program_plan()
        self.assertEqual(plan['interpreters'], chain)
        launch = json.loads(self.cli(*self._program_command(plan), data=self.body))
        self.cli('wait-output', launch['target']['pane'], '3', '--screen', 'reported-start')
        argv, paths, no_bytecode = json.loads(self.record.read_text())
        self.assertTrue(no_bytecode)
        self.assertEqual(paths, list(map(str, reversed(scripts))))
        for i in (0, 2, 3, 5):
            self.assertRegex(argv[i], r'^/dev/fd/[0-9]+$')
        self.assertEqual([argv[1], argv[4], *argv[6:]], [arguments[2], arguments[0], *self.arguments])

    def test_program_review_refuses_invalid_interpreters_cycles_and_fifth_script(self):
        self._program_fixture()
        disabled = self.root / 'disabled'
        disabled.write_text('#!/bin/sh\n')
        disabled.chmod(0o600)
        cycle = self.root / 'cycle'
        cycle.write_text(f'#!{cycle}\n')
        cycle.chmod(0o700)
        next_path = '/bin/sh'
        for i in range(4):
            layer = self.root / f'layer{i}'
            layer.write_text(f'#!{next_path}\n')
            layer.chmod(0o700)
            next_path = layer
        for header in (b'#!/bin/sh', b'#!/bin/sh'.ljust(255) + b'\n'):
            self.script.write_bytes(header)
            self.assertEqual(self._program_plan()['interpreters'], [
                dict(program='/bin/sh', executable=str(Path('/bin/sh').resolve()), argument=None)])
        for header, reason in [
            (b'#! \t\n', 'invalid'), (b'#!bin/sh\n', 'invalid'), (b'#!/bin/sh\r\n', 'invalid'),
            (b'#!/bin/sh\0secret\n', 'invalid'), (b'#!/bin/sh'.ljust(256) + b'\n', 'unsupported'),
            (b'#!' + bytes(self.root / 'absent') + b'\n', 'missing'),
            (b'#!' + bytes(disabled) + b'\n', 'denied'),
            (b'#!' + bytes(cycle) + b'\n', 'unsupported'),
            (b'#!' + bytes(next_path) + b'\n', 'unsupported'),
        ]:
            with self.subTest(header=header):
                self.script.write_bytes(header + b'touch unexpected\n')
                result = self._program_denied(*self.preview, data=self.body)
                self.assertEqual(json.loads(result.stdout), dict(refused=reason))
                self._program_private(result.stdout, result.stderr)
        self._no_program_started(self.layout)
        self.assertFalse((self.folder / 'unexpected').exists())

    def test_program_approval_rejects_replaced_nested_interpreter_at_same_path(self):
        self._program_fixture()
        reporter = self.script.rename(self.root / 'reporter')
        wrapper = self.root / 'wrapper'
        wrapper.write_text(f'#!{reporter}\n')
        wrapper.chmod(0o700)
        self.script.write_text(f'#!{wrapper} private-argument\n')
        self.script.chmod(0o700)
        plan = self._program_plan()
        old = reporter.rename(self.root / 'old')
        reporter.write_bytes(old.read_bytes())
        reporter.chmod(0o700)
        result = self._program_denied(*self._program_command(plan), data=self.body)
        self._program_private(result.stdout, result.stderr)
        self._no_program_started(self.layout)

    def test_program_undispatched_reminder_cannot_finish_as_a_shell_or_replay_arguments(self):
        from storage import blocked_dispatch
        self._program_fixture()
        plan = self._program_plan()
        op = plan['operation']
        with blocked_dispatch(self, *self._program_command(plan, '--announce'), data=self.body):
            reminders = self.cli('reminders')
            ticket, = json.loads(reminders)['reminders']
            self.assertEqual(ticket['operation'], op)
        self._program_private(reminders.encode(), (self.root / 'state/gentrix-desktop/reminders').read_bytes())
        for folder in [(), ('--cwd', self.folder)]:
            self._program_denied('finish-review', op, *folder)
            self._program_denied('finish', op, plan['review'], *folder)
        self._program_denied('inspect', op)
        self.assertEqual(self.cli('reminders'), reminders)
        self._no_program_started(self.layout)

    def test_program_review_rejects_malformed_sources_and_unsupported_executables(self):
        self._program_fixture()
        plain = self.root / 'no interpreter'
        plain.write_text(f'touch {self.record}\n')
        plain.chmod(0o700)
        disabled = self.root / 'not executable'
        disabled.write_bytes(self.script.read_bytes())
        bad = [
            dict(args='--flag'), dict(args=None), dict(args=[1]), dict(args=[None]), dict(args=[''] * 257),
            dict(args=['bad\0arg']), dict(args=['bad\narg']), dict(args=['bad\x7farg']), dict(args=['bad\u202earg']),
            dict(program='python3'), dict(program=''), dict(program=[str(self.script)]), dict(program=str(self.folder)),
            dict(program=str(plain)), dict(program=str(disabled)), dict(program=str(self.root / 'missing')),
            dict(program='/' + 'a' * 4095), dict(cwd='.'), dict(cwd=''), dict(cwd=None), dict(cwd=str(self.script)),
            dict(cwd=str(self.root / 'missing')), dict(cwd='/' + 'a' * 4095),
        ]
        for field, mark in [('program', '\u2067'), ('cwd', '\n')]:
            path = self.root / ('bad' + mark)
            path.symlink_to(self.script if field == 'program' else self.folder)
            bad.append({field: str(path)})
        bodies = [b'', b'{', b'[]', self.body + b'\xff', self.body.ljust(32769)]
        bodies.extend(json.dumps(dict(self.source, **change)).encode() for change in bad)
        for body in bodies:
            with self.subTest(body=body[:130], size=len(body)):
                result = self._program_denied(*self.preview, data=body)
                self.assertEqual(set(json.loads(result.stdout)), {'refused'})
                self._program_private(result.stdout, result.stderr)
        self._no_program_started(self.layout)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def test_program_approval_rejects_mixed_identity_source_and_layout(self):
        self._program_fixture()
        plan, other = self._program_plan(), self._program_plan()
        self.assertNotEqual(plan['operation'], other['operation'])
        self.assertNotEqual(plan['review'], other['review'])
        for changes in [dict(operation=other['operation']), dict(review=other['review']),
                        dict(space=self.layout['space']), dict(instance=dict(plan['instance'], keeper='f' * 32)),
                        dict(instance=dict(plan['instance'], boot='e' * 32))]:
            with self.subTest(changes=changes):
                self._program_denied(*self._program_command(dict(plan, **changes)), data=self.body)
        for change in [dict(args=self.arguments[1:]), dict(args=['substituted']), dict(program='/bin/cat'),
                       dict(cwd=str(self.root))]:
            body = json.dumps(dict(self.source, **change)).encode()
            self._program_denied(*self._program_command(plan), data=body)
        self._program_denied(*self._program_command(plan))
        self._no_program_started(self.layout)
        self.cli('space-new', 'Layout changed')
        current = json.loads(self.cli('tabs'))['layout']
        self._program_denied(*self.preview, data=self.body)
        for revision in (plan['layout'], current['revision']):
            self._program_denied(*self._program_command(dict(plan, layout=revision)), data=self.body)
        self._no_program_started(current)

    def test_program_approval_rechecks_files_even_when_resolved_paths_are_unchanged(self):
        self._program_fixture()
        plan = self._program_plan()
        original = self.script.rename(self.root / 'old reporter')
        self.script.write_bytes(original.read_bytes())
        self.script.chmod(0o700)
        self._program_denied(*self._program_command(plan), data=self.body)
        self._no_program_started(self.layout)
        plan = self._program_plan()
        self.folder.rename(self.root / 'old directory')
        self.folder.mkdir()
        self._program_denied(*self._program_command(plan), data=self.body)
        self._no_program_started(self.layout)

    def test_program_competing_approvals_only_run_one_child(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        self._program_fixture()
        plans = [self._program_plan(), self._program_plan()] * 2
        ready = Barrier(len(plans), timeout=5)

        def approve(plan):
            ready.wait()
            return self._program_call(*self._program_command(plan), data=self.body)

        with ThreadPoolExecutor(len(plans)) as workers:
            results = list(workers.map(approve, plans))
        launches = []
        for result, plan in zip(results, plans, strict=True):
            if not result.returncode:
                launch = json.loads(result.stdout)
                self.assertEqual(launch['operation'], plan['operation'])
                launches.append(launch)
        self.assertTrue(launches, [result.stderr for result in results])
        for launch in launches:
            self.assertEqual(launch, launches[0])
        self._program_started(launches[0])

    def test_task_folders_follow_the_live_leaders_not_the_starting_folder(self):
        start = self.root / 'private start'
        shell = start / 'private shell'
        tool = shell / 'private tool'
        tool.mkdir(parents=True)
        pane = self.cli('open', '--cwd', start, '--', '/bin/sh', '-i', '-c', r'''
cd "private shell" || exit 1
/bin/sh -c 'cd "private tool" || exit 1
printf "\033]7;file://localhost/untrusted\007"
echo tool-ready; read next
cd -P .. || exit 2
echo tool-moved; read done'
cd ..; echo shell-ready; read finish
''')
        self.cli('wait-output', pane, '3', '--screen', 'tool-ready')
        address = json.loads(self.cli('address', pane))
        task, target = address['task'], address['target']
        status = self.status(pane)
        leader, fg = status['pid'], status['foreground']
        self.assertNotEqual(leader, fg)
        ticks = Path(f'/proc/{fg}/stat').read_bytes().rsplit(b')', 1)[1].split()[19].decode()

        def folders():
            view = json.loads(self.cli('jobs', 'task:' + task, '--folders', '--target', json.dumps(target)))
            self.assertEqual((view['task'], view['target'], view['starting']), (task, target, str(start)))
            return view['leader'], view['foreground']

        original = dict(state='observed', pid=leader, cwd=str(shell))
        foreground = dict(state='observed', pid=fg, cwd=str(tool), startedTicks=ticks)
        self.assertEqual(folders(), (original, foreground))
        for needle in (b'private shell', b'private tool'):
            report = json.loads(self.cli('search-folders', '--stdin', data=needle))
            row, = report['results']
            self.assertEqual((row['target'], row['leader'], row['foreground']), (target, original, foreground))
            self.assertEqual(report['unavailable'], 0)
        self.assertEqual(self.status(pane)['grants'], status['grants'])
        for args in [('jobs', pane), ('jobs', pane, '--foreground'), ('list',), ('tabs',), ('events',)]:
            self.assertNotIn(str(self.root), self.cli(*args))

        # A non-UTF-8 cwd cannot be reported. Never substitute another process's folder.
        os.rename(tool, bytes(shell) + b'/\xff')
        current, unavailable = folders()
        self.assertEqual(current, original)
        self.assertEqual(unavailable['state'], 'unavailable')
        self.assertIsNone(unavailable.get('cwd'))
        report = json.loads(self.cli('search-folders', '--stdin', data=b'private tool'))
        self.assertEqual((report['eligible'], report['scanned'], report['unavailable']), (1, 1, 1))
        self.assertEqual(report['results'], [])
        self.cli('send', pane, data=b'next\n')
        self.cli('wait-output', pane, '3', '--screen', 'tool-moved')
        self.assertEqual(folders(), (original, dict(foreground, cwd=str(shell))))
        self.cli('send', pane, data=b'done\n')
        self.cli('wait-output', pane, '3', '--screen', 'shell-ready')
        current, same = folders()
        self.assertEqual(current, dict(original, cwd=str(start)))
        self.assertEqual(same['state'], 'same')
        self.assertIsNone(same.get('cwd'))
        self.cli('send', pane, data=b'finish\n')
        self.cli('wait', pane, '3')
        for ended in folders():
            self.assertEqual(ended['state'], 'exited')
            self.assertIsNone(ended.get('cwd'))

    def test_task_folders_require_an_exact_pin_and_negotiated_private_read(self):
        from events import Events
        physical = self.root / 'private physical'
        physical.mkdir()
        alias = self.root / 'alias'
        alias.symlink_to(physical)
        peer = self.cli('open', '--', '/bin/cat')
        other = json.loads(self.cli('address', peer))
        space = other['space']
        plan = json.loads(self.cli('directory-review', space, '--cwd', alias))
        owner = plan['instance']
        launch = json.loads(self.cli('allocate', owner['boot'], owner['keeper'], space, plan['layout'],
                                     '--cwd', alias, '--review', plan['review']))
        target = launch['target']
        pane = target['pane']
        address = json.loads(self.cli('address', pane))
        task = address['task']
        query = dict(task=task, target=target)
        with self.assertRaises(EOFError):
            Events.connect(self, ['task.resolve', 'run.resources'])(starting_folder=query)
        rpc = Events.connect(self, ['run.folders'])
        expected = dict(query, starting=str(physical))
        self.assertEqual(rpc(starting_folder=query), {'starting_folder': expected})
        for stale in [dict(query, task=other['task']), dict(query, target=dict(target, occupant='2'))]:
            self.assertEqual(rpc(starting_folder=stale), {'refused': 'stale'})
            refused = self.cli('jobs', 'task:' + stale['task'], '--folders', '--target',
                               json.dumps(stale['target']), failure='Stale')
            self.assertEqual(json.loads(refused), {'refused': 'stale'})
        self.cli('jobs', pane, '--folders', '--target', json.dumps(target), failure='Gentrix')
        self.cli('jobs', 'task:' + task, '--folders', failure='Gentrix')

        self.cli('park', address['tab'], address['tabRevision'], 'unlimited')
        before = self.status(pane)
        moved = physical.rename(self.root / 'renamed')
        view = json.loads(self.cli('jobs', 'task:' + task, '--folders', '--target', json.dumps(target)))
        self.assertEqual(view['starting'], str(physical))
        self.assertEqual(view['leader'], dict(state='observed', pid=before['pid'], cwd=str(moved)))
        self.assertEqual(rpc(starting_folder=query), {'starting_folder': expected})
        self.assertEqual(self.status(pane)['grants'], before['grants'])

    def test_scratch_collection_uses_exact_launch_not_cwd_folder_name_or_receipt_history(self):
        from events import Events
        space = self.cli('space-new', 'Experiment')
        source = self.scratch_source(self.root)
        _, operation, root = source
        ordinary = self.cli('open', '--space', space, '--cwd', root, '--', '/bin/cat')
        task = self.scratch_task(space, source)
        here, other = [json.loads(self.cli('address', p)) for p in (task, ordinary)]
        pin = dict(task=here['task'], target=here['target'])
        direct = ('jobs', 'task:' + pin['task'], '--scratch', '--target', json.dumps(pin['target']))
        with self.assertRaises(EOFError):
            Events.connect(self, ['run.folders'])(scratch_folder=pin)
        rpc = Events.connect(self, ['run.scratch'])
        self.assertEqual(rpc(scratch_folder=dict(pin, task=other['task'])), {'refused': 'stale'})
        self.assertEqual(rpc(scratch_folder=dict(pin, target=dict(pin['target'], occupant='2'))), {'refused': 'stale'})
        sample = json.loads(self.cli(*direct))
        self.assertEqual(sample, rpc(scratch_folder=pin)['scratch_folder'])
        self.assertEqual(sample['folder']['operation'], operation)
        self.assertEqual(sample['folder']['starting'], root)
        with self.assertRaises(EOFError):
            rpc(starting_folder=pin)
        self.assertIsNone(json.loads(self.cli('jobs', 'task:' + other['task'], '--scratch', '--target', json.dumps(other['target'])))['folder'])
        self.cli('send', task, data=b'cd ..; echo MOVED-THERE\n')
        self.cli('wait-output', task, '3', '--screen', 'MOVED-THERE')
        (self.root / 'state/gentrix-desktop/scratch-folders').unlink()
        os.rename(root, self.root / 'moved')
        os.mkdir(root)
        self.assertEqual(json.loads(self.cli(*direct)), sample)
        self.assertNotIn(operation, self.cli('tabs'))
        self.assertNotIn(root, self.cli('list'))
        self.assertNotIn(operation, self.cli('search'))
        scan = ['search-folders', '--scratch', '--stdin', '--space', space]
        book = json.loads(self.cli(*scan, data=b'Scratch-'))
        self.assertEqual((book['eligible'], book['scanned'], book['limited']), (2, 2, False))
        self.assertEqual(book['host'], os.uname().nodename.lower())
        self.assertEqual(book['results'], [dict(pin, space=space, tab=here['tab'], starting=root, operation=operation, parked=False, ended=False)])
        self.assertEqual(json.loads(self.cli(*scan, data=b'scratch-'))['results'], [])
        self.assertEqual(json.loads(self.cli(*scan, '--tab', other['tab'], data=b'Scratch-'))['results'], [])
        self.cli('park', here['tab'], here['tabRevision'], 'unlimited')
        self.assertEqual(json.loads(self.cli(*scan, '--layout', book['revision'], data=b'Scratch-', failure='Stale')), {'refused': 'stale'})
        self.assertEqual(json.loads(self.cli(*scan, '--state', 'open', data=b'Scratch-'))['results'], [])
        held, = json.loads(self.cli(*scan, '--state', 'parked', data=b'Scratch-'))['results']
        self.assertEqual(held, dict(book['results'][0], parked=True))

    def test_retained_scratch_is_pinned_bounded_and_does_not_follow_entries_or_read_contents(self):
        source = self.scratch_source(self.root)
        folder = Path(source[2])
        space = json.loads(self.cli('tabs'))['layout']['space']
        pane = self.scratch_task(space, source)
        ordinary = self.cli('open', '--cwd', folder, '--', '/bin/cat')
        before = self.status(pane)
        def inspect(pane, **overrides):
            address = json.loads(self.cli('address', pane))
            owner = address['target']['instance']
            target = dict(address['target'], **overrides)
            return ('scratch', 'retained', address['tab'], address['tabRevision'], '--target', json.dumps(target),
                    '--instance', owner['boot'], owner['keeper'])
        read = inspect(pane)
        self.assertIsNone(json.loads(self.cli(*inspect(ordinary)))['folder'])
        self.assertEqual(json.loads(self.cli(*read))['folder'], dict(starting=str(folder), operation=source[1], gitMarker=False,
                                                                     entries=[], limited=False))
        (folder / 'private\nline').write_text('secret-body')
        (folder / 'nested').mkdir()
        (folder / 'nested' / 'secret-child').touch()
        (folder / 'link').symlink_to(self.root / 'other-private-folder')
        (folder / '.hidden').touch()
        (folder / os.fsdecode(b'\xff')).touch()
        os.mkfifo(folder / 'pipe')
        self.cli('send', pane, data=b'cd ..; echo left-origin\n')
        self.cli('wait-output', pane, '3', '--screen', 'left-origin')
        (self.root / 'state/gentrix-desktop/scratch-folders').unlink()
        result = self.cli(*read)
        for private in ('secret-body', 'secret-child', 'other-private-folder'):
            self.assertNotIn(private, result)
        report = json.loads(result)
        self.assertEqual(report['target'], before['target'])
        self.assertEqual(report['folder']['entries'], [dict(kind='file', name='.hidden'), dict(kind='link', name='link'),
                         dict(kind='directory', name='nested'), dict(kind='special', name='pipe'),
                         dict(kind='file', name='private\nline'), dict(kind='file', bytes='/w==')])
        marker = folder / '.git'
        marker.symlink_to('missing')
        marked = json.loads(self.cli(*read))['folder']
        self.assertEqual(marked, dict(report['folder'], gitMarker=True))
        marker.unlink()
        (self.root / '.git').mkdir()
        self.assertEqual(json.loads(self.cli(*read))['folder'], marked)
        for index in range(122):
            (folder / str(index)).touch()
        exact = json.loads(self.cli(*read))['folder']
        self.assertEqual((len(exact['entries']), exact['limited']), (128, False))
        (folder / 'overflow').touch()
        full = json.loads(self.cli(*read))['folder']
        self.assertEqual((len(full['entries']), full['limited']), (128, True))
        self.assertEqual(self.status(pane)['pid'], before['pid'])
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])

    def test_retained_scratch_never_substitutes_another_job_tab_or_directory(self):
        source = self.scratch_source(self.root)
        space = json.loads(self.cli('tabs'))['layout']['space']
        folder = Path(source[2])
        pane = self.scratch_task(space, source)
        other = self.scratch_task(space, source)
        address = json.loads(self.cli('address', pane))
        owner = address['target']['instance']
        def sample(rev='1', target=address['target'], failure='Stale'):
            out = json.loads(self.cli('scratch', 'retained', address['tab'], rev, '--target', json.dumps(target),
                                      '--instance', owner['boot'], owner['keeper'], failure=failure))
            if failure:
                self.assertEqual(out, {'refused': failure.lower()})
            else:
                return out['folder']
        sample(target=json.loads(self.cli('address', other))['target'])
        sample(target=dict(address['target'], occupant='2'))
        sample('01', failure='Invalid')
        kept = folder.rename(self.root / 'kept')
        sample(failure='Missing')
        folder.mkdir()
        (folder / 'different').touch()
        sample()
        (folder / 'different').unlink()
        folder.rmdir()
        folder.symlink_to(kept)
        sample()
        folder.unlink()
        kept.rename(folder)
        (folder / 'kept').touch()
        self.cli('park', address['tab'], '1', 'unlimited')
        sample()
        self.assertEqual(sample('2', failure=None)['entries'], [dict(kind='file', name='kept')])

    def test_folder_search_scopes_before_literal_matching_and_keeps_all_task_hits(self):
        space = self.cli('space-new', 'Lab')
        shared = self.root / 'Shared folder'
        private = self.root / 'unrelated-private'
        shared.mkdir()
        private.mkdir()
        first = self.cli('open', '--space', space, '--cwd', shared, '--', '/bin/cat')
        second = self.cli('split', first, 'right', '1', '--cwd', shared, '--', '/bin/cat')
        other = self.cli('open', '--space', space, '--purpose', 'private-label', '--cwd', private, '--', '/bin/cat')
        held = self.cli('open', '--space', space, '--cwd', shared, '--', '/bin/cat')
        self.cli('open', '--cwd', shared, '--', '/bin/cat')
        address = json.loads(self.cli('address', held))
        self.cli('park', address['tab'], address['tabRevision'], 'unlimited')
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        pin = ('--layout', layout['revision'], '--instance', owner['boot'], owner['keeper'])
        grants = [self.status(p)['grants'] for p in (first, second, other, held)]

        def sample(state, query, count, expected, tab=None):
            args = ['search-folders']
            if query is not None:
                args.append('--stdin')
            args.extend(['--space', space])
            if tab:
                args.extend(['--tab', tab])
            if state:
                args.extend(['--state', state])
            raw = self.cli(*args, *pin, data=query or b'')
            self.assertNotIn('private-label', raw)
            if other not in expected:
                self.assertNotIn(str(private), raw)
            report = json.loads(raw)
            self.assertEqual((report['space'], report['state']), (space, state))
            self.assertEqual(report.get('tab'), tab)
            self.assertEqual((report['instance'], report['revision']), (owner, layout['revision']))
            self.assertEqual((report['eligible'], report['scanned'], report['unavailable']), (count, count, 0))
            self.assertFalse(report['limited'])
            self.assertEqual([row['target']['pane'] for row in report['results']], expected)
            for row, pane in zip(report['results'], expected, strict=True):
                location = json.loads(self.cli('address', pane))
                for key in ('task', 'target', 'tab', 'space'):
                    self.assertEqual(row[key], location[key])
                self.assertEqual((row['parked'], row['ended']), (pane == held, False))
                self.assertEqual(row['starting'], str(private if pane == other else shared))
                self.assertEqual(row['leader']['cwd'], row['starting'])
                self.assertEqual(row['foreground'], {'state': 'same'})

        sample('open', b'Shared fold', 3, [first, second])
        split = json.loads(self.cli('address', second))['tab']
        sample('open', None, 2, [first, second], split)
        sample(None, b'unrelated-private', 2, [], split)
        sample('parked', None, 1, [held], address['tab'])
        sample('parked', None, 1, [held])
        sample('ended', None, 0, [])
        sample(None, None, 4, [first, second, other, held])
        for query in (b'shared folder', b'Shared folder ', b'private-label', b'observed', address['task'].encode()):
            sample(None, query, 4, [])
        self.assertEqual([self.status(p)['grants'] for p in (first, second, other, held)], grants)
        self.assertEqual(json.loads(self.cli('search', 'Shared folder'))['results'], [])

    def test_folder_search_rejects_invalid_or_stale_scope_without_private_output(self):
        path = self.root / 'private-path'
        path.mkdir()
        pane = self.cli('open', '--cwd', path, '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        space = layout['space']
        self.cli('park', json.loads(self.cli('address', pane))['tab'], '1', 'unlimited')
        for bad in [('--space',), ('--state', 'removed'), ('--state', 'open', '--state', 'parked'),
                    ('--space', space, '--space', space), ('--layout', '01'), ('--stdin', '--stdin'),
                    ('--recent', '2'), ('--command',), ('--output',)]:
            self.assertEqual(self.cli('search-folders', *bad, failure='Gentrix'), '')
        for args, reason in [(('--layout', layout['revision']), 'Stale'),
                             (('--instance', layout['instance']['boot'], 'f' * 32), 'Stale'),
                             (('--space', 'a' * 32), 'Missing')]:
            refused = self.cli('search-folders', '--stdin', *args, data=bytes(path), failure=reason)
            self.assertEqual(json.loads(refused), {'refused': reason.lower()})
        for flags, data in [([path], b''), (['--stdin'], b''), (['--stdin'], bytes(path) + b'\n'),
                            (['--stdin'], bytes(path) + b'\xff'), (['--stdin'], bytes(path) + b'a' * 4096)]:
            result = subprocess.run([self.bin / 'gentrix', 'search-folders', *flags], cwd=self.root,
                                    env=self.env, input=data, capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b'')
            self.assertNotIn(bytes(path), result.stderr)

    def test_shell_job_groups_and_private_arguments(self):
        background = self.fifo('background')
        foreground = self.fifo('foreground')
        release = self.fifo('release')
        # The foreground helper starts a grandchild from a non-leader thread.
        # Both helpers report their actual PIDs before blocking for input.
        (self.root / 'private-script.py').write_text(r'''
import os, subprocess, sys, threading
assert os.environ['SECRET'] == 'private-environment'
with open('/proc/self/comm', 'wb') as comm:
    comm.write(b'private)\n\xff')

def launch():
    with subprocess.Popen(['/bin/cat'], stdin=subprocess.PIPE) as child:
        with open('foreground', 'w') as ready:
            print(os.getpid(), child.pid, file=ready)
        child.communicate(('retained-' + input() + '\n').encode())

if sys.argv[1] == 'background':
    with open('background', 'w') as ready:
        print(os.getpid(), file=ready)
    input()
else:
    thread = threading.Thread(target=launch)
    thread.start()
    thread.join()
''')
        pane = self.cli('open', '--', '/bin/sh', '-i', '-c', '''
export SECRET=private-environment
/usr/bin/python3 private-script.py background private-argument < release & bg=$!
/usr/bin/python3 private-script.py foreground private-argument
wait "$bg"
exit 23
''')
        bg = int(until(background, b'\n'))
        fg, grandchild = map(int, until(foreground, b'\n').split())
        leader = self.status(pane)['pid']
        raw = self.cli('jobs', pane)
        self.assertNotIn('private', raw)
        self.assertNotIn(str(self.root), raw)
        tree = json.loads(raw)
        self.assertFalse(tree['incomplete'], tree)
        status = tree['status']
        self.assertEqual(status['target']['pane'], pane)
        self.assertEqual(status['pid'], leader)
        self.assertEqual(status['foreground'], os.getpgid(fg))
        self.assertNotEqual(status['foreground'], os.getpgid(bg))
        expected = {leader: self.keeper.pid, fg: leader, bg: leader, grandchild: fg}
        self.assertCountEqual([p['pid'] for p in tree['processes']], expected.keys())
        for process in tree['processes']:
            pid = process['pid']
            proc = Path('/proc') / str(pid)
            self.assertEqual(process['parent'], expected[pid])
            self.assertEqual(process['group'], os.getpgid(pid))
            self.assertEqual(process['session'], leader)
            self.assertEqual(process['executable'], (proc / 'exe').readlink().name)
            self.assertRegex(process['state'], '^[A-Za-z]$')
            ticks = (proc / 'stat').read_bytes().rsplit(b')', 1)[1].split()[19]
            self.assertEqual(process['startedTicks'], ticks.decode())

        self.assertNotIn('sample', tree)
        self.assertTrue(all('usage' not in p for p in tree['processes']))
        task = 'task:' + json.loads(self.cli('address', pane))['task']
        raw = self.cli('jobs', task, '--foreground', '--target', json.dumps(status['target']))
        self.assertNotIn('private', raw)
        self.assertNotIn(str(self.root), raw)
        focus = json.loads(raw)
        self.assertFalse(focus['incomplete'])
        self.assertEqual(focus['status']['foreground'], os.getpgid(fg))
        self.assertEqual([p['pid'] for p in focus['processes']], [leader, fg, grandchild])
        self.assertEqual([p['parent'] for p in focus['processes'][1:]], [leader, fg])
        def counters(pid):
            fields = Path(f'/proc/{pid}/stat').read_bytes().rsplit(b')', 1)[1].split()
            return [int(fields[i]) for i in (11, 12, 21)]
        before = {pid: counters(pid) for pid in expected}
        start = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        raw = self.cli('jobs', task, '--resources', '--target', json.dumps(status['target']))
        end = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        self.assertNotIn('private', raw)
        self.assertNotIn(str(self.root), raw)
        resources = json.loads(raw)
        self.assertFalse(resources['incomplete'])
        sample = resources['sample']
        self.assertTrue(start <= int(sample['startMs']) <= int(sample['endMs']) <= end)
        self.assertEqual(sample['pageBytes'], os.sysconf('SC_PAGE_SIZE'))
        self.assertEqual(sample['ticksPerSecond'], os.sysconf('SC_CLK_TCK'))
        self.assertCountEqual([p['pid'] for p in resources['processes']], expected.keys())
        for process in resources['processes']:
            pid = process['pid']
            self.assertEqual(process['parent'], expected[pid])
            values = [int(process['usage'][k]) for k in ('userTicks', 'systemTicks', 'residentPages')]
            for low, observed, high in zip(before[pid], values, counters(pid)):
                self.assertLessEqual(min(low, high), observed)
                self.assertLessEqual(observed, max(low, high))
        self.assertEqual(self.status(pane)['grants'], status['grants'])
        wrong = dict(status['target'], occupant='2')
        self.cli('jobs', task, '--resources', '--target', json.dumps(wrong), failure='Stale')
        self.cli('jobs', task, '--foreground', '--target', json.dumps(wrong), failure='Stale')
        from events import Events
        rpc = Events.connect(self, ['run.resources'])
        self.assertEqual(rpc(resources={'target': wrong}), {'refused': 'stale'})
        self.assertEqual(rpc(resources={'target': status['target']})['processes']['status']['target'],
                         status['target'])

        other = self.cli('open', '--purpose', 'python3', '--', '/bin/cat')
        self.assertNotIn('processes', json.loads(self.cli('search', 'python3'))['results'][0])

        # Bracket the desk scan with independent kernel counters while both
        # jobs are blocked on their separate inputs.
        peer = self.status(other)
        before = {pid: counters(pid) for pid in [*expected, peer['pid']]}
        start = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        raw = self.cli('resources')
        end = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        after = {pid: counters(pid) for pid in before}
        for secret in ('private', str(self.root), 'python3', 'executable', 'grants', 'purpose'):
            self.assertNotIn(secret, raw)
        report = json.loads(raw)
        self.assertFalse(report['incomplete'])
        self.assertEqual(report['instance'], status['target']['instance'])
        self.assertEqual(report['revision'], json.loads(self.cli('tabs'))['layout']['revision'])
        self.assertCountEqual([r['target'] for r in report['tasks']], [status['target'], peer['target']])
        for row in report['tasks']:
            source = row['target']['pane']
            address = json.loads(self.cli('address', source))
            for key in ('task', 'target', 'space', 'tab', 'tabRevision'):
                self.assertEqual(row[key], address[key])
            self.assertEqual(row['state'], 'open')
            self.assertFalse(row['incomplete'])
            unit = row['sample']
            self.assertTrue(start <= int(unit['startMs']) <= int(unit['endMs']) <= end)
            self.assertEqual(unit['ticksPerSecond'], os.sysconf('SC_CLK_TCK'))
            self.assertEqual(unit['pageBytes'], os.sysconf('SC_PAGE_SIZE'))
            pids = expected if source == pane else [peer['pid']]
            self.assertEqual(row['processes'], len(pids))
            for key, fields, scale in [('cpuTicks', (0, 1), 1), ('residentBytes', (2,), unit['pageBytes'])]:
                low, high = [sum(bound(before[p][i], after[p][i]) for p in pids for i in fields)
                             for bound in (min, max)]
                self.assertIsInstance(row[key], str)
                self.assertLessEqual(low * scale, int(row[key]))
                self.assertLessEqual(int(row[key]), high * scale)
        self.assertEqual(self.status(other)['grants'], peer['grants'])
        scan = json.loads(self.cli('processes', 'pYthON'))
        self.assertFalse(scan['limited'] or scan['incomplete'])
        self.assertEqual(scan['observed'], 5)
        self.assertNotIn('private', str(scan))
        self.assertNotIn(str(self.root), str(scan))
        group, = scan['results']
        self.assertEqual(group['target'], status['target'])
        self.assertEqual(group['foreground'], os.getpgid(fg))
        self.assertCountEqual([p['pid'] for p in group['processes']], [fg, bg])
        self.assertEqual(json.loads(self.cli('processes', 'private-argument'))['results'], [])
        self.assertEqual(json.loads(self.cli('processes', 'private-script.py'))['results'], [])
        both = json.loads(self.cli('processes', 'cat'))['results']
        self.assertCountEqual([hit['target']['pane'] for hit in both], [pane, other])
        only, = json.loads(self.cli('processes', str(grandchild)))['results']
        self.assertEqual(only['target'], status['target'])
        self.assertEqual(only['processes'][0]['pid'], grandchild)
        self.assertEqual(self.status(pane)['grants'], status['grants'])

        os.write(release, b'done\n')
        self.cli('send', pane, data=b'output\n')
        self.cli('wait', pane, '3')
        ended = json.loads(self.cli('jobs', pane))
        self.assertEqual(ended['status']['exit'], 23)
        self.assertTrue(ended['status']['eof'])
        self.assertEqual(ended['processes'], [])
        self.assertEqual(json.loads(self.cli('jobs', task, '--foreground')), ended)
        self.assertIn('retained-output', self.cli('capture', pane))
        after = json.loads(self.cli('jobs', pane, '--resources'))
        self.assertEqual(after['processes'], [])
        self.assertEqual(after['status']['exit'], 23)
        self.assertTrue(after['status']['eof'])
        self.assertFalse(after['incomplete'])
        self.assertFalse(json.loads(self.cli('processes', str(leader)))['results'])
        self.assertEqual(json.loads(self.cli('processes'))['observed'], 1)
        record = json.loads(self.cli('address', other))
        self.cli('park', record['tab'], '1', 'unlimited')
        held = self.status(other)
        owner = held['target']['instance']
        parked, = json.loads(self.cli('processes', 'cat', '--instance', owner['boot'], owner['keeper']))['results']
        self.assertTrue(parked['parked'])
        self.assertEqual(parked['target'], held['target'])
        self.cli('processes', '--instance', owner['boot'], '1' * 32, failure='Stale')
        report = json.loads(self.cli('resources', '--instance', owner['boot'], owner['keeper']))
        finished, parked = sorted(report['tasks'], key=lambda r: r['state'])
        self.assertEqual((parked['target'], parked['task'], parked['state'], parked['tabRevision']),
                         (held['target'], record['task'], 'parked', '2'))
        self.assertEqual(parked['processes'], 1)
        self.assertEqual((finished['target'], finished['state'], finished['exit'], finished['eof']),
                         (status['target'], 'open', 23, True))
        self.assertEqual((finished['processes'], finished['cpuTicks'], finished['residentBytes']),
                         (0, '0', '0'))
        self.cli('resources', '--instance', owner['boot'], '1' * 32, failure='Stale')
        self.assertEqual(self.status(other)['grants'], held['grants'])

    def test_process_scope_counts_only_requested_trees_before_name_or_pid_filtering(self):
        space = self.cli('space-new', 'Lab')
        empty = self.cli('space-new', 'Vacant')
        home = self.cli('open', '--', '/bin/cat')
        first = self.cli('open', '--space', space, '--', '/bin/cat')
        second = self.cli('split', first, 'right', '1', '--', '/bin/cat')
        held = self.cli('open', '--space', space, '--', '/bin/cat')
        place = json.loads(self.cli('address', held))
        self.cli('park', place['tab'], '1', 'unlimited')
        layout = json.loads(self.cli('tabs'))['layout']
        before = [self.status(p)['grants'] for p in (home, first, second, held)]
        def sample(query, where, state, expected, matched, tab=None):
            args = ['processes', query]
            if where:
                args += ['--space', where]
            if tab:
                args += ['--tab', tab]
            if state:
                args += ['--state', state]
            report = json.loads(self.cli(*args, '--layout', layout['revision']))
            self.assertEqual((report['space'], report['state']), (where, state))
            self.assertEqual(report.get('tab'), tab)
            self.assertEqual((report['eligible'], report['scanned'], report['observed']), (expected,) * 3)
            self.assertFalse(report['limited'] or report['incomplete'])
            self.assertEqual([r['target']['pane'] for r in report['results']], matched)
        sample('cat', space, 'open', 2, [first, second])
        sample('cat', space, 'parked', 1, [held])
        sample('cat', layout['space'], None, 1, [home])
        sample(str(self.status(home)['pid']), space, None, 3, [])
        sample(str(self.status(second)['pid']), None, 'open', 3, [second])
        sample('cat', empty, None, 0, [])
        tab = json.loads(self.cli('address', first))['tab']
        sample('cat', None, None, 2, [first, second], tab)
        sample(str(self.status(held)['pid']), space, 'open', 2, [], tab)
        sample('cat', space, 'parked', 1, [held], place['tab'])
        for flags in [('--space', layout['space'], '--tab', tab), ('--tab', tab, '--state', 'parked'),
                      ('--tab', place['tab'], '--state', 'open')]:
            self.assertEqual(json.loads(self.cli('processes', *flags, failure='Stale')), {'refused': 'stale'})
        self.cli('processes', '--tab', 'f' * 32, failure='Missing')
        self.assertFalse(json.loads(self.cli('processes', '--', '--state', '--space', space))['results'])
        for bad in [('--space',), ('--state', 'ended'), ('--state', 'open', '--state', 'parked'),
                    ('--space', space, '--space', empty), ('--layout', '01'), ('--spaces',),
                    ('--tab', tab, '--tab', tab), ('--tab',), ('--recent', '1'), ('--output',), ('--command',)]:
            self.cli('processes', *bad, failure='Gentrix · local runtime')
        self.cli('processes', '--space', 'a' * 32, failure='Missing')
        self.assertEqual([self.status(p)['grants'] for p in (home, first, second, held)], before)
        self.cli('recover', place['tab'], '2', next(t['hold']['operation'] for t in layout['tabs'] if t['id'] == place['tab']))
        self.cli('processes', '--space', space, '--state', 'parked', '--layout', layout['revision'], failure='Stale')

    def test_ended_tab_is_not_an_empty_process_sample_or_a_wider_read(self):
        from layout import Layout
        pane = self.cli('open', '--', '/bin/true')
        self.cli('wait', pane, '3')
        address = json.loads(self.cli('address', pane))
        tab = address['tab']
        self.cli('park', tab, '1', 'unlimited')
        held, = Layout.tabs(self)
        fd, proc, _ = Layout.review(self, held, held['hold']['operation'])
        os.write(fd, f'end {tab}\n'.encode())
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0)
        other = self.cli('open', '--', '/bin/cat')
        self.assertEqual(json.loads(self.cli('processes', '--tab', tab, failure='Stale')), {'refused': 'stale'})
        report = json.loads(self.cli('processes'))
        self.assertEqual(report['eligible'], 1)
        self.assertEqual(report['results'][0]['target']['pane'], other)

    def test_pressure_is_shared_even_without_viewers_and_never_rebinds_a_dead_leader(self):
        from events import Events
        panes = [self.cli('open', '--purpose', 'private-leader', '--', '/bin/cat') for _ in range(2)]
        first, other = [self.status(p) for p in panes]
        target = first['target']
        wrong = dict(target, occupant='2')
        self.cli('pressure', panes[0], '--target', json.dumps(wrong), failure='Stale')
        self.cli('pressure', '--instance', target['instance']['boot'], '5' * 32, failure='Stale')
        observer = Events.connect(self, ['run.pressure'])
        self.assertEqual(observer(pressure={'target': wrong}), {'refused': 'stale'})
        with self.assertRaises(EOFError):
            Events.connect(self, ['run.memory'])(pressure={})
        scope = json.loads(self.cli('memory', panes[0]))['scope']
        before = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        self.cli('send', panes[1], data=b'responsive\n')
        self.cli('wait-output', panes[1], '3', '--screen', 'responsive')
        # No subscriptions: one subsequent cut still has both live leaders.
        deadline = time.monotonic() + 5
        while True:
            a = observer(pressure={'target': target})['pressure']
            if int(a['startMs']) >= before:
                break
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.1)
        raw = self.cli('pressure', panes[0], '--target', json.dumps(target))
        self.assertNotIn('private', raw)
        self.assertNotIn(str(self.root), raw)
        self.assertNotIn(panes[1], raw)
        self.assertEqual(json.loads(raw)['target'], target)
        peer = Events.connect(self, ['run.pressure'])
        b = peer(pressure={'target': other['target']})['pressure']
        if a['startMs'] != b['startMs']:
            a = observer(pressure={'target': target})['pressure']
        self.assertEqual((a['startMs'], a['endMs'], a['host'], a['groups']),
                         (b['startMs'], b['endMs'], b['host'], b['groups']))
        self.assertEqual(a['target'], target)
        self.assertEqual(a['instance'], target['instance'])
        self.assertFalse(a['stale'])
        if scope:
            self.assertEqual([(level['device'], level['inode']) for level in a['groups']],
                             [(level['device'], level['inode']) for level in scope['groups']])
        else:
            self.assertIsNone(a['groups'])
        self.assertEqual(self.status(panes[0])['grants'], first['grants'])
        self.cli('send', panes[0], data=b'final-output\n\x04')
        self.cli('wait', panes[0], '3')
        self.assertIn('final-output', self.cli('capture', panes[0]))
        self.assertIsNone(observer(pressure={'target': target})['pressure']['groups'])
        self.assertEqual(self.status(panes[1])['pid'], other['pid'])
        self.assertIsNone(self.status(panes[1])['exit'])

    def test_memory_scope_stays_bound_to_the_original_leader(self):
        from concurrent.futures import ThreadPoolExecutor
        from events import Events
        pane = self.cli('open', '--purpose', 'private-leader', '--', '/bin/cat')
        status = self.status(pane)
        target = status['target']
        owner = target['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        task = 'task:' + json.loads(self.cli('address', pane))['task']
        rpc = Events.connect(self, ['run.memory'])
        wrong = dict(target, occupant='2')
        self.assertEqual(rpc(memory={'target': wrong}), {'refused': 'stale'})
        self.cli('memory', task, '--target', json.dumps(wrong), failure='Stale')
        self.cli('memory', '--instance', owner['boot'], '1' * 32, failure='Stale')
        args = ('memory', task, '--target', json.dumps(target), *guard)
        before = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        raw = self.cli(*args)
        after = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        for secret in ('private', str(self.root), 'executable', 'grants', 'purpose', 'user.slice', '/sys/'):
            self.assertNotIn(secret, raw)
        sample = json.loads(raw)
        self.assertEqual(sample['instance'], owner)
        self.assertEqual(sample['target'], target)
        self.assertFalse(sample['leaderExited'])
        self.assertTrue(before <= int(sample['startMs']) <= int(sample['endMs']) <= after)
        host = sample['host']
        mem = {line.split()[0]: int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()}
        self.assertEqual(int(host['totalBytes']), mem['MemTotal:'] * 1024)
        self.assertEqual(int(host['swapTotalBytes']), mem['SwapTotal:'] * 1024)
        self.assertLessEqual(0, int(host['availableBytes']))
        self.assertLessEqual(int(host['swapFreeBytes']), int(host['swapTotalBytes']))
        psi = Path('/proc/pressure/memory')
        if psi.is_file():
            for line in psi.read_text().splitlines():
                record = host['stalls'][line.split()[0]]
                self.assertLessEqual(int(record['totalUs']), int(line.split('total=')[1]))
                self.assertTrue(0 <= record['avg10BasisPoints'] <= 10000)
        placement = Path(f"/proc/{status['pid']}/cgroup").read_text().strip()
        root = Path('/sys/fs/cgroup')
        leaf = root / placement.removeprefix('0::/')
        if placement.startswith('0::/') and '..' not in leaf.parts and (leaf / 'memory.current').is_file():
            scope = sample['scope']
            self.assertTrue(scope['keeperInLeaf'])
            self.assertEqual(len(scope['groups']), len(leaf.relative_to(root).parts) + 1)
            for level in scope['groups']:
                self.assertEqual((int(level['device']), int(level['inode'])), (leaf.stat().st_dev, leaf.stat().st_ino))
                for name, key in [('memory.high', 'high'), ('memory.max', 'max'), ('memory.swap.max', 'swapMax')]:
                    path = leaf / name
                    if path.is_file():
                        control = path.read_text().strip()
                        self.assertEqual(level[key], 'max' if control == 'max' else {'bytes': control})
                if (leaf / 'memory.current').is_file():
                    self.assertGreater(int(level['currentBytes']), 0)
                leaf = leaf.parent
        report = json.loads(self.cli('resources', *guard))['memory']
        self.assertIsNone(report['target'])
        self.assertIsNone(report['leaderExited'])
        self.assertEqual(report['instance'], owner)
        self.assertEqual(self.status(pane)['grants'], status['grants'])
        with ThreadPoolExecutor(max_workers=3) as pool:
            reads = [pool.submit(self.cli, *args) for _ in range(6)]
            self.cli('send', pane, data=b'still-interactive\n')
            self.cli('wait-output', pane, '3', '--screen', 'still-interactive')
            for sample in reads:
                self.assertEqual(json.loads(sample.result())['target'], target)
        self.cli('send', pane, data=b'\x04')
        self.cli('wait', pane, '3')
        ended = json.loads(self.cli(*args))
        self.assertTrue(ended['leaderExited'])
        self.assertIsNone(ended['scope'])
        self.assertEqual(ended['target'], target)

    def test_resources_keep_removal_placement_and_ended_tab_separate(self):
        from layout import Layout
        space = self.cli('space-new', 'private-space')
        done = self.cli('open', '--space', space, '--purpose', 'private-task', '--', '/bin/sh',
                        '-c', 'for i in $(seq 40); do echo private-output; done; exit 19')
        self.cli('wait', done, '3')
        sibling = self.cli('split', done, 'right', '1', '--purpose', 'private-task', '--', '/bin/true')
        self.cli('wait', sibling, '3')
        locations = [json.loads(self.cli('address', p)) for p in (done, sibling)]
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        fd, proc, _ = Layout.review(self, tab, done, command='close-pane')
        os.write(fd, f'close {done}\n'.encode())
        self.assertEqual(proc.wait(timeout=4), 0)
        self.cli('park', tab['id'], '3', 'unlimited')
        held, = json.loads(self.cli('tabs'))['layout']['tabs']
        fd, proc, _ = Layout.review(self, held, held['hold']['operation'])
        os.write(fd, f"end {tab['id']}\n".encode())
        self.assertEqual(proc.wait(timeout=4), 0)

        raw = self.cli('resources')
        self.assertNotIn('private', raw)
        rows = json.loads(raw)['tasks']
        self.assertCountEqual([r['target'] for r in rows], [a['target'] for a in locations])
        self.cli('address', 'label:private-task', failure='Ambiguous')
        choices = json.loads(self.cli('address', '--explain', 'label:private-task'))
        self.assertEqual(choices['status'], 'ambiguous')
        result, = json.loads(self.cli('search', 'label:private-task'))['results']
        self.assertEqual((result['target']['pane'], result['ended'], result['purposeMatches']), (sibling, True, 2))
        report = json.loads(self.cli('search-folders', '--state', 'ended'))
        self.assertEqual((report['eligible'], report['scanned'], report['unavailable']), (1, 1, 0))
        retained, = report['results']
        self.assertTrue(retained['ended'])
        self.assertEqual(retained['target'], locations[1]['target'])
        self.assertEqual(retained['starting'], str(self.root))
        self.assertEqual(retained['leader'], {'state': 'exited'})
        self.assertEqual(retained['foreground'], {'state': 'exited'})
        self.assertEqual(json.loads(self.cli('search-folders'))['eligible'], 1)
        self.assertEqual(choices['candidates'], [{k:r[k] for k in ('task', 'target', 'space', 'tab', 'tabRevision', 'state')}
                                                  for r in rows])
        keys = ('frame', 'historyRows', 'historyGap', 'alternate', 'encodedBytes')
        for location, state, revision, code in zip(locations, ('removed', 'ended'), ('3', '5'), (19, 0)):
            row = next(r for r in rows if r['target'] == location['target'])
            self.assertEqual((row['task'], row['space'], row['tab'], row['tabRevision']),
                             (location['task'], space, tab['id'], revision))
            self.assertEqual((row['state'], row['exit'], row['eof']), (state, code, True))
            facts = json.loads(self.cli('retention', 'task:' + location['task']))
            self.assertEqual(row['retention'], {k: facts[k] for k in keys})
            if state == 'removed':
                self.assertGreater(facts['historyRows'], 0)

    def test_resource_usage_tracks_work_not_an_unrelated_shell(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', '''
import time
print("waiting", flush=True)
input()
memory = bytearray(16 * 1024 * 1024)
end = time.process_time() + 0.07
while time.process_time() < end:
    pass
print("sample now", flush=True)
input()
''')
        other = self.cli('open', '--', '/bin/cat')
        self.cli('wait-output', pane, '3', '--screen', 'waiting')
        def usage():
            data = json.loads(self.cli('jobs', pane, '--resources'))
            process, = data['processes']
            self.assertNotEqual(process['pid'], self.status(other)['pid'])
            return process['usage']
        first = usage()
        self.cli('send', pane, data=b'compute\n')
        self.cli('wait-output', pane, '3', '--screen', 'sample now')
        last = usage()
        cpu = sum(int(last[k]) - int(first[k]) for k in ('userTicks', 'systemTicks'))
        self.assertGreater(cpu, 0)
        pages = int(last['residentPages']) - int(first['residentPages'])
        self.assertGreater(pages * os.sysconf('SC_PAGE_SIZE'), 8 * 1024 * 1024)
        self.assertEqual(self.status(other)['grants']['writer']['generation'], '0')


    def _start_reporter(self):
        # Keep instructions off the PTY: reports must not need a writer grant
        # or accidentally appear in terminal output.
        self.instructions = self.fifo('instructions')
        self.replies = self.fifo('replies')
        self.pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import json, os, signal, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

def report(data):
    env = os.environ.copy()
    if 'task' in request:
        env['GENTRIX_TASK'] = request['task']
    args = request.get('args', ['--caller'] if data is None else ['--stdin'])
    result = subprocess.run([sys.argv[1], 'report', *args], env=env,
                            input=b'' if data is None else data.encode(), capture_output=True,
                            start_new_session=request.get('detached', False),
                            preexec_fn=os.setpgrp if request.get('background') else None, timeout=4)
    return result.returncode, result.stdout.decode(), result.stderr.decode()

with open('instructions') as commands, open('replies', 'w') as replies:
    for line in commands:
        request = json.loads(line)
        if request == 'prompt':
            os.write(1, b'\x1b]133;A\x07at-prompt')
        elif request == 'leave leader':
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
            if os.fork():
                os._exit(17)
        elif request == 'finish':
            break
        else:
            if request.get('handoff'):
                child = os.fork()
                if child:
                    os.waitpid(child, 0)
                    os._exit(0)
                os.setpgrp()
                signal.signal(signal.SIGTTOU, signal.SIG_IGN)
                os.tcsetpgrp(0, os.getpgrp())
            if 'race' in request:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    result = list(pool.map(report, [request['data'], request['race']]))
            else:
                result = [report(request['data'])]
            print(json.dumps(result), file=replies, flush=True)
            continue
        print('null', file=replies, flush=True)
''', self.bin / 'gentrix')
        status = self.status(self.pane)
        self.target, self.leader = status['target'], status['pid']

    def _report_command(self, command):
        line = json.dumps(command, ensure_ascii=False).encode() + b'\n'
        self.assertEqual(os.write(self.instructions, line), len(line))
        if command != 'finish':
            return json.loads(until(self.replies, b'\n'))

    def _report(self, body=None, *, failure=None, race=None, **options):
        if race is not None:
            options['race'] = json.dumps(race)
        data = json.dumps(body, ensure_ascii=False) if isinstance(body, dict) else body
        results = self._report_command(dict(options, data=data))
        if race is not None:
            winner, = [i for i, (code, _, _) in enumerate(results) if code == 0]
            self.assertEqual(json.loads(results[1 - winner][1]), {'refused': 'stale'})
            return winner, json.loads(results[winner][1])
        (code, out, err), = results
        if failure:
            self.assertGreater(code, 0, (body, out, err))
            if failure is True:
                self.assertTrue(not out or set(json.loads(out)) == {'refused'}, out)
            else:
                self.assertEqual(json.loads(out), {'refused': failure}, err)
        else:
            self.assertEqual(code, 0, err)
            return json.loads(out)

    def _report_snapshot(self, caller=True):
        def without_ages(snapshot):
            ages = [event.pop('ageMs') for event in snapshot['events']]
            self.assertTrue(all(age >= 0 for age in ages))
            self.assertEqual(ages, sorted(ages))
            return snapshot
        view = without_ages(json.loads(self.cli('reports', self.pane, '--reporter',
                                                '--target', json.dumps(self.target))))
        if caller:
            self.assertEqual(without_ages(self._report()), view)
        return view

    def test_reporter_session_status_and_release_are_private_and_source_bound(self):
        self._start_reporter()
        pane, group = self.pane, self.leader
        initial = dict(target=self.target, sequence='0', foreground=group, active=None, evicted=False, events=[])
        self.assertEqual(self._report_snapshot(), initial)
        before = self.status(pane)
        cursor = json.loads(self.cli('events'))['resume']
        first = dict(adapter='gents', sessionId='private-session')
        claim = dict(target=self.target, after='0', source=None, change=dict(session=first))
        self.assertEqual(self._report(claim), dict(target=self.target, sequence='1', source='1'))
        active = dict(source='1', group=group, status=None, session=first)
        event = dict(source='1', sequence='1', group=group, change=claim['change'], reason=None)
        self.assertEqual(self._report_snapshot(), dict(initial, sequence='1', active=active, events=[event]))
        explanation = json.loads(self.cli('reports', pane, '--explain'))
        self.assertEqual((explanation['sessionClaim'], explanation['source'], explanation['state']),
                         (True, 'unknown', None))
        self.assertNotIn('private-', json.dumps(explanation))

        blocked = dict(app='private-app', state='blocked', kind='permission', progress=0,
                       title='private-title', message='private-message')
        update = dict(claim, source='1', after='1', change=dict(status=blocked))
        for wrong in [claim, dict(update, source=None), dict(update, source='2'), dict(update, after='0')]:
            self._report(wrong, failure='stale')
        self.assertEqual(self._report(update), dict(target=self.target, sequence='2', source='1'))
        self.assertEqual(self._report_snapshot()['active'], dict(active, status=blocked))
        explanation = json.loads(self.cli('reports', pane, '--explain', '--screen'))
        self.assertEqual((explanation['reporter'], explanation['source'], explanation['state'],
                          explanation['screen']['status']), ('blocked', 'reporter', 'blocked', 'reported'))
        self.assertNotIn('private-', json.dumps(explanation))
        self._report(dict(update, after='2', change=dict(status=dict(app='private-app', state='working'))))
        self._report(dict(update, after='3', change=dict(status=dict(app='private-app', state='done'))))
        done = dict(app='private-app', state='done', progress=None, kind=None, title='', message='')
        self.assertEqual(self._report_snapshot()['active'], dict(active, status=done))
        second = dict(adapter='other', sessionId='private-replacement')
        self._report(dict(update, after='4', change=dict(session=second)))
        state = self._report_snapshot()
        self.assertEqual(state['active'], dict(active, session=second))
        self.assertEqual([e['change'] for e in state['events']], [
            dict(session=second), dict(status=done), dict(status=dict(done, state='working')),
            dict(status=blocked), dict(session=first)])
        self.assertEqual(self.status(pane), before)
        self.assertEqual(json.loads(self.cli('events', '--after', cursor))['events'], [])
        for args in [('list',), ('events',), ('reports', pane), ('reports', pane, '--timeline'), ('completed',)]:
            self.assertNotIn('private-', self.cli(*args))
        self.assertEqual(json.loads(self.cli('reports', pane))['osc7501'], [])
        self.assertEqual(json.loads(self.cli('reports', pane, '--timeline'))['steps'], [])
        self.assertEqual(json.loads(self.cli('completed'))['runs'], [])

        release = dict(update, after='5', change=dict(release={}))
        self.assertEqual(self._report(release), dict(target=self.target, sequence='6', source='1'))
        released = self._report_snapshot()
        self.assertIsNone(released['active'])
        self.assertEqual(released['events'][0], dict(event, sequence='6', reason='explicit', change=release['change']))
        self._report(release, failure='stale')
        self._report(dict(release, after='6', source=None), failure=True)
        self.assertEqual(self._report(dict(claim, after='6')), dict(target=self.target, sequence='7', source='7'))
        self._report(dict(update, after='7'), failure='stale')
        self.assertEqual(self._report_snapshot()['active'], dict(active, source='7'))
        self.assertEqual(self.status(pane)['grants'], before['grants'])

    def test_reporter_competing_updates_commit_only_one_change(self):
        self._start_reporter()
        claim = dict(target=self.target, after='0', source=None, change=dict(status=dict(app='app', state='working')))
        self._report(claim)
        choices = [dict(app='app', state='blocked', kind=kind, title='', message='', progress=None)
                   for kind in ('auth', 'question')]
        left, right = [dict(claim, source='1', after='1', change=dict(status=s)) for s in choices]
        winner, receipt = self._report(left, race=right)
        self.assertEqual(receipt, dict(target=self.target, sequence='2', source='1'))
        snapshot = self._report_snapshot()
        self.assertEqual(snapshot['active']['status'], choices[winner])
        self.assertEqual([e['sequence'] for e in snapshot['events']], ['2', '1'])
        self.assertEqual(snapshot['events'][0]['change'], dict(status=choices[winner]))

    def test_reporter_rejects_malformed_changes_without_consuming_a_sequence(self):
        self._start_reporter()
        status = dict(app='app', state='working')
        session = dict(adapter='tool', sessionId='session')
        valid = dict(target=self.target, after='0', source=None, change=dict(status=status))
        for args in [[], ['--caller', '--stdin'], ['--stdin', '--stdin'], ['--stdin', self.pane]]:
            self._report(valid, args=args, failure=True)
        for bad in ['{', json.dumps(valid) + '{}', dict(valid, extra=True), dict(valid, after=0),
                    dict(valid, after='00'), dict(valid, change=dict(status=status, session=session)),
                    dict(valid, change=dict(launch={})), dict(valid, change={})]:
            self._report(bad, failure=True)
        for invalid in [dict(state='working'), dict(app='tool'), dict(status, extra=True),
                        dict(status, app='é' * 48 + 'a'), dict(status, title='é' * 64 + 'a'),
                        dict(status, message='é' * 256 + 'a'), dict(status, app='a\x1b'),
                        dict(status, title='a\u202e'), dict(status, message='a\nb'),
                        dict(status, state='finished'), dict(status, kind='permission'),
                        dict(status, state='blocked', kind='approve'),
                        *(dict(status, progress=p) for p in (-1, 101, 2.5, '1', True))]:
            with self.subTest(status=invalid):
                self._report(dict(valid, change=dict(status=invalid)), failure=True)
        for invalid in [dict(adapter='tool'), dict(sessionId='id'), dict(session, extra=True),
                        dict(session, adapter='é' * 32 + 'a'), dict(session, sessionId='é' * 256 + 'a'),
                        dict(session, adapter='a\x7f'), dict(session, sessionId='id\u2066')]:
            with self.subTest(session=invalid):
                self._report(dict(valid, change=dict(session=invalid)), failure=True)
        self.assertEqual(self._report_snapshot()['events'], [])
        self.assertEqual(self._report(valid), dict(target=self.target, sequence='1', source='1'))
        self._report(dict(valid, after='1', source='1', change=dict(release=dict(extra=True))), failure=True)
        self.assertEqual(self._report_snapshot()['active']['source'], '1')

    def test_reporter_byte_limits_eviction_and_reset_do_not_reuse_sequences(self):
        self._start_reporter()
        session = dict(adapter='é' * 32, sessionId='é' * 256)
        claim = dict(target=self.target, after='0', source=None, change=dict(session=session))
        self._report(claim)
        status = dict(app='é' * 48, state='idle', kind=None, progress=100, title='é' * 64, message='é' * 256)
        update = dict(claim, after='1', source='1', change=dict(status=status))
        self._report(update)
        self.assertEqual(self._report_snapshot()['active'],
                         dict(source='1', group=self.leader, session=session, status=status))
        for after in range(2, 16):
            self._report(dict(update, after=str(after), change=dict(status=dict(app='a', state='working', progress=after))))
        full = self._report_snapshot()
        self.assertIsNone(full['active']['session'])  # a different reported app cannot inherit it
        self.assertFalse(full['evicted'])
        self.assertEqual(full['events'][-1]['change'], claim['change'])
        self._report(dict(update, after='16'))
        clipped = self._report_snapshot()
        self.assertTrue(clipped['evicted'])
        self.assertEqual([e['sequence'] for e in clipped['events']], [str(i) for i in range(17, 1, -1)])
        self.assertEqual(clipped['active'], full['active'] | dict(status=status))
        self.assertEqual({e['source'] for e in clipped['events']}, {'1'})

        fd, client = self.terminal('terminal', self.pane, 'reset')
        until(fd, b'[Cancel]: ')
        os.write(fd, f'reset {self.pane}\n'.encode())
        self.assertEqual(client.wait(timeout=5), 0)
        reset = self._report_snapshot()
        self.assertIsNone(reset['active'])
        self.assertEqual(reset['events'], [])
        self.assertTrue(reset['evicted'])
        self.assertGreater(int(reset['sequence']), 17)
        self._report(claim, failure='stale')
        self._report(dict(update, after='17'), failure='stale')
        next_sequence = str(int(reset['sequence']) + 1)
        self.assertEqual(self._report(dict(claim, after=reset['sequence'])),
                         dict(target=self.target, source=next_sequence, sequence=next_sequence))

    def test_reporter_requires_own_task_session_and_foreground_group(self):
        import subprocess
        self._start_reporter()
        other = self.cli('open', '--', '/bin/cat')
        foreign = json.loads(self.cli('address', other))
        task = json.loads(self.cli('address', self.pane))['task']
        claim = dict(target=self.target, after='0', source=None,
                     change=dict(session=dict(adapter='gents', sessionId='private-session')))
        wrong = dict(claim, target=foreign['target'])
        self._report(wrong, failure=True)
        self._report(dict(claim, target=dict(self.target, occupant='2')), failure='stale')
        self.cli('reports', self.pane, '--reporter', '--target', json.dumps(foreign['target']), failure='Stale')
        self._report(claim, background=True, failure='denied')
        self._report(claim)
        update = dict(claim, after='1', source='1', change=dict(release={}))
        self._report(update, background=True, failure='denied')
        for options, write in [(dict(task='task:' + foreign['task']), wrong), (dict(detached=True), update)]:
            self._report(failure=True, **options)
            self._report(write, failure=True, **options)
        for env in [self.env, dict(self.env, GENTRIX_TASK='task:' + task)]:
            for flag in ['--caller', '--stdin']:
                result = subprocess.run([self.bin / 'gentrix', 'report', flag], cwd=self.root, env=env,
                                        input=json.dumps(update).encode() if flag == '--stdin' else b'',
                                        capture_output=True, timeout=5)
                self.assertGreater(result.returncode, 0)
                self.assertNotIn(b'private-session', result.stdout + result.stderr)
        self.assertEqual(self._report_snapshot()['sequence'], '1')
        self.assertEqual(json.loads(self.cli('reports', other, '--reporter'))['events'], [])

    def test_reporter_handoff_releases_before_the_next_foreground_update(self):
        self._start_reporter()
        claim = dict(target=self.target, after='0', source=None,
                     change=dict(session=dict(adapter='tool', sessionId='first')))
        self._report(claim)
        old = dict(claim, after='1', source='1', change=dict(status=dict(app='a', state='working')))
        # The new process group submits first, without an intervening observation.
        self._report(old, handoff=True, failure='stale')
        group = self.status(self.pane)['foreground']
        self.assertNotEqual(group, self.leader)
        released = self._report_snapshot()
        self.assertEqual(released['foreground'], group)
        self.assertIsNone(released['active'])
        self.assertEqual(released['events'][0], dict(sequence='2', source='1', group=self.leader,
                                                       change=dict(release={}), reason='foreground'))
        second = dict(adapter='tool', sessionId='second')
        self._report(dict(claim, after='2', change=dict(session=second)))
        self._report(dict(claim, after='3', source='1'), failure='stale')
        self.assertEqual(self._report_snapshot()['active'], dict(group=group, source='3', session=second, status=None))

    def test_reporter_prompt_and_leader_exit_each_release_once(self):
        self._start_reporter()
        claim = dict(target=self.target, after='0', source=None, change=dict(status=dict(app='a', state='error')))
        self._report(claim)
        self._report_command('prompt')
        self.cli('wait-output', self.pane, '3', '--screen', 'at-prompt')
        prompt = self._report_snapshot()
        self.assertIsNone(prompt['active'])
        self.assertEqual(prompt['events'][0], dict(sequence='2', source='1', group=self.leader,
                                                   change=dict(release={}), reason='prompt'))
        self._report(dict(claim, after='2'))
        self._report_command('leave leader')
        leader = json.loads(self.cli('wait', self.pane, '3', '--exit'))
        self.assertEqual((leader['exit'], leader['eof']), (17, False))
        ended = self._report_snapshot(caller=False)
        self.assertIsNone(ended['active'])
        self.assertEqual(ended['events'][0], dict(sequence='4', source='3', group=self.leader,
                                                  change=dict(release={}), reason='ended'))
        self._report_command('finish')
        self.cli('wait', self.pane, '3')
        self.assertEqual(self._report_snapshot(caller=False)['events'], ended['events'])
        self.assertEqual(json.loads(self.cli('completed'))['runs'], [])

    def test_foreground_pipeline_releases_the_old_claim_without_inventing_a_result(self):
        os.mkfifo(self.root / 'handoff')
        gate = open(self.root / 'handoff', 'r+b', buffering=0)
        self.addCleanup(gate.close)
        pane = self.cli('open', '--', '/bin/sh', '-i', '-c', r'''
printf '\033]7501;state=idle:app=gents\007\033]7501;state=blocked:id=helper\007waiting-for-start\n'
read start
/bin/cat < handoff | /bin/cat
printf 'returned-to-leader\n'
read answer
''')
        self.cli('wait-output', pane, '3', '--screen', 'waiting-for-start')
        leader = self.status(pane)['pid']
        claims = json.loads(self.cli('reports', pane))['osc7501']
        self.assertEqual([(r['state'], r['app']) for r in claims], [('blocked','gents'), ('idle','gents')])
        self.cli('send', pane, data=b'start\n')
        gate.write(b'pipeline-ready\n')
        self.cli('wait-output', pane, '3', '--screen', 'pipeline-ready')
        def focus():
            raw = self.cli('jobs', pane, '--foreground')
            self.assertNotIn('gents', raw)
            return json.loads(raw)
        sample = focus()
        group = sample['status']['foreground']
        self.assertNotEqual(group, leader)
        self.assertFalse(sample['incomplete'])
        self.assertEqual([p['executable'] for p in sample['processes'] if p['group'] == group], ['cat', 'cat'])
        self.assertEqual([p['pid'] for p in sample['processes'] if p['group'] != group], [leader])
        gate.close()
        self.cli('wait-output', pane, '3', '--screen', 'returned-to-leader')
        after = focus()
        self.assertEqual(after['status']['foreground'], leader)
        self.assertEqual([p['pid'] for p in after['processes']], [leader])
        self.assertEqual(json.loads(self.cli('reports', pane))['osc7501'], [])
        steps = json.loads(self.cli('reports', pane, '--timeline'))['steps']
        self.assertEqual([(s['change'], s['turn']) for s in steps], [('foreground', None), ('idle', None)])

    def test_foreground_release_precedes_replacement_reports_even_without_new_prompt(self):
        returned = self.fifo('back-at-shell')
        pane = self.cli('open', '--', '/bin/sh', '-i', '-c', r'''
printf '\033]7501;state=working:app=first\007\033]7501;state=blocked:id=helper\007waiting-shell\n'
read start
/bin/sh -c 'printf "\033]7501;state=working:app=other\007second-ready\n"; read again'
printf returned > back-at-shell
read finish
''')
        self.cli('wait-output', pane, '3', '--screen', 'waiting-shell')
        before = json.loads(self.cli('reports', pane, '--timeline'))['steps']
        self.assertEqual([s['change'] for s in before], ['working'])
        self.cli('send', pane, data=b'next\n')
        self.cli('wait-output', pane, '3', '--screen', 'second-ready')
        current, = json.loads(self.cli('reports', pane))['osc7501']
        self.assertEqual((current['app'], current['state']), ('other', 'working'))
        steps = json.loads(self.cli('reports', pane, '--timeline'))['steps']
        self.assertEqual([(s['change'], s['turn']) for s in steps],
                         [('working','3'), ('foreground','1'), ('working','1')])
        self.cli('send', pane, data=b'back\n')
        until(returned, b'returned')
        self.assertEqual(json.loads(self.cli('reports', pane))['osc7501'], [])
        last = json.loads(self.cli('reports', pane, '--timeline'))['steps'][0]
        self.assertEqual((last['change'], last['turn']), ('foreground','3'))

    def test_reaped_leader_is_not_proof_of_an_empty_pty(self):
        release = self.fifo('release')
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', '''
import os, signal
signal.signal(signal.SIGHUP, signal.SIG_IGN)
with open('release') as gate:
    if os.fork():
        os._exit(17)
    gate.readline()
    print('after-leader')
''')
        deadline = time.monotonic() + 5
        while True:
            tree = json.loads(self.cli('jobs', pane))
            if tree['status']['exit'] is not None:
                break
            self.assertLess(time.monotonic(), deadline, tree)
        self.assertEqual(tree['status']['exit'], 17)
        self.assertFalse(tree['status']['eof'])
        leader = json.loads(self.cli('wait', pane, '0', '--exit'))
        self.assertEqual((leader['exit'], leader['eof']), (17, False))
        self.cli('wait', pane, '0', failure='timed out')
        self.assertTrue(tree['incomplete'])
        self.assertEqual(tree['processes'], [])
        foreground = json.loads(self.cli('jobs', pane, '--foreground'))
        self.assertTrue(foreground['incomplete'])
        self.assertEqual(foreground['processes'], [])
        self.assertEqual((foreground['status']['exit'], foreground['status']['eof']), (17, False))
        partial = json.loads(self.cli('jobs', pane, '--resources'))
        self.assertTrue(partial['incomplete'])
        self.assertEqual(partial['processes'], [])
        self.assertFalse(partial['status']['eof'])
        resources = json.loads(self.cli('resources'))
        row, = resources['tasks']
        self.assertTrue(resources['incomplete'] and row['incomplete'])
        self.assertEqual((row['exit'], row['eof'], row['processes']), (17, False, 0))
        self.assertIsNone(row['cpuTicks'])
        self.assertIsNone(row['residentBytes'])
        scan = json.loads(self.cli('processes'))
        self.assertTrue(scan['incomplete'])
        self.assertFalse(scan['results'])
        os.write(release, b'done\n')
        self.cli('wait', pane, '3')
        self.assertIn('after-leader', self.cli('capture', pane))


if __name__ == '__main__':
    unittest.main(verbosity=2)
