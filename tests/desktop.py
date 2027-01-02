"""Drive the native Qt integration against disposable local PTYs, never the user desk."""
from contextlib import contextmanager
from datetime import datetime, timezone
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess as sp
import tempfile
import time
import unittest

import runtime
from package import IsolatedHome
from storage import ReceiptDesk, interrupt_before_dispatch


class WindowProposal(IsolatedHome):
    def test_offline_share_requires_one_selected_visible_pair_and_never_starts_services(self):
        self.prepare(runtime.BIN / 'gentrix')
        window, tab = '1' * 32, '2' * 32
        owner = dict(boot='3' * 32, keeper='4' * 32)
        pair = dict(left=dict(pixels=592, minimum=200), right=dict(pixels=345, minimum=330))
        branch = dict(fork='9', visibleDivider=pair, task='private')
        selected = dict(id=tab, revision='18', parked=False, panes=[{}, branch])
        snapshot = dict(version=1, window=window, instance=owner, selectedTab=tab, tabs=[selected])
        args = [window, tab, '18', '9', 'left', '10']

        def issue(raw, options=args):
            return sp.run([self.cli, 'window-share', *options], input=raw, text=True, capture_output=True,
                          env=self.env, cwd=self.home, timeout=5)

        protected = issue(json.dumps(dict(snapshot, tabs=[dict(selected, panes=[{}, dict(branch, fixedDivider=True)])])))
        self.assertNotEqual(protected.returncode, 0)
        self.assertIn('fixed in this window', protected.stderr)
        self.assertEqual(protected.stdout, '')
        raw = json.dumps(snapshot)
        for share in ['10', '90']:
            result = issue(raw, [*args[:-1], share])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), dict(action='pane.share', version=1, window=window,
                instance=owner, tab=tab, tabRevision='18', fork='9', side='left', percent=int(share), visibleDivider=pair))
        for i, value in [(0, tab), (1, window), (2, '17'), (3, '2'), (3, '09'), (4, 'right'), (4, 'top'),
                         (5, '9'), (5, '91'), (5, '+10')]:
            result = issue(raw, [*args[:i], value, *args[i+1:]])
            self.assertNotEqual(result.returncode, 0, (i, value))
            self.assertEqual(result.stdout, '')
        for bad in [dict(snapshot, version=2), dict(snapshot, selectedTab=window),
                    dict(snapshot, tabs=[selected, selected]), dict(snapshot, tabs=[dict(selected, parked=True)]),
                    dict(snapshot, tabs=[dict(selected, panes=[{}, branch, branch])]),
                    dict(snapshot, tabs=[dict(selected, panes=[{}, dict(branch, visibleDivider=None)])])]:
            self.assertNotEqual(issue(json.dumps(bad)).returncode, 0)
        for bad in [raw.replace('"fork":', '"fork":"2","fork":'), raw.replace('592', '100'), raw + ' ' * (1 << 20)]:
            self.assertNotEqual(issue(bad).returncode, 0)
        self.assertFalse((self.home / 'gentrix').exists())
        self.assertFalse((self.home / '.local/state/gentrix').exists())


class SettingsOnly(IsolatedHome):
    def safe_mode(self, mode, source):
        self.prepare(runtime.BIN / 'gentrix')
        self.env['PS1'] = 'gx-ready> '
        path = self.home / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_bytes(source)
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            self.env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.cli.with_name('gentrix-qt-test'), '--safe-mode', mode], cwd=self.home,
               env=self.env, timeout=25, check=True)
        self.assertEqual(path.read_bytes(), source)
        self.assertEqual(list(path.parent.iterdir()), [path])
        return path

    def test_safe_mode_tools_and_cancel_remain_offline_even_for_malformed_bytes(self):
        self.safe_mode('offline', b'\xff# private')
        for tail in (['--settings'], ['--safe-mode'], ['--read-only'], ['--cwd', '.'], ['0' * 32]):
            result = sp.run([self.cli.with_name('gentrix-qt'), '--safe-mode', *tail], cwd=self.home,
                            env=self.env, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse((self.home / 'gentrix-profile.backup').exists())
        self.assertFalse((self.home / 'gentrix').exists())
        self.assertFalse((self.home / '.local/state/gentrix').exists())

    def test_safe_mode_first_desk_uses_builtin_keys_and_launches_only_after_explicit_choice(self):
        self.safe_mode('host', b"schema=1\n[workspace]\nauto_start=true\n[bindings]\n'ctrl+b'='leader'\n'alt+t'='tab.list'\n")
        shell, = json.loads(self.gx('list'))
        self.assertTrue(Path(f"/proc/{shell['pid']}/exe").samefile('/bin/sh'))
        self.assertEqual((self.home / 'here').read_text().strip(), str(self.home))
        self.assertEqual(json.loads(self.gx('reminders'))['reminders'], [])

    def test_safe_mode_blocks_bay_without_automatic_host_fallback(self):
        self.safe_mode('bay', b'schema=1\n[workspace]\nenvironment="Bay"\nauto_start=true\n')
        self.assertEqual(json.loads(self.gx('list')), [])

    def test_safe_mode_rejected_profile_supplies_neither_command_nor_host_authority(self):
        self.safe_mode('rejected', b'schema=99\n')
        self.assertEqual(json.loads(self.gx('list')), [])

    def test_profile_retry_reads_outside_repairs_and_keeps_the_approved_draft_for_review(self):
        self.prepare(runtime.BIN / 'gentrix')
        self.env['XDG_CONFIG_HOME'] = str(self.home / 'settings directory')
        path = Path(self.env['XDG_CONFIG_HOME']) / 'gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_bytes(b'schema=99\n')
        path.chmod(0o600)
        (self.home / 'original').mkdir(mode=0o700)
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            self.env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.cli.with_name('gentrix-qt-test'), '--retry-profile'], cwd=self.home,
               env=self.env, timeout=25, check=True)
        self.assertEqual(path.read_bytes(), b'schema=1\n[navigation]\npark_seconds=75\n')
        self.assertEqual((self.home / 'gentrix-profile.backup').read_bytes(), b'\xff')
        self.assertEqual((self.home / 'original/gentrix-profile.backup').read_bytes(), b'schema=99\n')
        self.assertFalse((self.home / '.local/state/gentrix').exists())
        self.assertFalse((self.home / 'gentrix').exists())

    def test_rejected_draft_marks_exact_character_without_moving_focus_or_reusing_a_diagnostic(self):
        self.prepare(runtime.BIN / 'gentrix')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            self.env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.cli.with_name('gentrix-qt-test'), '--draft-error'], cwd=self.home,
               env=self.env, timeout=20, check=True)
        self.assertFalse((self.home / 'gentrix').exists())
        self.assertFalse((self.home / '.config/gentrix/gentrix.toml').exists())

    def test_settings_reviews_without_starting_a_desk_or_replacing_a_rejected_file(self):
        self.prepare(runtime.BIN / 'gentrix')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            self.env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        for tail in (['--read-only'], ['--cwd', '.'], ['0' * 32]):
            result = sp.run([self.cli.with_name('gentrix-qt'), '--settings', *tail], cwd=self.home,
                            env=self.env, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 2, result.stderr)
        sp.run([self.cli.with_name('gentrix-qt-test'), '--standalone-settings'], cwd=self.home,
               env=self.env, timeout=25, check=True)
        self.assertEqual((self.home / '.config/gentrix/gentrix.toml').read_bytes(), b'schema=8\n')
        self.assertFalse((self.home / 'gentrix').exists())
        self.assertFalse((self.home / '.local/state/gentrix').exists())


class PendingShell(runtime.LocalDesk):
    def test_first_shell_waits_for_the_desk_result(self):
        self.launch('initial')

    def test_first_shell_never_claims_input_after_an_intervening_gesture(self):
        self.launch('initial-gesture')

    def test_lost_first_shell_report_recovers_a_view_not_a_writer(self):
        self.launch('initial-lost')

    def test_lost_layout_after_open_leaves_the_exact_receipt_for_review(self):
        self.launch('lost-layout')

    def test_direct_new_tab_waits_for_the_confirmed_layout(self):
        self.launch('tab')

    def test_background_shell_appends_without_changing_the_writer_or_retiring_the_receipt(self):
        self.launch('background')

    def test_background_shell_lost_reply_inspects_once_without_following(self):
        self.launch('background-lost')

    def test_background_folder_keeps_the_approved_source_and_origin_draft(self):
        self.launch('background-folder')

    def test_background_project_binds_the_new_tab_not_the_origin(self):
        self.launch('background-project')

    def test_background_program_does_not_request_input_or_replay_a_held_approval(self):
        self.launch('background-program')

    def test_background_agent_draft_uses_the_same_review_and_keeps_input(self):
        self.launch('background-agent')

    def test_typing_during_new_tab_keeps_the_origin_writer(self):
        self.launch('typing')

    def test_returning_to_the_launch_space_does_not_restore_the_old_input_request(self):
        self.launch('roundtrip')

    def test_returning_to_the_launch_window_does_not_restore_the_old_input_request(self):
        self.launch('window')

    def test_new_space_lost_shell_reply_does_not_repeat_creation_or_jump_on_inspection(self):
        self.launch('space-lost')

    def test_new_space_lost_shell_and_inspection_leave_manual_review(self):
        self.launch('space-unknown')

    def test_gesture_during_split_layout_read_withholds_input(self):
        self.launch('split')

    def test_another_client_splits_the_tab_before_delivery(self):
        self.launch('changed')

    def test_lost_new_tab_reply_leaves_one_reviewable_launch(self):
        self.launch('lost')

    def launch(self, mode):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        space = mode.startswith('space-')
        profile.write_text('schema=1\n[bindings]\n"ctrl+g"="tab.new"\n' +
                           ('[workspace]\nauto_start=true\n' if space else ''))
        if mode == 'roundtrip':
            self.cli('space-new', 'Elsewhere')
        if mode == 'background-project':
            root = self.root / 'private project'
            root.mkdir()
            project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        pane = ''
        if not mode.startswith('initial'):
            pane = self.cli('open', '--purpose', 'private purpose', '--', '/bin/cat')
            original = self.status(pane)
        cursor = json.loads(self.cli('events'))['resume']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--pending-shell', mode, pane],
               cwd=self.root, env=env, timeout=25, check=True)
        events = json.loads(self.cli('events', '--after', cursor))['events']
        opened = [event['activity']['opened'] for event in events if 'opened' in event['activity']]
        self.assertEqual(len(opened), 2 if mode == 'changed' else 1)
        jobs = json.loads(self.cli('list'))
        self.assertEqual(len(jobs), len(opened) + bool(pane))
        shell, = [job for job in jobs if job['target'] == opened[0]['program']['target']]
        tabs = json.loads(self.cli('tabs'))['layout']['tabs']
        if mode == 'split':
            tab, = tabs
            branch, = tab['splits']
            self.assertEqual((branch['anchor'], branch['side'], branch['target']), (pane, 'right', shell['target']))
        else:
            self.assertEqual(len(tabs), 2 if pane else 1)
            self.assertEqual(tabs[-1]['root'], shell['target'])
            if mode == 'changed':
                branch, = tabs[-1]['splits']
                self.assertEqual(branch['anchor'], shell['target']['pane'])
                self.assertEqual(branch['target'], opened[1]['program']['target'])
                other, = [job for job in jobs if job['target'] == branch['target']]
                self.assertEqual(other['grants']['writer']['generation'], '0')
        if pane:
            origin, = [job for job in jobs if job['target']['pane'] == pane]
            self.assertEqual(origin['pid'], original['pid'])
            self.assertEqual(origin['grants']['writer']['generation'], '1')
            self.assertEqual(origin['grants']['size'], original['grants']['size'])
            draft = 'draft-during' if mode == 'typing' else 'draft'
            self.assertEqual(self.cli('capture', pane), draft if mode == 'tab' else draft + '-after')
        reminders = json.loads(self.cli('reminders'))['reminders']
        if mode in ('initial', 'tab'):
            self.assertEqual(shell['grants']['writer']['generation'], '1')
            self.assertEqual(reminders, [])
        else:
            self.assertEqual(shell['grants']['writer']['generation'], '0')
            ticket, = reminders
            self.assertEqual(ticket['operation'], opened[0]['operation'])
            if mode.startswith('background'):
                self.assertEqual(tabs[0]['root'], original['target'])
                self.assertEqual(ticket['project'], project if mode == 'background-project' else None)
                if mode == 'background-project':
                    self.assertEqual(json.loads(self.cli('address', shell['target']['pane']))['project'], project)
                    self.assertNotIn('project', json.loads(self.cli('address', pane)))
                if mode in ('background-program', 'background-agent'):
                    self.assertNotIn('/bin/cat', str(ticket))
                    self.assertEqual(Path('/proc', str(shell['pid']), 'exe').resolve(), Path('/bin/cat').resolve())
            if space:
                home, created = json.loads(self.cli('spaces'))['spaces']
                self.assertEqual((home['name'], created['name']), ('Home', 'Studio'))
                self.assertEqual((created['id'], created['tabs']), (ticket['space'], [tabs[-1]['id']]))
            self.assertEqual(ticket['placement'], None if mode != 'split' else
                             dict(anchor=original['target'], tab=tab['id'], side='right', expected='1'))
            self.assertEqual(json.loads(self.cli('inspect', ticket['operation'])), {'opened': shell['target']})


class OperationDesk(ReceiptDesk):
    def test_finish_after_verified_absence_leaves_focus_on_the_origin(self):
        self.finish_split('direct')

    def test_lost_finish_reply_inspects_only_the_original_operation(self):
        self.finish_split('lost')

    def test_lost_finish_and_inspection_need_manual_review(self):
        self.finish_split('unknown')

    def test_finish_inspection_cannot_fill_a_reselected_operation(self):
        self.finish_split('changed')

    def test_close_during_finish_inspection_preserves_the_private_reminder(self):
        self.finish_split('closed')

    def test_background_split_preserves_the_draft_without_stealing_a_peers_input(self):
        self.finish_split('background')

    def finish_split(self, mode):
        pane = self.cli('open', '--', '/bin/sh', '-i')
        if mode == 'direct':
            del self.env['SHELL']
        elif mode == 'lost':
            program = self.root / 'host "shell"\u202e\\u202e\nDirectory: invented.sh'
            program.symlink_to('/bin/sh')
            self.env['SHELL'] = str(program)
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        ticket = interrupt_before_dispatch(self, 'allocate', owner['boot'], owner['keeper'],
                                           layout['space'], layout['revision'], pane, 'right', '1')
        op = ticket['operation']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--finish', pane, op, mode], cwd=self.root, env=env, timeout=30, check=True)
        target = json.loads(self.cli('inspect', op))['opened']
        self.assertEqual(self.status(target['pane'])['grants']['writer']['generation'], '0')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual((self.root / 'proof').read_text(), 'before-after\n')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])
        self.assertEqual(len(json.loads(self.cli('list'))), 2)

    def test_finish_original_starting_folder_needs_an_exact_reentry(self):
        pane = self.cli('open', '--', '/bin/sh', '-i')
        folder = self.root / 'private recovery'
        folder.mkdir()
        preview = json.loads(self.cli('desk', '--cwd', folder))
        layout = preview['layout']
        owner = layout['instance']
        ticket = interrupt_before_dispatch(self, 'allocate', owner['boot'], owner['keeper'], layout['space'],
                                           layout['revision'], '--cwd', folder, '--review', preview['directory']['review'])
        op = ticket['operation']
        sp.run([self.bin / 'gentrix-qt-test', '--finish', pane, op, 'direct', folder], cwd=self.root,
               env=dict(self.env, QT_QPA_PLATFORM='offscreen'), timeout=30, check=True)
        target = json.loads(self.cli('inspect', op))['opened']
        status = self.status(target['pane'])
        self.assertEqual(status['grants']['writer']['generation'], '0')
        self.assertEqual(os.readlink(f"/proc/{status['pid']}/cwd"), str(folder))
        self.assertEqual((self.root / 'proof').read_text(), 'before-after\n')
        self.assertEqual(len(json.loads(self.cli('list'))), 2)

    def test_finish_independent_shell_rechecks_startup_after_confirmation_and_never_attaches(self):
        pane = self.cli('open', '--', '/bin/cat')
        original = json.loads(self.cli('address', pane))
        source = ('task:' + original['task'], json.loads(self.cli('saved'))['checkpoint']['serial'])
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        scope = ('--target', json.dumps(original['target']), '--instance', owner['boot'], owner['keeper'])
        plan = json.loads(self.cli('recovery-review', *source, *scope))
        op = plan['operation']
        ticket = interrupt_before_dispatch(self, 'recovery-shell', *source, op, plan['review'], *scope)
        (self.root / '.config/gentrix').mkdir(parents=True, exist_ok=True)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--finish-independent', original['task'], op], cwd=self.root,
               env=env, timeout=30, check=True)
        target = json.loads(self.cli('inspect', op))['opened']
        self.assertNotEqual(original['target']['run'], target['run'])
        job, = json.loads(self.cli('list'))
        self.assertEqual(job['target'], target)
        self.assertEqual(job['grants']['writer']['generation'], '0')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])

    def test_first_shell_outlives_its_unacknowledged_window(self):
        shell = self.root / 'initial-shell'
        shell.write_text('#!/bin/sh\necho $$ >> launches\necho started > started\nexec /bin/sh -i\n')
        shell.chmod(0o700)
        os.mkfifo(self.root / 'started')
        fd = os.open(self.root / 'started', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', SHELL=str(shell))
        cmd = [self.bin / 'gentrix-qt-test', '--reminder']
        ui = sp.Popen([*cmd, 'initial', '', '', '', ''], env=env, cwd=self.root,
                      stdin=sp.PIPE, stdout=sp.PIPE)
        self.addCleanup(ui.stdin.close)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'awaiting-reply')
        runtime.until(fd, b'started')
        runtime.stop(ui)
        ticket, = json.loads(self.cli('reminders'))['reminders']
        child, = json.loads(self.cli('list'))
        target = child['target']
        self.assertEqual(ticket['instance'], target['instance'])
        self.assertEqual(child['grants']['writer']['generation'], '0')
        runtime.stop(self.node)
        self.node = self.service('gentrix-node')
        report = json.loads(self.cli('desk', '--remember'))
        self.assertNotIn('allocation', report)
        self.assertEqual(ticket['space'], report['layout']['space'])
        sp.run([*cmd, 'review-startup', target['pane'], ticket['space'], target['pane'], target['attempt']],
               env=env, cwd=self.root, timeout=20, check=True)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.assertEqual(json.loads(self.cli('inspect', ticket['operation'])), {'opened': target})
        self.assertEqual((self.root / 'launches').read_text(), f"{child['pid']}\n")
        self.assertEqual(self.status(target['pane'])['grants'], child['grants'])

    def test_desktop_split_lost_reply_reminder_outlives_window(self):
        self.lose_reply('interrupt')

    def test_desktop_project_lost_reply_remembers_only_the_adopted_id(self):
        self.lose_reply('project')

    def test_reviewed_space_startup_lost_reply_survives_window_and_node(self):
        self.lose_reply('startup')

    def lose_reply(self, mode):
        project, startup = mode == 'project', mode == 'startup'
        if startup:
            profile = self.root / '.config/gentrix/gentrix.toml'
            profile.parent.mkdir(parents=True)
            profile.write_text('schema=1\n[workspace]\nauto_start=true\n[navigation]\n'
                               'status_order=["clock","tabs","parked","panes"]\n')
        anchor = self.cli('open', '--purpose', 'private purpose', '--', '/bin/sh', '-i')
        project_id = None
        if project:
            root = self.root / 'private project'
            root.mkdir()
            reviewed = json.loads(self.cli('project-review', root))
            project_id = self.cli('project-add', root, reviewed['review'])
        initial = self.status(anchor)
        layout = json.loads(self.cli('tabs'))['layout']
        tab, = layout['tabs']
        shell = self.root / 'shell'
        shell.write_text('#!/bin/sh\necho $$ >> "$HOME/launches"\necho started > "$HOME/started"\nexec /bin/sh -i\n')
        shell.chmod(0o700)
        os.mkfifo(self.root / 'started')
        fd = os.open(self.root / 'started', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', SHELL=str(shell))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        cmd = [self.bin / 'gentrix-qt-test', '--reminder']
        ui = sp.Popen([*cmd, mode, anchor, project_id or tab['id'], '', ''],
                      env=env, cwd=self.root,
                      stdin=sp.PIPE, stdout=sp.PIPE)
        self.addCleanup(ui.stdin.close)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'awaiting-reply')
        runtime.until(fd, b'started')
        runtime.stop(ui)
        ticket, = json.loads(self.cli('reminders'))['reminders']
        self.assertEqual(ticket['project'], project_id)
        self.assertNotIn('private project', str(ticket))
        self.assertEqual(ticket['placement'], None if project or startup else
                         dict(anchor=initial['target'], tab=tab['id'], side='below', expected='1'))
        after = json.loads(self.cli('tabs'))['layout']
        if startup:
            created, = after['spaces']
            self.assertEqual(created['name'], 'Private studio')
            self.assertNotIn(created['name'], str(ticket))
            self.assertNotIn(str(shell), str(ticket))
            self.assertEqual(ticket['space'], created['id'])
            self.assertEqual(after['tabs'][1]['space'], created['id'])
            self.assertEqual(int(ticket['layout']), int(layout['revision']) + 1)
        else:
            self.assertEqual(ticket['space'], layout['space'])
            self.assertEqual(ticket['layout'], layout['revision'])
        tabs = after['tabs']
        issued = tabs[1]['root'] if project or startup else tabs[0]['splits'][0]['target']
        if project:
            self.assertEqual(json.loads(self.cli('address', issued['pane']))['project'], project_id)
        child = self.status(issued['pane'])
        self.assertEqual(child['grants']['writer']['generation'], '0')
        runtime.stop(self.node)
        self.node = self.service('gentrix-node')
        review = 'review-' + mode if project or startup else 'review'
        sp.run([*cmd, review, anchor, ticket['space'] if startup else project_id or tab['id'],
                issued['pane'], issued['attempt']],
               env=env, cwd=self.root, timeout=20, check=True)
        self.assertEqual(json.loads(self.cli('reminders')), {'reminders': []})
        self.assertEqual(json.loads(self.cli('inspect', ticket['operation'])), {'opened': issued})
        self.assertEqual(self.status(issued['pane'])['grants'], child['grants'])
        self.assertEqual((self.root / 'launches').read_text(), f"{child['pid']}\n")
        self.assertEqual(self.status(anchor)['pid'], initial['pid'])
        self.cli('send', anchor, data=b'-after >> proof\nexit 17\n')
        self.assertEqual(json.loads(self.cli('wait', anchor, '3'))['exit'], 17)
        self.assertEqual((self.root / 'proof').read_text(), 'retained-after\n')

    def test_newer_typing_keeps_tab_and_unseen_reminder(self):
        anchor = self.cli('open', '--', '/bin/sh', '-i')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--reminder', 'newer', anchor, '', '', ''],
               env=env, cwd=self.root, timeout=20, check=True)
        ticket, = json.loads(self.cli('reminders'))['reminders']
        self.assertIsNone(ticket['placement'])
        opened = json.loads(self.cli('inspect', ticket['operation']))['opened']
        self.assertNotEqual(opened['pane'], anchor)
        self.assertEqual(self.status(opened['pane'])['grants']['writer']['generation'], '0')
        self.assertEqual((self.root / 'proof').read_text(), 'retained-here\n')

    def exercise(self, mode):
        first = self.cli('open', '--', '/bin/sh', '-i')
        original = self.status(first)
        space = self.cli('space-new', 'Other')
        if mode == 'warm':
            self.cli('open', '--operation', 'e' * 32, '--', '/nonexistent/gentrix-test', failure='LaunchFailed')
        job = self.unreceipted(runtime.OP, '--space', space)
        runtime.stop(self.node)
        if mode == 'cold':
            runtime.stop(self.keeper)
            self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([runtime.BIN / 'gentrix-qt-test', '--operations', mode, first, runtime.OP,
                       job['target']['pane'], job['target']['instance']['keeper']],
                      env=env, cwd=self.root, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'list-ready')
        pending, = json.loads(self.cli('pending'))['pending']
        self.assertEqual(pending['operation'], runtime.OP)
        self.assertEqual(pending['sameKeeper'], mode != 'cold')
        if mode != 'cold':
            request = (self.root / 'operation-request').read_bytes()
            owner = job['target']['instance']
            self.assertEqual(json.loads(request), dict(version=1, capability='operation.receipt',
                                                       scope=dict(operation=dict(instance=owner, id=runtime.OP))))
            self.assertEqual(json.loads(self.cli('observe', data=request)),
                             dict(instance=owner, operation=runtime.OP, state='unpublished', outcome=None))
            def check_wait(kind, failure=None):
                import shlex
                stem = 'operation-' + kind
                name, *args = shlex.split((self.root / (stem + '-command')).read_text())
                self.assertEqual(name, 'gentrix')
                prefix = ['wait-close', '--observe', '--pane'] if kind == 'pane' else ['wait', '--observe']
                self.assertEqual(args, [*prefix, 'operation:' + runtime.OP, '0', *(['--exit'] if kind == 'exit' else []),
                                        '--instance', owner['boot'], owner['keeper']])
                payload = (self.root / stem).read_bytes()
                result = json.loads(self.cli('observe', data=payload, failure=failure))
                self.assertEqual(result, json.loads(self.cli(*args, failure=failure)))
                return result
            for kind in ('exit', 'drain', 'pane'):
                self.assertEqual(check_wait(kind, 'Unknown'), {'refused': 'unknown'})
            self.assertEqual(json.loads(self.cli('pending'))['pending'], [pending])
        if mode == 'offline':
            runtime.stop(self.node)
        (self.root / 'inspect-ready').touch()
        out, _ = ui.communicate(timeout=20)
        self.assertEqual(ui.returncode, 0, out.decode())
        if mode == 'offline':
            self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [] if mode == 'warm' else [pending])
        self.assertEqual((self.root / 'launches').read_text(), f"{job['pid']}\n")
        if mode == 'cold':
            self.assertEqual(json.loads(self.cli('list')), [])
        else:
            self.assertEqual(self.status(job['target']['pane'])['grants'], job['grants'])
            current = self.status(first)
            self.assertEqual(current['target'], original['target'])
            self.assertEqual(current['pid'], original['pid'])
            self.assertEqual(current['grants']['writer']['generation'], '1')
            self.assertEqual(current['grants']['size'], original['grants']['size'])
            if mode == 'warm':
                self.assertEqual((self.root / 'proof').read_text(), 'before-after\n')
                for kind in ('exit', 'drain'):
                    self.assertEqual(check_wait(kind), dict(until=kind, observed=False, target=job['target'], exit=None, eof=False))
                self.assertEqual(check_wait('pane'), dict(until='pane', observed=False, target=job['target'],
                    instance=owner, tab=json.loads(self.cli('address', job['target']['pane']))['tab'], operation=None, closure=None))
                self.assertEqual(self.status(job['target']['pane'])['grants'], job['grants'])

    def test_receipt_does_not_take_another_tasks_input(self):
        self.exercise('warm')

    def test_private_reminder_refresh_preserves_the_reading_anchor_and_never_fills_an_empty_lookup(self):
        pane = self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        args = ('allocate', owner['boot'], owner['keeper'], layout['space'], layout['revision'])
        reminders = [interrupt_before_dispatch(self, *args) for _ in range(16)]
        journal = self.cli('journal')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--reminder-reading', reminders[0]['operation'],
                reminders[-1]['operation'], owner['boot'], owner['keeper']], cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], reminders[1:])
        self.assertEqual(self.cli('journal'), journal)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(self.cli('capture', pane), '')

    def test_disappearing_reminder_keeps_the_earlier_keeper_until_an_explicit_new_choice(self):
        self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        scope = ('allocate', owner['boot'], owner['keeper'], layout['space'], layout['revision'])
        a, b = (interrupt_before_dispatch(self, *scope) for _ in range(2))
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        job = self.cli('open', '--operation', runtime.OP, '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--operation-scope', a['operation'], b['operation'],
                owner['boot'], owner['keeper'], runtime.OP, job], cwd=self.root, env=env, timeout=20, check=True)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [b])
        self.assertEqual(self.cli('capture', job), '')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_PRIVATE_MOUNTS') == '1', 'requires private user/mount namespaces')
    def test_changed_boot_keeps_original_focus_and_reminder_for_inspection_only(self):
        import ctypes
        import uuid
        if not self.private_mount_child(__file__):
            return
        pane = self.cli('open', '--operation', runtime.OP, '--', '/bin/sh', '-c', 'echo once >> runs; exec cat')
        self.cli('send', pane, data=b'private-draft')
        self.cli('wait-output', pane, '3', '--screen', 'private-draft')
        address = json.loads(self.cli('address', pane))
        self.cli('recovery-focus', 'save', 'none', 'task:' + address['task'], '--target', json.dumps(address['target']))
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        ticket = interrupt_before_dispatch(self, 'allocate', owner['boot'], owner['keeper'], layout['space'], layout['revision'])
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        # Change only what new local processes read as boot identity. There
        # is no reboot and no change to system time, host mounts or sysctls.
        boot = uuid.uuid4()
        fixture = self.root / 'boot-id'
        fixture.write_text(str(boot) + '\n')
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.mount(os.fsencode(fixture), b'/proc/sys/kernel/random/boot_id', None, 4096, None):
            raise OSError(ctypes.get_errno(), 'private boot ID bind mount')
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        live = json.loads(self.cli('tabs'))['layout']['instance']
        self.assertEqual(live['boot'], boot.hex)
        self.assertNotEqual(live['boot'], owner['boot'])
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        for mode in ('cold', 'earlier'):
            if mode == 'earlier':
                self.cli('space-new', 'Work since restart')
            before = self.cli('saved'), self.cli('pending'), self.cli('journal'), self.cli('recovery-focus')
            sp.run([self.bin / 'gentrix-qt-test', '--boot-boundary', mode, owner['boot'], live['boot'], pane,
                    address['task'], ticket['operation']], cwd=self.root, env=env, timeout=15, check=True)
            self.assertEqual((self.cli('saved'), self.cli('pending'), self.cli('journal'), self.cli('recovery-focus')), before)
            self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [ticket])
            self.assertEqual(json.loads(self.cli('list')), [])
            self.assertEqual((self.root / 'runs').read_text(), 'once\n')

    def test_cold_landing_does_not_substitute_a_pane_for_missing_saved_focus(self):
        self.cold_landing('missing')

    def test_cold_landing_never_reports_a_lost_end_as_confirmed(self):
        self.cold_landing('unknown')

    def test_cold_landing_distinguishes_stop_receipt_from_exit(self):
        self.cold_landing('signal')

    def test_stop_receipt_and_ordinary_exit_settle_only_after_drain_on_a_torn_checkpoint(self):
        self.cold_landing('graceful')

    def test_stop_with_an_open_output_stream_still_needs_review(self):
        self.cold_landing('undrained')

    def test_stop_and_later_signal_death_do_not_establish_the_killer(self):
        self.cold_landing('killed')

    def cold_landing(self, mode):
        from layout import Layout
        observed = mode in ('graceful', 'undrained', 'killed')
        if mode == 'undrained':
            os.mkfifo(self.root / 'release')
            release = os.open(self.root / 'release', os.O_RDWR | os.O_NONBLOCK)
            self.addCleanup(os.close, release)
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', '''
import os, select, signal
signal.signal(signal.SIGTERM, lambda *_: print('handled', flush=True))
print('ready', flush=True)
answer = input()
if answer == 'undrained':
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    with open('release') as f:
        if os.fork(): os._exit(0)
        select.select([f], [], [], 30)
elif answer == 'killed':
    os.kill(os.getpid(), signal.SIGKILL)
''')
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        location = json.loads(self.cli('address', pane))
        if mode == 'missing':
            other = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
            marked = json.loads(self.cli('address', other))
        else:
            marked = location
        self.cli('recovery-focus', 'save', 'none', 'task:' + marked['task'], '--target', json.dumps(marked['target']))
        if mode != 'missing':
            if mode == 'unknown':
                self.cli('park', location['tab'], '1', 'unlimited')
                runtime.stop(self.node)
                self.restricted_node(b'rename')
            tab, = json.loads(self.cli('tabs'))['layout']['tabs']
            end = mode == 'unknown'
            command = 'end' if end else 'stop'
            scope = tab['hold']['operation'] if end else pane
            fd, request, _ = Layout.review(self, tab, scope, command=command, options=['--operation', runtime.OP])
            os.write(fd, f"{command} {tab['id'] if end else pane}\n".encode())
            request.communicate(timeout=5)
            self.assertEqual(request.returncode != 0, end)
            self.cli('wait-output', pane, '3', '--screen', 'handled')
            self.assertIsNone(self.status(pane)['exit'])
            if observed:
                self.cli('send', pane, data=(mode + '\n').encode())
                flags = ['--exit'] if mode == 'undrained' else []
                final = json.loads(self.cli('wait', pane, '3', *flags))
                self.assertEqual((final['exit'], final['eof']), (-9 if mode == 'killed' else 0, mode != 'undrained'))
                self.cli('journal')
        if mode != 'unknown':
            serial = json.loads(self.cli('saved'))['checkpoint']['serial']
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        if mode == 'undrained':
            os.write(release, b'done')
        if mode != 'unknown':
            (self.root / 'state/gentrix/layouts' / f'v1-{serial}.seal').write_bytes(b'torn')
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        before = self.cli('saved'), self.cli('pending'), self.cli('journal')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--cold-decision', mode, pane, location['task']],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.cli('saved'), self.cli('pending'), self.cli('journal')), before)
        self.assertEqual(json.loads(self.cli('list')), [])
        if observed:
            desk = json.loads(self.cli('desk', '--remember'))
            saved = desk['interrupted']
            self.assertTrue(saved['fallback'])
            self.assertEqual(saved['later'], [dict(operation=runtime.OP, target=location['target'], effect={'signal': 'requested'})])
            self.assertEqual(saved['observedExits'], [dict(target=location['target'], code=final['exit'], drained=final['eof'])])
            expected = 'exited' if mode == 'graceful' else 'unresolved'
            self.assertEqual(desk['recoveryFocus']['state'], expected)
            current, original = desk['layout']['instance'], saved['layout']['instance']
            self.cli('space-new', 'Independent work')
            past = json.loads(self.cli('recovery-history', saved['serial'], original['boot'], original['keeper'],
                                       '--remember', '--instance', current['boot'], current['keeper']))
            self.assertEqual(past['recoveryFocus'], desk['recoveryFocus'])
            self.assertEqual(past['checkpoint']['observedExits'], saved['observedExits'])
            self.assertEqual(past['checkpoint']['later'], saved['later'])

    def test_cold_reservation_is_not_actionable(self):
        self.exercise('cold')

    def test_offline_lookup_never_retries(self):
        self.exercise('offline')


class Desktop(runtime.LocalDesk):
    def setUp(self):
        super().setUp()
        if scale := os.environ.get('GENTRIX_TEST_QT_SCALE'):
            self.env['QT_SCALE_FACTOR'] = scale

    def first_use(self, mode):
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        args = [self.bin / 'gentrix-qt-test', '--guide', mode]
        if mode == 'crash':
            ui = sp.Popen(args, env=env, cwd=self.root, stdin=sp.PIPE, stdout=sp.PIPE)
            self.addCleanup(ui.stdin.close)
            self.addCleanup(runtime.stop, ui)
            runtime.until(ui.stdout.fileno(), b'at-search')
            runtime.stop(ui)
        else:
            sp.run(args, env=env, cwd=self.root, check=True, timeout=30)

    def guide_profile(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('schema=1\n[appearance]\nmotion="Still"\n[bindings]\n"ctrl+g"="split.right"\n')
        return path

    def test_quiet_start_is_dismissible_and_not_repeated(self):
        self.guide_profile()
        self.first_use('quiet')
        initial, = json.loads(self.cli('list'))
        self.assertEqual(json.loads(self.cli('guide'))['position'], 'quiet')
        self.first_use('repeat')
        self.first_use('observer')
        self.assertNotIn('guide', json.loads(self.cli('tabs')))
        self.assertIn('echo private-draft', self.cli('capture', initial['target']['pane']))
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def test_quiet_start_keeps_a_concurrent_guide_choice_visible_across_key_reload(self):
        self.guide_profile()
        self.first_use('quiet-conflict')
        self.assertEqual(json.loads(self.cli('guide'))['position'], 'question')
        original, = json.loads(self.cli('list'))
        self.assertEqual(original['grants']['writer']['generation'], '1')
        self.assertIn('echo private-draft', self.cli('capture', original['target']['pane']))
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def test_guided_setup_does_not_change_the_real_desk(self):
        path = self.guide_profile()
        profile = path.read_bytes()
        self.first_use('guided')
        self.assertEqual((self.root / 'proof').read_text(), 'private-draft-after\n')
        shell, = json.loads(self.cli('list'))
        self.assertEqual(shell['grants']['writer']['generation'], '1')
        self.assertEqual(shell['grants']['size']['generation'], '0')
        self.assertEqual(path.read_bytes(), profile)
        self.assertEqual(json.loads(self.cli('guide'))['position'], 'done')
        self.first_use('repeat')
        self.assertNotIn(b'private-draft', (self.root / 'state/gentrix-desktop/guide').read_bytes())

    def test_guide_rebuilds_isolated_review_steps_without_project_or_agent_access(self):
        profile = self.guide_profile()
        before = profile.read_bytes()
        source = self.cli('open', '--', '/bin/sh', '-i')
        original = self.status(source)
        for position in ('changes', 'question', 'source'):
            revision = json.loads(self.cli('guide'))['revision']
            self.cli('guide', 'set', revision, position)
            self.cli('send', source, data=b'echo private-draft')
            self.first_use('resume-' + position)
            proof = self.root / 'proof'
            self.assertEqual(proof.read_text(), 'private-draft-after\n')
            proof.unlink()
            self.assertEqual(json.loads(self.cli('guide'))['position'], 'done')
        current, = json.loads(self.cli('list'))
        self.assertEqual((current['target'], current['pid']), (original['target'], original['pid']))
        self.assertEqual(profile.read_bytes(), before)
        self.assertFalse((self.root / 'notes.md').exists())
        self.assertFalse((self.root / '.gents').exists())

    def test_guide_optional_examples_are_skippable_and_never_apply_preferences_or_links(self):
        path = self.guide_profile()
        profile = path.read_bytes()
        source = self.cli('open', '--', '/bin/sh', '-i')
        self.cli('send', source, data=b'echo untouched-draft')
        original = self.status(source)
        before = self.cli('journal')
        for position in ('shortcuts', 'harness', 'remote', 'bay'):
            with self.subTest(position=position):
                revision = json.loads(self.cli('guide'))['revision']
                self.cli('guide', 'set', revision, position)
                self.first_use('resume-example-' + position)
                self.assertEqual(json.loads(self.cli('guide'))['position'], 'done')
                self.assertEqual(path.read_bytes(), profile)
                self.assertEqual(self.cli('journal'), before)
                self.assertIn('echo untouched-draft', self.cli('capture', source))
                only, = json.loads(self.cli('list'))
                self.assertEqual((only['pid'], only['target']), (original['pid'], original['target']))
        for name in ('route-bindings', 'session-map'):
            self.assertFalse((self.root / 'state/gentrix-desktop' / name).exists())
        self.assertFalse((self.root / '.gents').exists())

    def test_killed_guide_rebuilds_only_the_sample_from_search(self):
        path = self.guide_profile()
        self.first_use('crash')
        before, = json.loads(self.cli('list'))
        self.assertEqual(json.loads(self.cli('guide'))['position'], 'search')
        self.assertFalse((self.root / 'proof').exists())
        self.assertEqual(json.loads(self.cli('tabs', '--workspace-ui'))['guide']['position'], 'search')
        path.write_text('schema=1\n[bindings]\n"ctrl+h"="split.right"\n')
        self.first_use('resume')
        after, = json.loads(self.cli('list'))
        self.assertEqual(before['target'], after['target'])
        self.assertEqual(before['pid'], after['pid'])
        self.assertEqual((self.root / 'proof').read_text(), 'private-draft-after\n')
        self.assertEqual(json.loads(self.cli('guide'))['position'], 'done')


    def interrupted_layout(self, fallback, ended=False):
        if not fallback:
            # Real prior keepers, not extra rows on the same keeper. A
            # different boot or serial alone is not a selection identity.
            for _ in range(2):
                self.cli('space-new', 'Équipe A')
                runtime.stop(self.node)
                runtime.stop(self.keeper)
                self.keeper = self.service('gentrix-keeper')
                self.node = self.service('gentrix-node')
        space = self.cli('space-new', 'Équipe A')
        self.cli('space-new', 'Empty')
        original = self.cli('open', '--space', space, '--', '/bin/cat')
        right = self.cli('split', original, 'right', '1', '--operation', runtime.OP,
                         '--purpose', 'private-purpose', '--', '/bin/cat')
        location = json.loads(self.cli('address', right))
        self.cli('park', location['tab'], '2', 'unlimited')
        checkpoint = json.loads(self.cli('saved'))['checkpoint']
        if fallback:
            if ended:
                from layout import Layout
                tab, = checkpoint['layout']['tabs']
                operation = '2' * 32
                fd, request, _ = Layout.review(self, tab, tab['hold']['operation'], options=['--operation', operation])
                os.write(fd, f"end {tab['id']}\n".encode())
                receipt = json.loads(request.communicate(timeout=5)[0])
                self.assertEqual(request.returncode, 0)
                self.assertEqual([s['pane'] for s in receipt['changed']['stops']], [original, right])
                checkpoint['later'] = sorted([dict(operation=operation, target=t, effect='ended')
                                              for t in [tab['root'], location['target']]], key=lambda d: d['target']['pane'])
                checkpoint['observedExits'] = []
                for pane in [original, right]:
                    final = json.loads(self.cli('wait', pane, '3'))
                    self.assertEqual((final['exit'], final['eof']), (-15, True))
                    checkpoint['observedExits'].append(dict(target=final['target'], code=-15, drained=True))
            else:
                self.cli('space-new', 'Torn')
            serial = json.loads(self.cli('saved'))['checkpoint']['serial']
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        if fallback:
            (self.root / 'state/gentrix/layouts' / f'v1-{serial}.seal').write_bytes(b'torn')
            checkpoint['fallback'] = True
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        saved = datetime.fromtimestamp(int(checkpoint['savedUnixMs']) / 1000, timezone.utc)
        mode = 'ended' if ended else 'fallback' if fallback else 'complete'
        sp.run([runtime.BIN / 'gentrix-qt-test', '--interrupted', mode,
                right, location['task'], checkpoint['layout']['instance']['keeper'], checkpoint['serial'],
                saved.isoformat(timespec='milliseconds').replace('+00:00', 'Z'), location['target']['run']],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(json.loads(self.cli('list')), [])
        live = json.loads(self.cli('tabs'))
        self.assertEqual(live['layout']['tabs'], [])
        if fallback:
            self.assertEqual(live['interrupted'], checkpoint)
            self.assertEqual(json.loads(self.cli('saved'))['checkpoint'], checkpoint)
        else:
            self.assertNotIn('interrupted', live)
            self.assertEqual([s['name'] for s in live['layout']['spaces']], ['New live space'])
        self.cli('address', 'task:' + location['task'], failure='Missing')
        if fallback:
            self.cli('space-new', 'New live space')
        # Rotate both generations of the live checkpoint, then lose the
        # coordinator and every window that held a copy of the first tree.
        current = self.cli('open', '--purpose', 'task:' + location['task'], '--', '/bin/cat')
        self.cli('send', current, data=b'untouched-draft')
        self.cli('wait-output', current, '3', '--screen', 'untouched-draft')
        runtime.stop(self.node)
        self.node = self.service('gentrix-node')
        before = self.cli('saved'), self.cli('pending'), self.cli('journal'), self.status(current)
        sp.run([runtime.BIN / 'gentrix-qt-test', '--interrupted', 'earlier-' + mode,
                right, location['task'], checkpoint['layout']['instance']['keeper'], checkpoint['serial'],
                saved.isoformat(timespec='milliseconds').replace('+00:00', 'Z'), location['target']['run']],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.cli('saved'), self.cli('pending'), self.cli('journal'), self.status(current)), before)
        self.assertEqual(self.cli('capture', current), 'untouched-draft')

    def test_recovery_focus_never_claims_input_or_recovers_a_parked_tab(self):
        first = self.cli('open', '--', '/bin/cat')
        right = self.cli('split', first, 'right', '1', '--purpose', 'private-focus', '--', '/bin/cat')
        location = json.loads(self.cli('address', right))
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        def run(mode):
            sp.run([self.bin / 'gentrix-qt-test', '--recovery-focus', mode, right, location['task']],
                   cwd=self.root, env=env, timeout=25, check=True)
        run('save')
        mark = json.loads(self.cli('recovery-focus'))['focus']
        self.assertEqual(mark['target'], location['target'])
        self.cli('send', right, data=b'-later')
        self.cli('wait-output', right, '3', '--screen', 'same-draft-later')
        space = self.cli('space-new', 'Other')
        review = json.loads(self.cli('move-review', location['tab'], '2', space))
        self.cli('move', location['tab'], '2', location['space'], space, review['layout'])
        other = self.cli('open', '--purpose', 'private-focus', '--', '/bin/cat')
        before = self.cli('list')
        run('warm')
        self.assertEqual(self.cli('list'), before)
        self.assertEqual(self.cli('capture', right), 'same-draft-later')
        self.assertEqual(json.loads(self.cli('recovery-focus'))['focus'], mark)
        self.cli('park', location['tab'], '3', 'unlimited')
        saved = self.cli('saved')
        run('parked')
        self.assertEqual(self.cli('saved'), saved)
        self.assertEqual(self.status(other)['grants']['writer']['generation'], '0')
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        run('cold')
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint'], json.loads(saved)['checkpoint'])
        self.assertIsNone(json.loads(self.cli('recovery-focus'))['focus'])

    def test_recovery_focus_unequal_nested_dividers_survive_warm_and_cold_returns(self):
        root = self.cli('open', '--', '/bin/cat')
        left = self.cli('split', root, 'left', '1', '--', '/bin/cat')
        above = self.cli('split', left, 'above', '2', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        address = json.loads(self.cli('address', above))
        def run(mode):
            sp.run([self.bin / 'gentrix-qt-test', '--recovery-focus', mode, above, address['task']],
                   cwd=self.root, env=env, timeout=20, check=True)
        run('save-shares')
        mark = json.loads(self.cli('recovery-focus'))['focus']
        self.assertEqual(mark['target'], address['target'])
        a, b = mark['dividers']['pairs']
        self.assertEqual((a['fork'], b['fork']), ('2', '3'))
        self.assertAlmostEqual(a['incoming'], 5600, delta=10)
        self.assertAlmostEqual(b['incoming'], 4000, delta=10)
        before = self.cli('saved'), self.cli('list'), self.cli('journal')
        run('warm-shares')
        run('compact-shares')
        self.assertEqual((self.cli('saved'), self.cli('list'), self.cli('journal')), before)
        for pane in (root, left, above):
            self.assertEqual(self.status(pane)['grants']['size']['generation'], '0')
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        run('cold-shares')
        self.assertEqual(json.loads(self.cli('recovery-focus'))['focus'], mark)
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_recovery_focus_restores_only_the_same_held_grid_and_history_after_a_move(self):
        pane = self.cli('open', '--', '/bin/sh', '-c',
                        'seq 1 75; echo private-界-history; seq 1 80; echo private-grid; exec cat')
        self.cli('wait-output', pane, '3', '--screen', 'private-grid')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        location = json.loads(self.cli('address', pane))
        def run(mode):
            sp.run([self.bin / 'gentrix-qt-test', '--recovery-focus', mode, pane, location['task']],
                   cwd=self.root, env=env, timeout=20, check=True)
        def mark():
            return json.loads(self.cli('recovery-focus'))['focus']
        path = self.root / 'state/gentrix-desktop/recovery-focus'
        run('select-grid')
        grid = mark()
        self.assertGreaterEqual(grid['position']['start'][1], 0)
        self.assertNotIn('parsed', grid)
        self.assertNotIn(b'private-', path.read_bytes())
        prior = self.cli('list')
        run('position-grid')
        self.assertEqual(self.cli('list'), prior)
        self.cli('recovery-focus', 'forget', grid['revision'])
        run('select-history')
        held = mark()
        self.assertLess(held['position']['start'][1], 0)
        self.assertLess(held['position']['top'], 0)
        self.assertNotIn(b'private-', path.read_bytes())
        space = self.cli('space-new', 'Moved')
        review = json.loads(self.cli('move-review', location['tab'], '1', space))
        self.cli('move', location['tab'], '1', location['space'], space, review['layout'])
        runtime.stop(self.node)
        self.node = self.service('gentrix-node')
        before = self.cli('list'), self.cli('saved'), self.cli('journal')
        run('position-history')
        self.assertEqual(mark(), held)
        def move_point(point):
            self.cli('recovery-focus', 'save', mark()['revision'], 'task:' + location['task'],
                     '--target', json.dumps(location['target']), '--position', json.dumps(point))
        top = held['position']['top']
        move_point(dict(held['position'], start=[0, top], end=[0, top]))
        run('position-scroll')
        move_point(dict(held['position'], top=-16384, start=[0, -16384]))
        run('position-unavailable')
        move_point(held['position'])
        self.assertEqual((self.cli('list'), self.cli('saved'), self.cli('journal')), before)
        self.cli('resize', pane, '100', '32')
        self.cli('send', pane, data=b'private-\xe7\x95\x8c-history')
        self.cli('wait-output', pane, '3', '--screen', 'private-界-history')
        before = self.cli('list')
        run('expired')
        self.assertNotIn('position', mark())
        self.assertEqual(self.cli('list'), before)

    def test_rectangle_returns_across_scrollback_without_storing_text_or_claiming_input(self):
        lines = ['ab界Z', 'a界!Z', 'abe\u0301xZ', 'a\U0001f600QZ', 'a', 'abRTZ'] + ['middle'] * 21 + ['private-grid private-界-history']
        pane = self.cli('open', '--', '/bin/sh', '-c', 'printf "%s" "$1"; exec cat', 'sh', '\n'.join(lines))
        self.cli('wait-output', pane, '3', '--screen', 'private-grid')
        address = json.loads(self.cli('address', pane))
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        def run(mode):
            sp.run([self.bin / 'gentrix-qt-test', '--recovery-focus', mode, pane, address['task']],
                   cwd=self.root, env=env, timeout=20, check=True)
        def mark():
            return json.loads(self.cli('recovery-focus'))['focus']
        run('select-rectangle')
        point = mark()['position']
        self.assertTrue(point['rectangle'])
        self.assertEqual((point['start'], point['end']), ([3, 1], [2, -4]))
        self.assertNotIn(b'abRTZ', (self.root / 'state/gentrix-desktop/recovery-focus').read_bytes())
        before = self.cli('list'), self.cli('saved'), self.cli('journal')
        run('position-rectangle')
        def replace(**changes):
            self.cli('recovery-focus', 'save', mark()['revision'], 'task:' + address['task'], '--target',
                     json.dumps(address['target']), '--position', json.dumps(point | changes))
        replace(end=point['start'], top=0)
        run('position-cell')
        replace(end=[511, 0])
        run('position-missing-cell')
        replace(end=[0, -16384], top=0)
        run('position-unavailable')
        self.assertEqual((self.cli('list'), self.cli('saved'), self.cli('journal')), before)
        replace()
        self.cli('send', pane, data=b'new-frame')
        self.cli('wait-output', pane, '3', '--screen', 'new-frame')
        run('expired')
        self.assertNotIn('position', mark())

    def test_cold_deep_split_of_drained_exits_does_not_prompt_for_recovery(self):
        root = self.cli('open', '--', '/bin/sh', '-c', 'exit 0')
        self.cli('wait', root, '3')
        last = root
        for revision in range(1, 5):
            last = self.cli('split', root, 'below', str(revision), '--', '/bin/sh', '-c', 'exit 19')
            self.cli('wait', last, '3')
        self.cli('journal')
        task = json.loads(self.cli('address', last))['task']
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        before = self.cli('saved')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--cold-decision', 'drained', last, task],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(self.cli('saved'), before)
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_cold_exit_signal_and_unobserved_neighbor_remain_distinct(self):
        first = self.cli('open', '--', '/bin/sh', '-c', 'echo private-output; exit 0')
        second = self.cli('split', first, 'right', '1', '--', '/bin/sh', '-c', 'kill -KILL $$')
        self.cli('split', first, 'below', '2', '--', '/bin/cat')
        for pane in (first, second):
            self.cli('wait', pane, '3')
        self.cli('journal')
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        before = self.cli('saved')
        sp.run([self.bin / 'gentrix-qt-test', '--recorded-exit', first, second], cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(self.cli('saved'), before)
        self.assertEqual(self.cli('list'), '[]')

    def test_review_leader_folder_and_recheck_missing_mount_without_launch(self):
        self.recovery_folder('review')

    def test_lost_folder_reply_checks_once_and_preserves_the_cold_reference(self):
        self.recovery_folder('lost')

    def test_lost_folder_and_inspection_replies_keep_the_original_id(self):
        self.recovery_folder('unknown')

    def recovery_folder(self, mode):
        folder = self.root / 'earlier folder'
        folder.mkdir()
        pane = self.cli('open', '--cwd', folder, '--', '/bin/sh', '-c',
                        'echo launch >> runs; echo private-output; exec /bin/cat')
        self.cli('wait-output', pane, '3', '--screen', 'private-output')
        task = json.loads(self.cli('address', pane))['task']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        def run(mode):
            sp.run([self.bin / 'gentrix-qt-test', '--recovery-folder', mode, task],
                   cwd=self.root, env=env, timeout=30, check=True)
        run(mode)
        address = json.loads(self.cli('address', pane))
        owner = address['target']['instance']
        saved = json.loads(self.cli('recovery-folder', 'show', 'task:' + task, '--target', json.dumps(address['target']),
                                    '--instance', owner['boot'], owner['keeper']))
        self.assertEqual(json.loads(self.cli('inspect', saved['operation'])), {'saved_folder': saved})
        self.assertEqual(saved['entry']['path'], str(folder))
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        folder.rename(self.root / 'unmounted')
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        before = self.cli('saved'), self.cli('journal')
        run('cold')
        self.assertEqual(self.cli('list'), '[]')
        self.assertEqual(before, (self.cli('saved'), self.cli('journal')))
        self.assertEqual((folder / 'runs').read_text(), 'launch\n')

    def test_independent_shell_requires_explicit_review_after_host_program_repair(self):
        self.independent_shell('repair')

    def test_review_new_home_shell_from_fallback_never_replays_old_job(self):
        self.independent_shell()

    def test_lost_independent_shell_reply_inspects_without_requesting_input(self):
        self.independent_shell('lost')

    def test_lost_independent_shell_and_lookup_keep_only_manual_review(self):
        self.independent_shell('unknown')

    def test_lost_post_launch_layout_keeps_the_independent_shell_reminder(self):
        self.independent_shell('lost-layout')

    def test_independent_shell_does_not_claim_input_after_a_later_split(self):
        self.independent_shell('changed')

    def test_independent_shell_respects_newer_window_input(self):
        self.independent_shell('gesture')

    def independent_shell(self, mode=None):
        folder = self.root / 'previous working directory'
        folder.mkdir()
        old = self.cli('open', '--cwd', folder, '--', '/bin/sh', '-c',
                       'echo launch >> runs; echo private-output; exec /bin/cat')
        self.cli('wait-output', old, '3', '--screen', 'private-output')
        original = json.loads(self.cli('address', old))
        self.cli('space-new', 'Not committed to the fallback')
        serial = json.loads(self.cli('saved'))['checkpoint']['serial']
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        (self.root / 'state/gentrix/layouts' / f'v1-{serial}.seal').write_bytes(b'torn')
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        args = [self.bin / 'gentrix-qt-test', '--independent', original['task'], old]
        if mode:
            args.append(mode)
        cursor = json.loads(self.cli('events'))['resume']
        if mode == 'repair':
            env['SHELL'] = str(self.root / 'missing "shell"\\nArguments: custom\u200f\u00a0\U000e0061')
            before = self.cli('saved'), self.cli('journal')
        sp.run(args, cwd=self.root, env=env, timeout=30, check=True)
        events = json.loads(self.cli('events', '--after', cursor))['events']
        opened = [event['activity']['opened'] for event in events if 'opened' in event['activity']]
        if mode == 'repair':
            self.assertEqual(opened, [])
            self.assertEqual((self.cli('saved'), self.cli('journal')), before)
            self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
            self.assertEqual(self.cli('list'), '[]')
            self.assertEqual((folder / 'runs').read_text(), 'launch\n')
            return
        self.assertEqual(len(opened), 2 if mode == 'changed' else 1)
        jobs = json.loads(self.cli('list'))
        self.assertEqual(len(jobs), len(opened))
        job, = (j for j in jobs if j['target'] == opened[0]['program']['target'])
        self.assertNotEqual(job['target']['run'], original['target']['run'])
        self.assertNotEqual(job['target']['instance'], original['target']['instance'])
        self.assertEqual((folder / 'runs').read_text(), 'launch\n')
        self.assertFalse((folder / 'proof').exists())
        self.assertNotIn('interrupted', json.loads(self.cli('tabs')))
        reminders = json.loads(self.cli('reminders'))['reminders']
        if mode:
            ticket, = reminders
            self.assertEqual((ticket['operation'], ticket['recoveryTask']), (opened[0]['operation'], original['task']))
            self.assertEqual(json.loads(self.cli('inspect', ticket['operation'])), {'opened': job['target']})
            self.assertTrue(all(j['grants']['writer']['generation'] == '0' for j in jobs))
            self.assertFalse((self.root / 'proof').exists())
        else:
            self.assertEqual((self.root / 'proof').read_text().strip(), str(self.root))
            self.assertEqual(reminders, [])

    def test_interrupted_file_check_clears_stale_results_and_does_not_run_project_setup(self):
        root = self.root / 'recorded root'
        root.mkdir()
        path = root / 'file.bin'
        path.write_bytes(b'private bytes\0\xff')
        (self.root / 'restored file').write_bytes(path.read_bytes())
        (self.root / 'another file').write_bytes(b'other content')
        setup = root / '.envrc'
        setup.write_text('touch unexpected\n')
        setup.chmod(0o755)
        space = json.loads(self.cli('tabs'))['layout']['space']
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        pane = self.cli('project-open', project, space)
        self.cli('wait-output', pane, '3', '--screen', 'gx-ready>')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        checkpoint = json.loads(self.cli('saved'))['checkpoint']
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--recovery-file', digest], cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'repair-ready')
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        plan = json.loads(self.cli('project-repair', 'review', project, self.root / 'original', *guard))
        self.cli('project-repair', 'apply', plan['review'], *guard, data=json.dumps(plan['request']).encode())
        (self.root / 'repair-done').touch()
        self.assertEqual(ui.wait(timeout=20), 0)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint'], checkpoint)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertFalse((self.root / 'original/unexpected').exists())
        self.assertEqual((self.root / 'original/file.bin').read_bytes(), b'private bytes\0\xff')
        self.assertEqual((self.root / 'restored file').read_bytes(), b'private bytes\0\xff')
        self.assertEqual((self.root / 'another file').read_bytes(), b'other content')

    def test_interrupted_layout_survives_refresh_and_live_edit(self):
        self.interrupted_layout(False)

    def test_observer_sees_only_complete_generation_after_torn_write(self):
        self.interrupted_layout(True)

    def test_later_end_overrides_both_launch_choices_on_an_older_parked_snapshot(self):
        self.interrupted_layout(True, ended=True)

    def raw_echo(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'ready-')
with open('received', 'wb', buffering=0) as log:
    while data := os.read(0, 64):
        log.write(data)
        os.write(1, data)
''')
        self.cli('wait-output', pane, '3', '--screen', 'ready-')
        return pane

    def test_voluntary_input_release_keeps_size_and_does_not_regrant_on_recovery(self):
        pane = self.raw_echo()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--controls', 'release', pane],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'control-held')
        sample = json.loads(self.cli('controls', pane))
        self.assertEqual(sample['grants']['writer']['generation'], '3')
        self.assertTrue(sample['grants']['writer']['owner'])
        self.assertEqual(sample['grants']['size'], dict(generation='1', owner=None))
        self.assertEqual((self.root / 'received').read_bytes(), b'ab')
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        (self.root / 'owner-changed').touch()
        output, _ = ui.communicate(timeout=12)
        self.assertEqual(ui.returncode, 0, output.decode())
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_terminal_progress_distinguishes_full_transfer_from_catching_up_after_review(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, time, tty
tty.setraw(0)
os.write(1, b'private-origin')
for step in ('rebase', 'damage', 'latest'):
    while not os.path.exists(step): time.sleep(.01)
    os.write(1, b'\r\nprivate-' + step.encode())
os.read(0, 1)
''')
        cursor = json.loads(self.cli('wait-output', pane, '3', '--screen', 'private-origin'))['resume']
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--frame-trail', pane, before['frame']],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'holding-origin')
        sample = json.loads(self.cli('retention', pane))
        self.assertEqual(sample['cachedFrame'], before['frame'])
        self.cli('release-cache', pane, sample['cachedFrame'], sample['evictions'], '--target', json.dumps(before['target']))
        for step in ('rebase', 'damage', 'latest'):
            (self.root / step).touch()
            # A screen wait would itself repopulate the released cache at
            # the old frame before the child has written the next row.
            cursor = json.loads(self.cli('wait-output', pane, '3', '--after', cursor))['resume']
            now = self.status(pane)
            if step == 'rebase':
                (self.root / 'full-frame').write_text(now['frame'])
                (self.root / 'sample-first').touch()
                runtime.until(ui.stdout.fileno(), b'full-received')
        (self.root / 'last-frame').write_text(now['frame'])
        (self.root / 'sample-last').touch()
        output, _ = ui.communicate(timeout=20)
        self.assertEqual(ui.returncode, 0, output.decode())
        self.assertEqual(self.status(pane)['grants'], before['grants'])
        self.assertFalse(json.loads(self.cli('retention', pane))['historyGap'])

    def test_key_before_window_activation_pauses_the_rest_of_the_line(self):
        pane = self.raw_echo()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--inactive-input', pane],
               cwd=self.root, env=env, check=True, timeout=20)
        self.assertEqual((self.root / 'received').read_bytes(), b'before-after')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_full_writer_queue_pauses_key_paste_mouse_and_combined_ime_without_replaying(self):
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        for mode in ('key', 'paste', 'mouse', 'ime'):
            with self.subTest(mode=mode):
                pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, sys, tty
tty.setraw(0)
os.write(1, b'\x1b[?2004h\x1b[?1002h\x1b[?1006hqueue-ready')
with open('typed-' + sys.argv[1], 'wb', buffering=0) as log:
    received = 0
    while True:
        data = os.read(0, 4096)
        log.write(data)
        received += len(data)
        if received == 65536 + 12:
            os.write(1, b'\r\nqueue-drained')
        if b'!' in data:
            os.write(1, b'\r\nqueue-done')
            break
''', mode)
                ui = sp.Popen([self.bin / 'gentrix-qt-test', '--full-input', mode, pane],
                              cwd=self.root, env=env, stdout=sp.PIPE)
                self.addCleanup(runtime.stop, ui)
                runtime.until(ui.stdout.fileno(), b'writer-attached')
                # Stop only the private node after attachment. No input credit
                # can return until the GUI has handled the refused gesture.
                self.node.send_signal(signal.SIGSTOP)
                try:
                    _, status = os.waitpid(self.node.pid, os.WUNTRACED)
                    self.assertTrue(os.WIFSTOPPED(status))
                    (self.root / ('paused-' + mode)).touch()
                    runtime.until(ui.stdout.fileno(), b'writer-full')
                finally:
                    self.node.send_signal(signal.SIGCONT)
                output, _ = ui.communicate(timeout=15)
                self.assertEqual(ui.returncode, 0, output.decode())
                self.assertEqual((self.root / ('typed-' + mode)).read_bytes(),
                                 b'\x1b[200~' + b'x' * 65536 + b'\x1b[201~' + '日!'.encode())
                self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def interrupted_paste(self, mode):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, sys, time, tty
tty.setraw(0)
os.write(1, b'\x1b[?2004hready')
for i in range(1, int(sys.argv[1]) + 1):
    gate = 'drain' if i == 1 else 'again'
    while not os.path.exists(gate): time.sleep(.01)
    received = bytearray()
    while not received.endswith(b'\x1b[201~'):
        received.extend(os.read(0, 4096))
    with open(f'received-{i}', 'wb') as log: log.write(received)
    os.write(1, f'drained-{i}'.encode())
assert os.read(0, 64) == b'fresh'
''', '2' if mode == 'race' else '1')
        self.cli('wait-output', pane, '3', '--screen', 'ready')

        def interrupt(i):
            self.cli('paste', pane, '--bracketed', data=b'x' * 65536, failure='paste stopped after')
            (self.root / ('drain' if i == 1 else 'again')).touch()
            self.cli('wait-output', pane, '3', '--screen', f'drained-{i}')
            sample = json.loads(self.cli('controls', pane))
            self.assertFalse(sample['paste']['pending'])
            self.assertEqual(sample['paste']['interrupted']['generation'], str(i))
            return sample

        if mode != 'native':
            before = interrupt(1)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        args = [self.bin / 'gentrix-qt-test', '--controls' if mode == 'paste' else '--ack-paste', mode, pane]
        ui = sp.Popen(args, cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        if mode == 'race':
            runtime.until(ui.stdout.fileno(), b'paste-reviewed')
            self.cli('ack-paste', pane, '1', '--target', json.dumps(before['target']))
            before = interrupt(2)
        output, _ = ui.communicate(timeout=15)
        self.assertEqual(ui.returncode, 0, output.decode())
        sample = json.loads(self.cli('controls', pane))
        if mode in ('paste', 'race'):
            self.assertEqual(sample, before)
            self.cli('send', pane, data=b'wrong', failure='Busy')
            self.cli('ack-paste', pane, sample['paste']['interrupted']['generation'])
        else:
            self.assertEqual(sample['paste'], dict(pending=False, interrupted=None))
            self.assertEqual(sample['grants']['writer'], dict(generation='1', owner=None))
        for i in range(1, 3 if mode == 'race' else 2):
            received = (self.root / f'received-{i}').read_bytes()
            self.assertTrue(0 < len(received) - 12 < 65536)
            self.assertEqual(received, b'\x1b[200~' + b'x' * (len(received) - 12) + b'\x1b[201~')
        self.cli('send', pane, data=b'fresh')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)

    def test_observer_controls_explain_an_interrupted_paste_without_acknowledging_it(self):
        self.interrupted_paste('paste')

    def test_native_paste_acknowledgment_waits_for_framing_and_never_restores_the_uncertain_writer(self):
        self.interrupted_paste('native')

    def test_lost_paste_acknowledgment_requires_inspection_without_replaying(self):
        self.interrupted_paste('lost')

    def test_stale_paste_review_cannot_acknowledge_the_next_interruption(self):
        self.interrupted_paste('race')

    def test_text_zoom_is_private_while_reviewing_a_240_column_terminal(self):
        pane = self.cli('open', '--grid', '240x32', '--', '/usr/bin/python3', '-c', r'''
import os, signal, tty
tty.setraw(0)
signal.signal(signal.SIGWINCH, lambda *_: os._exit(33))
os.write(1, b'!= ->' + b'x' * 231 + b'tail')
assert os.read(0, 64) == b'!'
assert os.get_terminal_size(0) == (240, 32)
os.write(1, b'\r\nconfirmed')
''')
        initial = self.status(pane)
        config = self.root / 'zoom config'
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', XDG_CONFIG_HOME=str(config))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--view-zoom', pane], cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        final = self.status(pane)
        self.assertEqual(final['grants']['size'], initial['grants']['size'])
        self.assertEqual(final['grants']['writer']['generation'], '1')
        self.assertEqual((config / 'gentrix/gentrix.toml').read_text(),
                         "schema=1\n[appearance]\nsize=18\npadding=32\nligatures='on'\n[navigation]\ntabs='detailed_maps'\n")

    def test_smallest_viewer_fit_is_a_single_controller_resize_with_explicit_live_participants(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, signal, tty
tty.setraw(0)
def resized(*_):
    cols, rows = os.get_terminal_size(0)
    with open('sizes', 'a') as log:
        print(cols, rows, file=log)
    os.write(1, f'\r\nwinch {cols}x{rows}'.encode())
signal.signal(signal.SIGWINCH, resized)
os.write(1, b'ready')
while True:
    signal.pause()
''')
        other = self.cli('open', '--', '/bin/cat')
        before = self.status(other)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--viewer-sizing', self.cli('address', pane), self.cli('address', other)],
               env=env, cwd=self.root, check=True, timeout=35)
        changed, = (self.root / 'sizes').read_text().splitlines()
        cols, rows = map(int, changed.split())
        final = self.status(pane)
        self.assertEqual(final['size'], dict(cols=cols, rows=rows))
        self.assertEqual(final['grants']['size'], dict(generation='1', owner=None))
        self.assertEqual(final['grants']['writer']['generation'], '1')
        self.assertEqual(self.status(other)['grants'], before['grants'])

    def test_independent_size_control_and_committed_divider(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, signal, tty
tty.setraw(0)
def resized(*_):
    cols, rows = os.get_terminal_size(0)
    with open('sizes', 'a') as log:
        print(cols, rows, file=log)
    os.write(1, f'\r\nwinch {cols}x{rows}'.encode())
signal.signal(signal.SIGWINCH, resized)
os.write(1, b'ready')
with open('input', 'wb', buffering=0) as log:
    while True:
        data = os.read(0, 64)
        if not data: break
        log.write(data)
        os.write(1, b'\r\nreceived ' + data)
''')
        other = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        initial = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([runtime.BIN / 'gentrix-qt-test', '--sizing', pane, other],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'size-owned')
        before = self.status(pane)
        grants = before['grants']
        self.assertEqual(before['size'], {'cols': 96, 'rows': 30})
        self.assertEqual(grants['size']['generation'], '1')
        self.assertTrue(grants['size']['owner'] and grants['writer']['owner'])
        self.assertNotEqual(grants['size']['owner'], grants['writer']['owner'])
        self.cli('resize', pane, '121', '44', failure='Busy')
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.cli('park-review', tab['id'], tab['revision'], failure='size control')
        (self.root / 'blocked').touch()
        runtime.until(ui.stdout.fileno(), b'size-released')
        released = self.status(pane)
        self.assertEqual(released['grants']['size'], {'generation': '1', 'owner': None})
        self.assertEqual(released['grants']['writer'], grants['writer'])
        self.cli('park-review', tab['id'], tab['revision'], failure='Stale')
        revised, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(revised['id'], tab['id'])
        self.assertEqual(revised['splits'][-1]['anchor'], other)
        added = revised['splits'][-1]['target']['pane']
        self.assertEqual(self.status(added)['grants']['writer']['generation'], '0')
        self.cli('park-review', revised['id'], revised['revision'])
        (self.root / 'can-park').touch()
        runtime.until(ui.stdout.fileno(), b'size-lost-ready')
        current = self.status(pane)
        self.assertEqual(current['pid'], initial['pid'])
        self.assertEqual(current['grants']['writer'], grants['writer'])
        self.assertEqual(current['grants']['size']['generation'], '2')
        self.assertTrue(current['grants']['size']['owner'])
        self.assertEqual(self.status(other)['grants']['size']['generation'], '0')
        self.assertEqual(self.status(other)['size'], initial['size'])
        runtime.stop(self.node)
        self.node = self.service('gentrix-node')
        (self.root / 'size-restart').touch()
        output, _ = ui.communicate(timeout=25)
        self.assertEqual(ui.returncode, 0, output.decode())
        self.assertEqual((self.root / 'input').read_bytes(), b'ab')
        changes = [tuple(map(int, row.split())) for row in (self.root / 'sizes').read_text().splitlines()]
        # Linux can merge consecutive SIGWINCH signals from the two keyboard steps.
        self.assertIn(len(changes), (7, 8), changes)
        self.assertEqual(changes[0], (96, 30))
        for a, b in zip(changes[1:], changes[2:-3]):
            self.assertGreaterEqual(b[0], a[0])
        self.assertGreater(changes[2][0], changes[1][0])
        self.assertLess(changes[-3][0], changes[-4][0])
        self.assertEqual(changes[-2], changes[-4])  # Original grant: undo fits again.
        self.assertEqual(changes[-1], changes[-3])  # New grant: last balance survives local undo.
        final = self.status(pane)
        self.assertEqual(final['size'], dict(zip(('cols', 'rows'), changes[-1])))
        self.assertEqual(final['grants']['size'], {'generation': '2', 'owner': None})
        self.assertEqual(final['grants']['writer'], {'generation': '1', 'owner': None})
        self.cli('resize', pane, '121', '44')
        self.assertEqual(self.status(pane)['size'], {'cols': 121, 'rows': 44})

    def test_first_join_failure_preserves_exact_hidden_targets_and_retries_without_writers(self):
        self.before_first_frame('warm')

    def test_observer_retry_before_first_frame_never_becomes_an_input_route(self):
        self.before_first_frame('observer')

    def test_keeper_changes_between_layout_and_first_visual_attachment(self):
        self.before_first_frame('replaced')

    def test_first_join_failure_rejects_a_replacement_keeper_on_retry(self):
        self.before_first_frame('changed')

    def before_first_frame(self, mode):
        command = ('--', '/bin/sh', '-c', 'echo first-$1; exec /bin/cat', 'view')
        first = self.cli('open', *command, 'one')
        second = self.cli('open', *command, 'two')
        third = self.cli('split', second, 'right', '1', *command, 'three')
        original = json.loads(self.cli('list'))
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([runtime.BIN / 'gentrix-qt-test', '--first-frame', mode, first, second, third],
                      cwd=self.root, env=env, stdin=sp.PIPE, stdout=sp.PIPE)
        self.addCleanup(ui.stdin.close)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'layout-before-join')
        runtime.stop(self.node)
        if mode == 'replaced':
            runtime.stop(self.keeper)
            self.keeper = self.service('gentrix-keeper')
            self.node = self.service('gentrix-node')
        ui.stdin.write(b'x')
        ui.stdin.flush()
        runtime.until(ui.stdout.fileno(), b'views-offline')
        if mode == 'changed':
            runtime.stop(self.keeper)
            self.keeper = self.service('gentrix-keeper')
        if mode != 'replaced':
            self.node = self.service('gentrix-node')
        output, _ = ui.communicate(b'x', timeout=20)
        self.assertEqual(ui.returncode, 0, output.decode())
        jobs = json.loads(self.cli('list'))
        if mode in ('replaced', 'changed'):
            self.assertEqual(jobs, [])
        else:
            for field in ('pid', 'target', 'size', 'grants'):
                self.assertEqual([job[field] for job in jobs], [job[field] for job in original])
            self.assertEqual(self.cli('capture', first), 'first-one')
            self.assertEqual(self.cli('capture', second), 'first-two')
            self.assertEqual(self.cli('capture', third), 'first-three')

    def reconnect_desk(self, cold):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\nnavigation.status_order=["reviews","tabs","panes","parked"]\n')
        pane = self.cli('open', '--', '/bin/sh', '-i')
        initial = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([runtime.BIN / 'gentrix-qt-test', '--reconnect', 'cold' if cold else 'warm', pane],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'draft-ready')
        runtime.stop(self.node)
        if cold:
            runtime.stop(self.keeper)
            self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        (self.root / 'services-ready').touch()
        output, _ = ui.communicate(timeout=25)
        self.assertEqual(ui.returncode, 0, output.decode())
        if cold:
            self.assertEqual(json.loads(self.cli('list')), [])
            self.assertFalse((self.root / 'continued').exists())
        else:
            final, = json.loads(self.cli('list'))
            for field in ('pid', 'target', 'size'):
                self.assertEqual(final[field], initial[field])
            self.assertEqual(final['grants']['writer']['generation'], '2')
            self.assertEqual(final['grants']['size'], initial['grants']['size'])
            self.assertEqual((self.root / 'continued').read_text(), f"{initial['pid']} interrupted\n")

    def test_refresh_preserves_the_original_draft_without_reclaiming_input(self):
        self.reconnect_desk(False)

    def test_refresh_refuses_a_replacement_keeper(self):
        self.reconnect_desk(True)

    def test_rectangles_follow_cells_in_history_and_on_screen(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
rows = ['ab\x1b[38;2;18;52;86m界\x1b[0mZ', 'a界!Z', 'abe\u0301xZ', 'a\U0001f600QZ', 'a', 'abRTZ']
os.write(1, ('\r\n'.join(rows + ['middle']*18 + rows)).encode())
with open('typed', 'wb') as log:
    while True:
        data = os.read(0, 128)
        log.write(data)
        if b'!' in data: break
os.write(1, b'\r\nfinished')
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--rectangle', pane],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(), b'!')

    def test_link_review_pins_destination_not_label_without_taking_control(self):
        pane = self.cli('open', '--grid', '24x3', '--', '/usr/bin/python3', '-c', r'''
import os, time, tty
tty.setraw(0)
def linked(uri, label):
    return '\x1b]8;;' + uri + '\x07' + label + '\x1b]8;;\x07'
os.write(1, (linked('urn:example:old', 'earlier') + '\r\n界' +
             linked('https://example.org/a?b=1&c=%0A', 'different.test') + '\r\nsecond\r\nend\x1b[H').encode())
while not os.path.exists('change'): time.sleep(.01)
os.write(1, ('\x1b[1;3H' + linked('https://other.test/', 'different.test') + '\x1b[3;1Hchanged').encode())
os.read(0, 1)
''')
        self.cli('wait-output', pane, '3', '--screen', 'second')
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--links', pane], cwd=self.root, env=env, timeout=25, check=True)
        after = self.status(pane)
        self.assertEqual(after['grants'], before['grants'])
        self.assertEqual(after['target'], before['target'])
        self.assertIn('changed', self.cli('capture', pane))

    def test_caret_tracks_each_half_of_a_wide_glyph_without_splitting_text(self):
        pane = self.cli('open', '--grid', '30x4', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, 'e\u0301=界\U0001f600Z\x1b[6 q\x1b[1;3H'.encode())
with open('typed', 'wb') as log:
    for key, position in [(b't', b'4'), (b'r', b'30'), (b'h', b'3'), (b'e', b'5'), (b't', b'6'), (b'!', b'7')]:
        data = os.read(0, 1)
        log.write(data)
        assert data == key
        os.write(1, b'\x1b[1;' + position + b'H')
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--wide-caret', pane], cwd=self.root, env=env, timeout=20, check=True)
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertEqual((self.root / 'typed').read_bytes(), b'trhet!')

    def test_capture_pins_grid_cursor_selection_and_history_across_screen_switch(self):
        pane = self.cli('open', '--grid', '10x5', '--', '/usr/bin/python3', '-c', r'''
import os, time, tty
tty.setraw(0)
os.write(1, ('\x1b]133;A\x07e\x1b]133;B\x07\x1b[1;38;2;12;34;56marly\x1b[0m\r\n\x1b]133;C;cmdline_url=undisplayed\x07'
             '0123456\x1b[3;38;2;222;90;19m789more\x1b[0m1234567\r\nab\x1b[4;38;2;35;207;120m界e\u0301\x1b[0mY\r\n'
             'TAIL\x1b]133;D;0\x07\r\nEND\x1b[3;6H').encode())
while not os.path.exists('alternate'):
    time.sleep(.01)
os.write(1, b'\x1b[?1049h\x1b[?25l\x1b[H\x1b[7;38;2;18;52;86;48;2;102;68;34m<img>&alt\x1b[0m')
with open('typed', 'wb') as log:
    while True:
        data = os.read(0, 64)
        log.write(data)
        if b'!' in data: break
os.write(1, b'\r\ndone')
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--capture', pane],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(), b'!')

    def test_history_paint_limit_preserves_plain_rows_at_the_same_frame(self):
        pane = self.cli('open', '--grid', '160x6', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'older-history\r\n')
for _ in range(2050):
    os.write(1, b'\x1b[31mx\x1b[32my' * 80 + b'\x1b[0m\r\n')
os.write(1, b'budget-ready')
os.read(0, 1)
''')
        self.cli('wait-output', pane, '10', '--screen', 'budget-ready')
        original = self.status(pane)
        sp.run([runtime.BIN / 'gentrix-qt-test', '--plain-history', pane], cwd=self.root,
               env=dict(self.env, QT_QPA_PLATFORM='offscreen'), timeout=40, check=True)
        self.assertEqual(self.status(pane), original)

    def test_keyboard_copy_tracks_cells_and_never_writes_pending_motion(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, time, tty
tty.setraw(0)
lines = ['one two three', 'ax bx cx', '', 'a界e\u0301!', 'abc界', 'a😀Q', '',
         'p'*79 + 'q東京z', *['middle']*42, 'last row']
os.write(1, '\r\n'.join(lines).encode())
while not os.path.exists('alternate'):
    time.sleep(.01)
os.write(1, b'\x1b[?1049h\x1b[Honly-alt')
with open('typed', 'wb') as log:
    while True:
        data = os.read(0, 64)
        log.write(data)
        if b'!' in data: break
os.write(1, b'complete')
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--motions', pane],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(), b'!')

    def test_logical_selection_and_pinned_copy(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, time, tty
tty.setraw(0)
# Styled blanks belong to the selection even at the end of a logical line.
os.write(1, ('x'*72+' [\x1b[1;38;2;97;99;101m/tmp/cafe\u0301/東京-42.rs:18\x1b[0m]\x1b[42m  \x1b[0m\r\n'
             '  indented，\x1b[3;9;38;2;199;122;64mfinal\x1b[0m').encode())
while not os.path.exists('alternate'):
    time.sleep(.01)
os.write(1, b'\x1b[?1049h\x1b[Honly-alt')
with open('typed', 'wb') as log:
    while True:
        data = os.read(0, 64)
        log.write(data)
        if b'!' in data: break
os.write(1, b'complete')
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--selection', pane],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(), b'!')

    def test_find_holds_exact_wraps_and_history_without_writing(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"leader g"="terminal.find"\n')
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty, time
tty.setraw(0)
def gate(path):
    while not os.path.exists(path):
        time.sleep(.01)
# Cross a 64-row page, a wide-cell spacer, the history/screen boundary,
# then a soft wrap on the live grid. Hard breaks must not match.
rows = [f'before {i}' for i in range(63)] + ['x'*79+' EDGE', 'y'*79+'界e\u0301']
rows += [f'page {i}' for i in range(70)]
rows += ['z'*79+' EdGe', 'hard', 'break', 'q'*79+' edge'] + [f'active {i}' for i in range(19)]
os.write(1, '\r\n'.join(rows).encode())
gate('flood')
os.write(1, b'\r\nflood'*18000 + b'\r\n' + b'x'*65537 + b'\r\nafter-flood')
gate('alternate')
os.write(1, b'\x1b[?1049h\x1b[Hprivate-alt')
with open('typed', 'wb') as f:
    while True:
        data = os.read(0, 1024)
        f.write(data)
        if b'!' in data: break
os.write(1, b'completed')
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--find', pane],
               cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(), b'\x06\x01!')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_pointer_focus_waits_for_idle_and_never_redirects_typing_or_composition(self):
        left = self.raw_echo()
        right = self.cli('split', left, 'right', '1', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'ready-')
with open('peer', 'wb', buffering=0) as log:
    while data := os.read(0, 64):
        log.write(data)
        os.write(1, data)
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--pointer-focus', left, right], cwd=self.root,
               env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'received').read_bytes(), b'l!')
        self.assertEqual((self.root / 'peer').read_bytes(), 'rd字'.encode())
        for target in (left, right):
            self.assertEqual(self.status(target)['grants']['writer']['generation'], '1')

    def test_mouse_focus_consumes_the_entire_first_click_but_not_the_next_one(self):
        pane = self.cli('open', '--grid', '60x48', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'\x1b[?1002h\x1b[?1006hguest control')
with open('typed', 'wb', buffering=0) as log:
    while True:
        data = os.read(0, 1024)
        log.write(data)
        if data.endswith(b'!'): break
os.write(1, b'\x1b[?1002l\r\ndone')
''')
        peer = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--focus-click', pane, peer],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(),
                         b'\x1b[<0;1;1M\x1b[<0;1;1m\x1b[<2;1;1M\x1b[<2;1;1m'
                         b'\x1b[<1;1;1M\x1b[<1;1;1m\x1b[<16;1;1M\x1b[<16;1;1m!')
        self.assertEqual(self.cli('capture', peer), '')
        for target in (pane, peer):
            self.assertEqual(self.status(target)['grants']['writer']['generation'], '1')

    def test_mouse_reports_follow_the_press_and_never_the_scrollbar(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\nappearance.padding=24\n')
        pane = self.cli('open', '--grid', '80x48', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, '\x1b[?1002h\x1b[?1006hlocal selection\r\nab界e\u0301X'.encode())
with open('typed', 'wb', buffering=0) as log:
    while True:
        data = os.read(0, 1024)
        log.write(data)
        if data.endswith(b'!'): break
os.write(1, b'\x1b[?1002l\r\ndone')
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--mouse', pane],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(),
                         b'\x1b[<16;1;1M\x1b[<36;6;2M\x1b[<0;6;2m'
                         b'\x1b[<64;1;1M\x1b[<65;6;2M\x1b[<80;1;1M'
                         b'\x1b[<1;1;1M\x1b[<1;1;1m\x1b[<2;1;1M\x1b[<2;1;1m!')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_inline_images_hold_in_review_resume_and_clear_without_regrant(self):
        from base64 import b64encode
        from viewport import png_image
        upper = b'\0' + bytes.fromhex('f34f6aff' * 2 + '41d69dff' * 2)
        lower = b'\0' + bytes.fromhex('367ef2ff' * 2 + 'ffffff00' * 2)
        original = b64encode(png_image(4, 4, upper * 2 + lower * 2))
        os.mkfifo(self.root / 'advance')
        pane = self.cli('open', '--grid', '30x6', '--cell-pixels', '8x16', '--', '/usr/bin/python3', '-c', r'''
from base64 import b64encode
import os, tty
tty.setraw(0)
gate = os.open('advance', os.O_RDWR)
red, green, blue, clear = (bytes.fromhex(c) for c in ('f34f6aff', '41d69dff', '367ef2ff', 'ffffff00'))
def grid(title, a, b, c):
    rgba = (a*2 + b*2)*2 + (c*2 + clear*2)*2
    os.write(1, b'\x1b[2;5H\x1b_Ga=T,f=32,s=4,v=4,i=7,p=1,c=16,r=4,C=1,q=2;' +
             b64encode(rgba) + b'\x1b\\\x1b[6;24H\x1b_Ga=p,i=7,p=2,c=1,r=1,C=1,q=2;\x1b\\\x1b[H' + title)
os.write(1, b'\x1b[2;5H\x1b_Ga=T,f=100,i=7,p=1,c=16,r=4,C=1,q=2;' + ORIGINAL +
         b'\x1b\\\x1b[HOriginal color grid')
assert os.read(gate, 1) == b'a'
grid(b'Replaced color grid', green, blue, red)
with open('typed', 'wb') as log:
    log.write(os.read(0, 64))
os.write(1, b''.join(b'\x1b[2;5H\x1b_Ga=p,i=7,p=%d,c=1,r=1,C=1,q=2;\x1b\\' % n for n in range(2, 34)) +
         b'\x1b[HOver limit on images\x1b[K')
assert os.read(gate, 1) == b'b'
os.write(1, b'\x1b_Ga=d,d=I,i=7,q=2;\x1b\\\x1b[HCleared color grid\x1b[K')
os.read(0, 1)
'''.replace('ORIGINAL', repr(original)))
        initial = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--images', pane], cwd=self.root,
               env=env, timeout=25, check=True)
        after = self.status(pane)
        for key in ('pid', 'target', 'size', 'exit', 'eof'):
            self.assertEqual(after[key], initial[key])
        self.assertEqual(after['grants']['writer']['generation'], '1')
        self.assertEqual(after['grants']['size'], initial['grants']['size'])
        self.assertEqual((self.root / 'typed').read_bytes(), b'!')

    def test_terminal_maintenance_keeps_drafts_and_held_observer_output(self):
        os.mkfifo(self.root / 'advance')
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
gate = os.open('advance', os.O_RDWR)
os.write(1, b'oldest\r\n' + b'history\r\n' * 30 + b'ready\x1b[?1h\x1b[?2004h')
assert os.read(gate, 1) == b'a'
os.write(1, b'\r\n\x1b]133;A\x07shell> \x1b]133;B\x07newer')
with open('typed', 'wb', buffering=0) as log:
    for expected, output in [(b'\x1bOA', b'primary'), (b'x', b'\x1b[?1049h\x1b[Halternate\x1b[>11u'),
                             (b'\x1b[A', b'done')]:
        data = b''
        while len(data) < len(expected):
            data += os.read(0, 64)
        log.write(data)
        assert data == expected, data
        os.write(1, output)
    os.read(0, 1)
''')
        initial = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--maintain', pane], cwd=self.root,
               env=env, timeout=35, check=True)
        after = self.status(pane)
        for key in ('pid', 'target', 'size', 'exit', 'eof'):
            self.assertEqual(after[key], initial[key])
        self.assertEqual(after['grants']['writer']['generation'], '1')
        self.assertEqual(after['grants']['size'], initial['grants']['size'])
        self.assertEqual((self.root / 'typed').read_bytes(), b'\x1bOAx\x1b[A')

    def test_keyboard_protocol_is_owned_by_the_live_guest(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
def read_to(marker):
    data = bytearray()
    while not data.endswith(marker):
        data.extend(os.read(0, 1))
    return data
os.write(1, b'\x1b[>3u\x1b[?u')
with open('typed', 'wb', buffering=0) as log:
    log.write(read_to(b'u'))
    os.write(1, b'protocol-ready')
    log.write(read_to('日'.encode()))
    os.write(1, b'\x1b[>11u\x1b[?u')
    log.write(read_to(b'u'))
    os.write(1, b'\r\nall-keys')
    log.write(read_to('語'.encode()))
    os.write(1, b'\x1b[<2u\x1b[?u')
    log.write(read_to(b'u'))
    os.write(1, b'\r\nlegacy-ready')
    log.write(read_to(b'!'))
os.write(1, b'\r\nkeys-received')
''')
        sp.run([runtime.BIN / 'gentrix-qt-test', '--protocol-keys', pane],
               cwd=self.root, env=dict(self.env, QT_QPA_PLATFORM='offscreen'), timeout=20, check=True)
        # Kitty flags 3 exclude releases for Enter/Tab/Backspace. Adding
        # report-all (8) enables them and turns printable keys into CSI u.
        self.assertEqual((self.root / 'typed').read_bytes(),
                         b'\x1b[?3u\x1b[107;5u\x1b[107;5:2u\x1b[107;5:3u'
                         b'\x1b[13;2u\x1b[27u\x1b[27;1:3u' + '€日'.encode() +
                         b'\x1b[?11u\x1b[13;2u\x1b[13;2:3u\x1b[120u\x1b[120;1:3u'
                         + '𐐀'.encode() + b'\x1b[49;2u\x1b[49;1:3u'
                         b'\x1b[98u' + '語'.encode() + b'\x1b[?0u\x01\x03\x04'
                         # Legacy fixterms distinguishes shifted @ from direct Ctrl+@.
                         b'\x00\x1b[64;5u\x7f\x00\x7f\t\x1b[1;5A!')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_name_samples_use_the_foreground_pipeline_and_never_replace_a_draft(self):
        work = self.root / 'private-parent' / 'Build & <work>'
        work.mkdir(parents=True)
        tool = self.root / 'Worker.EXE'
        shutil.copy('/bin/cat', tool)
        pane = self.cli('open', '--', '/bin/sh', '-i', '-c', r'''
printf '\033]2;Reported\007'
/bin/sh -c 'cd "private-parent/Build & <work>" && echo pipeline-ready && exec /bin/cat' private-argument | ./Worker.EXE
''')
        self.cli('wait-output', pane, '3', '--screen', 'pipeline-ready')
        other = self.cli('open', '--', '/bin/true')
        self.cli('wait', other, '3')
        layout = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--name-samples', pane], cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'name-saved')
        tool.unlink()  # No verified executable name for this group member on the next check.
        os.rename(work, bytes(work.parent) + b'/\xff')
        (self.root / 'sample-again').touch()
        out, _ = ui.communicate(timeout=20)
        self.assertEqual(ui.returncode, 0, out.decode())
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(self.status(other)['grants']['writer']['generation'], '0')
        self.assertEqual(self.cli('capture', pane), 'pipeline-ready')
        self.assertEqual(json.loads(self.cli('search', 'Build & <work>'))['results'], [])

    def test_reported_title_and_fixed_name_never_retarget_a_tab(self):
        config = self.root / '.config/gentrix/gentrix.toml'
        config.parent.mkdir(parents=True)
        config.write_text('schema=1\n[bindings]\n"leader r"="tab.rename"\n"leader y"="pane.alias"\n')
        os.mkfifo(self.root / 'title-change')
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'\x1b]2;run &X\x07ready')
with open('typed', 'wb', buffering=0) as log:
    for title in ['new name', 'hidden\u202ehost', 'final']:
        log.write(os.read(0, 64))
        os.write(1, ('\x1b]2;' + title + '\x07').encode())
    with open('title-change', 'rb') as changed:
        os.write(1, b'\x1b]2;' + changed.read(32) + b'\x07')
    log.write(os.read(0, 64))
    os.write(1, b'done')
    os.read(0, 1)
''')
        other = self.cli('split', pane, 'right', '1', '--', '/bin/sh', '-c',
                         r"printf '\033]2;other\007'; exec /bin/cat")
        second = self.cli('open', '--', '/bin/cat')
        before = json.loads(self.cli('tabs'))
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--titles', pane, other, second],
               cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(), b'abcd')
        self.assertEqual(self.cli('capture', second), 'target-draft')
        for query in ('Trail &X', 'Night &Watch', 'other', 'final'):
            self.assertEqual(json.loads(self.cli('search', query))['results'], [])
        after = json.loads(self.cli('tabs'))
        self.assertGreaterEqual(int(after.pop('nowMs')), int(before.pop('nowMs')))
        self.assertEqual(after, before)
        for key in (pane, other, second):
            self.assertEqual(self.status(key)['grants']['writer']['generation'], '1')

    def test_reset_one_chord_preserves_custom_rebindings_and_close_reviews(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        old = (b'schema=1\r\n[list_keys]\r\nsearch_next="ctrl+j"\r\n[bindings]\r\n'
               b'"leader b"="navigation.forward" # displaced\r\n"alt+left"="navigation.back"\r\n'
               b'"primary+k"="palette" # portable\r\n"leader w"="tab.close"\r\n"leader x"="pane.close"\r\n')
        path.write_bytes(old)
        origin = self.cli('open', '--', '/bin/sh', '-i')
        other = self.cli('open', '--space', self.cli('space-new', 'Other'), '--', '/bin/cat')
        before = self.status(other)['grants']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--reset-key', origin, other],
               cwd=self.root, env=env, timeout=30, check=True)
        saved = path.read_bytes()
        for note in (b'# displaced', b'# portable', b'# private draft', b'search_next="ctrl+j"'):
            self.assertIn(note, saved)
        self.assertNotIn(b'\n', saved.replace(b'\r\n', b''))
        self.assertEqual(json.loads(self.cli('config', 'plan', '--previous'))['source'].encode(), old)
        self.assertEqual(json.loads(self.cli('config', 'show'))['intent']['bindings'],
                         {'ctrl+space':'leader', 'leader leader':'leader.send', 'leader w':'tab.close',
                          'leader x':'pane.close', 'alt+m':'navigation.back'})
        self.assertEqual((self.root / 'proof').read_text(), 'kept-draft\n')
        self.assertEqual(before, self.status(other)['grants'])
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_shortcut_import_reviews_only_selected_keys_and_keeps_pty(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        managed = self.root / 'managed.toml'
        (self.root / 'invalid-utf8.json').write_bytes(b'[\xff]')
        (self.root / 'not-whitespace.json').write_bytes(
            b'[\xc2\xa0{"key":"mod+g","command":"terminal.toggle"}]\r\n')
        prefix = b'schema=1\r\n[navigation]\r\npark_seconds=99 # retain\xc2\xa0space\r\n[bindings]\r\n'
        managed.write_bytes(prefix + b'"alt+l" = "pane.right"\r\n')
        path.symlink_to(managed)
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'READY')
with open('typed', 'wb', buffering=0) as f:
    while True:
        data = os.read(0, 1024)
        if not data: break
        f.write(data)
        os.write(1, data.hex().encode())
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--shortcuts', pane], cwd=self.root, env=env, timeout=25, check=True)
        self.assertTrue(path.is_symlink())
        text = managed.read_bytes()
        self.assertTrue(text.startswith(prefix))
        self.assertNotIn(b'\n', text.replace(b'\r\n', b''))
        self.assertFalse((self.root / 'forbidden').exists())
        self.assertEqual((self.root / 'typed').read_bytes(), b'a\x02!')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        bindings = json.loads(self.cli('config', 'explain', 'bindings'))['value']
        self.assertEqual(bindings, {'alt+l': 'pane.right', 'ctrl+b': 'leader', 'leader leader': 'leader.send',
                                    'leader z': 'pane.zoom', 'leader k': 'palette'})

    def test_sole_float_and_hidden_restore_share_the_live_keyboard_table(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('''schema = 1
[bindings]
"ctrl+g" = "pane.float"
"leader f" = "pane.moveFloat"
"leader n" = "pane.minimizeAll"
"leader u" = "pane.restoreAll"
"leader t" = "pane.transfer"
''')
        pane = self.cli('open', '--', '/bin/cat')
        original = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--float', pane], env=env, cwd=self.root, timeout=25, check=True)
        current, = json.loads(self.cli('list'))
        self.assertEqual(current['target'], original['target'])
        self.assertEqual(current['pid'], original['pid'])
        self.assertEqual(current['grants']['writer']['generation'], '1')
        self.assertEqual(current['grants']['size'], original['grants']['size'])
        self.assertEqual(self.cli('capture', pane), 'root-return')
        self.assertEqual(json.loads(self.cli('tabs'))['layout']['revision'], '1')

    def test_float_dock_keeps_the_original_view_and_only_the_target_gets_input(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('''schema = 1
[bindings]
"leader e" = "pane.emphasize"
"leader u" = "pane.undoSizes"
"leader d" = "pane.share"
"alt+q" = "pane.last"
"leader t" = "pane.transfer"
"leader m" = "pane.minimize"
"leader r" = "pane.restoreAll"
''')
        left = self.cli('open', '--', '/bin/cat')
        top = self.cli('split', left, 'right', '1', '--', '/bin/cat')
        bottom = self.cli('split', top, 'below', '2', '--', '/bin/cat')
        before = [self.status(pane) for pane in (left, top, bottom)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--float', left, top, bottom], env=env,
               cwd=self.root, timeout=35, check=True)
        layout, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(layout['revision'], '5')  # only the explicit rotation and new split
        for old, text in zip(before, ('untouched', 'neighbor', 'draft-paste-after')):
            pane = old['target']['pane']
            new = self.status(pane)
            self.assertEqual((new['target'], new['pid']), (old['target'], old['pid']))
            self.assertEqual(new['grants']['size'], old['grants']['size'])
            self.assertEqual(new['grants']['writer']['generation'], '1')
            self.assertEqual(self.cli('capture', pane), text)

    def test_minimized_panes_remain_live_and_restore_the_same_tree(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+q"="pane.last"\n')
        os.mkfifo(self.root / 'finish')
        left = self.cli('open', '--', '/bin/cat')
        top = self.cli('split', left, 'right', '1', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'ready\r\n')
with open('finish', 'rb') as signal:
    signal.read()
# Each title is a separately parsed update. The authority still has to answer
# every cursor query even if this minimized view never projects that frame.
for n in range(192):
    os.write(1, f'\x1b]2;burst-{n}\x07line-{n}\r\n\x1b[6n'.encode())
    reply = b''
    while not reply.endswith(b'R'):
        reply += os.read(0, 1)
    assert reply == f'\x1b[{min(24, n + 3)};1R'.encode(), reply
os.write(1, b'\x1b]2;done\x07complete')
''')
        bottom = self.cli('split', top, 'below', '2', '--', '/bin/cat')
        before = [self.status(pane) for pane in (left, top, bottom)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--minimize', left, top, bottom], env=env,
               cwd=self.root, timeout=35, check=True)
        layout, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(layout['revision'], '4')  # only the explicit split changed the tree
        self.assertIsNone(layout.get('hold'))
        extra = layout['splits'][-1]['target']['pane']
        self.assertEqual(self.status(extra)['grants']['writer']['generation'], '0')
        for old in before:
            new = self.status(old['target']['pane'])
            self.assertEqual((new['target'], new['pid']), (old['target'], old['pid']))
            self.assertEqual(new['grants']['size'], old['grants']['size'])
            self.assertEqual(new['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', left), 'draft')
        self.assertEqual(self.cli('capture', bottom), 'lowbackagain')
        self.assertEqual(self.status(top)['exit'], 0)

    def test_minimized_sole_pane_survives_whole_tab_park_and_recovery(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\nnavigation.status_order=["view","position"]\n')
        pane = self.cli('open', '--', '/bin/cat')
        old = self.status(pane)
        sp.run([self.bin / 'gentrix-qt-test', '--minimize', pane],
               env=dict(self.env, QT_QPA_PLATFORM='offscreen'), cwd=self.root, timeout=30, check=True)
        new = self.status(pane)
        self.assertEqual((new['target'], new['pid']), (old['target'], old['pid']))
        self.assertEqual(new['grants']['writer']['generation'], '3')
        self.assertEqual(self.cli('capture', pane), 'draftrestoredagain')
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(tab['revision'], '5')
        self.assertIsNone(tab.get('hold'))

    def test_window_placement_is_local_and_preserves_the_shared_dock(self):
        self.window_split('host')

    def test_window_placement_inherits_project_and_keeps_the_first_float(self):
        self.window_split('project')

    def test_window_placement_does_not_take_focus_from_newer_input(self):
        self.window_split('late')

    def window_split(self, mode):
        root = self.root
        project = None
        if mode == 'project':
            profile = root / '.config/gentrix/gentrix.toml'
            profile.parent.mkdir(parents=True)
            profile.write_text('schema=1\n[bindings]\n"alt+shift+w"="pane.next"\n"leader w"="split.window"\n')
            root = root / 'floating project'
            root.mkdir()
            project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
            source = self.cli('project-open', project, json.loads(self.cli('tabs'))['layout']['space'])
        else:
            source = self.cli('open', '--', '/bin/cat')
        before = self.status(source)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--split-window', mode, source],
               cwd=self.root, env=env, timeout=25, check=True)
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        branch, = tab['splits']
        self.assertEqual((branch['anchor'], branch['side']), (source, 'right'))
        pane = branch['target']['pane']
        self.assertEqual(json.loads(self.cli('address', pane)).get('project'), project)
        self.assertEqual(self.status(source)['pid'], before['pid'])
        self.assertEqual(self.status(source)['grants']['size'], before['grants']['size'])
        self.assertEqual(self.status(source)['grants']['writer']['generation'], '1')
        self.assertEqual(len(json.loads(self.cli('list'))), 2)
        reminders = json.loads(self.cli('reminders'))['reminders']
        if mode == 'late':
            ticket, = reminders
            self.assertEqual(ticket['placement']['anchor'], before['target'])
            self.assertEqual(ticket['placement']['side'], 'right')
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')
            self.assertEqual(self.cli('capture', source), 'local-later')
        else:
            self.assertEqual(reminders, [])
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
            self.assertEqual((self.root / 'window-path').read_text().strip(), str(root))

    def test_auto_balance_changes_only_untouched_runs_on_join_and_departure(self):
        from layout import transfer_args

        left = self.cli('open', '--', '/bin/cat')
        right = self.cli('split', left, 'right', '1', '--', '/bin/cat')
        before = self.status(left)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_REDUCE_MOTION='1')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--auto-balance', left, right], cwd=self.root, env=env,
                      stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'remove-column')
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        moving = tab['splits'][2]['target']['pane']
        request = json.loads(self.cli('move-pane-review', tab['id'], '5', moving, 'new'))['request']
        self.cli(*transfer_args(request))
        output, _ = ui.communicate(timeout=20)
        self.assertEqual(ui.returncode, 0, output.decode())
        after = self.status(left)
        for key in ('target', 'size', 'pid'):
            self.assertEqual(after[key], before[key])
        self.assertEqual(after['grants']['size'], before['grants']['size'])
        self.assertEqual(after['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', left), 'origin')
        self.assertEqual(self.cli('capture', right), '')
        self.assertEqual(self.cli('capture', moving), '')

    def test_topology_change_cancels_divider_capture_before_carrying_over_weights(self):
        left = self.cli('open', '--', '/bin/cat')
        right = self.cli('split', left, 'right', '1', '--', '/bin/cat')
        before = self.status(left)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--divider-replacement', left, right],
               env=env, cwd=self.root, timeout=25, check=True)
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(tab['revision'], '4')
        self.assertEqual(self.cli('capture', left), 'same-job')
        self.assertEqual(self.cli('capture', right), '')
        after = self.status(left)
        for field in ('target', 'pid', 'size'):
            self.assertEqual(after[field], before[field])
        self.assertEqual(after['grants']['size'], before['grants']['size'])
        self.assertEqual(after['grants']['writer']['generation'], '1')

    def test_requested_split_shares_are_private_and_follow_the_incoming_side(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+enter"="split.best"\n"leader j"="split.best"\n')
        source = self.cli('open', '--', '/bin/cat')
        before = self.status(source)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--split-shares', source],
               env=env, cwd=self.root, timeout=30, check=True)
        self.assertEqual(self.cli('capture', source), 'original')
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual([(b['anchor'], b['side']) for b in tab['splits']],
                         [(source, side) for side in ('left', 'above', 'right', 'below')])
        self.assertEqual(self.status(source)['pid'], before['pid'])
        self.assertEqual(self.status(source)['grants']['size'], before['grants']['size'])
        self.assertEqual(self.status(source)['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('reminders')), {'reminders': []})

    def test_stacked_panes_keep_the_original_tree_focus_and_writers(self):
        self._stacked_panes('Expressive')

    def test_subtle_zoom_does_not_move_the_corners(self):
        self._stacked_panes('Subtle')

    def test_reduced_motion_keeps_zoom_instant_across_compact_and_tiled_modes(self):
        self._stacked_panes('Expressive', reduced=True)

    def _stacked_panes(self, motion, reduced=False):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text(f'schema=1\n[appearance]\nmotion="{motion}"\n[bindings]\n"alt+q"="pane.last"\n"leader q"="pane.last"\n')
        left = self.cli('open', '--', '/bin/cat')
        top = self.cli('split', left, 'right', '1', '--', '/bin/cat')
        bottom = self.cli('split', top, 'below', '2', '--', '/bin/cat')
        before = [self.status(p) for p in (left, top, bottom)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--stacked', left, top, bottom],
               env=dict(env, GENTRIX_REDUCE_MOTION=str(int(reduced))), cwd=self.root, timeout=30, check=True)
        layout, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(layout['revision'], '4')
        extra = layout['splits'][-1]['target']['pane']
        self.assertEqual(self.status(extra)['grants']['writer']['generation'], '0')
        for old, expected in zip(before, ['left', 'highsafe', 'low']):
            pane = old['target']['pane']
            current = self.status(pane)
            self.assertEqual((current['target'], current['pid']), (old['target'], old['pid']))
            self.assertEqual(current['grants']['writer']['generation'], '1')
            self.assertEqual(current['grants']['size'], old['grants']['size'])
            self.assertEqual(self.cli('capture', pane), expected)

    def test_scroll_reveals_focused_tab_or_space_without_opening_copying_or_reordering(self):
        # A cold desk claims only its first writer. A hidden visit would
        # leave a grant generation behind even without subsequent typing.
        panes = [self.cli('open', '--', '/bin/cat') for _ in range(32)]
        for i in range(17):
            self.cli('space-new', f'Work {i}')
        layout = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--hidden-destination', panes[0], layout['tabs'][-1]['id']],
               env=env, cwd=self.root, timeout=30, check=True)
        self.assertEqual(self.cli('capture', panes[0]), 'heldsafe')
        self.assertEqual(self.status(panes[0])['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        for pane in panes[1:]:
            self.assertEqual(self.cli('capture', pane), '')
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')

    def test_space_rename_keeps_identity_and_history_after_reorder_lost_reply_and_stale_review(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[navigation]\nsort="name"\n')
        origin = self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Zulu')
        before = json.loads(self.cli('tabs'))['layout']
        cursor = json.loads(self.cli('events'))['resume']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--rename-space', origin], env=env,
               cwd=self.root, timeout=35, check=True)
        after = json.loads(self.cli('tabs'))['layout']
        self.assertEqual(after['spaces'][0], dict(id=space, name='Zen'))
        self.assertEqual(after['spaces'][1]['name'], 'Peer')
        self.assertEqual(after['tabs'], before['tabs'])
        self.assertEqual(after['renames'], '3')
        events = json.loads(self.cli('events', '--after', cursor, '--explain'))['events']
        changes = [e for e in events if 'space_renamed' in e['activity']]
        self.assertEqual([e['activity']['space_renamed']['space'] for e in changes], [space] * 3)
        self.assertEqual(self.cli('capture', origin), 'draftsafe')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_space_maps_keep_subpixel_destinations_visible_but_not_minimized_panes(self):
        for side in ('right', 'above'):
            space = self.cli('space-new', 'Columns' if side == 'right' else 'Rows')
            root = self.cli('open', '--space', space, '--', '/bin/cat')
            for revision in range(1, 8):
                self.cli('split', root, side, str(revision), '--', '/bin/cat')
        before = json.loads(self.cli('tabs'))['layout']
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        for style in ('mini_maps', 'detailed_maps'):
            with self.subTest(style=style):
                profile.write_text(f'schema=1\nnavigation.tabs="{style}"\n')
                sp.run([self.bin / 'gentrix-qt-test', '--tiny-space-map', style], env=env,
                       cwd=self.root, timeout=25, check=True)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        for job in json.loads(self.cli('list')):
            self.assertEqual(job['grants']['writer']['generation'], '0')

    def test_active_space_header_survives_fold_scroll_and_long_literal_names(self):
        origin = self.cli('open', '--', '/bin/cat')
        for n in range(11):
            self.cli('space-new', f'Bench {n}')
        target = self.cli('space-new', '<b>' + 'W' * 84 + '\u202e' + 'Finish')
        before = json.loads(self.cli('tabs'))
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--space-trail', origin, target], env=env,
               cwd=self.root, timeout=25, check=True)
        after = json.loads(self.cli('tabs'))
        self.assertGreaterEqual(int(after.pop('nowMs')), int(before.pop('nowMs')))
        self.assertEqual(after, before)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_space_order_is_a_window_view_not_layout_or_focus_history(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n')
        origin = self.cli('open', '--', '/bin/cat')
        for name in ('Zulu', 'alpha', 'Bravo'):
            self.cli('space-new', name)
        before = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--space-order', origin], env=env,
               cwd=self.root, timeout=30, check=True)
        after = json.loads(self.cli('tabs'))['layout']
        self.assertEqual(after['spaces'][:-1], before['spaces'])
        self.assertEqual(after['spaces'][-1]['name'], 'aardvark')
        self.assertEqual(int(after['revision']), int(before['revision']) + 1)
        self.assertEqual(after['tabs'], before['tabs'])
        self.assertEqual(self.cli('capture', origin), 'draftsafe')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_rail_release_never_enters_a_changed_launcher_or_revised_split(self):
        origin = self.cli('open', '--', '/bin/cat')
        self.cli('space-new', 'Bench')
        self.cli('space-new', 'Studio')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--held-space', origin], env=env,
               cwd=self.root, timeout=25, check=True)
        self.assertEqual(self.cli('capture', origin), 'draftsafe')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        others = [row for row in json.loads(self.cli('list')) if row['target']['pane'] != origin]
        self.assertEqual(len(others), 4)
        held, = json.loads(self.cli('parked'))['layout']['tabs']
        self.assertIn(held['root'], [job['target'] for job in others])
        for job in others:
            self.assertEqual(job['grants']['writer']['generation'], '0')
            self.assertEqual(self.cli('capture', job['target']['pane']), '')

    def test_rail_history_keeps_the_reviewed_split_and_refuses_a_repopulated_launcher(self):
        left = self.cli('open', '--', '/bin/cat')
        right = self.cli('split', left, 'right', '1', '--', '/bin/sh', '-i')
        before = self.status(right)
        first = self.cli('space-new', 'Bench')
        self.cli('space-new', 'Studio')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--space-visits', left, right], env=env,
               cwd=self.root, timeout=25, check=True)
        self.assertEqual((self.root / 'proof').read_text(), f"{before['pid']} rail-return\n")
        self.assertEqual(self.status(right)['grants']['writer']['generation'], '1')
        self.assertEqual(self.status(right)['grants']['size'], before['grants']['size'])
        self.assertEqual(self.cli('capture', left), '')
        incoming, = [r for r in json.loads(self.cli('list')) if r['target']['pane'] not in (left, right)]
        self.assertEqual(json.loads(self.cli('address', incoming['target']['pane']))['space'], first)
        self.assertEqual(incoming['grants']['writer']['generation'], '0')

    def test_workspace_actions_revoke_old_offers_and_keep_focus_across_overflow(self):
        panes = [self.cli('open', '--purpose', 'Twin', '--', '/bin/cat') for _ in range(2)]
        before = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--overflow-offers', *panes], env=env,
               cwd=self.root, timeout=25, check=True)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual([self.cli('capture', p) for p in panes], ['draft-safe', ''])
        self.assertEqual(self.status(panes[0])['grants']['writer']['generation'], '1')

    def test_private_rail_resize_fold_and_narrow_actions(self):
        pane = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--rail', pane], env=env,
               cwd=self.root, timeout=25, check=True)
        current, = json.loads(self.cli('list'))
        self.assertEqual((current['target'], current['pid']), (before['target'], before['pid']))
        self.assertEqual(current['grants']['writer']['generation'], '1')
        self.assertEqual(current['grants']['size'], before['grants']['size'])
        self.assertEqual(self.cli('capture', pane), 'draftsafe')

    def test_pins_restore_order_and_protect_only_this_window(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+1"="tab.1"\n"alt+x"="tab.close"\n')
        panes = [self.cli('open', '--', '/bin/cat') for _ in range(4)]
        layout = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--tab-pins', panes[0]], env=env,
               cwd=self.root, timeout=30, check=True)
        self.assertEqual([self.cli('capture', pane) for pane in panes], ['passed', '', '', ''])
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        for pane in panes:
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_held_position_keys_do_not_follow_replacements_after_peer_parks(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+1"="tab.1"\n"alt+2"="tab.2"\n'
                           '"alt+3"="task.3"\n"leader 3"="task.3"\n"alt+n"="pane.next"\n')
        first = self.cli('open', '--purpose', 'Twin', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--held-positions', first],
               cwd=self.root, env=env, timeout=25, check=True)
        tabs = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual([bool(t.get('hold')) for t in tabs], [False, True, True, False, False])
        self.assertEqual(self.cli('capture', first), 'beforeafter-kept')
        self.assertEqual(self.status(first)['grants']['writer']['generation'], '1')
        self.assertEqual(len(tabs[0]['splits']), 3)
        for split in tabs[0]['splits']:
            new = split['target']['pane']
            self.assertEqual(self.status(new)['grants']['writer']['generation'], '0')
            self.assertEqual(self.cli('capture', new), '')
        for tab in tabs[1:]:
            pane = tab['root']['pane']
            self.assertEqual(self.cli('capture', pane), '')
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')

    def test_palette_tab_position_rechecks_local_pins_selected_split_and_parked_destination(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('''schema=1
[bindings]
"alt+3"="tab.1"
"ctrl+a"="leader.alternate"
"leader f"="tab.1"
"alt+q"="pane.last"
"alt+u"="tab.recent"
"leader u"="tab.recent"
''')
        origin = self.cli('open', '--purpose', 'Twin', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--tab-actions', origin], cwd=self.root, env=env,
               timeout=25, check=True)
        self.assertEqual(self.cli('capture', origin), 'draftsafe')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        _, held, remaining = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertTrue(held['hold'])
        self.assertIsNone(remaining['hold'])
        for target in (held['root'], held['splits'][0]['target'], remaining['root']):
            self.assertEqual(self.cli('capture', target['pane']), '')
            self.assertEqual(self.status(target['pane'])['grants']['writer']['generation'], '0')

    def test_tab_keycaps_follow_positions_but_rename_follows_identity(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('''schema=1
[bindings]
"alt+1"="tab.1"
"alt+3"="tab.3"
"alt+9"="tab.9"
"alt+0"="tab.last"
"leader f"="tab.last"
"ctrl+a"="leader.alternate"
"leader c"="tab.1"
''')
        panes = [self.cli('open', '--', '/bin/cat') for _ in range(3)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--tab-positions', *panes], env=env,
               cwd=self.root, timeout=35, check=True)
        self.assertEqual([self.cli('capture', pane) for pane in panes], ['a', 'bd', 'c'])
        self.assertEqual([t['root']['pane'] for t in json.loads(self.cli('tabs'))['layout']['tabs']], panes)
        for pane in panes:
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_moving_tabs_during_drag_never_moves_the_new_occupant_or_types_into_it(self):
        tabs = [self.cli('open', '--', '/bin/cat') for _ in range(6)]
        dest = self.cli('space-new', 'Studio')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        sp.run([runtime.BIN / 'gentrix-qt-test', '--changing-drag', tabs[0], dest],
               env=env, cwd=self.root, timeout=35, check=True)
        layout = json.loads(self.cli('tabs'))['layout']
        self.assertEqual([t['root']['pane'] for t in layout['tabs'] if t.get('space') == dest],
                         [tabs[1], tabs[2], tabs[3], tabs[5]])
        self.assertEqual([self.cli('capture', pane) for pane in tabs], ['draftsafe'] + [''] * 5)
        self.assertEqual(self.status(tabs[0])['grants']['writer']['generation'], '1')

    def test_revised_splits_cancel_only_their_own_held_tab_choices(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"leader j"="tab.panes"\n')
        tabs = [self.cli('open', '--', '/bin/cat') for _ in range(3)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--revised-tabs', *tabs], cwd=self.root, env=env, timeout=25, check=True)
        current = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual([tab['root']['pane'] for tab in current], tabs)
        self.assertEqual([tab['revision'] for tab in current], ['1', '6', '3'])
        self.assertEqual(self.cli('capture', tabs[0]), 'draftsafe')
        self.assertEqual(self.status(tabs[0])['grants']['writer']['generation'], '1')
        for tab in current[1:]:
            self.assertEqual(self.cli('capture', tab['root']['pane']), '')
            for branch in tab['splits']:
                pane = branch['target']['pane']
                self.assertEqual(self.cli('capture', pane), '')
                self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')

    def test_moving_tabs_does_not_retarget_the_open_chooser(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+2"="tab.2"\n"alt+3"="tab.3"\n"alt+0"="tab.last"\n')
        tabs = [self.cli('open', '--', '/bin/cat') for _ in range(5)]
        dest = self.cli('space-new', 'Studio')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--more', tabs[0], dest],
               env=env, cwd=self.root, timeout=25, check=True)
        self.assertEqual(self.cli('capture', tabs[0]), 'leftright')
        layout = json.loads(self.cli('tabs'))['layout']
        self.assertEqual([t['root']['pane'] for t in layout['tabs'] if t.get('space') == dest], tabs[1:3])
        for pane in tabs[1:]:
            self.assertEqual(self.cli('capture', pane), '')

    def test_four_tab_edges_reveal_and_restore_without_switching_or_writing(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[navigation]\ntab_edge="left"\ntab_width=238\ntab_text=130\n')
        panes = [self.cli('open', '--', '/bin/cat') for _ in range(10)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--tab-edges', panes[0]], env=env,
               cwd=self.root, timeout=40, check=True)
        self.assertEqual([self.cli('capture', pane) for pane in panes], ['abcxyz'] + [''] * 9)
        self.assertEqual(self.status(panes[0])['grants']['writer']['generation'], '1')
        self.assertEqual([t['root']['pane'] for t in json.loads(self.cli('tabs'))['layout']['tabs']], panes)

    def test_workspace_settings_start_one_host_shell_only_in_the_new_space(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n')
        pane = self.cli('open', '--', '/bin/cat')
        original = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--workspace-settings', pane], env=env,
               cwd=self.root, timeout=35, check=True)
        workspace = json.loads(self.cli('config', 'show'))['intent']['workspace']
        self.assertTrue(workspace['auto_start'])
        self.assertEqual((workspace['startup'], workspace['environment']), ('Plain shell', 'Host'))
        self.assertIn('# imported', profile.read_text())
        current = self.status(pane)
        self.assertEqual((current['target'], current['pid']), (original['target'], original['pid']))
        self.assertEqual(current['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', pane), 'beforeafter')
        home, build = json.loads(self.cli('spaces'))['spaces']
        self.assertEqual(home['tabs'], [json.loads(self.cli('address', pane))['tab']])
        self.assertEqual(build['name'], 'Build')
        shell, = [s for s in json.loads(self.cli('list')) if s['target']['pane'] != pane]
        self.assertEqual(build['tabs'], [json.loads(self.cli('address', shell['target']['pane']))['tab']])
        self.assertEqual((self.root / 'workspace-shell').read_text().strip(), str(shell['pid']))

    def test_alert_settings_preserve_other_routes_and_a_live_draft_without_starting_checks(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text("schema=1\n[attention]\nnotify = ['failure','approval'] # saved")
        pane = self.cli('open', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--alert-editor', pane], env=env, cwd=self.root, timeout=20, check=True)
        policy = json.loads(self.cli('config', 'show'))['intent']
        self.assertEqual(policy['attention'], dict(notify=['failure', 'approval', 'question'], coalesce_ms=1250))
        self.assertEqual(policy['navigation']['alerts'], 'grouped')
        for text in ('# saved', 'coalesce_ms = 1250 # unsaved'):
            self.assertIn(text, profile.read_text())
        self.assertEqual(self.cli('capture', pane), 'draftmore')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_recovery_clocks_stage_without_touching_current_holds_or_writers(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text("schema=1\n[navigation]\npark_seconds = 'unlimited' # saved")
        other = self.cli('open', '--', '/bin/cat')
        tab = json.loads(self.cli('address', other))['tab']
        hold = json.loads(self.cli('park', tab, '1', '15m'))['changed']['hold']
        pane = self.cli('open', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--recovery-editor', pane], env=env,
               cwd=self.root, timeout=35, check=True)
        self.assertEqual(profile.read_text(), 'schema=1\n[navigation]\npark_seconds = 7200 # saved\n'
                                            'bay_empty_seconds = "unlimited" # unsaved')
        self.assertEqual(json.loads(self.cli('parked'))['layout']['tabs'][0]['hold'], hold)
        self.assertEqual(self.cli('capture', pane), 'draftmore')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_smart_labels_quiet_only_live_decoration_and_preserve_the_original_title(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\nnavigation.tab_labels="smart"\n')
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
with open('typed', 'xb', buffering=0) as log:
    for title in ('⠋ Build & Test', '⠙ Build & Test', 'host@lab:~', '~/private', 'Bash', '⠙⠕', '⠋ Done'):
        os.write(1, ('\x1b]2;' + title + '\x07').encode())
        log.write(os.read(0, 1))
    os.write(1, b'done')
    os.read(0, 1)
''')
        other = self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--smart-labels', pane], cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(), b'abcdefg')
        self.assertEqual(self.cli('capture', other), '')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)

    def test_quiet_chrome_preserves_tab_identity_and_prioritizes_local_counts(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[navigation]\ntab_labels="name"\nstatus_order=["parked","tabs","panes","clock"]\n')
        first = self.cli('open', '--', '/bin/sh', '-c', r"printf '\033]2;Build & Test\007'; exec /bin/cat")
        self.cli('split', first, 'below', '1', '--', '/bin/cat')
        self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Later')
        held = []
        for args in [(), ('--space', space)]:
            target = self.cli('open', *args, '--', '/bin/cat')
            self.cli('park', json.loads(self.cli('address', target))['tab'], '1', 'unlimited')
            held.append(self.status(target))
        original = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--quiet-chrome', first], cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], original)
        self.assertEqual(self.cli('capture', first), 'abcdef')
        self.assertEqual(self.status(first)['grants']['writer']['generation'], '1')
        for pane in held:
            self.assertEqual(self.status(pane['target']['pane'])['grants'], pane['grants'])

    def test_tab_settings_preserve_draft_and_reveal_a_single_tab(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[navigation]\ntab_edge="right"\ntab_visibility="multiple"\ntab_width=181\n')
        pane = self.cli('open', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--tab-editor', pane], env=env,
               cwd=self.root, timeout=35, check=True)
        self.assertIn('633 # unsaved', profile.read_text())
        navigation = json.loads(self.cli('config', 'show'))['intent']['navigation']
        self.assertEqual(navigation['tab_labels'], 'position')
        self.assertEqual(navigation['agents'], 'inbox')
        self.assertEqual(navigation['sort'], 'recent')
        self.assertEqual(navigation['status_order'], ['clock', 'tabs', 'panes', 'parked', 'reviews', 'view', 'position'])
        self.assertEqual(self.cli('capture', pane), 'ab')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def cold_tabs(self, replace):
        panes = [self.cli('open', '--', '/bin/sh', '-c', f'printf job-{i}:; exec /bin/cat')
                 for i in range(31 if replace else 100)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        args = [self.bin / 'gentrix-qt-test', '--cold-tabs', 'replace' if replace else 'live', *panes]
        ui = sp.Popen(args, env=env, cwd=self.root, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'cold-tab-hidden')
        before = {r['target']['pane']: r for r in json.loads(self.cli('list'))}
        self.assertEqual([p for p, r in before.items() if r['grants']['writer']['owner']], panes[:1])
        self.assertIsNone(json.loads(self.cli('retention', panes[-1]))['cachedFrame'])
        if replace:
            runtime.stop(self.node)
            runtime.stop(self.keeper)
            self.keeper = self.service('gentrix-keeper')
            self.node = self.service('gentrix-node')
            fresh = self.cli('open', '--', '/bin/sh', '-c', 'printf replacement; exec /bin/cat')
        else:
            self.cli('send', panes[1], data=b'updated')
        (self.root / 'changed').touch()
        output, _ = ui.communicate(timeout=35)
        self.assertEqual(ui.returncode, 0, output.decode())
        if replace:
            only, = json.loads(self.cli('list'))
            self.assertEqual(only['target']['pane'], fresh)
            self.assertEqual(only['grants']['writer']['generation'], '0')
            self.assertEqual(self.cli('capture', fresh), 'replacement')
            return
        after = {r['target']['pane']: r for r in json.loads(self.cli('list'))}
        self.assertEqual(after.keys(), before.keys())
        for i, key in enumerate(panes):
            for field in ('pid', 'target', 'size'):
                self.assertEqual(after[key][field], before[key][field])
            grants = after[key]['grants']
            self.assertEqual(grants['size'], before[key]['grants']['size'])
            self.assertEqual(grants['writer'], dict(owner=None, generation='1' if i in (0, 1, 99) else '0'))
        for i, draft in [(0, 'draftsafe'), (1, 'updated'), (50, ''), (99, 'tailend')]:
            self.assertEqual(self.cli('capture', panes[i]), f'job-{i}:' + draft)

    def test_large_workspace_cold_views_preserve_held_output_and_explicit_control(self):
        self.cold_tabs(False)

    def test_unseen_and_suspended_tabs_refuse_a_replacement_keeper(self):
        self.cold_tabs(True)

    def test_tab_overflow_reveals_without_switching_or_writing(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[navigation]\ntab_wheel="standard"\n')
        tabs = [self.cli('open', '--', '/bin/cat') for _ in range(7)]
        self.assertEqual(json.loads(self.cli('tabs'))['tabWheel'], 'standard')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--overflow', tabs[0]], env=env,
               cwd=self.root, timeout=30, check=True)
        self.assertEqual(self.cli('capture', tabs[0]), 'draftsafe')
        self.assertEqual(self.status(tabs[0])['grants']['writer']['generation'], '1')
        for pane in tabs[1:]:
            self.assertEqual(self.cli('capture', pane), '')
        self.assertEqual([t['root']['pane'] for t in json.loads(self.cli('tabs'))['layout']['tabs']], tabs)

    def test_background_yields_to_typing_composition_drag_and_another_desk(self):
        pane = self.raw_echo()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--background-input', pane],
               env=env, cwd=self.root, check=True, timeout=20)
        self.assertEqual((self.root / 'received').read_bytes(), 'alpha候betagamma'.encode())
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_scene_independence_visibility_and_reduced_motion(self):
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        for reduced in ('0', '1'):
            sp.run([self.bin / 'gentrix-qt-test', '--scenes'], env=dict(env, GENTRIX_REDUCE_MOTION=reduced),
                   cwd=self.root, timeout=12, check=True)

    def _cursor_motion(self, reduced):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[appearance]\nbackground="Off"\n')
        pane = self.cli('open', '--', '/bin/sh', '-c',
                        'printf "ready>"; read a; test "$a" = abc || exit 1; '
                        'stty -echo; printf "hidden>"; read b; test "$b" = private || exit 2; '
                        'stty echo; printf "restored>"; read c; test "$c" = de')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_REDUCE_MOTION=str(int(reduced)))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--cursor-motion', pane], env=env,
               cwd=self.root, timeout=35, check=True)
        self.assertNotIn('private', self.cli('capture', pane))
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.cli('send', pane, data=b'\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)

    def test_cursor_traces_respect_private_input_and_lifecycle(self):
        self._cursor_motion(False)

    def test_reduced_motion_prevents_live_cursor_traces(self):
        self._cursor_motion(True)

    def test_import_settings_stages_only_selected_groups_and_keeps_shell(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_bytes(b'schema=1\r\n[appearance]\r\ntheme="Source"\r\neffect = "Off" # local look\r\n'
                            b'[workspace]\r\nauto_start=false\r\nstartup="Plain shell"\r\nenvironment="Host"\r\n'
                            b'[bay]\r\nmode="original"\r\n'
                            b'[navigation]\r\ntabs="mini_maps"\r\npark_seconds=31\r\n'
                            b'[bindings]\r\n"alt+l" = "pane.right"\r\n')
        original_keys = json.loads(self.cli('config', 'show'))['keyboard']
        (self.root / 'incoming.toml').write_text('''schema = 1
[appearance]
theme = "Tide"
font = "Gentrix Missing Import Face 946"
size = 140
[workspace]
auto_start = true
startup = "Browser"
environment = "Bay"
[bay]
mode = "copy"
[navigation]
tabs = "detailed_maps"
[bindings]
"alt+k" = "palette"
[list_keys]
search_next = "ctrl+j"
''')
        pane = self.cli('open', '--', '/bin/sh', '-c', 'printf "ready>"; read line; test "$line" = beforeafter')
        original = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--import-settings', pane], env=env, cwd=self.root, timeout=35, check=True)
        raw = profile.read_bytes()
        self.assertIn(b'effect = "Matrix" # local look\r\n', raw)
        self.assertIn(b'# unsaved\r\n', raw)
        self.assertNotIn(b'\n', raw.replace(b'\r\n', b''))
        saved = json.loads(self.cli('config', 'show'))
        intent = saved['intent']
        self.assertEqual(intent['appearance']['theme'], 'Tide')
        self.assertEqual(intent['navigation']['tabs'], 'detailed_maps')
        self.assertEqual(intent['navigation']['park_seconds'], 73)
        self.assertFalse(intent['workspace']['auto_start'])
        self.assertEqual(intent['workspace']['startup'], 'Plain shell')
        self.assertEqual(intent['workspace']['environment'], 'Host')
        self.assertEqual(intent['bay']['mode'], 'original')
        self.assertEqual(saved['keyboard'], original_keys)
        self.assertIn(b'[bindings]\r\n"alt+l" = "pane.right"\r\n', raw)
        self.assertNotIn(b'[list_keys]', raw)
        current, = json.loads(self.cli('list'))
        self.assertEqual((current['target'], current['pid']), (original['target'], original['pid']))
        self.assertEqual(current['grants']['writer']['generation'], '1')
        self.cli('send', pane, data=b'\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)

    def test_customize_uses_draft_without_touching_pty_or_publishing_on_preview(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_bytes(b'schema=1\r\n[appearance]\r\neffect = "Matrix" # alias\r\nfont = "My Mono" # unchanged\r\n'
                            b'[bindings]\r\n"ctrl+g"="split.right"\r\n')
        pane = self.cli('open', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--customize', pane], env=env, cwd=self.root, timeout=45, check=True)
        self.assertEqual(self.cli('capture', pane), 'firstlast')
        self.assertEqual(json.loads(self.cli('guide'))['position'], 'pair')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('config', 'desktop'))['appearance'],
                         dict(theme='Custom', background='Contours', motion='Still', intensity=154, speed=72,
                              pointer_shadow=False, caret_echo=True, density='Compact', finish='Glass', padding=18, ligatures='off',
                              custom=dict(base='#e8edf5', panel='#fafbff', accent='#344aae', secondary='#fafbff')))
        raw = profile.read_bytes()
        self.assertIn(b'font = "My Mono" # unchanged', raw)
        self.assertIn(b'size = 22', raw)
        self.assertIn(b'padding = 18', raw)
        self.assertEqual(self.status(pane)['grants']['size']['generation'], '0')
        self.assertIn(b'# alias', raw)
        self.assertIn(b'# unsaved outside the editor', raw)
        self.assertIn(b'# newer edit', raw)
        self.assertNotIn(b'\n', raw.replace(b'\r\n', b''))

    def test_appearance_does_not_rewrite_held_ansi_or_take_input(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[appearance]\ntheme="Iris"\nmotion="Still"\nfont="Private"\n')
        pane = self.cli('open', '--', '/bin/sh', '-c',
                        r"printf '\033[38;2;12;12;22mRGB\033[0m \033[7mREVERSE\033[0m != -> '; exec /bin/cat")
        initial = json.loads(self.cli('tabs'))
        self.assertNotIn('Private', str(initial))
        self.assertEqual(initial['appearance']['theme'], 'Iris')
        self.assertEqual(json.loads(self.cli('tabs', '--local-font'))['appearance']['font'], 'Private')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--appearance', pane], env=env, cwd=self.root, timeout=40, check=True)
        self.assertEqual(self.cli('capture', pane), 'RGB REVERSE != -> beforeafter')
        self.assertEqual(self.status(pane)['grants']['size']['generation'], '0')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('tabs'))['appearance']['theme'], 'Source')

    def test_saved_matches_survive_a_broken_profile_without_claiming_readiness(self):
        self.saved_matches('profile')

    def test_saved_matches_can_be_forgotten_after_keeper_loss_without_restarting(self):
        self.saved_matches('offline')

    def test_damaged_matches_are_not_an_empty_local_report(self):
        self.saved_matches('damaged')

    def saved_matches(self, mode):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        source = (Path(__file__).resolve().parents[1] / 'examples/gentrix.toml').read_bytes()
        profile.write_bytes(source.replace(b'"studio"', b'"local"').replace(b'"lab"', b'"local"'))
        pane = self.cli('open', '--', '/bin/cat')
        for route in ('atlas', 'beacon'):
            folder = self.root / route / 'same'
            folder.mkdir(parents=True)
            project = self.cli('project-add', folder, json.loads(self.cli('project-review', folder))['review'])
            plan = json.loads(self.cli('route', 'review', route, project))
            self.cli('route', 'bind', route, project, plan['review'])
        book = self.root / 'state/gentrix-desktop/route-bindings'
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--saved-matches', pane, project, mode],
                      env=env, cwd=self.root, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'settings-ready')
        if mode == 'offline':
            runtime.stop(self.node)
            runtime.stop(self.keeper)
            folder.rename(self.root / 'missing')
        elif mode == 'profile':
            profile.write_bytes(b'schema = [')
        else:
            book.write_bytes(b'damaged')
        before = profile.read_bytes()
        (self.root / 'compare-now').touch()
        if mode != 'damaged':
            runtime.until(ui.stdout.fileno(), b'forget-ready')
            saved = json.loads(self.cli('route', 'saved'))
            self.assertEqual(saved['bindings']['beacon'], project)
            self.cli('route', 'forget', 'atlas', saved['revision'])
            (self.root / 'other-changed').touch()
        output, _ = ui.communicate(timeout=20)
        self.assertEqual(ui.returncode, 0, output.decode())
        self.assertEqual(profile.read_bytes(), before)
        if mode == 'damaged':
            self.assertEqual(book.read_bytes(), b'damaged')
        else:
            self.assertEqual(json.loads(self.cli('route', 'saved'))['bindings'], {})
        if mode == 'offline':
            self.cli('list', failure='cannot connect')
            self.assertFalse(folder.exists())
        else:
            self.assertEqual([row['target']['pane'] for row in json.loads(self.cli('list'))], [pane])

    def test_compare_setups_keeps_local_workspace_matches_out_of_shared_reports(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        source = (Path(__file__).resolve().parents[1] / 'examples/gentrix.toml').read_bytes()
        source = source.replace(b'"studio"', b'"local"') + b'\n# device-private comment\n'
        profile.write_bytes(source)
        folder = self.root / 'private directory'
        folder.mkdir()
        project = self.cli('project-add', folder, json.loads(self.cli('project-review', folder))['review'])
        pane = self.cli('open', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--setups', project], env=env, cwd=self.root,
               timeout=35, check=True)
        self.assertEqual(json.loads(self.cli('route', 'saved'))['bindings'], {})
        self.assertEqual(profile.read_bytes(), source)
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def test_profile_conflict_keeps_draft_and_reviews_against_actual_destination(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        base = '# original Ω\r\nschema=1\r\n[navigation]\r\npark_seconds=20\r\n# keep\r\ntabs="mini_maps"\r\n'.encode()
        profile.write_bytes(base)
        pane = self.cli('open', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--profile-conflict', pane], env=env, cwd=self.root,
               timeout=35, check=True)
        expected = base.replace(b'original', b'draft').replace(b'20', b'44').replace(b'mini_maps', b'detailed_maps')
        self.assertTrue(profile.is_symlink())
        self.assertEqual(profile.read_bytes(), expected)
        self.assertEqual((self.root / 'retarget.toml').read_bytes(), expected)
        self.assertEqual(self.cli('capture', pane), 'beforeafter')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_safe_keys_survive_profile_repair_and_restore_without_writing(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'READY')
while True:
    os.write(1, os.read(0, 128).hex().encode())
''')
        self.cli('wait-output', pane, '3', '--screen', 'READY')
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('schema=2\n')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_SAFE_KEYS='1')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--safe-keys', pane], env=env, cwd=self.root, timeout=25, check=True)
        self.assertEqual(self.cli('capture', pane), 'READY020221')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_window_projection_separates_local_dependencies_safe_keys_and_portable_intent(self):
        pane = self.cli('open', '--', '/bin/cat')
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=1\n[appearance]\nfont="system-mono"\nsize=8\nbackground="Off"\n'
                        '[bindings]\n"ctrl+b"="leader"\n')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_REDUCE_MOTION='1')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--window-projection', pane], env=env, cwd=self.root, timeout=30, check=True)
        self.assertEqual(self.cli('capture', pane), 'kept')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(path.read_text(), 'schema=8\n')
        backup = json.loads(self.cli('config', 'show'))
        self.assertIn('last approved', backup['warning'])
        self.assertEqual(backup['intent']['appearance']['font'], 'GX Missing Face 0087')
        self.assertEqual(backup['intent']['appearance']['size'], 1)
        self.assertEqual(backup['intent']['navigation']['tab_edge'], 'bottom')
        self.assertNotIn('GX Missing', self.cli('tabs'))

    def test_profile_reload_is_atomic_private_and_keeps_the_original_writer(self):
        pane = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', XDG_CONFIG_HOME=str(self.root / 'new settings'))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--reload', pane], env=env, cwd=self.root, timeout=30, check=True)
        current, = json.loads(self.cli('list'))
        self.assertEqual((current['target'], current['pid']), (before['target'], before['pid']))
        self.assertEqual(current['grants']['writer']['generation'], '1')
        self.assertEqual(current['grants']['size'], before['grants']['size'])
        self.assertEqual(self.cli('capture', pane), 'left日right')
        self.assertIn('ctrl+b', (self.root / 'managed.toml').read_text())

    def test_manual_agent_migration_scopes_replies_and_keeps_every_change_opt_in(self):
        pane = self.cli('open', '--', '/bin/cat')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        original = (b'schema=1\r\n# local-only-marker\r\n[navigation]\r\npark_seconds=92 # keep\r\n'
                    b'[bindings]\r\n"alt+l"="pane.right"\r\n')
        profile.write_bytes(original)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--migration', pane], env=env, cwd=self.root, timeout=30, check=True)
        self.assertEqual(profile.read_bytes(), original)
        self.assertEqual(self.cli('capture', pane), 'kept')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_export_unsaved_profile_and_update_a_copy_without_applying_or_rearming(self):
        pane = self.cli('open', '--', '/bin/cat')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        managed = self.root / 'managed.toml'
        source = b'schema=1\n# installed\n'
        managed.write_bytes(source)
        profile.symlink_to(managed)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--profile-export', pane], env=env, cwd=self.root, timeout=25, check=True)
        self.assertTrue(profile.is_symlink())
        self.assertEqual(managed.read_bytes(), source)
        expected = (b'schema=1\r\n[bindings] # work\r\n"Alt+z" = "pane.zoom" # my key\r\n'
                    b'"ctrl+b"="leader"\r\n[navigation]\r\npark_seconds=83')
        self.assertEqual((self.root / 'gentrix-profile.toml').read_bytes(), expected)
        self.assertEqual(self.cli('capture', pane), 'kept')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_shortcut_inspector_matches_terminal_only_leader_and_proposed_contexts(self):
        pane = self.cli('open', '--', '/bin/cat')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        source = ('schema=1\nlist_keys.search_next="ctrl+j"\n[bindings]\n"ctrl+b"="leader"\n"ctrl+a"="leader.alternate"\n"leader f"="tab.rename"\n'
                  '"leader r"="pane.next"\n"alt+g"="files.open"\n"ctrl+j"="terminal.find"\n"alt+y"="refresh"\n')
        profile.write_text(source)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--key-contexts', pane], env=env, cwd=self.root, timeout=20, check=True)
        self.assertEqual(profile.read_text(), source)
        self.assertEqual(self.cli('capture', pane), 'kept')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_quote_one_stroke_bypasses_shortcuts_not_the_guest_protocol(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+u"="terminal.quote"\n')
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'\x1b[>11uquote-ready')
data = bytearray()
while not data.endswith('語'.encode()):
    data.extend(os.read(0, 512))
with open('typed', 'wb') as record:
    record.write(data)
os.write(1, b'quote-done')
os.read(0, 1)
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--quote-key', pane], cwd=self.root, env=env, timeout=20, check=True)
        pairs = b''.join(b'\x1b[%d;6u\x1b[%d;6:3u' % (key, key) for key in b'vfsw')
        self.assertEqual((self.root / 'typed').read_bytes(),
                         '日'.encode() + pairs + b'\x1b[17~\x1b[17;1:3~' + '語'.encode())
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_shared_leader_composition_and_draft_across_two_nested_tmux_detaches(self):
        tmux = shutil.which('tmux')
        self.assertIsNotNone(tmux, 'install tmux to qualify nested desktop input')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"ctrl+b"="leader.alternate"\n')
        # Disable tmux's timing-based paste inference: the test delivers
        # genuine individual key events with no human delay between them.
        config = self.root / 'keys.conf'
        config.write_text('set -g status off\nset -g assume-paste-time 0\n')
        def server(name):
            args = [tmux, '-u', '-S', str(self.root / (name + '.sock')), '-f', str(config)]
            self.addCleanup(sp.run, [*args, 'kill-server'], cwd=self.root, env=self.env, timeout=4,
                            stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
            return args
        outer, inner = server('outer'), server('inner')
        def state(args):
            result = sp.check_output([*args, 'display-message', '-p', '#{pane_pid} #{session_attached}'],
                                     cwd=self.root, env=self.env, timeout=4)
            return tuple(map(int, result.split()))
        guest = self.root / 'guest.py'
        guest.write_text(r'''
import os, tty
tty.setraw(0)
with open('typed', 'wb', buffering=0) as log:
    os.write(1, b'draft:')
    while True:
        data = os.read(0, 4096)
        log.write(data)
        if b'\r' in data:
            break
        os.write(1, data.replace(b'\x02', b'<prefix>'))
''')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        def drive(mode, command, expected):
            pane = self.cli('open', '--', *command)
            self.cli('wait-output', pane, '5', '--screen', 'draft:')
            pid, attached = state(inner)
            self.assertEqual(attached, 1)
            sp.run([self.bin / 'gentrix-qt-test', '--nested-mux', mode, pane], cwd=self.root,
                   env=env, timeout=20, check=True)
            self.assertEqual(json.loads(self.cli('wait', pane, '5'))['exit'], 0)
            self.assertEqual((self.root / 'typed').read_bytes(), expected)
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
            if mode != 'finish':
                tab = json.loads(self.cli('address', pane))['tab']
                self.cli('park', tab, '1', 'unlimited')
            return pid
        first = 'one界e\u0301\U0001f642'.encode() + b'\x02'
        nested = [*outer, 'new-session', '-s', 'outer', '/usr/bin/env', '-u', 'TMUX', '-u', 'TMUX_PANE',
                  *inner, 'new-session', '-s', 'inner', '/usr/bin/python3', str(guest)]
        pid = drive('outer', nested, first)
        self.assertEqual(state(outer)[1], 0)
        self.assertEqual(state(inner), (pid, 1))
        runtime.stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(drive('inner', [*outer, 'attach-session', '-t', 'outer'], first + b'two'), pid)
        self.assertEqual(state(inner), (pid, 0))
        self.assertEqual(drive('finish', [*inner, 'attach-session', '-t', 'inner'], first + b'two\r'), pid)

    def test_terminal_bindings_are_scoped_and_literal_bytes_are_not_replayed(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('''schema = 1
[bindings]
"ctrl+b" = "leader"
"ctrl+a" = "leader.alternate"
"leader %" = "split.right"
"leader l" = "pane.right"
"leader j" = "pane.down"
"leader k" = "pane.up"
"leader h" = "pane.left"
"leader +" = "resize.down"
"ctrl+shift+right" = "resize.right"
"alt+r" = "resize.mode"
"leader shift+l" = "swap.right"
"alt+h" = "swap.left"
"primary+k" = "palette"
"ctrl+alt+e" = "files.open"
"alt+shift+left" = "pane.zoom"
"leader 2" = "tab.2"
"leader 9" = "tab.9"
"leader w" = "tab.list"
"leader c" = "tab.new"
"leader `" = "tab.previous"
"leader f" = "files.open"
"alt+g" = "review.open"
''')
        origin = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'READY')
with open('typed', 'wb', buffering=0) as record:
    while True:
        data = os.read(0, 512)
        if not data: break
        record.write(data)
        os.write(1, data.hex().encode())
''')
        right = self.cli('split', origin, 'right', '1', '--', '/bin/cat')
        below = self.cli('split', right, 'below', '2', '--', '/bin/cat')
        second = self.cli('open', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--bindings', origin, right, below, second],
               cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(),
                         bytes.fromhex('02 03 04 0b') + '日€𐐀pastezzz'.encode() + bytes.fromhex('01 02 00 21'))
        self.assertEqual(self.cli('capture', right), 'r')
        self.assertEqual(self.cli('capture', below), 'b')
        self.assertEqual(self.cli('capture', second), 't')
        added, = [job for job in json.loads(self.cli('list'))
                  if job['target']['pane'] not in (origin, right, below, second)]
        self.assertEqual(added['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', added['target']['pane']), 'gx-ready> echo tab-draft')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_external_transfer_never_retargets_input_and_reuses_hidden_writers(self):
        from layout import transfer_args

        moving = self.cli('open', '--', '/bin/cat')
        survivor = self.cli('split', moving, 'right', '1', '--', '/bin/cat')
        anchor = self.cli('open', '--', '/bin/cat')
        self.cli('space-new', 'Elsewhere')
        source, dest = json.loads(self.cli('tabs'))['layout']['tabs']
        ui = sp.Popen([runtime.BIN / 'gentrix-qt-test', '--external-transfer', moving, survivor, anchor],
                      cwd=self.root, env=dict(self.env, QT_QPA_PLATFORM='offscreen'), stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'moving-root')
        before = self.status(moving)
        request = json.loads(self.cli('move-pane-review', source['id'], '2', moving,
                                      'beside', dest['id'], '1', anchor, 'below'))['request']
        self.cli(*transfer_args(request))
        runtime.until(ui.stdout.fileno(), b'hidden-transfer')
        request = json.loads(self.cli('move-pane-review', dest['id'], '2', moving, 'new'))['request']
        self.cli(*transfer_args(request))
        self.assertEqual(self.status(moving)['grants'], before['grants'])
        (self.root / 'transfer-done').touch()
        out, _ = ui.communicate(timeout=22)
        self.assertEqual(ui.returncode, 0, out.decode())
        self.assertEqual(self.status(moving)['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', moving), 'moving-there-again')
        self.assertEqual(self.cli('capture', survivor), '')
        self.assertEqual(self.cli('capture', anchor), '')

    def test_move_only_retires_an_empty_source_without_sending_input_to_the_promoted_tab(self):
        moving = self.cli('open', '--', '/bin/cat')
        other = self.cli('open', '--', '/bin/cat')
        before = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--move-only', moving, other], env=env, cwd=self.root,
               timeout=25, check=True)
        after = json.loads(self.cli('tabs'))['layout']
        self.assertEqual(after['tasks'], before['tasks'])
        self.assertEqual(int(after['revision']), int(before['revision']) + 2)
        remaining, = after['tabs']
        self.assertEqual(remaining['id'], before['tabs'][1]['id'])
        self.assertEqual(remaining['splits'][0]['target'], before['tabs'][0]['root'])
        for pane, text in ((moving, 'source'), (other, 'selected')):
            self.assertEqual(self.cli('capture', pane), text)
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_move_only_keeps_the_anchor_and_the_reviewed_share_and_float(self):
        self.split_existing(True)

    def test_split_existing_filters_and_seats_the_reviewed_peer_without_launching(self):
        self.split_existing(False)

    def test_bay_split_can_move_existing_work_without_host_fallback(self):
        self.split_existing(True, 'bay')

    def test_rejected_profile_allows_only_existing_split_sources(self):
        self.split_existing(False, 'rejected')

    def split_existing(self, stay, policy='host'):
        first = self.cli('open', '--', '/bin/cat')
        anchor = self.cli('split', first, 'below', '1', '--', '/bin/cat')
        other = self.cli('open', '--', '/bin/cat')
        moving = self.cli('split', other, 'right', '1', '--', '/bin/cat')
        pinned = self.cli('open', '--', '/bin/cat')
        self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        self.cli('park', layout['tabs'][-1]['id'], '1')
        away = self.cli('space-new', 'Away')
        self.cli('open', '--space', away, '--', '/bin/cat')
        root = self.root / 'project'
        root.mkdir()
        token = json.loads(self.cli('project-review', root))['review']
        project = self.cli('project-add', root, token)
        self.cli('project-open', project, layout['space'])
        initial = json.loads(self.cli('tabs'))['layout']
        panes = (first, anchor, other, moving, pinned)
        before = [self.status(p) for p in panes]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        if policy != 'host':
            profile = self.root / '.config/gentrix/gentrix.toml'
            profile.parent.mkdir(parents=True, exist_ok=True)
            source = 'schema=1\n[workspace]\nenvironment="Bay"\n' if policy == 'bay' else 'schema=99\n'
            profile.write_text(source)
        sp.run([runtime.BIN / 'gentrix-qt-test', '--split-existing', *panes, 'stay' if stay else 'follow', policy],
               cwd=self.root, env=env, timeout=35, check=True)
        if policy != 'host':
            self.assertEqual(profile.read_text(), source)
        after = json.loads(self.cli('tabs'))['layout']
        self.assertEqual(after['tasks'], initial['tasks'])
        self.assertEqual(int(after['revision']), int(initial['revision']) + 5)
        self.assertEqual(after['tabs'][1:], initial['tabs'][2:])
        self.assertEqual([(b['anchor'], b['side'], b['target']['pane']) for b in after['tabs'][0]['splits']],
                         [(first, 'below', anchor), (anchor, 'left', moving), (first, 'right', other)])
        self.assertEqual(json.loads(self.cli('reminders')), {'reminders': []})
        for old, text in zip(before, ('', 'local-kept' if stay else 'local', '', 'peer-moved', '')):
            pane = old['target']['pane']
            new = self.status(pane)
            self.assertEqual((new['target'], new['pid']), (old['target'], old['pid']))
            self.assertEqual(new['grants']['size'], old['grants']['size'])
            self.assertEqual(new['grants']['writer']['generation'], '1')
            self.assertEqual(self.cli('capture', pane), text)

    def lost_transfer(self, mode):
        first = self.cli('open', '--', '/bin/cat')
        moving = self.cli('split', first, 'right', '1', '--', '/bin/cat')
        original = self.status(moving)
        source, = json.loads(self.cli('tabs'))['layout']['tabs']
        cursor = json.loads(self.cli('events'))['resume']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--lost-transfer', mode, first, moving], env=env,
               cwd=self.root, timeout=25, check=True)
        current, destination = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(current, dict(source, splits=[], revision='3'))
        self.assertEqual(destination['root'], original['target'])
        self.assertEqual(destination['revision'], '2' if mode == 'changed' else '1')
        events = json.loads(self.cli('events', '--after', cursor))['events']
        left, right = [e for e in events if 'transferred' in e['activity']]
        self.assertEqual([left['tab'], right['tab']], [current['id'], destination['id']])
        self.assertEqual(left['activity']['transferred'], right['activity']['transferred'])
        live = self.status(moving)
        self.assertEqual((live['pid'], live['target']), (original['pid'], original['target']))
        self.assertEqual(live['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', moving), 'draft-after' if mode == 'lost' else 'draft')
        self.assertEqual(self.cli('capture', first), 'newer' if mode == 'input' else '')

    def test_lost_move_only_receipt_keeps_the_keyboard_off_the_promoted_sibling(self):
        self.lost_transfer('stay')

    def test_lost_pane_move_follows_only_the_original_receipt(self):
        self.lost_transfer('lost')

    def test_lost_pane_move_and_lookup_preserve_manual_inspection(self):
        self.lost_transfer('unknown')

    def test_lost_pane_move_does_not_follow_after_another_split(self):
        self.lost_transfer('changed')

    def test_lost_pane_move_does_not_steal_newer_terminal_input(self):
        self.lost_transfer('input')

    def test_transfer_keeps_the_original_widget_draft_and_private_observer(self):
        source = self.cli('open', '--', '/bin/cat')
        moving = self.cli('split', source, 'right', '1', '--', '/bin/cat')
        other = self.cli('open', '--', '/bin/cat')
        initial = json.loads(self.cli('tabs'))['layout']
        before = [self.status(pane) for pane in (source, moving, other)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--transfer', source, moving, other],
               cwd=self.root, env=env, timeout=45, check=True)
        layout = json.loads(self.cli('tabs'))['layout']
        self.assertEqual(layout['revision'], '10')  # rotation and three transfers only
        self.assertEqual(layout['tasks'], initial['tasks'])
        self.assertEqual([tab['id'] for tab in layout['tabs']], [tab['id'] for tab in initial['tabs']])
        self.assertEqual(layout['tabs'][0]['splits'][0]['target'], before[1]['target'])
        self.assertEqual(layout['tabs'][1]['splits'], [])
        retired, = layout['retired']
        self.assertEqual(retired['revision'], '2')
        for old, text in zip(before, ('original', 'moved-first-new-home', '')):
            pane = old['target']['pane']
            new = self.status(pane)
            self.assertEqual((new['target'], new['pid']), (old['target'], old['pid']))
            self.assertEqual(new['grants']['size'], old['grants']['size'])
            self.assertEqual(new['grants']['writer']['generation'], '1')
            self.assertEqual(self.cli('capture', pane), text)

    def test_grip_only_commits_the_displayed_drop(self):
        source = self.cli('open', '--', '/bin/sh', '-i')
        target = self.cli('split', source, 'right', '1', '--', '/bin/cat')
        pid = self.status(source)['pid']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--grip', source, target],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'drop-result').read_text(), f'{pid} drag-intact\n')
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(tab['revision'], '5')
        self.assertEqual(tab['root']['pane'], target)
        split, = tab['splits']
        self.assertEqual((split['target']['pane'], split['side'], split['fork']), (source, 'right', '4'))
        self.assertEqual(self.status(source)['grants']['writer']['generation'], '1')

    def test_grip_undo_redo_lost_replies_cannot_reapply_or_rewind_a_newer_layout(self):
        a = self.cli('open', '--', '/bin/cat')
        b = self.cli('split', a, 'right', '1', '--', '/bin/cat')
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        initial = [self.status(pane) for pane in (a, b)]
        cursor = json.loads(self.cli('events'))['resume']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--lost-arrange', a, b, owner['boot'], owner['keeper']],
               env=env, cwd=self.root, timeout=30, check=True)
        changes = [e['activity']['rearranged'] for e in json.loads(self.cli('events', '--after', cursor))['events']
                   if 'rearranged' in e['activity']]
        self.assertEqual([e['revision'] for e in changes], ['3', '4', '5', '6'])
        self.assertEqual(len({e['operation'] for e in changes}), 4)
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual((tab['revision'], tab['root']['pane'], tab['splits'][0]['side']), ('6', b, 'below'))
        for previous, text in zip(initial, ('first', 'newer')):
            pane = previous['target']['pane']
            live = self.status(pane)
            self.assertEqual((live['target'], live['pid']), (previous['target'], previous['pid']))
            self.assertEqual(live['grants']['writer']['generation'], '1')
            self.assertEqual(self.cli('capture', pane), text)

    def test_arrangement_fit_uses_local_canvas_zoom_floats_and_minimized_strip(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\nnavigation.status_order=["view","position"]\n')
        a = self.cli('open', '--', '/bin/cat')
        b = self.cli('split', a, 'below', '1', '--', '/bin/cat')
        c = self.cli('split', b, 'below', '2', '--', '/bin/cat')
        before, = json.loads(self.cli('tabs'))['layout']['tabs']
        original = json.loads(self.cli('list'))
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--arrange-fit', a, b, c], cwd=self.root, env=env, timeout=30, check=True)
        after, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(after, dict(before, revision='5', splits=[dict(s, fork=str(i)) for i, s in enumerate(before['splits'], 2)]))
        for old in original:
            pane = old['target']['pane']
            current = self.status(pane)
            self.assertEqual((current['target'], current['pid'], current['grants']['size']),
                             (old['target'], old['pid'], old['grants']['size']))
            self.assertEqual(current['grants']['writer']['generation'], '1')
            self.assertEqual(self.cli('capture', pane), 'draft-kept' if pane == a else '')

    def test_group_picker_preserves_nested_dividers_draft_and_stale_review_boundary(self):
        a = self.cli('open', '--', '/bin/sh', '-i')
        b = self.cli('split', a, 'right', '1', '--', '/bin/cat')
        c = self.cli('split', b, 'below', '2', '--', '/bin/cat')
        d = self.cli('split', c, 'right', '3', '--', '/bin/cat')
        before = {p: self.status(p) for p in (a, b, c, d)}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--arrange-group', a, b, c, d],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual((self.root / 'grouped').read_text(), f"{before[a]['pid']} original-draft\n")
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(tab['revision'], '8')
        self.assertEqual([(s['fork'], s['target']['pane'], s['side']) for s in tab['splits']],
                         [('5', a, 'left'), ('3', c, 'left'), ('4', d, 'below')])
        for pane, original in before.items():
            after = self.status(pane)
            for key in ('pid', 'target', 'size'):
                self.assertEqual(after[key], original[key])
            self.assertEqual(after['grants']['writer']['generation'], '1')
            self.assertEqual(after['grants']['size'], original['grants']['size'])

    def test_rearrangement_preserves_live_panes_and_original_draft(self):
        left = self.cli('open', '--', '/bin/cat')
        right = self.cli('split', left, 'right', '1', '--', '/bin/cat')
        bottom = self.cli('split', right, 'below', '2', '--', '/bin/sh', '-i')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"leader r"="pane.rotate"\n"leader up"="swap.up"\n')
        before = {p: self.status(p) for p in (left, right, bottom)}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--arrange', left, right, bottom],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual((self.root / 'moved').read_text(), f"{before[bottom]['pid']} original-draft\n")
        self.assertEqual(len(json.loads(self.cli('list'))), 3)
        for pane, original in before.items():
            current = self.status(pane)
            for key in ('pid', 'target', 'size'):
                self.assertEqual(current[key], original[key])
            self.assertEqual(current['grants']['writer']['generation'], '1')
            self.assertEqual(current['grants']['size'], original['grants']['size'])
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(tab['revision'], '9')

    def test_completed_turns_preview_is_passive_and_open_marks_only_the_exact_parked_result(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Hidden')
        def completed(state):
            script = r'''printf "\033]7501;state=working:app=private-agent:progress=32\007"
printf "\033]7501;state=blocked:kind=auth:msg=cHJpdmF0ZQ==\007"
printf "\033]7501;state=$1\007\033]7501;state=$1\007ready"
read draft'''
            pane = self.cli('open', '--space', space, '--', '/bin/sh', '-c', script, 'sh', state)
            self.cli('wait-output', pane, '3', '--screen', 'ready')
            return json.loads(self.cli('address', pane))
        error = completed('error')
        self.cli('park', error['tab'], '1', 'unlimited')
        success = completed('done')
        tasks = [error, success]
        before = [self.status(a['target']['pane']) for a in tasks]
        layout = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--completed', origin, error['task'], success['task']],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'draft-intact\n')
        result = json.loads(self.cli('completed'))
        self.assertEqual(result['unread'], 1)
        self.assertEqual({r['task']:r['items'][0]['read'] for r in result['runs']},
                         {error['task']:True, success['task']:False})
        self.assertEqual([self.status(a['target']['pane']) for a in tasks], before)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertFalse((self.root / 'state/gentrix-desktop/request-reads').exists())

    def test_agent_choices_recheck_recent_paths_and_keep_numbers_without_launching(self):
        pane = self.cli('open', '--', '/bin/cat')
        first = self.root / 'first tools'
        other = self.root / 'other tools'
        for folder in first, other:
            folder.mkdir(mode=0o700)
            (folder / 'pi').symlink_to('/bin/cat')
        # A command name is not agent identity. None of these choices should run.
        (first / 'omp').symlink_to('/bin/cat')
        (first / 'tool2').symlink_to('/bin/cat')
        (first / 'gents').touch(mode=0o600)
        (first / 'codex').symlink_to('codex')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', PATH=os.pathsep.join(map(str, (first, other))))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        before = json.loads(self.cli('tabs'))['layout']
        sp.run([self.bin / 'gentrix-qt-test', '--agent-choices', pane, first / 'omp', first / 'pi', other / 'pi'],
               env=env, cwd=self.root, check=True, timeout=25)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(self.cli('capture', pane), 'untouched')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('reminders')), dict(reminders=[]))

    def literal_program(self, name):
        program = self.root / name
        program.write_text(r'''#!/bin/sh
echo $$ >> "$HOME/launches"
pwd -P
printf 'argc=%s\n' "$#"
printf '<%s>\n' "$@"
exec /bin/cat
''')
        program.chmod(0o700)
        return program

    def test_run_program_split_preserves_literal_arguments_draft_and_share(self):
        self.program_split('run')

    def test_project_program_split_uses_saved_root_not_anchor_cwd(self):
        self.program_split('project')

    def test_start_agent_split_reviews_the_available_command(self):
        self.program_split('agent')

    def test_floating_program_split_retains_its_dock_side_and_share(self):
        self.program_split('float')

    def test_cancelling_reviewed_program_split_starts_nothing(self):
        self.program_split('cancel')

    def program_split(self, mode):
        folder = self.root / 'here with spaces'
        folder.mkdir()
        project = None
        if mode == 'project':
            project = self.cli('project-add', folder, json.loads(self.cli('project-review', folder))['review'])
            pane = self.cli('project-open', project, json.loads(self.cli('tabs'))['layout']['space'])
        else:
            pane = self.cli('open', '--', '/bin/cat')
        original = self.status(pane)
        before = json.loads(self.cli('tabs'))['layout']
        tab, = before['tabs']
        program = self.literal_program('omp' if mode == 'agent' else 'show $arguments')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', SHELL=str(self.root / 'missing shell'), PATH=str(self.root))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--program-split', mode, pane, tab['id'], program, folder, project or ''],
               cwd=self.root, env=env, timeout=30, check=True)
        jobs = json.loads(self.cli('list'))
        anchor, = (job for job in jobs if job['target'] == original['target'])
        self.assertEqual(anchor['pid'], original['pid'])
        self.assertEqual(anchor['grants']['writer']['generation'], '1')
        self.assertEqual(anchor['grants']['size'], original['grants']['size'])
        self.assertTrue(self.cli('capture', pane).endswith('kept-draft'))
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        layout = json.loads(self.cli('tabs'))['layout']
        if mode == 'cancel':
            self.assertEqual(jobs, [anchor])
            self.assertEqual(layout, before)
            self.assertFalse((self.root / 'launches').exists())
            return

        current, = layout['tabs']
        self.assertEqual((current['id'], current['root']), (tab['id'], original['target']))
        branch, = current['splits']
        launched, = (job for job in jobs if job != anchor)
        self.assertEqual((branch['anchor'], branch['side'], branch['target']), (pane, 'right', launched['target']))
        child = launched['target']['pane']
        self.assertEqual(json.loads(self.cli('address', child)).get('project'), project)
        self.assertEqual((self.root / 'launches').read_text(), f"{launched['pid']}\n")
        self.assertEqual(self.cli('capture', child).splitlines(),
                         [str(folder), 'argc=6', '<two words>', '<>', '<$HOME>', '<*>', '<$(touch injected)>', '<--offline>'])
        self.assertFalse((folder / 'injected').exists())

    def test_run_program_tab_requires_fresh_review_and_preserves_literal_arguments_and_draft(self):
        pane = self.cli('open', '--', '/bin/cat')
        original = self.status(pane)
        folder = self.root / 'here with spaces'
        folder.mkdir()
        program = self.literal_program('show $arguments')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', SHELL=str(self.root / 'missing shell'))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--program-tab', pane, program, folder],
               cwd=self.root, env=env, timeout=30, check=True)

        jobs = json.loads(self.cli('list'))
        self.assertEqual(len(jobs), 2)
        launched, = (job for job in jobs if job['target']['pane'] != pane)
        self.assertEqual((self.root / 'launches').read_text(), f"{launched['pid']}\n")
        self.assertEqual(self.cli('capture', launched['target']['pane']).splitlines(),
                         [str(folder), 'argc=6', '<two words>', '<>', '<$HOME>', '<*>', '<$(touch injected)>', '<--flag>'])
        self.assertFalse((folder / 'injected').exists())
        layout = json.loads(self.cli('tabs'))['layout']
        self.assertCountEqual([tab['root'] for tab in layout['tabs']], [original['target'], launched['target']])
        self.assertTrue(all(tab.get('space', layout['space']) == layout['space'] and not tab['splits']
                            for tab in layout['tabs']))
        self.assertEqual(self.cli('capture', pane), 'kept-draft')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def test_available_programs_checks_client_path_without_launching_or_losing_input(self):
        pane = self.cli('open', '--', '/bin/sh', '-i')
        original = self.status(pane)
        # Only the desktop client sees these directories. Shadow any system
        # install both before and after the first executable disappears.
        first = self.root / 'client $tools' / 'gents'
        second = self.root / 'other tools' / 'gents'
        for program in (first, second):
            program.parent.mkdir(mode=0o700)
            program.write_text('#!/bin/sh\necho launched >> "$HOME/program-launched"\n')
            program.chmod(0o700)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen',
                   PATH=os.pathsep.join((str(first.parent), str(second.parent), self.env['PATH'])))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--programs', pane, first, second],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertFalse((self.root / 'program-launched').exists())
        self.assertEqual((self.root / 'proof').read_text(), 'original-intact\n')
        current, = json.loads(self.cli('list'))
        self.assertEqual((current['target'], current['pid']), (original['target'], original['pid']))
        self.assertEqual(current['grants']['writer']['generation'], '1')
        self.assertEqual(current['grants']['size'], original['grants']['size'])

    def test_gents_unconfigured_leaves_terminal_alone(self):
        pane = self.cli('open', '--', '/bin/sh', '-i')
        self.assertEqual(json.loads(self.cli('gents', 'list', failure='NotConfigured')), {'refused': 'not_configured'})
        sp.run([self.bin / 'gentrix-qt-test', '--gents', pane], cwd=self.root,
               env=dict(self.env, QT_QPA_PLATFORM='offscreen'), timeout=20, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'unsubmitted-intact\n')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def explain_action(self, mode, pane, scope):
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', mode, pane, scope], env=env, cwd=self.root, check=True, timeout=35)
        for name in ('request-reads', 'question-snoozes'):
            self.assertFalse((self.root / 'state/gentrix-desktop' / name).exists())

    def test_explain_action_pins_preview_and_fences_unrelated_layout_edits(self):
        pane = self.cli('open', '--purpose', 'private-purpose', '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        target = address['target']
        preview = json.loads(self.cli('describe', '--examples', 'task:' + address['task'], '--target', json.dumps(target)))
        self.explain_action('--explain-action', pane, preview['examples']['tab.inspect']['command'])
        self.assertEqual(self.cli('capture', pane), 'kept-draft-returned')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(self.status(pane)['grants']['size']['generation'], '0')
        self.assertEqual(json.loads(self.cli('address', pane))['target'], target)
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(tab['revision'], '1')
        self.assertIsNone(tab.get('hold'))

    def test_explain_disabled_action_never_picks_a_task_in_an_empty_space(self):
        pane = self.cli('open', '--purpose', 'private-purpose', '--', '/bin/cat')
        space = self.cli('space-new', 'Empty')
        before = self.status(pane)
        self.explain_action('--explain-empty', pane, space)
        self.assertEqual(self.status(pane), before)
        home, named = json.loads(self.cli('spaces'))['spaces']
        self.assertEqual(home['tabs'], [json.loads(self.cli('address', pane))['tab']])
        self.assertEqual(len(named['tabs']), 1)

    def test_window_inspection_separates_local_placements_and_never_wakes_cold_terminals(self):
        root = self.cli('open', '--purpose', 'private-purpose', '--', '/bin/cat')
        split = self.cli('split', root, 'right', '1', '--', '/bin/cat')
        self.cli('split', split, 'above', '2', '--', '/bin/cat')
        cold = [self.cli('open', '--', '/bin/cat') for _ in range(31)]
        space = self.cli('space-new', 'private-other')
        parked = self.cli('open', '--space', space, '--', '/bin/cat')
        peer = self.cli('split', parked, 'left', '1', '--', '/bin/cat')
        child = self.cli('split', peer, 'above', '2', '--', '/bin/cat')
        tab = json.loads(self.cli('address', parked))['tab']
        self.cli('arrange', tab, '3', 'group', parked, 'below', '3')
        self.cli('park', tab, '4', 'unlimited')
        before = json.loads(self.cli('tabs'))['layout']
        self.explain_action('--method-window', self.cli('address', root), split)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(self.cli('capture', root), 'private-draft')
        programs = {p['target']['pane']:p['grants'] for p in json.loads(self.cli('list'))}
        self.assertEqual(programs[root]['writer']['generation'], '1')
        self.assertEqual(programs[root]['size'], dict(generation='1', owner=None))
        self.assertEqual(self.status(root)['size'], dict(cols=92, rows=27))
        for pane in [*cold, parked, peer, child]:
            for channel in ('writer', 'size'):
                self.assertEqual(programs[pane][channel]['generation'], '0')

    def test_show_operation_keeps_empty_scope_and_fences_its_first_occupant(self):
        pane = self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Empty')
        before = self.status(pane)
        self.explain_action('--methods-empty', pane, space)
        self.assertEqual(self.status(pane), before)
        other, = [run for run in json.loads(self.cli('list')) if run['target']['pane'] != pane]
        self.assertEqual(other['grants']['writer']['generation'], '0')
        self.assertEqual(other['grants']['size']['generation'], '0')

    def test_show_operation_copies_only_scoped_observations_and_fences_changed_tab(self):
        pane = self.cli('open', '--purpose', 'my-private-purpose', '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        expected = json.loads(self.cli('describe', '--examples', 'task:' + address['task'], '--target', json.dumps(address['target'])))
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--methods', pane, expected['examples']['run.resources']['command']],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual(self.cli('capture', pane), 'untouched')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(self.status(pane)['grants']['size']['generation'], '0')
        self.assertEqual(len(json.loads(self.cli('list'))), 2)

    def test_scoped_list_navigation_palette_and_reviewed_profile(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_bytes(b'schema=1\r\n# retain this draft\r\n[bindings]\r\n"ctrl+g"="split.right"\r\n'
                         b'"ctrl+a"="leader.alternate"\r\n"leader y"="split.right"\r\n"leader f"="refresh"\r\n')
        origin = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'list-ready')
with open('typed', 'wb', buffering=0) as record:
    while True:
        data = os.read(0, 512)
        record.write(data)
        if b'!' in data:
            os.write(1, b'keys-returned')
            break
''')
        for name in ('North zone', 'South zone', 'Other'):
            self.cli('space-new', name)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--lists', origin], cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(), b'orig\n\x0b!')
        self.assertIn(b'# retain this draft\r\n', path.read_bytes())
        self.assertEqual(json.loads(self.cli('config', 'show'))['intent']['list_keys'],
                         dict(search_next='ctrl+j', search_previous='ctrl+k', search_last='off',
                              palette_next='alt+down', palette_previous='alt+up', activity_next='ctrl+k'))
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def test_activity_visit_restores_its_filter_and_scroll_but_not_a_changed_placement(self):
        origin = self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Group')
        peers = [self.cli('open', '--space', space, '--', '/bin/cat') for _ in range(24)]
        target = peers[2]
        task = json.loads(self.cli('address', target))['task']
        grants = [self.status(p)['grants'] for p in peers]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--activity-return', origin, target, task],
               cwd=self.root, env=env, timeout=32, check=True)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual([self.status(p)['grants'] for p in peers], grants)
        self.assertEqual(self.cli('capture', target), '')

    def test_activity_refresh_preserves_latest_reading_but_never_an_old_action(self):
        self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Group')
        panes = [self.cli('open', '--space', space, '--', '/bin/cat') for _ in range(24)]
        choice = json.loads(self.cli('address', panes[2]))
        before = self.status(panes[2])
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--activity-place', space, choice['task'], choice['tab']],
               cwd=self.root, env=env, timeout=25, check=True)
        held, = json.loads(self.cli('parked'))['layout']['tabs']
        self.assertEqual(held['id'], choice['tab'])
        self.assertEqual(self.status(panes[2]), before)
        self.assertEqual(self.cli('capture', panes[2]), '')

    def test_activity_wait_distinguishes_retirement_from_end_and_follows_only_on_request(self):
        from layout import transfer_args
        origin = self.cli('open', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Build')
        moving, anchor = [self.cli('open', '--space', space, '--', '/bin/cat') for _ in range(2)]
        _, src, dst = json.loads(self.cli('tabs'))['layout']['tabs']
        plan = json.loads(self.cli('move-pane-review', src['id'], '1', moving, 'beside', dst['id'], '1', anchor, 'left'))
        before = [self.status(p) for p in (moving, anchor)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--activity-retire', origin, moving, src['id'], dst['id']],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'wait-transfer')
        self.cli(*transfer_args(plan['request']))
        tail, _ = ui.communicate(timeout=12)
        self.assertEqual(ui.returncode, 0, tail)
        self.assertEqual(json.loads(self.cli('address', moving))['tab'], dst['id'])
        retired = self.cli('observe', data=(self.root / 'read-retired').read_bytes(), failure='retired')
        self.assertEqual(json.loads(retired), {'refused': 'retired'})
        moved = json.loads(self.cli('observe', data=(self.root / 'read-moving').read_bytes()))
        self.assertEqual((moved['observed'], moved['tab'], moved['target']), (False, dst['id'], before[0]['target']))
        self.assertEqual([self.status(p) for p in (moving, anchor)], before)
        self.assertEqual(self.cli('capture', origin), 'gx-ready> echo before')

    def test_activity_wait_pins_the_job_and_separates_exit_drain_close_and_cancel(self):
        import shlex
        from layout import Layout
        origin = self.cli('open', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Build')
        os.mkfifo(self.root / 'gate')
        gate = os.open(self.root / 'gate', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, gate)
        pane = self.cli('open', '--space', space, '--', '/usr/bin/python3', '-c', '''
import os, signal, select
signal.signal(signal.SIGHUP, signal.SIG_IGN)
with open('gate') as f:
    if os.fork(): os.kill(os.getpid(), signal.SIGTERM)
    select.select([f], [], [], 30)
    print('\\a\\alast bytes')
''')
        leader = json.loads(self.cli('wait', pane, '3', '--exit'))
        self.assertEqual((leader['exit'], leader['eof']), (-15, False))
        tab = json.loads(self.cli('address', pane))['tab']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--activity-wait', origin, pane, tab],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'wait-drain')
        self.assertEqual(self.status(pane), leader)
        self.assertEqual((self.root / 'wait-proof').read_text(), 'before-after\n')
        name, *args = shlex.split((self.root / 'wait-command').read_text())
        self.assertEqual(name, 'gentrix')
        self.assertEqual(json.loads(self.cli(*args)), dict(until='exit', observed=True, target=leader['target'], exit=-15, eof=False))
        def read(kind, failure=None):
            return json.loads(self.cli('observe', data=(self.root / ('read-' + kind)).read_bytes(), failure=failure))
        self.assertEqual(read('exit'), dict(until='exit', observed=True, target=leader['target'], exit=-15, eof=False))
        self.assertEqual(read('drain'), dict(until='drain', observed=False, target=leader['target'], exit=-15, eof=False))
        self.assertEqual(read('bytes')['outcome'], 'deadline')
        self.assertEqual(read('bells')['outcome'], 'deadline')
        os.write(gate, b'drain')
        runtime.until(ui.stdout.fileno(), b'wait-close-ready')
        self.assertEqual(self.cli('capture', pane), 'last bytes')
        name, *args = shlex.split((self.root / 'byte-command').read_text())
        self.assertEqual([name, *args[:2]], ['gentrix', 'wait-output', '--observe'])
        self.assertEqual(json.loads(args[args.index('--target') + 1]), leader['target'])
        self.assertEqual(args[-3:], ['--instance', leader['target']['instance']['boot'], leader['target']['instance']['keeper']])
        check = json.loads(self.cli(*args))
        self.assertEqual((check['observed'], check['outcome'], check['newBytes'], check['eof']), (True, 'match', '14', True))
        self.assertEqual(read('bytes'), check)
        self.assertEqual(read('eof')['outcome'], 'eof')
        name, *bells = shlex.split((self.root / 'bell-command').read_text())
        self.assertEqual(name, 'gentrix')
        self.assertEqual((bells[:4], bells[4], bells[6:]), (args[:4], '--after-bell', args[6:]))
        self.assertTrue(bells[5].startswith('bells:'))
        final = json.loads(self.cli(*bells))
        self.assertEqual(read('bells'), final)
        self.assertEqual((final['observed'], final['newBells'], final['eof']), (True, '2', True))
        self.assertEqual(read('bells-eof')['outcome'], 'eof')
        self.assertTrue(read('drain')['observed'])
        waiting = read('pane')
        self.assertFalse(waiting['observed'])
        self.assertIsNone(waiting['closure'])
        name, *args = shlex.split((self.root / 'literal-command').read_text())
        self.assertEqual(name, 'gentrix')
        self.assertNotIn('last bytes', str(args))
        private = json.loads(self.cli(*args, data=b'last bytes'))
        self.assertEqual((private['observed'], private['until'], private['target'], private['physical'], private['line']),
                         (True, 'recent', leader['target'], True, True))
        for kind, options in [('screen', dict(line=False, physical=False)), ('recent', dict(line=True, physical=True, rows=13))]:
            template = self.root / ('read-' + kind)
            template.chmod(0o600)
            self.assertEqual(json.loads(template.read_bytes())['wait'], dict(until=kind, seconds=0, stdin=options))
            replay = json.loads(self.cli('observe', '--file', template, '--pattern-stdin', data=b'last bytes'))
            self.assertEqual((replay['observed'], replay['until'], replay['target']), (True, kind, leader['target']))
            self.assertNotIn('last bytes', str(replay))
            if kind == 'recent':
                self.assertEqual(replay, private)
        self.cli('park', tab, '1', 'unlimited')
        held, = json.loads(self.cli('parked'))['layout']['tabs']
        fd, end, _ = Layout.review(self, held, held['hold']['operation'], options=['--operation', runtime.OP])
        os.write(fd, f'end {tab}\n'.encode())
        original, _ = end.communicate(timeout=3)
        self.assertEqual(end.returncode, 0)
        runtime.until(ui.stdout.fileno(), b'wait-restart')
        receipt = (self.root / 'end-receipt').read_bytes()
        journal = self.cli('journal')
        record = json.loads(self.cli('observe', data=receipt))
        self.assertEqual((record['instance'], record['operation'], record['state']),
                         (leader['target']['instance'], runtime.OP, 'published'))
        self.assertEqual(record['outcome'], json.loads(original))
        self.assertEqual(self.cli('journal'), journal)
        for kind in ('pane', 'tab'):
            closed = read(kind)
            self.assertEqual((closed['until'], closed['observed'], closed['operation'], closed['tab']), (kind, True, runtime.OP, tab))
            self.assertEqual(closed['closure'], 'ended')
            self.assertEqual(closed['receipt'], json.loads(receipt))
        self.assertEqual(self.status(pane)['grants'], leader['grants'])
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.assertEqual(read('tab', 'Stale'), {'refused': 'stale'})
        self.assertEqual(json.loads(self.cli('observe', data=receipt, failure='Stale')), {'refused': 'stale'})
        (self.root / 'next-keeper').touch()
        tail, _ = ui.communicate(timeout=10)
        self.assertEqual(ui.returncode, 0, tail)
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_watch_addresses_match_only_recorded_participants_after_transfer_stop_and_removal(self):
        from layout import Layout, transfer_args
        anchor = self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Elsewhere')
        peer = self.cli('open', '--', '/bin/cat')
        before = json.loads(self.cli('events'))
        layout = before['snapshot']['layout']
        src, dest = layout['tabs']
        pane = self.cli('split', anchor, 'right', '1', '--', '/bin/cat')
        original = json.loads(self.cli('address', pane))
        move = json.loads(self.cli('move-pane-review', src['id'], '2', pane, 'beside', dest['id'], '1', peer, 'left'))
        self.cli(*transfer_args(move['request']))
        self.cli('resize', pane, '111', '35')
        current = json.loads(self.cli('tabs'))['layout']
        self.cli('move', dest['id'], '2', layout['space'], space, current['revision'])
        for command, confirm in [('stop', 'stop'), ('close-pane', 'close')]:
            tab = next(t for t in Layout.tabs(self) if t['id'] == dest['id'])
            fd, proc, _ = Layout.review(self, tab, pane, command=command)
            os.write(fd, f'{confirm} {pane}\n'.encode())
            self.assertEqual(proc.wait(timeout=4), 0)
            self.cli('wait', pane, '3')
        facts = json.loads(self.cli('events', '--after', before['resume']))
        untouched = self.cli('journal'), self.cli('events'), self.cli('list')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--watch-addresses', before['resume'], json.dumps(original),
                anchor, peer, dest['id'], space, facts['resume']], cwd=self.root, env=env, timeout=15, check=True)
        self.assertEqual((self.cli('journal'), self.cli('events'), self.cli('list')), untouched)

    def test_watch_retirement_stops_only_the_source_and_cannot_reconstruct_a_missing_transfer(self):
        from events import Events
        from layout import transfer_args
        moving, anchor = [self.cli('open', '--', '/bin/cat') for _ in range(2)]
        cut = json.loads(self.cli('events'))
        layout = cut['snapshot']['layout']
        src, dst = [t['id'] for t in layout['tabs']]
        plan = json.loads(self.cli('move-pane-review', src, '1', moving, 'beside', dst, '1', anchor, 'left'))
        self.cli(*transfer_args(plan['request']))
        self.cli('resize', moving, '111', '35')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        def watch(mode, cursor):
            before = self.cli('list'), self.cli('events'), self.cli('journal')
            sp.run([self.bin / 'gentrix-qt-test', '--watch-retirement', mode, json.dumps(layout['instance']),
                    cut['resume'], src, dst, cursor], env=env, cwd=self.root, timeout=18, check=True)
            self.assertEqual((self.cli('list'), self.cli('events'), self.cli('journal')), before)
        original = cut['resume'] + ':' + src
        last = json.loads(self.cli('events', '--after', original, '--wait-change'))
        watch('live', last['resume'])
        rpc = Events.connect(self, ['view.attach', 'terminal.resize'])
        view = rpc(attach=dict(target=self.status(anchor)['target']))['attached']['view']
        generation = rpc(grant=dict(view=view, right='size', expected='0'))['granted']['generation']
        for i in range(257):
            size = dict(cols=90 + i % 2, rows=31)
            self.assertEqual(rpc(resize=dict(view=view, generation=generation, size=size))['status']['size'], size)
        watch('lost', original)
        for cursor, reason in [(original, 'Gap'), (last['resume'], 'retired')]:
            refused = self.cli('events', '--after', cursor, '--wait-change', '--explain', failure=reason)
            self.assertEqual(json.loads(refused), {'refused': reason.lower()})

    def _copied_watch_feed(self, filename, owner, cursor, page):
        import select
        import shlex
        name, *args = shlex.split((self.root / filename).read_text())
        self.assertEqual([name, *args], ['gentrix', 'events', '--after', cursor, '--follow', '--explain',
                                         '--instance', owner['boot'], owner['keeper']])
        process = sp.Popen([self.bin / name, *args], cwd=self.root, env=self.env,
                           stdout=sp.PIPE, stderr=sp.DEVNULL)
        self.addCleanup(runtime.stop, process)
        self.assertTrue(select.select([process.stdout], [], [], 3)[0])
        self.assertEqual(json.loads(process.stdout.readline()), {k: v for k, v in page.items() if k != 'next'})
        process.stdout.close()
        self.assertNotEqual(process.wait(timeout=2), 0)

    def test_watch_tab_keeps_the_snapshot_subscription_after_transfer_gap_and_replacement(self):
        from events import Events
        from layout import transfer_args
        anchor = self.cli('open', '--', '/bin/cat')
        moving = self.cli('split', anchor, 'right', '1', '--', '/bin/cat')
        peer = self.cli('open', '--', '/bin/cat')
        source, dest = json.loads(self.cli('tabs'))['layout']['tabs']
        tab = source['id']
        owner = source['root']['instance']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--watch-tab', moving, peer, tab, anchor],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'tab-cut')
        plan = json.loads(self.cli('move-pane-review', tab, '2', moving, 'beside', dest['id'], '1', peer, 'left'))
        self.cli(*transfer_args(plan['request']))
        self.cli('resize', moving, '113', '29')
        self.cli('resize', anchor, '112', '31')
        before = self.cli('journal'), self.cli('list')
        (self.root / 'transferred').touch()
        runtime.until(ui.stdout.fileno(), b'tab-paused')
        self.assertEqual((self.cli('journal'), self.cli('list')), before)
        cursor = json.loads(self.cli('events', '--tab', tab))['resume']
        request = (self.root / 'tab-next').read_bytes()
        self.assertEqual(json.loads(request), dict(version=1, capability='events.subscribe',
            scope=dict(tab=dict(instance=owner, id=tab)), page=dict(after=cursor, waitChange=True)))
        self.cli('resize', peer, '115', '28')
        self.cli('resize', anchor, '114', '27')
        page = json.loads(self.cli('observe', data=request))
        self.assertEqual([event['tab'] for event in page['events']], [tab])
        self.assertEqual(page['next']['scope'], json.loads(request)['scope'])
        self._copied_watch_feed('tab-feed', owner, cursor, page)
        rpc = Events.connect(self, ['view.attach', 'terminal.resize'])
        view = rpc(attach=dict(target=source['root']))['attached']['view']
        generation = rpc(grant=dict(view=view, right='size', expected='2'))['granted']['generation']
        for i in range(257):
            size = dict(cols=90 + i % 2, rows=31)
            self.assertEqual(rpc(resize=dict(view=view, generation=generation, size=size))['status']['size'], size)
        (self.root / 'tab-gap').touch()
        runtime.until(ui.stdout.fileno(), b'tab-reset')
        self.cli('resize', moving, '91', '24')
        rpc(resize=dict(view=view, generation=generation, size=dict(cols=111, rows=29)))
        runtime.until(ui.stdout.fileno(), b'tab-replace')
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        (self.root / 'tab-replaced').touch()
        tail, _ = ui.communicate(timeout=10)
        self.assertEqual(ui.returncode, 0, tail)
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_activity_watch_explains_without_control_and_stops_on_a_lost_interval(self):
        from events import Events
        shell = self.cli('open', '--', '/bin/sh', '-i')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--watch-activity', shell], cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        def phase(message):
            runtime.until(ui.stdout.fileno(), message.encode())
        def release(file):
            (self.root / file).touch()
        phase('activity-ready')
        other = self.cli('open', '--operation', runtime.OP, '--purpose', 'private-name', '--', '/bin/cat')
        job = self.status(other)
        release('before-watch')
        phase('watch-paused')
        payload = (self.root / 'watch-receipt').read_bytes()
        owner = job['target']['instance']
        self.assertEqual(json.loads(payload), dict(version=1, capability='operation.receipt',
                                                   scope=dict(operation=dict(id=runtime.OP, instance=owner))))
        self.assertEqual(json.loads(self.cli('observe', data=payload)),
                         dict(instance=owner, operation=runtime.OP, state='published', outcome={'opened': job['target']}))
        tab = json.loads(self.cli('address', other))['tab']
        resume = json.loads(self.cli('events'))['resume']
        change = (self.root / 'watch-next').read_bytes()
        self.assertEqual(json.loads(change), dict(version=1, capability='events.subscribe', scope=dict(host=owner),
                                                  page=dict(after=resume, waitChange=True)))
        hold = json.loads(self.cli('park', tab, '1', '1s'))['changed']['hold']
        page = json.loads(self.cli('observe', data=change))
        self.assertEqual(page['events'][0]['tab'], tab)
        self.assertEqual(page['explanations'][0]['receipt']['scope']['operation']['id'], hold['operation'])
        self.assertEqual(page['next']['page'], dict(after=page['resume'], waitChange=True))
        self._copied_watch_feed('watch-feed', owner, resume, page)
        release('after-park')
        phase('watch-due')
        self.assertEqual(self.status(other), job)
        self.cli('recover', tab, '2', hold['operation'])
        release('after-recovery')
        phase('watch-repark')
        newer = json.loads(self.cli('park', tab, '3', 'unlimited'))['changed']['hold']
        phase('watch-replaced')
        self.cli('recover', tab, '4', newer['operation'])
        phase('watch-more')
        self.assertEqual(self.status(other)['grants'], job['grants'])
        rpc = Events.connect(self, ['view.attach', 'terminal.resize'])
        view = rpc(attach=dict(target=job['target']))['attached']['view']
        generation = rpc(grant=dict(view=view, right='size', expected='0'))['granted']['generation']
        def burst(count):
            for n in range(count):
                size = dict(cols=120 + n % 2, rows=27)
                self.assertEqual(rpc(resize=dict(view=view, generation=generation, size=size))['status']['size'], size)
        burst(24)
        phase('watch-burst')
        burst(256)
        release('catch-up')
        phase('watch-scrolled')
        burst(38)
        phase('watch-compact')
        burst(257)
        release('compacted')
        phase('watch-restart')
        self.assertEqual((self.root / 'watch-proof').read_text(), 'kept-draft\n')
        self.assertEqual(self.status(shell)['grants']['writer']['generation'], '1')
        self.assertEqual(self.status(other)['grants']['writer'], job['grants']['writer'])
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        release('replacement')
        tail, _ = ui.communicate(timeout=12)
        self.assertEqual(ui.returncode, 0, tail)
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_clear_activity_is_window_local_and_undo_only_restores_its_remaining_runs(self):
        active = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Group')
        other = self.cli('space-new', 'Other')
        panes = [active]
        for space, status in [(group, 0), (group, 17), (other, 9)]:
            pane = self.cli('open', '--space', space, '--', '/bin/sh', '-c', f'printf kept-{status}; exit {status}')
            self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], status)
            panes.append(pane)
        ids = [json.loads(self.cli('address', p))['task'] for p in panes]
        before = json.loads(self.cli('tabs'))['layout']
        grants = [self.status(p)['grants'] for p in panes[1:]]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--activity-clear', *ids],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual([self.status(p)['grants'] for p in panes[1:]], grants)
        self.assertEqual([self.cli('capture', p) for p in panes[1:]], ['kept-0', 'kept-17', 'kept-9'])
        book = json.loads(self.cli('events', '--personal'))['disposition']
        self.assertEqual(book['v1'], {ids[1]: dict(state='settled', target=self.status(panes[1])['target'])})

    def test_explain_status_inspects_live_rows_only_on_request_and_preserves_input(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Other')
        shutil.copy('/bin/cat', self.root / 'codex')
        watched = self.cli('open', '--space', space, '--', '/bin/sh', '-c',
                           'stty raw -echo && printf ready && exec ./codex')
        self.cli('wait-output', watched, '3', '--screen', 'ready')
        self.cli('resize', watched, '96', '24')
        self.cli('send', watched, data=b'\033[?25l\033[22;1Hprivate-screen\033[23;1H'
                 b'Press enter to confirm or esc to cancel')
        self.cli('wait-output', watched, '3', '--screen', 'esc to cancel')
        task = json.loads(self.cli('address', watched))['task']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--evidence', origin, task],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'draft-intact\n')
        self.assertEqual(json.loads(self.cli('completed'))['runs'], [])
        self.assertEqual(json.loads(self.cli('reports', watched))['osc7501'], [])

    def test_reporter_history_keeps_private_claims_out_of_turns_and_preserves_input(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Other')
        os.mkfifo(self.root / 'report-stage')
        self.addCleanup(os.close, os.open(self.root / 'report-stage', os.O_RDWR | os.O_NONBLOCK))
        watched = self.cli('open', '--space', space, '--', '/usr/bin/python3', '-c', '''
import json, os, subprocess, sys
cli = [sys.argv[1], 'report']
initial = json.loads(subprocess.check_output([*cli, '--caller']))
after, source = initial['sequence'], None
def submit(**change):
    global after, source
    body = dict(target=initial['target'], after=after, source=source, change=change)
    receipt = json.loads(subprocess.check_output([*cli, '--stdin'], input=json.dumps(body).encode()))
    after = receipt['sequence']
    source = None if 'release' in change else receipt['source']

gate = os.open('report-stage', os.O_RDONLY)
submit(status=dict(app='private-builder', state='working'))
submit(status=dict(app='private-builder', state='done'))
submit(release={})
submit(session=dict(adapter='private-adapter', sessionId='private-session'))
submit(status=dict(app='private-builder', state='blocked', kind='permission', progress=38,
                   title='Review build', message='<b>private-review</b>'))
print('report-ready', flush=True)
os.read(gate, 1)
submit(session=dict(adapter='private-adapter', sessionId='new-session'))
print('session-changed', flush=True)
os.read(gate, 1)
for progress in range(16):
    submit(status=dict(app='private-builder', state='working', progress=progress))
submit(release={})
print('source-released', flush=True)
os.read(0, 1)
''', self.bin / 'gentrix')
        self.cli('wait-output', watched, '5', '--screen', 'report-ready')
        address = self.cli('address', watched)
        before = self.status(watched)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--reporter', origin, address],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'draft-intact\n')
        self.assertEqual(json.loads(self.cli('completed'))['runs'], [])
        self.assertEqual(json.loads(self.cli('reports', watched))['osc7501'], [])
        self.assertNotIn('private-', self.cli('capture', watched))
        after = self.status(watched)
        for key in ('target', 'pid', 'grants', 'exit', 'eof'):
            self.assertEqual(after[key], before[key])
    def test_activity_uses_program_evidence_and_refresh_fences_the_selection(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[list_keys]\nactivity_next="ctrl+k"\nactivity_previous="ctrl+j"\n')
        origin = self.cli('open', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Other')
        os.mkfifo(self.root / 'handoff')
        self.addCleanup(os.close, os.open(self.root / 'handoff', os.O_RDWR | os.O_NONBLOCK))
        os.mkfifo(self.root / 'helper-stage')
        self.addCleanup(os.close, os.open(self.root / 'helper-stage', os.O_RDWR | os.O_NONBLOCK))
        watched = self.cli('open', '--space', space, '--', '/bin/sh', '-i', '-c',
                           r'''/bin/sh -c '
child() { printf "\033]7501;state=blocked:kind=permission:id=review/test:progress=30:title=UmV2aWV3IGJ1aWxk:msg=PGI+Q29udGludWU/PC9iPuKArg==\007"; }
printf "\033]7501;state=working\007\033]7501;state=blocked:kind=auth\007\033]7501;state=working\007"
printf "\033]7501;state=done\007\033]7501;state=done\007\033]7501;state=idle:app=builder\007"
printf "\033]7501;state=blocked:kind=auth:id=review2/test\007"
child
printf child-ready
read stage < helper-stage
printf "\033]7501;state=working:app=lint:id=review\007parent-arrived\n"
read stage < helper-stage
printf "\033]7501;state=clear:id=review\007helper-gone\n"
read stage < helper-stage
printf "\033]7501;state=clear:id=review2\007"
child
printf helper-restored
read step < handoff'
read original
printf 'returned:%s\n' "$original"
read rest''')
        self.cli('wait-output', watched, '3', '--screen', 'child-ready')
        self.cli('send', watched, data=b'private-screen\n')
        self.cli('wait-output', watched, '3', '--screen', 'private-screen')
        os.mkfifo(self.root / 'release')
        release = os.open(self.root / 'release', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, release)
        left = self.cli('open', '--space', space, '--', '/usr/bin/python3', '-c', '''
import os, select, signal
signal.signal(signal.SIGHUP, signal.SIG_IGN)
with open("release") as gate:
    if os.fork():
        os._exit(17)
    select.select([gate], [], [], 40)
    print("late-output")
''')
        receipt = json.loads(self.cli('wait', left, '3', '--exit'))
        self.assertEqual((receipt['exit'], receipt['eof']), (17, False))
        target = receipt['target']
        owner = target['instance']
        self.cli('task-state', 'none', '--instance', owner['boot'], owner['keeper'],
                 data=json.dumps(dict(task=json.loads(self.cli('address', left))['task'], target=target, state='settled')).encode(), failure='Denied')
        held = self.cli('open', '--space', space, '--', '/bin/cat')
        held_tab = json.loads(self.cli('address', held))['tab']
        self.cli('park', held_tab, '1', 'unlimited')
        done = self.cli('open', '--space', space, '--', '/bin/sh', '-c', 'kill -TERM $$')
        self.assertEqual(json.loads(self.cli('wait', done, '3'))['exit'], -15)
        guests = [watched, left, held, done]
        addresses = [self.cli('address', pane) for pane in guests]
        grants = [self.status(pane)['grants'] for pane in guests]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        try:
            sp.run([self.bin / 'gentrix-qt-test', '--activity', origin, *addresses],
                   cwd=self.root, env=env, timeout=35, check=True)
        finally:
            os.write(release, b'leave\n')
        self.cli('wait', left, '3')
        self.assertIn('late-output', self.cli('capture', left))
        self.assertEqual((self.root / 'proof').read_text(), 'activity-draft\n')
        self.assertEqual([self.status(pane)['grants'] for pane in guests], grants)
        self.assertEqual(len(json.loads(self.cli('list'))), 5)

    def test_process_observer_survives_origin_and_rejects_stale_selection(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Watch')
        os.mkfifo(self.root / 'pulse')
        gate = os.open(self.root / 'pulse', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, gate)
        pane = self.cli('open', '--space', space, '--', '/bin/sh', '-c',
                        'echo observer-ready; read line < pulse; echo "$line"; exec cat')
        self.cli('wait-output', pane, '3', '--screen', 'observer-ready')
        original = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--observer', origin, self.cli('address', pane),
                       str(original['pid'])], cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'source-closed')
        end = time.monotonic() + 3
        while self.status(origin)['grants']['writer']['owner'] is not None:
            self.assertLess(time.monotonic(), end)
        self.assertEqual((self.root / 'proof').read_text(), 'kept-draft\n')
        self.assertEqual(self.status(pane)['grants'], original['grants'])
        os.write(gate, b'still-watching\n')
        out, _ = ui.communicate(timeout=15)
        self.assertEqual(ui.returncode, 0, out.decode())
        after = self.status(pane)
        self.assertEqual(after['target'], original['target'])
        self.assertEqual(after['pid'], original['pid'])
        self.assertEqual(after['grants'], original['grants'])
        self.assertIsNone(after['exit'])
        self.assertEqual(len(json.loads(self.cli('list'))), 2)
        self.assertNotIn('must-not-send', self.cli('capture', pane))

    def test_resource_comparison_sorts_tracks_and_drills_into_the_same_occupant(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        other = self.cli('space-new', 'Other')
        worker = self.cli('open', '--space', other, '--purpose', 'private-label', '--', '/usr/bin/python3', '-c', '''
import subprocess
held = bytearray(16 * 1024 * 1024)
children = [subprocess.Popen(['/bin/cat'], stdin=subprocess.PIPE) for _ in range(10)]
print('private-marker', flush=True)
input()
''')
        self.cli('wait-output', worker, '3', '--screen', 'private-marker')
        parked = self.cli('open', '--space', other, '--purpose', 'private-label', '--', '/bin/sh', '-c',
                          'cat; exit 0')
        self.cli('send', parked, data=b'parked-ready\n')
        self.cli('wait-output', parked, '3', '--screen', 'parked-ready')
        held = json.loads(self.cli('address', parked))
        self.cli('park', held['tab'], '1', 'unlimited')
        done = self.cli('open', '--space', other, '--', '/bin/sh', '-c', 'exit 19')
        self.cli('wait', done, '3')
        before = [self.status(p)['grants'] for p in (worker, parked, done)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        args = [self.bin / 'gentrix-qt-test', '--resource-overview', origin, self.cli('address', worker),
                str(self.status(worker)['pid']), held['task'], json.loads(self.cli('address', done))['task']]
        ui = sp.Popen(args, cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        start = runtime.until(ui.stdout.fileno(), b'resources-ready')
        self.assertEqual((self.root / 'resource-proof').read_text(), 'kept-draft\n')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual([self.status(p)['grants'] for p in (worker, parked, done)], before)
        self.assertTrue(json.loads(self.cli('address', worker))['parked'])
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        (self.root / 'replacement').touch()
        tail, _ = ui.communicate(timeout=15)
        self.assertEqual(ui.returncode, 0, start + tail)
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_command_search_keeps_private_matches_separate_from_terminal_output(self):
        self.marked_search('command')

    def test_marked_output_search_never_reveals_a_command_or_later_frame(self):
        self.marked_search('output')

    def marked_search(self, kind):
        origin = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Group')
        other = self.cli('open', '--space', group, '--purpose', 'Other command', '--', '/bin/sh', '-c',
                         r'printf "\033]133;A\007$ \033]133;B\007other ABcd\n\033]133;C\007done output-only\n\033]133;D;0\007"; exec cat')
        self.cli('wait-output', other, '3', '--screen', 'done')
        pane = self.cli('open', '--space', group, '--purpose', 'Original command', '--grid', '12x6', '--', '/usr/bin/python3', '-c', r'''
import os, time, tty
tty.setraw(0)
os.write(1, b'\x1b]133;A\x07$ \x1b]133;B\x0701234567ABcd\r\n\x1b]133;C\x07output-only\r\n'
            b'\x1b]133;D;0\x07\x1b]133;A\x07$ \x1b]133;B\x07draft-only')
while not os.path.exists('advance'): time.sleep(.01)
os.write(1, b'\r\n\x1b]133;C\x07later\r\n\x1b]133;D;0\x07')
os.read(0, 1)
''')
        self.cli('wait-output', pane, '3', '--screen', 'draft-only')
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--marked-search', origin, pane, kind], env=env, cwd=self.root, timeout=25, check=True)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual(before['grants'], self.status(pane)['grants'])
        self.assertEqual(self.cli('capture', pane, '--command'), 'draft-only')

    def test_output_search_reads_only_on_request_and_drops_the_private_query(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        group = self.cli('space-new', 'Group')
        def terminal(label):
            pane = self.cli('open', '--grid', '12x4', '--space', group, '--purpose', label,
                            '--', '/bin/sh', '-c', 'printf "0123456789ABcd-quiet    next\\nhard\\nbreak"; exec cat')
            self.cli('wait-output', pane, '3', '--screen', 'break')
            return pane
        parked, target = terminal('Old build'), terminal('Active build')
        self.cli('park', json.loads(self.cli('address', parked))['tab'], '1', 'unlimited')
        before = self.status(parked)['grants'], self.status(target)['grants']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--output-search', origin, target, parked],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(before, (self.status(parked)['grants'], self.status(target)['grants']))
        self.assertEqual((self.root / 'output-proof').read_text(), 'kept-draft\n')

    def test_search_blocked_elsewhere_keeps_the_selected_space_and_exact_pane_not_an_old_claim(self):
        origin = self.cli('open', '--purpose', 'Twin', '--', '/bin/sh', '-i')
        group = self.cli('space-new', 'Group')
        fake = self.cli('open', '--space', group, '--purpose', 'Twin', '--', '/bin/sh', '-c',
                        r"printf '\033]2;blocked\007permission needed'; exec /bin/cat")
        self.cli('wait-output', fake, '3', '--screen', 'permission needed')
        remote = self.cli('split', fake, 'right', '1', '--purpose', 'Twin', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'\x1b]7501;state=blocked:id=private-id:msg=UHJpdmF0ZQ==\x07\x1b]7501;state=working\x07ready')
assert os.read(0, 1) == b'x'
os.write(1, b'\x1b]7501;state=clear\x07cleared')
os.read(0, 1)
''')
        self.cli('wait-output', remote, '3', '--screen', 'ready')
        held = self.cli('open', '--space', group, '--purpose', 'Twin', '--', '/bin/sh', '-c',
                        r"printf '\033]7501;state=blocked:kind=question\007waiting'; exec /bin/cat")
        self.cli('wait-output', held, '3', '--screen', 'waiting')
        self.cli('park', json.loads(self.cli('address', held))['tab'], '1', 'unlimited')
        before = [self.status(p)['grants'] for p in (fake, remote, held)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--blocked-search', origin, remote, fake, held],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'kept-draft\n')
        self.assertTrue(json.loads(self.cli('address', held))['parked'])
        self.assertEqual(self.cli('capture', fake), 'permission needed')
        self.assertEqual(self.cli('capture', remote), 'readycleared')
        self.assertEqual([self.status(p)['grants'] for p in (fake, held)], [before[0], before[2]])
        self.assertIsNone(self.status(remote)['grants']['writer']['owner'])
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_scratch_promotion_reconciles_both_decisions_without_changing_a_live_terminal(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        source = self.scratch_source(self.root)
        _, operation, root = source
        target = self.scratch_task(self.cli('space-new', 'Group'), source)
        address = json.loads(self.cli('address', target))
        writer, terminal = self.attach(target)
        runtime.until(writer, b'gx-ready>')
        os.write(writer, b'echo existing')
        runtime.until(writer, b'echo existing')
        before = self.status(target)
        self.assertIsNotNone(before['grants']['writer']['owner'])
        note = Path(root) / 'unversioned'
        note.write_text('private note')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--scratch-promote', origin, target, operation, address['task']],
               cwd=self.root, env=env, timeout=30, check=True)
        project, = json.loads(self.cli('projects'))
        self.assertEqual(project['root'], root)
        self.assertEqual(json.loads(self.cli('address', target)), dict(address, project=project['id'], tabRevision='2'))
        self.assertEqual(json.loads(self.cli('search-folders', '--scratch'))['results'], [])
        now = self.status(target)
        self.assertEqual((before['pid'], before['grants']), (now['pid'], now['grants']))
        os.write(writer, b'-control\r')
        runtime.until(writer, b'existing-control')
        os.write(writer, b'\x1d')
        self.assertEqual(terminal.wait(timeout=4), 0)
        self.assertEqual(len(json.loads(self.cli('list'))), 2)
        self.assertEqual(note.read_text(), 'private note')
        self.assertEqual(list(note.parent.iterdir()), [note])
        self.assertIn('echo kept', self.cli('capture', origin))

    def test_scratch_search_suppresses_plain_twins_and_returns_without_a_private_query(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Group')
        source = self.scratch_source(self.root)
        _, op, path = source
        plain = self.cli('open', '--space', space, '--cwd', path, '--', '/bin/cat')
        target = self.scratch_task(space, source)
        address = json.loads(self.cli('address', target))
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        before = [self.status(p)['grants'] for p in (plain, target)]
        sp.run([self.bin / 'gentrix-qt-test', '--scratch-search', origin, target, op, address['task']],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual([self.status(p)['grants'] for p in (plain, target)], before)
        self.assertIn('echo kept', self.cli('capture', origin))
        self.assertEqual(list(Path(path).iterdir()), [])

    def test_folder_search_samples_real_paths_and_jumps_without_taking_input(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Group')
        start = self.root / 'Shared start'
        for folder in (start, self.root / 'Live shell', self.root / 'Live [Tool]'):
            folder.mkdir()
        launch = ('open', '--space', space, '--purpose', 'Builder', '--cwd', start, '--')
        duplicate = self.cli(*launch, '/bin/sh', '-i')
        # Leave the original shell waiting in a different folder from its foreground job.
        target = self.cli(*launch, '/bin/sh', '-i', '-c', '''cd "../Live shell" || exit 1
/bin/sh -c 'cd "../Live [Tool]" && printf ready && exec cat'
exit $?''')
        self.cli('wait-output', target, '3', '--screen', 'ready')
        ended = self.cli(*launch, '/bin/true')
        self.cli('wait', ended, '3')
        # Process exit alone doesn't end the tab. Review that exact parked tab.
        from layout import Layout
        address = json.loads(self.cli('address', ended))
        self.cli('park', address['tab'], address['tabRevision'], 'unlimited')
        held = next(tab for tab in Layout.tabs(self) if tab['id'] == address['tab'])
        fd, proc, _ = Layout.review(self, held, held['hold']['operation'])
        os.write(fd, f"end {held['id']}\n".encode())
        self.assertEqual(proc.wait(timeout=4), 0)
        def inventory():
            return {s['target']['pane']: s for s in json.loads(self.cli('list'))}
        before = inventory()
        status = before[target]
        self.assertNotEqual(status['pid'], status['foreground'])
        screen = self.cli('capture', target)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--folder-search', origin, target,
                str(status['pid']), str(status['foreground'])],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'kept-draft\n')
        after = inventory()
        self.assertEqual(before.keys(), after.keys())
        self.assertEqual(after[origin]['grants']['writer']['generation'], '1')
        for pane in (duplicate, target, ended):
            self.assertEqual(after[pane]['grants'], before[pane]['grants'])
        self.assertEqual(self.cli('capture', target), screen)

    def test_process_filters_do_not_use_titles_or_take_input(self):
        origin = self.cli('open', '--purpose', 'cat', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Group')
        os.mkfifo(self.root / 'release')
        self.addCleanup(os.close, os.open(self.root / 'release', os.O_RDWR | os.O_NONBLOCK))
        (self.root / 'tool work').mkdir()
        # Keep the original shell alive instead of letting it exec the final command.
        target = self.cli('open', '--space', space, '--purpose', 'Worker', '--',
                          '/bin/sh', '-i', '-c', '''head -c 120 < release & echo ready
/bin/sh -c 'cd "tool work" && exec cat'
exit $?''')
        self.cli('wait-output', target, '3', '--screen', 'ready')
        duplicate = self.cli('open', '--space', space, '--purpose', 'Worker', '--', '/bin/cat')
        self.cli('park', json.loads(self.cli('address', duplicate))['tab'], '1', 'unlimited')
        self.cli('space-new', 'Vacant')
        status = self.status(target)
        held = self.status(duplicate)
        end = time.monotonic() + 3
        while True:
            jobs = json.loads(self.cli('jobs', target))
            pids = {p['executable']: str(p['pid']) for p in jobs['processes']}
            if 'head' in pids and 'cat' in pids and jobs['status']['foreground'] == int(pids['cat']):
                self.assertNotEqual(jobs['status']['pid'], int(pids['cat']))
                break
            self.assertLess(time.monotonic(), end)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--processes', origin, target, duplicate,
                pids['cat'], pids['head'], str(len(jobs['processes']))],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'kept-draft\n')
        self.assertEqual(self.status(target)['grants'], status['grants'])
        self.assertEqual(self.status(duplicate)['grants'], held['grants'])
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_return_to_each_live_visit_restores_its_own_held_cells_not_a_later_selection(self):
        origin = self.cli('open', '--grid', '240x24', '--', '/usr/bin/python3', '-c', r'''
import os, time
rows = [f'row {i:03} 界 cell' for i in range(180)]
rows[24] = 'x' * 220
os.write(1, '\n'.join(rows).encode())
while not os.path.exists('advance'):
    time.sleep(.01)
os.write(1, b'\r\nnewer frame')
''')
        self.cli('wait-output', origin, '3', '--screen', 'row 179')
        other = self.cli('open', '--space', self.cli('space-new', 'Elsewhere'), '--', '/bin/cat')
        before = [self.status(p)['grants'] for p in (origin, other)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        for mode in ('held', 'released', 'switch', 'changed'):
            with self.subTest(mode=mode):
                sp.run([self.bin / 'gentrix-qt-test', '--visit-output', mode, origin, other],
                       cwd=self.root, env=dict(env, XDG_CONFIG_HOME=str(self.root / mode)), check=True, timeout=25)
                self.assertEqual([self.status(p)['grants'] for p in (origin, other)], before)

    def test_parked_return_highlights_only_verified_held_positions(self):
        for mode in ('mixed', 'screen', 'large', 'rectangle', 'rectangle-screen', 'rectangle-history',
                     'rectangle-limit', 'rectangle-lost', 'changed'):
            with self.subTest(mode=mode):
                pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, sys, time
rows = [f'before {i}' for i in range(174)]
rows.extend(['e\u0301xhistory', '界'+'q'*76+'界EdgeMatch', 'a界screen'])
rows.extend(f'visible {i}' for i in range(1, 23))
os.write(1, '\n'.join(rows).encode())
if sys.argv[1] in ('changed', 'rectangle-lost'):
    while not os.path.exists('advance'):
        time.sleep(.01)
    os.write(1, b'\r\nnew-cut')
''', mode)
                if mode in ('changed', 'rectangle-lost'):
                    self.cli('wait-output', pane, '3', '--screen', 'visible 22')
                else:
                    self.cli('wait', pane, '3')
                dest = self.cli('open', '--', '/bin/cat')
                origin = json.loads(self.cli('address', pane))['tab']
                before = [self.status(p)['grants'] for p in (pane, dest)]
                env = dict(self.env, QT_QPA_PLATFORM='offscreen')
                if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
                    env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
                sp.run([self.bin / 'gentrix-qt-test', '--held-return', mode, pane, dest, origin],
                       cwd=self.root, env=env, check=True, timeout=30)
                (self.root / 'advance').unlink(missing_ok=True)
                self.assertEqual([self.status(p)['grants'] for p in (pane, dest)], before)
                self.cli('park', json.loads(self.cli('address', dest))['tab'], '1', 'unlimited')

    def test_stalled_history_read_yields_to_the_next_visit_without_consuming_forward(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        before = self.status(origin)
        clients = [self.cli('open', '--space', self.cli('space-new', name), '--', '/bin/cat')
                   for name in ('Middle', 'Studio')]
        grants = [self.status(p)['grants'] for p in clients]
        owner = before['target']['instance']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--slow-history', origin, *clients, owner['boot'], owner['keeper']],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'history-ready')
        self.node.send_signal(signal.SIGSTOP)
        try:
            _, status = os.waitpid(self.node.pid, os.WUNTRACED)
            self.assertTrue(os.WIFSTOPPED(status))
            (self.root / 'history-paused').touch()
            runtime.until(ui.stdout.fileno(), b'search-ready')
        finally:
            self.node.send_signal(signal.SIGCONT)
        output, _ = ui.communicate(timeout=20)
        self.assertEqual(ui.returncode, 0, output.decode())
        self.assertEqual((self.root / 'proof').read_text(), f"{before['pid']} kept-draft\n")
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual(grants, [self.status(p)['grants'] for p in clients])
        self.assertEqual([self.cli('capture', p) for p in clients], ['', ''])

    def test_history_swipes_settle_once_without_stealing_scroll_or_terminal_input(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+left"="navigation.back"\n"alt+right"="navigation.forward"\n')
        origin = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'history-ready')
with open('typed', 'wb', buffering=0) as out:
    while True:
        text = os.read(0, 128)
        out.write(text)
        if b'!' in text:
            os.write(1, b'history-done')
''')
        self.cli('wait-output', origin, '3', '--screen', 'history-ready')
        others = [self.cli('open', '--space', self.cli('space-new', name), '--', '/bin/cat')
                  for name in ('Middle', 'Last')]
        before = [self.status(p)['grants'] for p in others]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--history-swipes', origin, *others],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual((self.root / 'typed').read_bytes(), b'first\0!')
        self.assertEqual(before, [self.status(p)['grants'] for p in others])
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_ambiguous_task_prefix_counts_retained_panes_and_requires_a_real_split_choice(self):
        from layout import Layout
        origin = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Group')
        # Guarantee two identical first digits in a tab outside the open space.
        workers = [self.cli('open', '--space', group, '--purpose', 'Twin', '--', '/bin/true')]
        for revision in range(1, 17):
            workers.append(self.cli('split', workers[0], 'right', str(revision), '--purpose', 'Twin', '--', '/bin/true'))
        buckets = {}
        for pane in workers:
            task = json.loads(self.cli('address', pane))['task']
            buckets.setdefault(task[0], []).append((task, pane))
        digit, twins = next((k, group) for k, group in buckets.items() if len(group) > 1)
        chosen, original = twins[0]
        self.cli('split', origin, 'right', '1', '--purpose', 'Twin', '--', '/bin/cat')
        for _, pane in twins[1:]:
            self.cli('wait', pane, '3')
            tab = json.loads(self.cli('tabs'))['layout']['tabs'][1]
            fd, proc, _ = Layout.review(self, tab, pane, command='close-pane')
            os.write(fd, f'close {pane}\n'.encode())
            proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, 0)
        before = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--prefix-search', origin, digit, chosen, original],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(self.cli('capture', origin), 'draft-safe')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_search_visit_restores_reading_place_without_selecting_a_replacement(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        for i in range(24):
            self.cli('space-new', f'Bench {i:02}')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--search-place', origin],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'held-draft\n')
        self.assertEqual(len(json.loads(self.cli('list'))), 2)
        incoming = json.loads(self.cli('address', 'label:Incoming'))['target']['pane']
        self.assertEqual(self.status(incoming)['grants']['writer']['generation'], '0')

    def test_search_project_union_limits_reads_and_reveals_only_one_outside_task(self):
        origin = self.cli('open', '--', '/bin/cat')
        # Outside the initial space, opening the window requests no writers.
        studio = self.cli('space-new', 'Studio')
        other = self.cli('space-new', 'Other')
        self.cli('space-new', 'Vacant')
        projects, peers = [], []
        for name in ('east', 'west', 'outside'):
            root = self.root / name / 'Twin'
            root.mkdir(parents=True)
            sp.run(['/usr/bin/git', 'init', '-q', '-b', 'topic/' + name], cwd=root, env=self.env, timeout=5, check=True)
            project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
            pane = self.cli('project-open', project, studio if name == 'east' else other)
            projects.append(project)
            peers.append(pane)
            self.cli('send', pane, data=b'union-needle')
            self.cli('wait-output', pane, '3', '--screen', 'union-needle')
        before = json.loads(self.cli('tabs'))['layout']
        grants = [self.status(p)['grants'] for p in peers]
        task = json.loads(self.cli('address', peers[-1]))['task']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--search-projects', origin, *projects, peers[-1], task],
               cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual(self.cli('capture', origin), 'scope-draft')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual([self.status(p)['grants'] for p in peers], grants)
        for p in peers:
            self.assertNotIn('wrong', self.cli('capture', p))

    def test_switch_scopes_keep_project_identity_without_following_a_duplicate_folder(self):
        def add(parent):
            root = self.root / parent / 'Same'
            root.mkdir(parents=True)
            return self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        first, second = add('east'), add('west')
        origin = self.cli('project-open', first, json.loads(self.cli('tabs'))['layout']['space'])
        studio = self.cli('space-new', 'Studio')
        dest = self.cli('project-open', first, studio)
        twin = self.cli('project-open', second, studio)
        unbound = self.cli('open', '--space', studio, '--purpose', 'Same', '--', '/bin/cat')
        tab = json.loads(self.cli('address', twin))['tab']
        before = {p: self.status(p) for p in (origin, dest, twin, unbound)}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--switch-scope', origin, dest, twin, unbound, first, second, tab],
               cwd=self.root, env=env, timeout=25, check=True)
        after = {s['target']['pane']: s for s in json.loads(self.cli('list'))}
        self.assertEqual({p: s['pid'] for p, s in before.items()}, {p: s['pid'] for p, s in after.items()})
        self.assertIn('echo scope-draft', self.cli('capture', origin))
        self.assertEqual(after[origin]['grants']['writer']['generation'], '1')
        for pane in (dest, twin, unbound):
            self.assertEqual(after[pane]['grants'], before[pane]['grants'])

    def test_refresh_preserves_search_choice_but_never_selects_a_moved_split_or_its_successor(self):
        from layout import transfer_args
        origin = self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Group')
        left = self.cli('open', '--space', space, '--purpose', 'Twin', '--', '/bin/cat')
        moving = self.cli('split', left, 'right', '1', '--purpose', 'Twin', '--', '/bin/cat')
        target = self.cli('open', '--space', space, '--purpose', 'Twin', '--', '/bin/cat')
        _, src, dst = json.loads(self.cli('tabs'))['layout']['tabs']
        change = json.loads(self.cli('move-pane-review', src['id'], '2', moving, 'beside', dst['id'], '1', target, 'left'))
        before = {p: self.status(p)['grants'] for p in (left, moving, target)}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--refresh-search', origin, moving, *transfer_args(change['request'])],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(json.loads(self.cli('address', moving))['tab'], dst['id'])
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual({p: self.status(p)['grants'] for p in before}, before)
        self.assertTrue(all(not self.cli('capture', p) for p in before))

    def test_all_tabs_groups_matching_panes_and_rechecks_the_reviewed_split(self):
        from layout import Layout
        origin = self.cli('open', '--purpose', 'Desk', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Other')
        self.cli('space-new', 'Vacant')
        left = self.cli('open', '--space', space, '--purpose', 'Twin', '--', '/bin/cat')
        right = self.cli('split', left, 'right', '1', '--purpose', 'Twin', '--', '/bin/cat')
        tab = json.loads(self.cli('address', right))['tab']
        parked = self.cli('open', '--space', space, '--purpose', 'Twin parked', '--', '/bin/cat')
        self.cli('park', json.loads(self.cli('address', parked))['tab'], '1', 'unlimited')
        done = self.cli('open', '--space', space, '--purpose', 'Twin ended', '--', '/bin/true')
        self.cli('wait', done, '3')
        ended = json.loads(self.cli('address', done))['tab']
        self.cli('park', ended, '1', 'unlimited')
        reviewed = next(t for t in json.loads(self.cli('tabs'))['layout']['tabs'] if t['id'] == ended)
        fd, proc, _ = Layout.review(self, reviewed, reviewed['hold']['operation'])
        os.write(fd, f'end {ended}\n'.encode())
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0)
        grants = {p: self.status(p)['grants'] for p in (left, right, parked)}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--all-tabs', origin, left, right, tab],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'before-after\n')
        self.assertEqual({p: self.status(p)['grants'] for p in grants}, grants)
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual(len(json.loads(self.cli('tabs'))['layout']['tabs']), 4)

    def test_task_cycle_skips_holds_and_ended_tabs_and_never_follows_a_replaced_choice(self):
        from layout import Layout
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+j"="task.next"\n"leader k"="task.previous"\n'
                           '"alt+1"="task.1"\n"leader 3"="task.3"\n"alt+9"="task.9"\n"alt+u"="tab.recent"\n'
                           '"ctrl+tab"="task.hold"\n')
        origin = self.cli('open', '--purpose', 'Twin', '--', '/bin/cat')
        space = self.cli('space-new', 'Other')
        parked = self.cli('open', '--space', space, '--purpose', 'Twin', '--', '/bin/cat')
        self.cli('park', json.loads(self.cli('address', parked))['tab'], '1', 'unlimited')
        done = self.cli('open', '--space', space, '--purpose', 'Twin', '--', '/bin/true')
        self.cli('wait', done, '3')
        ended = json.loads(self.cli('address', done))['tab']
        self.cli('park', ended, '1', 'unlimited')
        reviewed = next(t for t in json.loads(self.cli('tabs'))['layout']['tabs'] if t['id'] == ended)
        fd, proc, _ = Layout.review(self, reviewed, reviewed['hold']['operation'])
        os.write(fd, f'end {ended}\n'.encode())
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0)
        left = self.cli('open', '--space', space, '--purpose', 'Twin', '--', '/bin/cat')
        right = self.cli('split', left, 'right', '1', '--purpose', 'Twin', '--', '/bin/cat')
        tail = self.cli('open', '--space', space, '--purpose', 'Twin', '--', '/bin/cat')
        tab = json.loads(self.cli('address', right))['tab']
        grants = {p: self.status(p)['grants'] for p in (left, right, tail, parked)}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--cycle-tasks', origin, left, right, tail, tab],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual(self.cli('capture', origin), 'draft-kept-safe')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual({p: self.status(p)['grants'] for p in grants}, grants)
        self.assertTrue(all(not self.cli('capture', p) for p in grants))
        self.assertEqual(len(json.loads(self.cli('tabs'))['layout']['tabs']), 5)

    def test_numbered_task_rechecks_the_original_ninth_destination_before_moving(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+9"="task.9"\n')
        origin = self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Other')
        others = [self.cli('open', '--space', space, '--purpose', 'Twin', '--', '/bin/cat') for _ in range(9)]
        first = json.loads(self.cli('address', others[0]))['tab']
        grants = {p: self.status(p)['grants'] for p in others}
        sp.run([self.bin / 'gentrix-qt-test', '--numbered-task', origin, others[7], others[8], first],
               cwd=self.root, env=dict(self.env, QT_QPA_PLATFORM='offscreen'), timeout=30, check=True)
        self.assertEqual(self.cli('capture', origin), 'draft-safe')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual({p: self.status(p)['grants'] for p in others}, grants)

    def test_search_and_return_to_existing_split(self):
        origin = self.cli('open', '--purpose', 'Original', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Other')
        left = self.cli('open', '--space', space, '--purpose', 'Same', '--', '/bin/cat')
        right = self.cli('split', left, 'right', '1', '--purpose', 'Same', '--', '/bin/cat')
        empty = self.cli('space-new', 'Same bench')
        task = json.loads(self.cli('address', right))['task']
        self.cli('send', right, data=b'retained-on-right\n')
        before = [self.status(p) for p in (origin, left, right)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--search', origin, left, right, task],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'ticket').read_text(), f"{before[0]['pid']} original-draft\n")
        self.assertEqual(len(json.loads(self.cli('list'))), 4)
        new = json.loads(self.cli('address', 'label:Incoming'))
        self.assertEqual(new['space'], empty)
        self.assertEqual(self.status(new['target']['pane'])['grants']['writer']['generation'], '0')
        for pane, original in zip((left, right), before[1:]):
            self.assertEqual(self.status(pane)['grants'], original['grants'])
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def explore_originals(self, move):
        home = json.loads(self.cli('tabs'))['layout']['space']
        studio = self.cli('space-new', 'Studio')
        third = self.cli('space-new', 'Receiving')
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        listener.setblocking(False)
        local = self.root / 'reference.ppm'
        local.write_bytes(b'P6\n1 1\n255\n\xff\x00\x00')
        def add(label):
            folder = self.root / ('Tree ' + label) / 'work'
            folder.mkdir(parents=True)
            env = dict(self.env, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null')
            sp.run(['/usr/bin/git', 'init', '-q', '-b', 'review/' + label], cwd=folder, env=env, timeout=5, check=True)
            old = folder / ('previous-' + label)
            old.write_text('exact rename ' + label + '\n')
            def git(*args):
                sp.run(['/usr/bin/git', '-c', 'user.name=Test', '-c', 'user.email=desk@example.invalid', *args],
                       cwd=folder, env=env, timeout=5, check=True)
            (folder / 'zz-cross').write_text('crossing categories')
            (folder / 'replaced').write_text('file before folder')
            git('add', '--', old.name, 'zz-cross', 'replaced')
            git('commit', '-qm', 'baseline')
            git('mv', '--', old.name, 'zz-current-' + label)
            if label == 'A':
                (folder / 'replaced').unlink()
                for part in ['one/deep', 'two']:
                    inside = folder / 'replaced' / part
                    inside.mkdir(parents=True)
                    (inside / 'child.py').write_text(part)
            (folder / 'tests').mkdir()
            git('mv', '--', 'zz-cross', 'tests/kept.py')
            (folder / 'tests/staged.ts').write_text('ordinary test')
            git('add', '--', 'tests/staged.ts')
            for name in ['tests/measure.generated.ts', 'measure_test.go', 'measure.min.js']:
                (folder / name).touch()
            (folder / 'contest.ts').write_bytes(bytes(range(256)) * 256)
            file = folder / ('selected-' + label)
            file.write_text('index ' + label + '\n')
            git('add', '--', file.name)
            file.write_text('working bytes ' + label + '\n')
            sub = folder / 'notes'
            sub.mkdir()
            (sub / 'first.txt').write_text(
                '# Review notes\n\n**read on request ' + label + '** and *keep the draft*.\n\n'
                '- [destination](https://example.invalid/private-target "hidden tooltip")\n'
                '- Local ![sample](' + local.as_uri() + ')\n'
                f'- Remote ![sample](http://127.0.0.1:{listener.getsockname()[1]}/remote.png)\n\n'
                '<img src="' + local.as_uri() + '">\n\n'
                'Directions: \u202e and &#x202e;\n\n```sh\necho "$project"\n```\n\n'
                + 'Paragraph with `inline code`.\n\n' * 55)
            sibling = folder / 'other'
            sibling.mkdir()
            (sibling / 'beside.txt').write_text(
                '{"z":900719925474099312345, "a": 1.23000e+99999,\r\n'
                '"z": [true,false,null,{},[],-0], "escaped":"\\u202E \\" \\/",'
                '"label":"sibling ' + label + ' \u202e <img src=reference.ppm>"}')
            nested = sub / '.more'
            nested.mkdir()
            for n in range(129):
                (nested / f'entry-{n:03}').touch()
            (nested / 'target.txt').write_text('chosen hidden version')
            for n in range(38):
                (folder / f'zz-{n:02}-long-meaningful-path-with-a-shared-prefix-and-distinct-working-bytes.txt').touch()
            stages = []
            for i, name in enumerate([file.name, 'notes/first.txt', 'zz-current-' + label], 1):
                oid = sp.check_output(['/usr/bin/git', 'hash-object', '-w', '--', name], cwd=folder, env=env, timeout=5).strip()
                stages.append(b'100644 ' + oid + f' {i}\tzy-conflict\n'.encode())
                stages.append(b'100644 ' + oid + f' {i}\ttests/review-conflict.ts\n'.encode())
            sp.run(['/usr/bin/git', 'update-index', '--index-info'], cwd=folder, env=env, timeout=5, check=True,
                   input=b''.join(stages))
            (folder / '.git/info').mkdir(exist_ok=True)
            (folder / '.git/info/exclude').write_text('notes/.more/entry-*\n.copy-*\n')
            for tail in [b'bad\x81', b'line\nbreak', b'literal\\path & note', 'direction\u202e'.encode()]:
                with open(os.fsencode(folder) + b'/.copy-' + tail, 'wb'):
                    pass
            (folder / '.hidden').touch()
            (folder / 'link').symlink_to(sub)
            return self.cli('project-add', folder, json.loads(self.cli('project-review', folder))['review'])
        a, b = add('A'), add('B')
        one = self.cli('project-open', a, home)
        two = self.cli('project-open', b, studio)
        split = self.cli('split', two, 'right', '1', '--purpose', 'Linux checks', '--', '/bin/cat')
        held = self.cli('project-open', b, studio)
        self.cli('park', json.loads(self.cli('address', held))['tab'], '1', 'unlimited')
        self.cli('open', '--space', third, '--purpose', 'Linux checks', '--', '/bin/cat')
        before = {s['target']['pane']: s['pid'] for s in json.loads(self.cli('list'))}
        tab = json.loads(self.cli('address', two))['tab']
        review = json.loads(self.cli('move-review', tab, '2', third))
        args = ['move', 'move', tab, '2', studio, third, review['layout']] if move else ['visit']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--originals', one, split, a, b, *args],
               env=env, cwd=self.root, timeout=30, check=True)
        with self.assertRaises(BlockingIOError):
            listener.accept()
        self.assertEqual({s['target']['pane']: s['pid'] for s in json.loads(self.cli('list'))}, before)
        self.assertEqual(self.status(one)['grants']['writer']['generation'], '1')
        for pane in [two, split, held]:
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')
            self.assertEqual(self.status(pane)['grants']['size']['generation'], '0')
        self.assertEqual(json.loads(self.cli('address', split))['space'], third if move else studio)
        self.assertIn('echo source-draft', self.cli('capture', one))

    def test_files_open_with_is_explicit_project_local_and_leaves_kept_views_alone(self):
        space = json.loads(self.cli('tabs'))['layout']['space']
        panes = []
        for name in ('north', 'south'):
            root = self.root / name
            root.mkdir()
            (root / 'list.data').write_text(f'1,{name}\n2,second')
            (root / 'other.DATA').write_text('a,b\nc,d')
            (root / '.other.private').write_text('hidden')
            (root / 'large.data').write_bytes(bytes((8 << 20) + 1))
            (root / 'README').write_text('# Read only\n')
            (root / 'broken.json').write_text('{]')
            (root / 'blob.bin').write_bytes(b'\x00\xff\x1b')
            (root / 'link.data').symlink_to('list.data')
            project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
            panes.append(self.cli('project-open', project, space))
        before = {s['target']['pane']: s['pid'] for s in json.loads(self.cli('list'))}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--file-open-with', *panes], cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual({s['target']['pane']: s['pid'] for s in json.loads(self.cli('list'))}, before)
        self.assertEqual((self.root / 'north/list.data').read_text(), '1,north\n2,second')
        self.assertIn('echo stay-local', self.cli('capture', panes[0]))

    def test_private_archive_navigates_by_ordinal_without_extracting_or_following_links(self):
        import gzip
        import stat
        import zipfile
        from projects import _tar_bytes, _zip_bytes
        root = self.root / 'archives'
        root.mkdir()
        leaf = _zip_bytes(('cells.txt', '東京\n\x1b[31m<b>raw</b>\u202e'.encode()), ('bytes.bin', b'\x00\xff\x1b'))
        nested = gzip.compress(_tar_bytes(('data/deep.zip', leaf), ('empty.txt', b'')), mtime=0)
        link = zipfile.ZipInfo('alias')
        link.external_attr = stat.S_IFLNK << 16
        bundle = _zip_bytes(('../outside', b'private escape'), (link, b'../outside'), ('too-big', bytes(65537)),
                            ('report.tar.gz', nested), ('after.txt', b'after'), compression=zipfile.ZIP_DEFLATED)
        (root / 'report.zip').write_bytes(bundle)
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        pane = self.cli('project-open', project, json.loads(self.cli('tabs'))['layout']['space'])
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--file-archive', pane], cwd=self.root, env=env, timeout=25, check=True)
        after, = json.loads(self.cli('list'))
        self.assertEqual((after['target'], after['pid']), (before['target'], before['pid']))
        self.assertEqual(after['grants']['writer']['generation'], '1')
        self.assertEqual(list(root.iterdir()), [root / 'report.zip'])
        self.assertFalse((self.root / 'outside').exists())
        self.assertEqual((root / 'report.zip').read_bytes(), b'replaced')

    def test_private_jpeg_orients_pixels_only_on_request_and_keeps_the_original_snapshot(self):
        from jpeg_fixture import photo
        root = self.root / 'photos'
        root.mkdir()
        # Two legal, ignored application markers put this over the plain-read limit.
        encoded = photo()
        original = encoded[:2] + (b'\xff\xef\x80\x02' + bytes(32768)) * 2 + encoded[2:]
        (root / 'portrait.jpg').write_bytes(original)
        (root / 'broken.jpg').write_bytes(encoded[:-2])
        (root / 'replaced.jpg').write_bytes(encoded)
        (root / 'large.jpg').write_bytes(bytes(8 * 1024 * 1024 + 1))
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        pane = self.cli('project-open', project, json.loads(self.cli('tabs'))['layout']['space'])
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--file-photo', pane], cwd=self.root, env=env, timeout=25, check=True)
        after, = json.loads(self.cli('list'))
        self.assertEqual((after['target'], after['pid']), (before['target'], before['pid']))
        self.assertEqual(after['grants']['writer']['generation'], '1')
        self.assertEqual((root / 'portrait.jpg').read_bytes(), original)
        self.assertEqual((root / 'broken.jpg').read_bytes(), encoded[:-2])
        self.assertEqual({p.name for p in root.iterdir()}, {'portrait.jpg', 'replaced.jpg', 'broken.jpg', 'large.jpg'})

    def test_table_snapshot_keeps_the_selected_source_cell_through_held_paging_and_replacement(self):
        root = self.root / 'records'
        root.mkdir()
        # Same source rows as the desktop typed-selection comparison.
        with (root / 'routes.csv').open('w', newline='') as out:
            csv.writer(out).writerows((i, f'Summit, {i}', 1000 + i % 2500,
                                       'Reviewed' if i % 5 else 'Pending') for i in range(1, 150001))
        (root / 'quotes.tsv').write_bytes('\ufeff"two\tfields"\t"東京\n""山"""\t\r\n=1+1\t\x1b\u202e\tend'.encode())
        (root / 'invalid.csv').write_text('A,B\n1,"private-broken')
        (root / 'binary.csv').write_bytes(b'private\x00' * 9000)
        (root / 'expired.csv').write_bytes(b'old,version\n' * 6000)
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        pane = self.cli('project-open', project, json.loads(self.cli('tabs'))['layout']['space'])
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--file-table', pane], cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(self.status(pane)['pid'], before['pid'])
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual((self.root / 'table-proof').read_text(), 'kept-draft\n')
        self.assertEqual((root / 'routes.csv').read_text(), 'changed,source\n')
        self.assertEqual((root / 'invalid.csv').read_text(), 'A,B\n1,"private-broken')

    def test_project_originals_filter_and_return_to_draft(self):
        self.explore_originals(False)

    def test_project_originals_refuse_a_new_placement(self):
        self.explore_originals(True)

    def test_adopt_only_launches_the_selected_project_on_request(self):
        self.project_adoption()

    def project_adoption(self, *options):
        active = self.cli('open', '--', '/bin/cat')
        first, second = (self.root / f'Tree {label}/work' for label in 'AB')
        for path in first, second:
            path.mkdir(parents=True)
            setup = path / 'setup.sh'
            setup.write_text('#!/bin/sh\ntouch setup-ran\n')
            setup.chmod(0o700)
        (self.root / 'alias').symlink_to(first)
        sp.run(['/usr/bin/git', 'init', '-q', '-b', 'review/local'], cwd=first,
               env=dict(self.env, GIT_CONFIG_NOSYSTEM='1'), timeout=5, check=True)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--projects', *options, active],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((first / 'here').read_text().strip(), str(first))
        self.assertEqual(json.loads(self.cli('reminders')), {'reminders': []})
        self.assertFalse((second / 'here').exists())
        self.assertFalse(list(self.root.rglob('setup-ran')))
        self.assertIn('private draft', self.cli('capture', active))
        target, = (s['target'] for s in json.loads(self.cli('list')) if s['target']['pane'] != active)
        adopted, = (p for p in json.loads(self.cli('projects')) if p['root'] == str(first))
        self.assertEqual(json.loads(self.cli('address', target['pane']))['project'], adopted['id'])
        return target, first

    def test_tab_picker_never_launches_on_cancel_stale_scope_or_a_replaced_dialog(self):
        pane = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--tab-picker', pane], cwd=self.root,
               env=env, check=True, timeout=25)
        after, = json.loads(self.cli('list'))
        self.assertEqual((after['target'], after['pid']), (before['target'], before['pid']))
        self.assertEqual(after['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', pane), 'draft-intact')
        self.assertEqual(json.loads(self.cli('reminders')), {'reminders': []})
        self.assertEqual([s['name'] for s in json.loads(self.cli('spaces'))['spaces']], ['Home', 'While choosing'])

    def new_shell_folder(self, mode, *, split=False):
        path = self.root / 'here with spaces'
        path.mkdir()
        command = ['--', '/bin/sh', '-i']
        if mode == 'override':
            old = self.root / 'old preference'
            old.mkdir()
            change = json.loads(self.cli('starting-folder', 'review', 'none', 'fixed', old))
            self.cli('starting-folder', 'save', 'none', 'fixed', old, '--review', change['review'])
            old.rmdir()
        if mode == 'foreground':
            command += ['-c', '''/bin/sh -c 'cd "here with spaces"; echo tool-ready; exec /bin/cat'; exit''']
        pane = self.cli('open', '--cwd', path if mode == 'inherit' else self.root, *command)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        action = '--split-folder' if split else '--new-folder'
        sp.run([self.bin / 'gentrix-qt-test', action, pane, path, mode], cwd=self.root,
               env=env, check=True, timeout=30)
        if mode == 'scratch':
            path, = path.iterdir()
            operation, = json.loads(self.cli('scratch', 'receipts'))['receipts']
            self.assertEqual(operation['state'], 'published')
            self.assertTrue(path.name.endswith(operation['operation']))
            self.assertEqual(json.loads(self.cli('starting-folder'))['mode'], 'pane')
        self.assertEqual((path / 'new-tab').read_text(), str(path) + '\n')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(len(json.loads(self.cli('list'))), 2)
        self.assertEqual(json.loads(self.cli('projects')), [])
        self.assertIn('echo original-draft', self.cli('capture', pane))
        if split:
            tab, = json.loads(self.cli('tabs'))['layout']['tabs']
            branch, = tab['splits']
            self.assertEqual((branch['anchor'], branch['side']), (pane, 'right'))

    def test_scratch_cancel_lost_reply_and_separate_shell_review_keep_the_original_draft(self):
        self.new_shell_folder('scratch')

    def test_new_tab_from_private_fixed_folder_without_export_or_adoption(self):
        self.new_shell_folder('fixed')
        setting = json.loads(self.cli('starting-folder'))
        self.assertEqual((setting['mode'], setting['cwd']), ('fixed', str(self.root / 'here with spaces')))
        self.assertFalse((self.root / '.config/gentrix/gentrix.toml').exists())

    def test_split_from_private_fixed_folder_preserves_the_anchor(self):
        self.new_shell_folder('fixed', split=True)

    def test_missing_fixed_folder_requires_an_explicit_override(self):
        self.new_shell_folder('override')

    def test_new_tab_in_foreground_tool_folder_keeps_original_input(self):
        self.new_shell_folder('foreground')

    def test_split_in_foreground_tool_folder_keeps_original_input(self):
        self.new_shell_folder('foreground', split=True)

    def test_new_tab_here_preserves_the_original_draft(self):
        self.new_shell_folder('inherit')

    def test_new_tab_in_chosen_folder_rechecks_the_review(self):
        self.new_shell_folder('choose')

    def test_split_here_preserves_the_anchor_draft(self):
        self.new_shell_folder('inherit', split=True)

    def test_split_in_chosen_folder_rechecks_the_review(self):
        self.new_shell_folder('choose', split=True)

    def test_folder_drop_uses_the_active_space_and_never_treats_a_match_as_a_launch_or_save(self):
        root = self.root / 'work 100% #1'
        root.mkdir()
        alias = self.root / 'link & review'
        alias.symlink_to(root)
        origin = self.cli('open', '--', '/bin/cat')
        parked = self.cli('open', '--cwd', root, '--', '/bin/cat')
        self.cli('park', json.loads(self.cli('tabs'))['layout']['tabs'][-1]['id'], '1')
        away = self.cli('space-new', 'Other space')
        live = self.cli('open', '--space', away, '--cwd', root, '--', '/bin/cat')
        before = json.loads(self.cli('tabs'))['layout']
        owner = before['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        choices = json.loads(self.cli('project-review', alias, '--matches', away, *guard))
        self.assertEqual(choices['projectReview'], json.loads(self.cli('project-review', alias)))
        self.assertEqual(choices['space'], away)
        self.assertEqual(choices['spaceName'], 'Other space')
        self.assertEqual(choices['layout'], before['revision'])
        self.assertEqual({t['pane'] for t in choices['directory']['matches']}, {live, parked})
        self.assertNotIn(origin, json.dumps(choices))
        self.assertEqual(choices['directory']['cwd'], str(root))
        self.assertEqual(choices['directory']['source'], str(alias))
        self.cli('project-review', root, '--matches', 'f' * 32, *guard, failure='Stale')
        self.cli('allocate', owner['boot'], owner['keeper'], before['space'], before['revision'], '--cwd', alias,
                 '--review', choices['directory']['review'], failure='Starting folder, program or desk changed')
        self.assertEqual(json.loads(self.cli('projects')), [])
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--drop-folder', origin, alias, root, live], env=env, cwd=self.root,
               timeout=35, check=True)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.cli('capture', live), '')
        self.assertEqual(self.status(live)['grants']['writer']['generation'], '0')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        project, = json.loads(self.cli('projects'))
        self.assertEqual(project['root'], str(root))
        tabs = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(tabs[:-1], before['tabs'])
        self.assertEqual(tabs[-1]['space'], away)
        self.assertFalse(tabs[-1].get('project'))
        self.assertEqual((root / 'launched').read_text().strip(), str(root))
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def test_starting_folder_warm_matches_are_views_not_writer_requests(self):
        folder = self.root / 'folder with spaces\u200fProgram: "demo"\u061c\\n'
        folder.mkdir()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        for tail in (['--read-only'], ['--cwd', '.'], ['0' * 32]):
            result = sp.run([self.bin / 'gentrix-qt', '--cwd', '.', *tail], env=env,
                            cwd=self.root, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(self.cli('list')), [])
        def run(mode, target=''):
            sp.run([self.bin / 'gentrix-qt-test', '--starting-folder', folder, mode, target],
                   env=env, cwd=self.root, timeout=25, check=True)
        run('initial')
        self.assertEqual((folder / 'initial').read_text().strip(), str(folder))
        self.cli('open', '--cwd', folder, '--', '/bin/cat')
        self.cli('park', json.loads(self.cli('tabs'))['layout']['tabs'][-1]['id'], '1')
        away = self.cli('space-new', 'Shared names')
        other = self.cli('open', '--space', away, '--', '/bin/cat')
        chosen = self.cli('split', other, 'below', '1', '--cwd', folder, '--', '/bin/cat')
        baseline = {s['target']['pane']: s['grants'] for s in json.loads(self.cli('list'))}
        for mode in ('cancel', 'view', 'launch'):
            run(mode, chosen)
            current = {s['target']['pane']: s['grants'] for s in json.loads(self.cli('list'))}
            self.assertEqual(len(current), len(baseline) + (mode == 'launch'))
            self.assertEqual({p: current[p] for p in baseline}, baseline)
        self.assertEqual(self.cli('capture', chosen), '')
        self.assertEqual((folder / 'second').read_text().strip(), str(folder))
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def run_launcher(self, *args):
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--space-launcher', *args], cwd=self.root,
               env=env, timeout=30, check=True)
        self.assertEqual(json.loads(self.cli('reminders')), {'reminders': []})

    def test_launcher_reports_missing_program_then_waits_for_explicit_shell_after_repair(self):
        self.env['SHELL'] = str(self.root / 'missing host shell')
        self.run_launcher('repair-program')
        shell, = json.loads(self.cli('list'))
        self.assertEqual(shell['grants']['writer']['generation'], '1')
        self.assertEqual((self.root / 'here').read_text().strip(), str(self.root))

    def test_launcher_repairs_cold_bay_without_implicit_retry(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nenvironment="Bay"\n')
        self.run_launcher()
        shell, = json.loads(self.cli('list'))
        self.assertEqual(shell['grants']['writer']['generation'], '1')
        self.assertEqual((self.root / 'here').read_text().strip(), str(self.root))

    def test_first_scratch_uses_its_receipt_in_the_selected_space_not_the_fixed_preference(self):
        self.first_scratch('scratch-open')

    def test_first_scratch_refuses_a_replaced_folder_and_cancel_keeps_the_original(self):
        self.first_scratch('scratch-cancel')

    def test_first_scratch_rejects_a_new_layout_after_folder_creation(self):
        self.first_scratch('scratch-stale')

    def first_scratch(self, mode):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        original = self.status(origin)
        space = self.cli('space-new', 'Fresh')
        fixed = self.root / 'fixed'
        fixed.mkdir()
        change = json.loads(self.cli('starting-folder', 'review', 'none', 'fixed', fixed))
        self.cli('starting-folder', 'save', 'none', 'fixed', fixed, '--review', change['review'])
        self.run_launcher(space, mode)
        receipt, = json.loads(self.cli('scratch', 'receipts'))['receipts']
        path, = self.root.glob('Scratch-*')
        self.assertEqual(receipt['state'], 'published')
        self.assertTrue(path.name.endswith(receipt['operation']))
        self.assertEqual(json.loads(self.cli('starting-folder'))['cwd'], str(fixed))
        self.assertEqual(list(fixed.iterdir()), [])
        self.assertEqual(json.loads(self.cli('projects')), [])
        jobs = json.loads(self.cli('list'))
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        if mode != 'scratch-open':
            self.assertEqual([job['target'] for job in jobs], [original['target']])
            self.assertEqual(list(path.iterdir()), [])
            return
        shell, = [job for job in jobs if job['target'] != original['target']]
        self.assertEqual((self.root / 'kept').read_text(), f"{original['pid']} beforeafter\n")
        self.assertEqual((path / 'here').read_text().strip(), str(path))
        address = json.loads(self.cli('address', shell['target']['pane']))
        self.assertEqual(address['space'], space)
        sample = json.loads(self.cli('jobs', 'task:' + address['task'], '--scratch', '--target', json.dumps(shell['target'])))
        self.assertEqual(sample['folder']['operation'], receipt['operation'])
        self.assertEqual(sample['folder']['starting'], str(path))

    def test_launcher_opens_reviewed_folder_in_empty_space_not_home(self):
        pane = self.cli('open', '--', '/bin/sh', '-i')
        original = self.status(pane)
        space = self.cli('space-new', 'Fresh')
        folder = self.root / 'another folder'
        folder.mkdir()
        self.run_launcher(space, folder)
        home, fresh = json.loads(self.cli('spaces'))['spaces']
        self.assertEqual(home['tabs'], [json.loads(self.cli('address', pane))['tab']])
        shell, = [s for s in json.loads(self.cli('list')) if s['target']['pane'] != pane]
        self.assertEqual(fresh['tabs'], [json.loads(self.cli('address', shell['target']['pane']))['tab']])
        self.assertEqual((folder / 'here').read_text().strip(), str(folder))
        self.assertFalse((self.root / 'here').exists())
        self.assertEqual((self.root / 'kept').read_text(), f"{original['pid']} beforeafter\n")
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_full_space_and_recorded_exhaustion_keep_the_name_and_operation_without_retry(self):
        from events import Events
        pane = self.cli('open', '--', '/bin/sh', '-i')
        owner = self.status(pane)['target']['instance']
        rpc = Events.connect(self, ['host.capacity', 'space.create'])
        pool = rpc(keeper_capacity={})['keeper_capacity']['spaces']
        for i in range(pool['limit'] - pool['used']):
            request = dict(instance=owner, operation=f'{i+1:032x}', name=f'Other {i}')
            self.assertIn('created_space', rpc(create_space=request))
        denied = sp.run([self.bin / 'gentrix', 'space-new', '--operation', runtime.OP, 'Over limit'],
                        env=self.env, cwd=self.root, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(denied.returncode, 0)
        self.assertEqual(denied.stdout, '')
        for command in ('health --limits', 'journal'):
            self.assertIn(f"gentrix {command} --instance {owner['boot']} {owner['keeper']}", denied.stderr)
        self.assertTrue(denied.stderr.endswith('gentrix: Exhausted\n'))
        self.full_pool(pane, 'space')

    def test_full_temporary_shell_pool_keeps_existing_rows_and_does_not_rearm(self):
        pane = self.cli('open', '--', '/bin/sh', '-i')
        owner = self.status(pane)['target']['instance']
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('saved', failure='StorageBlocked')
        start = ('temporary-open', owner['boot'], owner['keeper'], 'access')
        for i in range(json.loads(self.cli('temporary'))['limit']):
            self.cli(*start, f'{i + 1:032x}', f'Local repair {i}')
        denied = sp.run([self.bin / 'gentrix', *start, runtime.OP, 'Over limit'],
                        env=self.env, cwd=self.root, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(denied.returncode, 0)
        self.assertEqual(json.loads(denied.stdout), {'refused': 'exhausted'})
        self.assertIn(f"gentrix health --limits --instance {owner['boot']} {owner['keeper']}", denied.stderr)
        self.assertNotIn('gentrix journal', denied.stderr)
        self.full_pool(pane, 'temporary')

    def full_pool(self, pane, kind):
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        original = json.loads(self.cli('health', '--limits'))
        sp.run([self.bin / 'gentrix-qt-test', '--full-pool', kind, pane, runtime.OP],
               env=env, cwd=self.root, timeout=25, check=True)
        if kind == 'space':
            original['operations']['used'] += 1  # only the explicit Create space
        self.assertEqual(json.loads(self.cli('health', '--limits')), original)
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual((self.root / 'capacity-proof').read_text(), 'original-retained\n')

    def test_one_off_space_presets_show_recent_without_reapplying_or_changing_profile(self):
        origin = self.cli('open', '--', '/bin/cat')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        source = 'schema=1\n[workspace]\nauto_start=false\nenvironment="Host"\n'
        profile.write_text(source)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--space-presets', origin],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual(profile.read_text(), source)
        spaces = json.loads(self.cli('spaces'))['spaces']
        self.assertEqual([(s['name'], len(s['tabs'])) for s in spaces], [('Home', 1), ('Quiet', 0), ('Manual', 1)])
        shell, = [s for s in json.loads(self.cli('list')) if s['target']['pane'] != origin]
        self.assertEqual(shell['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        entry, = json.loads(self.cli('space-drafts'))['entries']
        self.assertEqual((entry['state'], entry['space']), ('created', spaces[1]['id']))

    def test_background_spaces_retain_edits_and_never_navigate_or_acquire_input(self):
        origin = self.cli('open', '--', '/bin/cat')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--background-spaces', origin],
               cwd=self.root, env=env, timeout=35, check=True)
        spaces = json.loads(self.cli('spaces'))['spaces']
        self.assertEqual([(s['name'], len(s['tabs'])) for s in spaces],
                         [('Home', 1), ('A', 1), ('B', 1), ('Still editing', 0)])
        entries = json.loads(self.cli('space-drafts'))['entries']
        self.assertEqual([(e['name'], e['state']) for e in entries],
                         [('Still editing', 'created'), ('Still editing', 'startup_changed'),
                          ('B', 'refused'), ('B', 'started'), ('A', 'started')])
        self.assertCountEqual([r['operation'] for r in json.loads(self.cli('reminders'))['reminders']],
                              [e['startupOperation'] for e in entries if e['state'] == 'started'])
        for child in json.loads(self.cli('list')):
            generation = '1' if child['target']['pane'] == origin else '0'
            self.assertEqual(child['grants']['writer']['generation'], generation)

    def test_new_space_starts_only_the_reviewed_host_shell(self):
        origin = self.cli('open', '--', '/bin/cat')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--startup', origin],
               cwd=self.root, env=env, timeout=25, check=True)
        spaces = json.loads(self.cli('spaces'))['spaces']
        self.assertEqual([s['name'] for s in spaces], ['Home', 'Build', 'Isolated'])
        self.assertEqual(spaces[2]['tabs'], [])
        tab, = spaces[1]['tabs']
        shell, = [s for s in json.loads(self.cli('list')) if s['target']['pane'] != origin]
        self.assertEqual(json.loads(self.cli('address', shell['target']['pane']))['tab'], tab)
        self.assertEqual(shell['grants']['writer']['generation'], '1')
        self.assertEqual((self.root / 'new-space').read_text(), f"{shell['pid']} preserved\n")
        self.assertEqual(json.loads(self.cli('reminders')), {'reminders': []})

    def test_drag_reviews_inactive_tab_and_exact_space(self):
        pane = self.cli('open', '--', '/bin/cat')
        other = self.cli('open', '--', '/bin/cat')
        self.cli('space-new', 'Notes')
        destination = self.cli('space-new', 'Studio')
        tabs = json.loads(self.cli('tabs'))['layout']['tabs']
        original = next(t for t in tabs if t['root']['pane'] == pane)
        untouched = next(t for t in tabs if t['root']['pane'] == other)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--transfer', original['id'], pane],
               cwd=self.root, env=env, timeout=25, check=True)
        after = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertCountEqual(after, [untouched, dict(original, space=destination, revision='2')])

    def test_move_selected_tabs_preserves_active_split_grant_and_order(self):
        self.move_selected_tabs()

    def test_lost_group_move_receipt_checks_the_ordered_set_once(self):
        self.move_selected_tabs('lost')

    def move_selected_tabs(self, *mode):
        dest = self.cli('space-new', 'Studio')
        left = self.cli('open', '--purpose', 'Server', '--', '/bin/sh', '-i')
        right = self.cli('split', left, 'right', '1', '--', '/bin/sh', '-i')
        self.cli('open', '--purpose', 'Stay here', '--', '/bin/cat')
        pinned = self.cli('open', '--purpose', 'Logs', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        first, other, last = layout['tabs']
        before = self.status(right)
        cursor = json.loads(self.cli('events'))['resume']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--move-selected', left, right, pinned, cursor, *mode],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual((self.root / 'receipt').read_text(), f"{before['pid']} move-preserved\n")
        current = self.status(right)
        self.assertEqual(current['target'], before['target'])
        self.assertEqual(current['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], dict(
            layout, revision=str(int(layout['revision']) + 2), tabs=[
                dict(first, space=dest, revision='3'), other, dict(last, space=dest, revision='2')]))
        events = json.loads(self.cli('events', '--after', cursor))['events']
        moved = [e for e in events if 'moved' in e['activity']]
        self.assertEqual([e['tab'] for e in moved], [last['id'], first['id']])
        self.assertEqual(moved[0]['activity']['moved']['operation'], moved[1]['activity']['moved']['operation'])

    def lost_move(self, mode):
        dest = self.cli('space-new', 'Studio')
        pane = self.cli('open', '--', '/bin/cat')
        original = self.status(pane)
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        cursor = json.loads(self.cli('events'))['resume']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--lost-move', mode, pane], env=env, cwd=self.root, check=True, timeout=20)
        events = json.loads(self.cli('events', '--after', cursor))['events']
        event, = [e for e in events if 'moved' in e['activity']]
        self.assertEqual(event['tab'], tab['id'])
        current, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(current['space'], dest)
        self.assertEqual(current['revision'], '3' if mode == 'changed' else '2')
        self.assertEqual(current['root'], original['target'])
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', pane), 'draft-after' if mode == 'lost' else 'draft')

    def test_move_reply_lost_checks_the_operation_and_keeps_the_same_writer(self):
        self.lost_move('lost')

    def test_covered_move_receipt_reports_confirmation_without_dismissing_the_newer_field(self):
        self.lost_move('covered')

    def test_move_and_lookup_replies_lost_allow_only_later_inspection(self):
        self.lost_move('unknown')

    def test_move_receipt_does_not_follow_a_tab_after_a_later_split(self):
        self.lost_move('changed')

    def test_move_confirmation_does_not_follow_a_replacement_keeper(self):
        self.cli('space-new', 'Studio')
        pane = self.cli('open', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--move-replaced', pane], env=env, cwd=self.root, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'move-reviewed')
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.cli('space-new', 'Studio')
        self.cli('open', '--', '/bin/cat')
        def placement():
            return json.loads(self.cli('tabs'))['layout'], self.cli('journal'), self.cli('list')
        before = placement()
        (self.root / 'replacement').touch()
        output, _ = ui.communicate(timeout=12)
        self.assertEqual(ui.returncode, 0, output.decode())
        self.assertEqual(placement(), before)

    def test_move_preserves_widget_and_input_generation(self):
        left = self.cli('open', '--', '/bin/sh', '-i')
        right = self.cli('split', left, 'right', '1', '--', '/bin/sh', '-i')
        before = self.status(right)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--spaces', left, right],
               cwd=self.root, env=env, timeout=25, check=True)
        current = self.status(right)
        self.assertEqual(current['target'], before['target'])
        self.assertEqual(current['grants']['writer']['generation'], '1')
        self.assertEqual((self.root / 'receipt').read_text(), f"{before['pid']} preserved\n")
        layout = json.loads(self.cli('tabs'))['layout']
        home, studio, other = json.loads(self.cli('spaces'))['spaces']
        self.assertEqual(other['tabs'], [])
        self.assertEqual(home['tabs'], [])
        self.assertEqual(studio['name'], 'Studio')
        self.assertEqual(studio['tabs'], [t['id'] for t in layout['tabs']])
        self.assertEqual(len(json.loads(self.cli('list'))), 3)
        shell = self.status(layout['tabs'][-1]['root']['pane'])
        self.assertEqual(Path(f"/proc/{shell['pid']}/cwd").resolve(), self.root)

    def test_live_membership_preserves_focus_and_does_not_claim_imports(self):
        active = self.cli('open', '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--watch', active],
               cwd=self.root, env=env, timeout=25, check=True)
        current, background = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual(self.status(background['root']['pane'])['grants']['writer']['generation'], '0')
        self.assertIn('draft 日本', self.cli('capture', active))
        self.assertIn('external-local', self.cli('capture', current['splits'][0]['target']['pane']))

    def test_park_reviews_count_timed_holds_in_the_active_space_only(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\nnavigation.status_order=["reviews","parked"]\n')
        studio = self.cli('space-new', 'Studio')
        self.cli('space-new', 'Later')
        tabs = []
        for duration in ('unlimited', '600s', None, 'unlimited'):
            scope = ('--space', studio) if len(tabs) == 3 else ()
            pane = self.cli('open', *scope, '--', '/bin/cat')
            tabs.append(json.loads(self.cli('address', pane))['tab'])
            if duration:
                self.cli('park', tabs[-1], '1', duration)
        before = json.loads(self.cli('list'))
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--park-reviews', tabs[2]], cwd=self.root, env=env, timeout=20, check=True)
        self.assertEqual(json.loads(self.cli('list')), before)
        review = json.loads(self.cli('parked'))
        self.assertEqual(review['needsReview'], [tabs[2]])
        self.assertEqual([row['id'] for row in review['layout']['tabs']], tabs)

    def test_park_deadline_is_review_only_even_in_observer_and_blocked_storage(self):
        local = self.cli('open', '--', '/bin/cat')
        self.cli('park', json.loads(self.cli('address', local))['tab'], '1', 'unlimited')
        studio = self.cli('space-new', 'Studio')
        pane = self.cli('open', '--space', studio, '--', '/bin/sh', '-i')
        self.cli('send', pane, data=b'echo $$ re-')
        self.cli('wait-output', pane, '3', '--screen', 'echo $$ re-')
        address = json.loads(self.cli('address', pane))
        self.cli('park', address['tab'], '1', '2s')
        before = self.status(pane)
        layout = json.loads(self.cli('tabs'))['layout']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())

        def view(mode):
            sp.run([self.bin / 'gentrix-qt-test', '--due', mode, pane], cwd=self.root, env=env, timeout=20, check=True)
            self.assertEqual(self.status(local)['grants']['writer']['generation'], '0')
            if mode != 'Recover':
                self.assertEqual(self.status(pane), before)
                self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
                self.assertEqual(json.loads(self.cli('parked'))['needsReview'], [address['tab']])
                self.assertFalse((self.root / 'recovered').exists())

        view('Read-only')
        layouts = self.root / 'state/gentrix/layouts'
        layouts.chmod(0o750)
        self.cli('saved', failure='StorageBlocked')
        view('Storage blocked')
        runtime.stop(self.node)
        layouts.chmod(0o700)
        self.node = self.service('gentrix-node')
        view('Recover')
        self.assertEqual((self.root / 'recovered').read_text(), f"{before['pid']} re-continued\n")
        self.assertEqual(self.status(pane)['target'], before['target'])
        self.assertEqual(json.loads(self.cli('parked'))['needsReview'], [])

    def test_lost_park_and_recovery_replies_are_not_replayed(self):
        # An already finished pane has no writer to release, so Park dispatches
        # in the confirmation turn, before the viewer can consume its reply.
        pane = self.cli('open', '--', '/bin/true')
        self.cli('wait', pane, '3')
        address = json.loads(self.cli('address', pane))
        cursor = json.loads(self.cli('events'))['resume']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--hold-receipt', pane, address['tab']], cwd=self.root,
               env=env, timeout=25, check=True)
        events = json.loads(self.cli('events', '--after', cursor))['events']
        changes = [e['activity']['changed'] for e in events if 'changed' in e['activity']]
        self.assertEqual([c['hold'] is not None for c in changes], [True, False])
        self.assertEqual([c['revision'] for c in changes], ['2', '3'])
        for change in changes:
            receipt = json.loads(self.cli('inspect', change['operation']))['changed']
            self.assertEqual(receipt['revision'], change['revision'])
        self.assertEqual(self.status(pane)['target'], address['target'])
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])

    def search_hold(self, mode, source='--hold-route'):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        space = self.cli('space-new', 'Work')
        left = self.cli('open', '--space', space, '--purpose', 'Twin', '--', '/bin/cat')
        pane = self.cli('split', left, 'right', '1', '--purpose', 'Twin', '--', '/bin/sh', '-i')
        address = json.loads(self.cli('address', pane))
        self.cli('send', pane, data=b'echo $$ re-')
        self.cli('wait-output', pane, '3', '--screen', 'echo $$ re-')
        self.cli('park', address['tab'], '2', 'unlimited')
        held, = json.loads(self.cli('parked'))['layout']['tabs']
        hold = held['hold']['operation']
        # Both the space and the program look like another hold's address.
        twin = self.cli('space-new', 'task:' + address['task'])
        program = self.root / pane
        program.write_bytes(Path('/bin/cat').read_bytes())
        program.chmod(0o700)
        decoy = self.cli('open', '--space', twin, '--purpose', 'Twin', '--', str(program))
        self.cli('park', json.loads(self.cli('address', decoy))['tab'], '1', 'unlimited')
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', source, mode, origin, pane, address['task'],
                address['tab'], hold, decoy], cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'before-after\n')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual(self.status(decoy)['grants']['writer']['generation'], '0')
        current = {t['id']: t for t in json.loads(self.cli('parked'))['layout']['tabs']}
        if mode in ('recover', 'lost'):
            self.assertNotIn(address['tab'], current)
            self.assertEqual((self.root / 'ticket').read_text(), 'ticket-returned\n')
            # The command prefix was written through a separate CLI grant.
            self.assertEqual(int(self.status(pane)['grants']['writer']['generation']),
                             int(before['grants']['writer']['generation']) + 1)
            self.assertEqual((self.root / 'recovered').read_text(), f"{before['pid']} re-continued\n")
        elif mode == 'newer':
            self.assertNotIn(address['tab'], current)
            self.assertEqual((self.root / 'ticket').read_text(), 'ticket-newer\n')
            self.assertEqual(self.status(pane)['grants'], before['grants'])
            self.assertFalse((self.root / 'recovered').exists())
        else:
            self.assertNotEqual(current[address['tab']]['hold']['operation'], hold)
            self.assertEqual(self.status(pane)['grants'], before['grants'])
            self.assertFalse((self.root / 'recovered').exists())

    def test_direct_shelf_targets_a_chosen_split_with_back_and_forward(self):
        self.search_hold('recover', '--shelf-hold')

    def test_direct_shelf_follows_only_the_receipt_after_a_lost_reply(self):
        self.search_hold('lost', '--shelf-hold')

    def test_direct_shelf_keeps_newer_input_at_the_origin(self):
        self.search_hold('newer', '--shelf-hold')

    def test_direct_shelf_refuses_replacement_of_the_selected_hold(self):
        self.search_hold('stale', '--shelf-hold')

    def test_search_hold_preserves_the_chosen_split_through_review_and_recovery(self):
        self.search_hold('recover')

    def test_search_hold_lost_reply_follows_only_the_verified_receipt(self):
        self.search_hold('lost')

    def test_search_hold_newer_input_wins_without_losing_the_real_recovery(self):
        self.search_hold('newer')

    def test_search_hold_refuses_recovery_followed_by_a_new_hold_of_the_same_jobs(self):
        self.search_hold('stale')

    def test_activity_hold_review_is_scoped_and_recovers_only_the_original_split(self):
        self.search_hold('recover', '--activity-hold')

    def test_activity_hold_review_follows_the_receipt_after_a_lost_reply(self):
        self.search_hold('lost', '--activity-hold')

    def test_activity_hold_review_preserves_input_after_a_confirmed_recovery(self):
        self.search_hold('newer', '--activity-hold')

    def test_activity_hold_review_rejects_both_older_and_newer_snapshots_after_repark(self):
        self.search_hold('stale', '--activity-hold')

    def test_parked_visits_restore_private_reading_not_the_next_hold(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        program = self.root / 'gx-review-queue'
        program.write_bytes(Path('/bin/cat').read_bytes())
        program.chmod(0o700)
        peers = [self.cli('open', '--', str(program)) for _ in range(16)]
        for tab in json.loads(self.cli('tabs'))['layout']['tabs'][1:]:
            self.cli('park', tab['id'], '1', 'unlimited')
        held = json.loads(self.cli('parked'))['layout']['tabs']
        anchor = held[4]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--shelf-visits', origin, *peers[:2], anchor['id'],
                anchor['hold']['operation']], cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual((self.root / 'returned').read_text(), 'original-draft\n')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        remaining = json.loads(self.cli('parked'))['layout']['tabs']
        self.assertEqual([t['id'] for t in remaining], [t['id'] for t in held[2:]])
        self.assertNotEqual(remaining[2]['hold']['operation'], anchor['hold']['operation'])
        for pane in peers[2:]:
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')

    def test_parked_refresh_distinguishes_exec_missing_evidence_exit_and_drain(self):
        origin = self.cli('open', '--', '/bin/sh', '-i')
        source = self.root / 'gx-park-first'
        source.write_bytes(Path('/bin/sh').read_bytes())
        source.chmod(0o700)
        (self.root / 'observe.py').write_text('''
import os, signal
signal.signal(signal.SIGHUP, signal.SIG_IGN)
print('second-program', flush=True)
with open('exit') as gate:
    gate.readline()
    if os.fork():
        os._exit(17)
    with open('drain') as release:
        release.readline()
    print('last-child-output', flush=True)
''')
        signals = {}
        for stage in ('exec', 'exit', 'drain'):
            os.mkfifo(self.root / stage)
            signals[stage] = os.open(self.root / stage, os.O_RDWR | os.O_NONBLOCK)
            self.addCleanup(os.close, signals[stage])
        leader = self.cli('open', '--', str(source), '-c', 'read next < exec; exec /usr/bin/python3 observe.py')
        sibling = self.cli('split', leader, 'right', '1', '--', '/bin/sh', '-c', 'echo sibling-only; exec /bin/cat')
        self.cli('wait-output', sibling, '3', '--screen', 'sibling-only')
        neighbor = self.cli('open', '--', '/bin/cat')
        for pane, revision in ((leader, '2'), (neighbor, '1')):
            self.cli('park', json.loads(self.cli('address', pane))['tab'], revision, '600')
        before = json.loads(self.cli('parked'))['layout']['tabs']
        controls = {p: self.status(p)['grants'] for p in (leader, sibling, neighbor)}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--shelf-programs', origin, leader, sibling],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        for stage in signals:
            runtime.until(ui.stdout.fileno(), b'shelf-' + stage.encode())
            os.write(signals[stage], b'go\n')
            if stage == 'exec':
                self.cli('wait-output', leader, '3', '--screen', 'second-program')
            elif stage == 'exit':
                status = json.loads(self.cli('wait', leader, '3', '--exit'))
                self.assertEqual((status['exit'], status['eof']), (17, False))
            else:
                self.cli('wait', leader, '3')
                self.cli('wait-output', leader, '3', '--screen', 'last-child-output')
            (self.root / ('done-' + stage)).touch()
        tail, _ = ui.communicate(timeout=10)
        self.assertEqual(ui.returncode, 0, tail)
        self.assertEqual((self.root / 'proof').read_text(), 'still-typing\n')
        self.assertEqual(json.loads(self.cli('parked'))['layout']['tabs'], before)
        self.assertEqual({p: self.status(p)['grants'] for p in controls}, controls)
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_open_shelf_retires_only_changed_holds_and_stops_on_disconnect(self):
        panes = [self.cli('open', '--', '/bin/cat') for _ in range(3)]
        for pane in panes:
            self.cli('park', json.loads(self.cli('address', pane))['tab'], '1', '1s')
        first, second, third = json.loads(self.cli('parked'))['layout']['tabs']
        first_hold, second_hold = [tab['hold']['operation'] for tab in (first, second)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--shelf-peers', first_hold, second_hold],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(runtime.stop, ui)
        runtime.until(ui.stdout.fileno(), b'shelf-held')
        self.cli('recover', first['id'], '2', first_hold)
        self.cli('park', first['id'], '3', 'unlimited')
        runtime.until(ui.stdout.fileno(), b'shelf-reading')
        self.cli('recover', third['id'], '2', third['hold']['operation'])
        runtime.until(ui.stdout.fileno(), b'shelf-disconnect')
        before = json.loads(self.cli('parked'))['layout']['tabs']
        runtime.stop(self.node)
        tail, _ = ui.communicate(timeout=10)
        self.assertEqual(ui.returncode, 0, tail)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('parked'))['layout']['tabs'], before)
        replacement, kept = before
        self.assertNotEqual(replacement['hold']['operation'], first_hold)
        self.assertEqual(kept, second)
        for pane in panes:
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')

    def test_search_parked_across_spaces_and_recover_by_task(self):
        program = self.root / 'gx-shelf-unarmed'
        program.write_bytes(Path('/bin/cat').read_bytes())
        program.chmod(0o700)
        local = self.cli('open', '--', str(program))
        home = json.loads(self.cli('address', local))['tab']
        self.cli('park', home, '1', 'unlimited')
        space = self.cli('space-new', 'Studio')
        pane = self.cli('open', '--space', space, '--', '/bin/sh', '-i')
        self.cli('send', pane, data=b'echo $$ re-')
        location = json.loads(self.cli('address', pane))
        pid = self.status(pane)['pid']
        self.cli('park', location['tab'], '1', '600')
        self.cli('open', '--space', space, '--', '/bin/cat')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--shelf', local, pane, location['task']],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'recovered').read_text(), f'{pid} re-continued\n')
        held, = json.loads(self.cli('parked'))['layout']['tabs']
        self.assertEqual(held['id'], home)
        self.assertEqual(self.status(local)['grants']['writer']['generation'], '0')

    @contextmanager
    def review_install(self, installed):
        # Exercise real peer identity. Never exempt the test binary at the node.
        desktop = runtime.BIN / 'gentrix-qt-test'
        if not installed:
            yield desktop
            return
        with tempfile.TemporaryDirectory(dir=runtime.BIN.parent) as installation:
            runtime.stop(self.node)
            root = Path(installation)
            for name in ['gentrix', 'gentrix-node', 'gentrix-keeper']:
                (root / name).hardlink_to(runtime.BIN / name)
            (root / 'gentrix-qt').hardlink_to(desktop)
            self.node = self.service(root / 'gentrix-node')
            try:
                yield root / 'gentrix-qt'
            finally:
                runtime.stop(self.node)

    def test_standalone_saved_diagnostics_revoke_late_results_and_only_copy_reviewed_text(self):
        self.cli('open', '--purpose', 'private-purpose', '--', '/bin/cat')
        healthy = self.cli('health', '--redacted').encode()
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('saved', failure='StorageBlocked')
        raw = self.cli('health', '--redacted').encode()
        self.assertEqual(json.loads(raw)['storageFault'], 'access')
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        folder = self.root / 'secret folder'
        folder.mkdir(mode=0o700)
        review = json.loads(self.cli('diagnostics', 'review', folder, data=raw))
        self.cli('diagnostics', 'save', folder, review['review'], data=raw)
        original = self.root / 'healthy.json'
        original.write_bytes(healthy)
        original.chmod(0o600)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--offline-diagnostics'], cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(Path(review['path']).read_bytes(), raw)
        self.assertEqual(original.read_bytes(), healthy)
        self.assertFalse((self.root / '.config/gentrix/gentrix.toml').exists())
        self.cli('list', failure='cannot connect to gentrix-node')

    def test_data_health_pins_diagnostics_and_preserves_input_across_storage_failure(self):
        pane = self.cli('open', '--purpose', 'secret-label', '--', '/bin/sh', '-i')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        args = [self.bin / 'gentrix-qt-test', '--health', pane, self.cli('health', '--redacted')]
        sp.run(args, cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'proof').read_text(), 'private-before-after\n')
        report = self.root / 'gentrix-diagnostics.json'
        self.assertEqual(report.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(report.read_bytes()), json.loads(self.cli('health', '--redacted')))
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('storage'))['storage']['fault'], 'access')
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def test_emergency_review_with_blocked_storage_targets_one_open_held_or_temporary_job(self):
        live = self.cli('open', '--', '/bin/cat')
        held = self.cli('open', '--', '/bin/cat')
        tab = json.loads(self.cli('tabs'))['layout']['tabs'][1]
        self.cli('park', tab['id'], '1', 'unlimited')
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        with self.review_install(True) as desktop:
            (self.root / 'state/gentrix/layouts').chmod(0o750)
            self.cli('saved', failure='StorageBlocked')
            temporary = json.loads(self.cli('temporary-open', owner['boot'], owner['keeper'], 'access', runtime.OP, 'Repair'))
            pane = temporary['target']['pane']
            address = 'temporary:' + pane
            self.cli('send', address, data=b'''exec /usr/bin/python3 -c 'import signal;signal.signal(15,signal.SIG_DFL);print(123*45,flush=True);signal.pause()'\n''')
            self.cli('wait-output', address, '3', '--screen', '5535')
            sp.run([desktop, '--emergency', live, held, pane], cwd=self.root, env=env, timeout=25, check=True)
            for key in [live, held, address]:
                self.assertEqual(json.loads(self.cli('wait', key, '3'))['exit'], -15)
            self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
            self.cli('journal', failure='StorageBlocked')

    def retained_scratch(self, action):
        source = self.scratch_source(self.root)
        folder = Path(source[2])
        note = folder / 'kept\nnotes'
        note.write_text('private-body')
        (folder / 'alias').symlink_to(self.root / 'private-destination')
        layout = json.loads(self.cli('tabs'))['layout']
        root = self.scratch_task(layout['space'], source)
        sibling = self.cli('split', root, 'below', '1', '--cwd', folder, '--', '/bin/cat')
        self.cli('send', root, data=b'exit 23\n')
        self.assertEqual(json.loads(self.cli('wait', root, '3'))['exit'], 23)
        tab = json.loads(self.cli('address', root))['tab']
        if action == 'end':
            self.cli('park', tab, '2', 'unlimited')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        with self.review_install(True) as desktop:
            sp.run([desktop, '--retained-scratch', action, root, sibling], cwd=self.root, env=env, timeout=25, check=True)
            current, = json.loads(self.cli('tabs'))['layout']['tabs']
            self.assertEqual(current['id'], tab)
            if action == 'end':
                outcome = json.loads(self.cli('inspect', current['end']))['changed']
                self.assertEqual(outcome['stops'], [dict(pane=root, state='exited'), dict(pane=sibling, state='requested')])
            else:
                self.assertEqual(current['root']['pane'], sibling)
                self.assertEqual(current['splits'], [])
                self.assertIsNone(self.status(sibling)['exit'])
            self.assertEqual(note.read_text(), 'private-body')
            self.assertTrue((folder / 'alias').is_symlink())
            self.assertNotIn(str(folder), self.cli('saved'))

    def test_end_scratch_reviews_each_origin_privately_and_retains_files_for_the_whole_tab(self):
        self.retained_scratch('end')

    def test_remove_scratch_reviews_only_the_retired_pane_without_following_a_link(self):
        self.retained_scratch('remove')

    def test_remove_finished_split_requires_review_and_preserves_the_other_writer(self):
        self.review_remove()

    def test_signal_is_not_an_exit_code_in_park_resources_removal_or_saved_evidence(self):
        self.review_remove('signal')

    def test_lost_remove_receipt_keeps_sibling_input_and_manual_inspection(self):
        self.review_remove('lost')

    def review_remove(self, *flags):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+x"="pane.close"\n')
        first = self.cli('open', '--purpose', 'Same name', '--', '/bin/sh', '-i')
        signalled = 'signal' in flags
        finish = 'kill -TERM $$' if signalled else 'exit 18'
        job = self.cli('split', first, 'right', '1', '--purpose', 'Same name', '--', '/bin/sh', '-c',
                       r'seq 1 18000; printf "\033[2J\033[Hretained\n"; ' + finish)
        self.assertEqual(json.loads(self.cli('wait', job, '3'))['exit'], -15 if signalled else 18)
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        with self.review_install(True) as desktop:
            original = json.loads(self.cli('address', job))
            task = original['task']
            sp.run([desktop, '--remove', first, job, task, original['target']['run'], *flags], cwd=self.root, env=env, timeout=30, check=True)
            current, = json.loads(self.cli('tabs'))['layout']['tabs']
            self.assertEqual(current, dict(tab, splits=[], revision='3'))
            self.assertEqual(self.status(first)['grants']['writer']['generation'], '1')
            self.assertEqual((self.root / 'proof').read_text(), 'unchanged-draft\n')
            closed = json.loads(self.cli('wait-close', '--pane', job, '0'))
            self.assertEqual(json.loads(self.cli('inspect', closed['closed']))['changed']['closed'], job)
            self.assertEqual(self.cli('capture', job), 'retained')
            from layout import transfer_args
            location = json.loads(self.cli('address', job))
            dest = self.cli('open', '--', '/bin/cat')
            other = json.loads(self.cli('address', dest))['tab']
            move = json.loads(self.cli('move-pane-review', tab['id'], '3', first, 'beside', other, '1', dest, 'left'))
            self.cli(*transfer_args(move['request']))
            checkpoint = json.loads(self.cli('saved'))['checkpoint']
        runtime.stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        sp.run([self.bin / 'gentrix-qt-test', '--cold-removal', tab['id'], job, location['task'], closed['closed'],
                'signal' if signalled else 'exit'],
               cwd=self.root, env=env, timeout=20, check=True)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('saved')), dict(checkpoint=checkpoint, evidence='interrupted', readOnly=True))
        self.cli('address', 'task:' + location['task'], failure='Missing')
        owner = json.loads(self.cli('tabs'))['layout']['instance']
        match = json.loads(self.cli('recovery-find', 'task:' + task, '--instance', owner['boot'], owner['keeper']))
        self.assertEqual(match['match']['target'], location['target'])
        self.assertEqual(match['checkpoint']['layout']['closed'][0]['operation'], closed['closed'])
        for field in ['pane', 'run']:
            report = self.cli('recovery-find', field + ':' + location['target'][field], '--instance', owner['boot'], owner['keeper'])
            self.assertEqual(json.loads(report), match)

    def review_stop(self, mode):
        first = self.cli('open', '--', '/bin/sh', '-i')
        job = self.cli('split', first, 'right', '1', '--', '/bin/cat')
        before = self.status(job)
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        with self.review_install(mode != 'denied') as desktop:
            args = [desktop, '--stop', mode, first, job, tab['id']]
            if mode == 'disconnect':
                ui = sp.Popen(args, cwd=self.root, env=env, stdout=sp.PIPE)
                self.addCleanup(runtime.stop, ui)
                runtime.until(ui.stdout.fileno(), b'review-ready')
                runtime.stop(self.node)
                (self.root / 'node-stopped').touch()
                self.assertEqual(ui.wait(timeout=12), 0)
                self.node = self.service(desktop.parent / 'gentrix-node')
            else:
                sp.run(args, cwd=self.root, env=env, timeout=25, check=True)
            current, = json.loads(self.cli('tabs'))['layout']['tabs']
            approved = mode in ('approved', 'lost')
            self.assertEqual(current, dict(tab, revision='3' if approved else '2'))
            self.assertEqual(self.status(first)['grants']['writer']['generation'], '1')
            self.assertIsNone(self.status(first)['exit'])
            self.assertEqual(self.status(job)['target'], before['target'])
            self.assertEqual(self.status(job)['grants']['size'], before['grants']['size'])
            if approved:
                self.assertEqual(json.loads(self.cli('wait', job, '3'))['exit'], -15)
                self.assertEqual((self.root / 'proof').read_text(), 'sibling-alive\n')
            else:
                self.assertIsNone(self.status(job)['exit'])
            self.assertEqual(self.cli('capture', job), 'private-change' if mode == 'stale' else 'private')

    def test_build_deferral_follows_the_keeper_across_writable_and_observer_desks(self):
        pane = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--build-gate', pane], cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(json.loads(self.cli('build-gate'))['builds'], {'revision': '4', 'deferred': False})
        self.assertEqual(self.cli('capture', pane), 'guarded-draft')
        self.assertEqual(self.status(pane)['pid'], before['pid'])
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_shared_pressure_sheds_only_decoration_and_respects_composition_on_relief(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        original = 'schema=1\n[appearance]\nmotion="Expressive"\nbackground="Matrix"\n'
        profile.write_text(original)
        pane = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        for generation, reduced in enumerate(('0', '1'), 1):
            sp.run([self.bin / 'gentrix-qt-test', '--pressure-motion', pane], cwd=self.root,
                   env=dict(env, GENTRIX_REDUCE_MOTION=reduced), timeout=25, check=True)
            self.assertEqual(profile.read_text(), original)
            self.assertEqual(self.cli('capture', pane), 'unsubmitted-intact' * generation)
            self.assertEqual(self.status(pane)['pid'], before['pid'])
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], str(generation))

    def test_pressure_stop_requires_continuous_membership_and_preserves_the_other_writer(self):
        first = self.cli('open', '--', '/bin/sh', '-i')
        job = self.cli('split', first, 'right', '1', '--', '/bin/cat')
        sibling = self.status(first)
        target = self.status(job)['target']
        with self.review_install(True) as desktop:
            sp.run([desktop, '--pressure-stop', first, job, json.dumps(target)], cwd=self.root,
                   env=dict(self.env, QT_QPA_PLATFORM='offscreen'), timeout=25, check=True)
            self.assertEqual(json.loads(self.cli('wait', job, '3'))['exit'], -15)
            current = self.status(first)
            self.assertEqual((current['target'], current['pid'], current['exit']),
                             (sibling['target'], sibling['pid'], None))
            self.assertEqual(current['grants']['writer']['generation'], '1')
            self.assertEqual((self.root / 'proof').read_text(), 'sibling-alive\n')
            tab, = json.loads(self.cli('tabs'))['layout']['tabs']
            self.assertEqual(tab['revision'], '3')

    def test_stop_preserves_sibling_draft_and_leaves_output_open(self):
        self.review_stop('approved')

    def test_lost_stop_receipt_keeps_sibling_input_and_reports_signal_only(self):
        self.review_stop('lost')

    def test_stop_after_new_writer_fails_closed(self):
        self.review_stop('stale')

    def test_stop_after_disconnect_stays_unknown(self):
        self.review_stop('disconnect')

    def test_uninstalled_client_cannot_stop_a_live_job(self):
        self.review_stop('denied')

    def review_end(self, mode, motion='Expressive', reduced=False):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text(f'schema=1\n[appearance]\nmotion="{motion}"\n')
        left = self.cli('open', '--', '/bin/cat')
        finish = 'kill -TERM $$' if mode == 'lost' else 'exit 23'
        right = self.cli('split', left, 'below', '1', '--', '/bin/sh', '-c', 'echo final; ' + finish)
        self.cli('wait', right, '3')
        tab = json.loads(self.cli('address', left))['tab']
        hold = json.loads(self.cli('park', tab, '2', 'unlimited'))['changed']['hold']['operation']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_REDUCE_MOTION=str(int(reduced)))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        with self.review_install(mode != 'denied') as desktop:
            command = [desktop, '--end', mode, left, right, tab, hold]
            if mode == 'disconnect':
                ui = sp.Popen(command, cwd=self.root, env=env, stdout=sp.PIPE)
                self.addCleanup(runtime.stop, ui)
                runtime.until(ui.stdout.fileno(), b'review-ready')
                runtime.stop(self.node)
                (self.root / 'node-stopped').touch()
                self.assertEqual(ui.wait(timeout=10), 0)
                self.node = self.service(desktop.parent / 'gentrix-node')
            else:
                sp.run(command, cwd=self.root, env=env, timeout=25, check=True)
            current, = json.loads(self.cli('tabs'))['layout']['tabs']
            if mode in ('approved', 'lost', 'unconfirmed'):
                receipt = json.loads(self.cli('inspect', current['end']))['changed']
                self.assertEqual(receipt['stops'], [dict(pane=left, state='requested'), dict(pane=right, state='exited')])
                self.assertEqual(json.loads(self.cli('wait', left, '3'))['exit'], -15)
            else:
                self.assertNotIn('end', current)
                self.assertIsNone(self.status(left)['exit'])
                self.assertEqual(current['hold'] is None, mode == 'stale')
            self.assertEqual(self.status(right)['exit'], -15 if mode == 'lost' else 23)
            self.assertEqual(self.cli('capture', right), 'final')

    def test_desktop_end_distinguishes_signal_from_exit(self):
        self.review_end('approved')

    def test_lost_end_reply_inspects_once_without_claiming_exit(self):
        self.review_end('lost')

    def test_unconfirmed_end_preserves_manual_inspection_without_a_second_request(self):
        self.review_end('unconfirmed')

    def test_subtle_end_fades_the_reviewed_map_only(self):
        self.review_end('approved', motion='Subtle')

    def test_reduced_motion_end_keeps_the_receipt(self):
        self.review_end('approved', reduced=True)

    def test_desktop_end_loses_to_concurrent_recovery(self):
        self.review_end('stale')

    def test_desktop_end_never_replays_after_disconnect(self):
        self.review_end('disconnect')

    def test_uninstalled_client_cannot_end_a_tab(self):
        self.review_end('denied')

    def _group_park(self, entry):
        keep, left, other, pin = [self.cli('open', '--', '/bin/cat') for _ in range(4)]
        right = self.cli('split', left, 'right', '1', '--', '/bin/cat')
        panes = (keep, left, right, other, pin)
        before = [self.status(pane) for pane in panes]
        layout = json.loads(self.cli('tabs'))['layout']
        cursor = json.loads(self.cli('events'))['resume']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--group-park', entry, *panes],
               cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual([self.cli('capture', pane) for pane in panes], ['keeping', '', 'rightback', 'guestback', ''])
        for pane, prior, generation in zip(panes, before, ('1', '2', '2', '2', '1')):
            after = self.status(pane)
            self.assertEqual((after['target'], after['pid']), (prior['target'], prior['pid']))
            self.assertEqual(after['grants']['writer']['generation'], generation)
        self.assertEqual(json.loads(self.cli('parked'))['layout']['tabs'], [])
        events = json.loads(self.cli('events', '--after', cursor))['events']
        changes = [(e['tab'], e['activity']['changed']) for e in events if 'changed' in e['activity']]
        first, second = [t['id'] for t in layout['tabs'][1:3]]
        self.assertEqual([tab for tab, _ in changes], [first, second, second, first])
        hold = changes[0][1]['hold']
        self.assertEqual([change['hold'] for _, change in changes], [hold, hold, None, None])
        self.assertEqual(hold['seconds'], 420)
        self.assertTrue(all(not change['ended'] for _, change in changes))

    def test_park_others_excludes_anchor_and_pins(self):
        self._group_park('others')

    def test_park_selection_drains_reviewed_tabs_only(self):
        self._group_park('selected')

    def test_middle_click_reviews_and_parks_only_the_background_split(self):
        first, second = [self.cli('open', '--', '/bin/cat') for _ in range(2)]
        tail = self.cli('split', second, 'right', '1', '--', '/bin/cat')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"alt+x"="tab.close"\n')
        panes = (first, second, tail)
        before = [self.status(pane) for pane in panes]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--background-park', *panes],
               cwd=self.root, env=env, timeout=35, check=True)
        self.assertEqual([self.cli('capture', pane) for pane in panes], ['firststill', 'holding', ''])
        for pane, prior, generation in zip(panes, before, ('1', '2', '2')):
            after = self.status(pane)
            self.assertEqual((after['target'], after['pid']), (prior['target'], prior['pid']))
            self.assertEqual(after['grants']['writer']['generation'], generation)
        self.assertEqual(json.loads(self.cli('parked'))['layout']['tabs'], [])

    def _shelf_motion(self, motion, reduced=False, narrow=False):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text(f'schema=1\n[appearance]\nbackground="Off"\nmotion="{motion}"\n')
        self.cli('space-new', 'Studio')
        left = self.cli('open', '--', '/bin/cat')
        right = self.cli('split', left, 'right', '1', '--', '/bin/cat')
        before = self.status(right)
        cursor = json.loads(self.cli('events'))['resume']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_REDUCE_MOTION=str(int(reduced)))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        mode = 'narrow' if narrow else 'Still' if reduced else motion
        sp.run([self.bin / 'gentrix-qt-test', '--shelf-motion', mode, right],
               env=env, cwd=self.root, timeout=30, check=True)
        after = self.status(right)
        self.assertEqual((after['target'], after['pid']), (before['target'], before['pid']))
        self.assertEqual(after['grants']['writer']['generation'], '2')
        self.assertEqual(self.cli('capture', right), 'private-draftcontinued')
        events = json.loads(self.cli('events', '--after', cursor))['events']
        changes = [e['activity']['changed'] for e in events if 'changed' in e['activity']]
        self.assertEqual([c['hold'] is not None for c in changes],
                         [True, False, True] if mode == 'Expressive' else [True, False])
        for change in changes:
            receipt = json.loads(self.cli('inspect', change['operation']))['changed']
            self.assertEqual((receipt['revision'], receipt['hold']), (change['revision'], change['hold']))

    def test_rapid_park_return_reverses_only_accepted_geometry(self):
        self._shelf_motion('Expressive')

    def test_subtle_park_only_highlights_the_shelf(self):
        self._shelf_motion('Subtle')

    def test_still_park_retains_receipts_and_input(self):
        self._shelf_motion('Still')

    def test_hidden_shelf_uses_local_receipts_not_a_corner(self):
        self._shelf_motion('Expressive', narrow=True)

    def test_system_reduced_motion_settles_park_and_return(self):
        self._shelf_motion('Expressive', True)

    def test_park_and_recover_split_drafts(self):
        left = self.cli('open', '--', '/bin/sh', '-i')
        right = self.cli('split', left, 'right', '1', '--', '/bin/sh', '-i')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[navigation]\npark_seconds=173\n')
        before = {pane: self.status(pane) for pane in (left, right)}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([runtime.BIN / 'gentrix-qt-test', '--park', left, right],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual((self.root / 'after').read_text(), 'intact\n')
        for pane, side in [(left, 'left'), (right, 'right')]:
            current = self.status(pane)
            self.assertEqual(current['target'], before[pane]['target'])
            self.assertEqual(current['pid'], before[pane]['pid'])
            self.assertEqual((self.root / side).read_text(), f"{current['pid']} {side}\n")

    def test_lost_temporary_launch_finds_only_its_original_operation_without_input(self):
        self.temporary_handoff('lost')

    def test_lost_temporary_launch_and_inventory_keep_manual_refresh_available(self):
        self.temporary_handoff('unknown')

    def test_escape_during_temporary_launch_cancels_only_the_writer_handoff(self):
        self.temporary_handoff('escape')

    def test_temporary_launch_never_overrides_a_newer_field(self):
        self.temporary_handoff('covered')

    def test_temporary_launch_never_opens_under_a_replacement_dialog(self):
        self.temporary_handoff('replaced')

    def temporary_handoff(self, mode):
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('saved', failure='StorageBlocked')
        owner = json.loads(self.cli('temporary'))['instance']
        first = json.loads(self.cli('temporary-open', owner['boot'], owner['keeper'], 'access', runtime.OP, 'Local repair 1'))
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--temporary-handoff', mode], cwd=self.root, env=env, timeout=25, check=True)
        sessions = json.loads(self.cli('temporary'))['sessions']
        self.assertIn(first, sessions)
        sessions.remove(first)
        new, = sessions
        self.assertEqual(new['name'], 'Local repair 2')
        for session in [first, new]:
            address = 'temporary:' + session['target']['pane']
            self.cli('send', address, data=b'exit 24\n')
            final = json.loads(self.cli('wait', address, '3'))
            self.assertEqual(final['exit'], 24)
            self.assertEqual(final['grants']['writer']['generation'], '1')  # Only the explicit send above.
            self.assertEqual(final['grants']['size']['generation'], '0')
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def test_temporary_shell_requires_review_and_keeps_its_grants_separate(self):
        binary = self.bin / 'gentrix-qt-test'
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        layouts = self.root / 'state/gentrix/layouts'
        layouts.chmod(0o750)
        self.cli('saved', failure='StorageBlocked')
        sp.run([binary, '--temporary'], cwd=self.root, env=env, timeout=25, check=True)
        session, = json.loads(self.cli('temporary'))['sessions']
        self.assertEqual(session['name'], 'Local repair')
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        runtime.stop(self.node)
        layouts.chmod(0o700)
        self.node = self.service('gentrix-node')
        self.assertIsNone(json.loads(self.cli('temporary'))['fault'])
        sp.run([binary, '--temporary', json.dumps(session)], cwd=self.root, env=env, timeout=25, check=True)
        address = 'temporary:' + session['target']['pane']
        self.cli('send', address, data=b'-once > proof; exit 26\n')
        final = json.loads(self.cli('wait', address, '3'))
        self.assertEqual(final['exit'], 26)
        self.assertEqual(final['grants']['writer']['generation'], '2')
        self.assertEqual((self.root / 'proof').read_text(), 'retained-once\n')
        self.assertEqual(json.loads(self.cli('desk'))['layout']['tabs'], [])
        self.assertEqual(json.loads(self.cli('saved'))['evidence'], 'absent')

    def test_native_views(self):
        binary = runtime.BIN / 'gentrix-qt-test'
        panes = [self.cli('open', '--', '/bin/cat') for _ in range(2)]
        sibling = self.cli('split', panes[0], 'right', '1', '--', '/bin/cat')
        probe = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'\x1b[?1049h\x1b[?1h\x1b[1;4;38;2;12;210;96;48;2;32;48;64mREADY\x1b[0m')
def read(n):
    data = b''
    while len(data) < n:
        data += os.read(0, n - len(data))
    return data
assert read(3) == b'\x1bOA'
os.write(1, b'\x1b[?1l\r\x1b[38;2;225;60;75mREADY\x1b[0m')
assert read(3) == b'\x1b[A'
os.write(1, b'\r\nmodes confirmed')
''')
        (self.root / '.inputrc').write_text('set enable-bracketed-paste on\n')
        shell = self.cli('open', '--', '/bin/bash', '--noprofile', '--norc', '-i')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([binary, *panes, sibling, probe, shell], cwd=self.root, env=env, timeout=45, check=True)
        self.assertEqual(json.loads(self.cli('reminders')), {'reminders': []})
        self.assertEqual((self.root / 'inserted').read_text(), 'first\nsecond\n')
        self.assertIn('modes confirmed', self.cli('capture', probe))
        self.assertIn('right-side', self.cli('capture', sibling))
        self.assertNotIn('right-side', self.cli('capture', panes[0]))
        tab = json.loads(self.cli('tabs'))['layout']['tabs'][0]
        self.assertEqual([(b['anchor'], b['side']) for b in tab['splits']],
                         [(panes[0], 'right'), (sibling, 'below'), (sibling, 'above')])
        self.assertEqual(self.status(sibling)['grants']['size']['generation'], '0')
        self.assertEqual(self.status(tab['splits'][-1]['target']['pane'])['grants']['writer']['generation'], '0')
        profile_env = dict(env, XDG_CONFIG_HOME=str(self.root / 'private profile'))
        sp.run([binary, '--profile'], cwd=self.root, env=profile_env, timeout=25, check=True)
        self.assertNotIn('park_seconds', self.cli('capture', panes[0]))
        layouts = self.root / 'state/gentrix/layouts'
        layouts.chmod(0o750)
        self.cli('saved', failure='StorageBlocked')
        layouts.chmod(0o700)
        sp.run([binary, '--storage', sibling], cwd=self.root, env=env, timeout=15, check=True)
        self.assertIn('right-side-live', self.cli('capture', sibling))
        # Closing the desktop only releases its views. Both children still own
        # their PTYs, and the CLI can explicitly acquire each writer.
        for pane in panes:
            self.assertEqual(self.cli('send', pane, data=b'after-desktop\n'), '14')


if __name__ == '__main__':
    unittest.main(verbosity=2)
