"""Linux AT-SPI events and fresh state on the shipping client, never the user's display."""
from contextlib import closing, contextmanager, nullcontext
import json
import os
from pathlib import Path
import secrets
import select
import subprocess as sp
import sys
import time
import unittest

from runtime import LocalDesk, stop

LAB = Path(__file__).resolve().parents[1] / 'lab/desktop'


@unittest.skipUnless(os.environ.get('GENTRIX_TEST_ATSPI') == '1', 'needs Xvfb and the Linux accessibility bridge')
class Accessibility(LocalDesk):
    def test_split_focus_value_and_return_reach_the_reader_and_original_terminal(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=1\nnavigation.tab_labels="smart"\nnavigation.status_order=["view","position"]\n'
                        '[bindings]\n"ctrl+tab"="task.hold"\n"alt+right"="pane.right"\n')
        source = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'ready')
with open('delivered', 'wb', buffering=0) as record:
    while True:
        data = os.read(0, 256)
        record.write(data)
        layer = (b'\x1b_Ga=T,f=24,s=1,v=1,i=7,c=1,r=1,C=1,q=2;809q\x1b\\' if data == b'a'
                 else b'\x1b_Ga=d,d=I,i=7,q=2;\x1b\\')
        os.write(1, '\x1b]2;⠋ Build & Test: final verification across two terminals\x07'.encode() + data + layer)
''')
        other = self.cli('split', source, 'right', '1', '--', '/bin/cat')
        self.cli('wait-output', source, '3', '--screen', 'ready')
        tab = json.loads(self.cli('address', source))['tab']
        before = [self.status(pane) for pane in (source, other)]
        run_reader(self, 'split', source, tab, other)
        self.assertEqual((self.root / 'delivered').read_bytes(), b'ab')
        self.assertEqual(self.cli('capture', other), '')
        for initial, pane in zip(before, (source, other)):
            after = self.status(pane)
            for key in ('target', 'pid', 'size'):
                self.assertEqual(after[key], initial[key])
            self.assertEqual(after['grants']['size'], initial['grants']['size'])
            self.assertEqual(after['grants']['writer']['generation'], '1')

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_FCITX_PREFIX'), 'needs the pinned Fcitx and Pinyin usr tree')
    def test_native_pinyin_commits_only_to_the_current_terminal_and_cancels_on_focus_loss(self):
        self.input_pair('pinyin', 'a好xz', 'b好yv')

    def test_native_dead_accent_does_not_follow_focus_or_cross_review(self):
        self.input_pair('accent', 'éex', 'eée')

    def input_pair(self, journey, first, second):
        guest = r'''
import os, sys, tty
with open(sys.argv[1], 'xb', buffering=0) as record:
    tty.setraw(0)
    os.write(1, b'ready')
    while data := os.read(0, 256):
        record.write(data)
'''
        source = self.cli('open', '--', '/usr/bin/python3', '-c', guest, 'first')
        other = self.cli('split', source, 'right', '1', '--', '/usr/bin/python3', '-c', guest, 'second')
        for pane in (source, other):
            self.cli('wait-output', pane, '3', '--screen', 'ready')
        run_reader(self, journey, source, json.loads(self.cli('address', source))['tab'], other)
        self.assertEqual((self.root / 'first').read_text(), first)
        self.assertEqual((self.root / 'second').read_text(), second)
        for pane in (source, other):
            self.assertEqual(self.cli('capture', pane).strip(), 'ready')
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_arrange_group_announces_both_members_and_returns_to_original_writer(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=1\nnavigation.tab_labels="maps"\n')
        pane = self.cli('open', '--', '/bin/cat')
        right = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        bottom = self.cli('split', right, 'below', '2', '--', '/bin/cat')
        before = json.loads(self.cli('tabs'))['layout']
        run_reader(self, 'group', pane, right, bottom)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], before)
        self.assertEqual(self.cli('capture', pane), 'ab')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        for peer in (right, bottom):
            self.assertEqual(self.cli('capture', peer), '')

    def test_saved_address_focus_identifies_the_exact_occupant_without_announcing_private_ids(self):
        original = self.root / 'private-volume'
        original.mkdir()
        (original / '.envrc').write_text('touch unexpected\n')
        first = self.cli('open', '--cwd', original, '--purpose', 'private-purpose', '--', '/bin/cat')
        second = self.cli('split', first, 'right', '1', '--', '/bin/cat')
        places = [json.loads(self.cli('address', pane)) for pane in (first, second)]
        target = places[0]['target']
        owner = target['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        plan = json.loads(self.cli('recovery-folder', 'review', 'task:' + places[0]['task'], '--target', json.dumps(target), *guard))
        self.cli('recovery-folder', 'save', plan['review'], *guard, data=json.dumps(plan['request']).encode())
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        original.rename(self.root / 'unmounted')
        before = self.cli('saved'), self.cli('journal')
        run_reader(self, 'checkpoint', json.dumps(places))
        self.assertEqual((self.cli('saved'), self.cli('journal')), before)
        self.assertEqual([p.name for p in original.iterdir()], ['.envrc'])
        self.assertEqual(self.cli('list'), '[]')

    def test_docked_path_for_an_unnamed_split_survives_filtering_without_entering_it(self):
        origin = self.cli('open', '--purpose', 'Origin', '--', '/bin/cat')
        space = self.cli('space-new', 'Group')
        root = self.cli('open', '--space', space, '--', '/bin/cat')
        left = self.cli('split', root, 'left', '1', '--', '/bin/cat')
        upper = self.cli('split', root, 'above', '2', '--', '/bin/cat')
        lower = self.cli('split', left, 'below', '3', '--', '/bin/cat')
        positions = {root: 'Right › Bottom', left: 'Left › Top', upper: 'Right › Top', lower: 'Left › Bottom'}
        grants = {pane: self.status(pane)['grants'] for pane in positions}
        tab = json.loads(self.cli('address', root))['tab']
        run_reader(self, 'docked', origin, tab, json.dumps(positions))
        self.assertEqual(self.cli('capture', origin), 'ab')
        self.assertEqual({pane: self.status(pane)['grants'] for pane in positions}, grants)
        self.assertTrue(all(not self.cli('capture', pane) for pane in positions))

    def test_search_focus_tracks_duplicate_tasks_and_announces_a_moved_choice(self):
        source = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Group')
        twins = [self.cli('open', '--space', group, '--purpose', 'Twin', '--', '/bin/cat') for _ in range(2)]
        locations = [json.loads(self.cli('address', p)) for p in twins]
        original = [self.status(p)['grants'] for p in twins]
        destination = self.cli('space-new', 'Other')
        run_reader(self, 'search', source, json.dumps(locations), destination)
        self.assertEqual(self.cli('capture', source), 'ab')
        self.assertEqual(self.status(source)['grants']['writer']['generation'], '1')
        for pane, grants, space in zip(twins, original, (group, destination), strict=True):
            self.assertEqual(self.cli('capture', pane), '')
            self.assertEqual(self.status(pane)['grants'], grants)
            self.assertEqual(json.loads(self.cli('address', pane))['space'], space)

    def test_output_reader_hears_only_coverage_until_focusing_each_matching_terminal(self):
        source = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Group')
        twins = [self.cli('open', '--space', group, '--purpose', 'Twin', '--', '/bin/sh', '-c',
                          f'echo privatecontent{suffix}; exec /bin/cat') for suffix in ('one', 'two')]
        for p in twins:
            self.cli('wait-output', p, '3', '--screen', 'privatecontent')
        locations = [json.loads(self.cli('address', p)) for p in twins]
        grants = [self.status(p)['grants'] for p in twins]
        run_reader(self, 'output', source, json.dumps(locations))
        self.assertEqual(self.cli('capture', source), 'ab')
        self.assertEqual(self.status(source)['grants']['writer']['generation'], '1')
        self.assertEqual([self.status(p)['grants'] for p in twins], grants)
        self.assertEqual([self.cli('capture', p) for p in twins], ['privatecontentone', 'privatecontenttwo'])

    def test_process_coverage_omits_names_and_only_the_scoped_cell_reports_the_pid(self):
        private = self.root / 'privatepath'
        private.mkdir()
        pane = self.cli('open', '--purpose', 'PrivateWorker', '--cwd', private, '--', '/bin/cat')
        unopened = self.cli('space-new', 'Unopened')
        other = self.cli('open', '--space', unopened, '--purpose', 'Unrelated', '--', '/bin/cat')
        before = self.status(other)
        run_reader(self, 'processes', pane, str(self.status(pane)['pid']))
        self.assertEqual(self.cli('capture', pane), 'ab')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', other), '')
        self.assertEqual(self.status(other)['grants'], before['grants'])

    def test_bell_reader_can_mark_and_check_without_opening_output_or_taking_input(self):
        source = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Other')
        pane = self.cli('open', '--space', group, '--', '/bin/sh', '-c', r'printf "\007private-output"; read line')
        self.cli('wait-output', pane, '3', '--screen', 'private-output')
        before = self.status(pane)
        run_reader(self, 'bell-wait', source, json.dumps([json.loads(self.cli('address', pane))]))
        self.assertEqual(self.status(pane), before)
        self.assertEqual(self.cli('capture', source), 'ab')
        self.assertEqual(self.cli('capture', pane), 'private-output')

    def test_watch_tab_reader_knows_the_subscription_before_opening_the_first_event(self):
        self._read_watch('watch-tab', 1)

    def test_watch_reader_enters_the_exact_filtered_event_without_broadcasting_live_ids(self):
        self._read_watch('watch', 2)

    def _read_watch(self, journey, resizes):
        source = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Other')
        peers = [self.cli('open', '--space', group, '--purpose', 'private-purpose', '--', '/bin/cat') for _ in range(2)]
        places = [json.loads(self.cli('address', p)) for p in peers]
        grants = [self.status(p)['grants'] for p in peers]
        run_reader(self, journey, source, json.dumps(places), self.bin / 'gentrix')
        self.assertEqual(self.cli('capture', source), 'ab')
        self.assertEqual(self.status(source)['grants']['writer']['generation'], '1')
        for pane, initial in zip(peers, grants, strict=True):
            # Only explicit resizes take size control.
            after = self.status(pane)['grants']
            self.assertEqual(after['writer'], initial['writer'])
            self.assertEqual(after['size'], dict(owner=None, generation=str(int(initial['size']['generation']) + resizes)))
            self.assertEqual(self.cli('capture', pane), '')

    def test_actions_and_activity_focus_the_filtered_program_not_the_hidden_first_row(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=1\nappearance.density="Compact"\n')
        source = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Group')
        twins = [self.cli('open', '--space', group, '--', '/bin/cat') for _ in range(2)]
        locations = [json.loads(self.cli('address', p)) for p in twins]
        original = [self.status(p)['grants'] for p in twins]
        run_reader(self, 'activity', source, json.dumps(locations))
        self.assertEqual(self.cli('capture', source), 'ab')
        self.assertEqual(self.status(source)['grants']['writer']['generation'], '1')
        for pane, grants in zip(twins, original, strict=True):
            self.assertEqual(self.cli('capture', pane), '')
            self.assertEqual(self.status(pane)['grants'], grants)

    def test_tool_group_returns_reader_to_the_filtered_group_without_opening_a_tool(self):
        pane = self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        run_reader(self, 'tools', pane)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(self.cli('capture', pane), 'ab')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])

    def test_method_reader_enters_a_filtered_preview_then_returns_without_copying_or_acting(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=1\n[list_keys]\npalette_next="ctrl+j"\npalette_previous="ctrl+k"\n')
        pane = self.cli('open', '--purpose', 'private title', '--', '/bin/cat')
        peer = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        child = self.cli('split', peer, 'below', '2', '--', '/bin/cat')
        address, journal = self.cli('address', pane), self.cli('journal')
        run_reader(self, 'methods', pane)
        self.assertEqual(self.cli('capture', pane), 'ab')
        for other in (peer, child):
            self.assertEqual(self.cli('capture', other), '')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('address', pane), address)
        self.assertEqual(self.cli('journal'), journal)

    def test_reader_reports_exact_alternate_sequence_in_help_and_settings(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        text = 'schema=1\n[bindings]\n"ctrl+a"="leader.alternate"\n"leader f"="tab.rename"\n'
        path.write_text(text)
        pane = self.cli('open', '--', '/bin/cat')
        run_reader(self, 'alternate', pane)
        self.assertEqual(self.cli('capture', pane), 'ab')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(path.read_text(), text)

    def test_settings_reader_reaches_filtered_origins_and_shortcuts_without_running_them(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        text = 'schema=1\nnavigation.park_seconds=927\n[bindings]\n"ctrl+g"="split.right"\n'
        path.write_text(text)
        pane = self.cli('open', '--', '/bin/cat')
        run_reader(self, 'settings', pane)
        self.assertEqual(self.cli('capture', pane), 'ab')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        self.assertEqual(path.read_text(), text)
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def test_workspace_reader_distinguishes_equal_names_and_returns_without_adopting(self):
        for name in ('one', 'two'):
            (self.root / name / 'same').mkdir(parents=True)
        (self.root / 'alias').symlink_to('two/same')
        workspace = self.root / 'pair.code-workspace'
        folders = [{'path': name, 'name': 'Twin', 'ignored': 'not-for-review'} for name in ('one/same', 'two/same', 'alias')]
        folders.append({'name': 'not-for-review', 'path': 'https://not-for-review/folder'})
        workspace.write_text(json.dumps({'folders': folders, 'tasks': {'command': 'touch setup-ran'}}))
        pane = self.cli('open', '--', '/bin/cat')
        before = self.cli('projects')
        run_reader(self, 'folders', pane)
        self.assertEqual(self.cli('projects'), before)
        self.assertFalse((self.root / 'setup-ran').exists())
        self.assertEqual(self.cli('capture', pane), 'ab')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_large_map_announces_the_selected_duplicate_after_filter_and_return(self):
        source = self.cli('open', '--', '/bin/cat')
        path = self.root / 'library.json'
        path.write_text(json.dumps(dict(version=1, entries=[
            dict(id=f'{i:032x}', kind='local', name='Duplicate', order=i) for i in range(10000, 0, -1)])))
        token = json.loads(self.cli('map', 'preview', path))['review']
        self.cli('map', 'import', path, token)
        # Prepare a replacement library with the same labels but neither
        # the selected entry nor its immediate successor. Publish it mid-visit.
        book = self.root / 'state/gentrix-desktop/session-map'
        book.rename(self.root / 'large-map')
        path.write_text(json.dumps(dict(version=1, entries=[
            dict(id=f'{i:032x}', kind='local', name='Duplicate', order=i) for i in (17, 43)])))
        token = json.loads(self.cli('map', 'preview', path))['review']
        self.cli('map', 'import', path, token)
        book.rename(self.root / 'other-map')
        (self.root / 'large-map').rename(book)
        run_reader(self, 'map', source)
        self.assertEqual(self.cli('capture', source), 'ab')
        self.assertEqual(self.status(source)['grants']['writer']['generation'], '1')
        self.assertEqual(json.loads(self.cli('map', 'list'))['bindings'], {})

    def test_park_retires_the_tab_and_preserves_the_review_selection(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=1\nnavigation.status_order=["reviews"]\n')
        source = self.cli('open', '--', '/bin/cat')
        tab = json.loads(self.cli('address', source))['tab']
        before = self.status(source)
        run_reader(self, 'park', source, tab)
        self.assertEqual(self.cli('capture', source), 'abcd')
        after = self.status(source)
        for key in ('target', 'pid', 'size'):
            self.assertEqual(before[key], after[key])
        self.assertEqual(after['grants']['writer']['generation'], '2')
        self.assertEqual(after['grants']['size'], before['grants']['size'])
        recovered, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual((recovered['id'], recovered['revision']), (tab, '3'))
        self.assertIsNone(recovered.get('hold'))

    def test_more_tabs_keeps_the_readers_choice_and_announces_only_its_revision_and_loss(self):
        panes = [self.cli('open', '--', '/bin/cat') for _ in range(5)]
        tabs = [tab['id'] for tab in json.loads(self.cli('tabs'))['layout']['tabs']]
        destination = self.cli('space-new', 'Elsewhere')
        run_reader(self, 'overflow', panes[0], json.dumps([tabs, destination, panes[-1]]), str(self.bin / 'gentrix'))
        self.assertEqual(self.cli('capture', panes[0]), 'ab')
        layout = json.loads(self.cli('tabs'))['layout']['tabs']
        self.assertEqual([t['id'] for t in layout if t.get('space') == destination], [tabs[1], tabs[-1]])
        split, = layout[-1]['splits']
        other = split['target']['pane']
        self.assertEqual(self.status(other)['grants']['writer']['generation'], '0')
        self.assertTrue(all(not self.cli('capture', pane) for pane in panes[1:] + [other]))

    def test_placement_and_paused_input_are_announced_once_without_speaking_receipt_ids(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[bindings]\n"ctrl+g"="tab.new"\n')
        source = self.cli('open', '--purpose', 'Private launch', '--', '/bin/cat')
        before = self.status(source)
        run_reader(self, 'placement', source, json.loads(self.cli('address', source))['tab'])
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        branch, = tab['splits']
        self.assertEqual(tab['root'], before['target'])
        self.assertEqual(branch['anchor'], source)
        self.assertEqual(self.cli('capture', source), 'a')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.assertEqual(len(json.loads(self.cli('list'))), 2)
        for pane in (source, branch['target']['pane']):
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')

    def test_panel_toggles_switch_views_and_restore_original_writer(self):
        pane = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        run_reader(self, 'panels', pane)
        self.assertEqual(self.cli('capture', pane), 'ab')
        after = self.status(pane)
        self.assertEqual(after['target'], before['target'])
        self.assertEqual(after['grants']['size'], before['grants']['size'])
        self.assertEqual(after['grants']['writer']['generation'], '1')

    def test_guide_and_end_announce_once_without_reading_the_terminal(self):
        source = self.cli('open', '--', '/bin/cat')
        past = self.cli('open', '--', '/bin/sh', '-c', 'echo private-output; exit 23')
        self.cli('wait', past, '3')
        tab = json.loads(self.cli('address', past))['tab']
        self.cli('park', tab, '1', 'unlimited')
        run_reader(self, 'end', source, tab, past)
        self.assertEqual(json.loads(self.cli('guide'))['position'], 'shortcuts')
        ended, = [t for t in json.loads(self.cli('tabs'))['layout']['tabs'] if t['id'] == tab]
        receipt = json.loads(self.cli('inspect', ended['end']))['changed']
        self.assertEqual(receipt['stops'], [dict(pane=past, state='exited')])
        self.assertEqual(self.cli('capture', source), '')
        self.assertEqual(self.status(source)['grants']['writer']['generation'], '1')


def run_reader(case, *args):
    env = dict(case.env, QT_LINUX_ACCESSIBILITY_ALWAYS_ON='1', QT_QPA_PLATFORM='xcb', LIBGL_ALWAYS_SOFTWARE='1',
               GSETTINGS_BACKEND='memory', DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(case.root / 'no-system'),
               TMPDIR=str(case.root), PATH=os.environ['PATH'], PYTHONPATH=os.environ.get('PYTHONPATH', ''))
    if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
        env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve()) + '.atspi.png'
    if args[0] == 'accent':
        env['QT_IM_MODULE'] = 'compose'
    if args[0] == 'pinyin':
        root = Path(os.environ['GENTRIX_TEST_FCITX_PREFIX']).resolve()
        env.update(ACCESS_PREFIX=str(root), PATH=f"{root}/bin:{env['PATH']}", LD_LIBRARY_PATH=str(root / 'lib'),
                   QT_IM_MODULE='fcitx', XMODIFIERS='@im=fcitx', QT_PLUGIN_PATH=str(root / 'lib/qt6/plugins'),
                   FCITX_ADDON_DIRS=str(root / 'lib/fcitx5'), XDG_DATA_DIRS=f'{root}/share:/usr/share')
    sp.run(['dbus-run-session', '--config-file=' + str(LAB / 'session.conf'), '--', sys.executable,
            '-B', Path(__file__).resolve(), '--reader', case.bin / 'gentrix-qt', *args],
           cwd=case.root, env=env, check=True, timeout=30)


@contextmanager
def private_screen():
    from Xlib import display
    from types import SimpleNamespace
    # -displayfd is a readiness handshake with this child, not a probe for
    # any X server accepting connections at a guessed display number.
    number = str(1000 + os.getpid() % 30000)
    name = ':' + number
    auth = Path.cwd() / 'Xauthority'
    auth.touch(mode=0o600, exist_ok=False)
    os.environ['XAUTHORITY'] = str(auth)
    sp.run(['xauth', 'source', '-'], input=f'add {name} . {secrets.token_hex(16)}\n', text=True, check=True)
    with sp.Popen(['Xvfb', name, '-displayfd', '1', '-screen', '0', '1440x900x24', '-nolisten', 'tcp',
                   '-noreset', '-auth', auth], stdout=sp.PIPE) as server:
        try:
            if not select.select([server.stdout], [], [], 5)[0] or server.stdout.readline().decode().strip() != number:
                raise RuntimeError('private Xvfb did not acquire the requested display')
            conn = display.Display(name)
            os.environ['DISPLAY'] = name
            try:
                yield SimpleNamespace(conn=conn, root=conn.screen().root)
            finally:
                conn.close()
        finally:
            server.terminate()


def wait_for(check, what):
    deadline = time.monotonic() + 4
    while True:
        result = check()
        if result:
            return result
        if time.monotonic() >= deadline:
            raise AssertionError(what)
        time.sleep(0.02)


def focus_window(screen, prefix):
    from Xlib import X, error
    title = screen.conn.intern_atom('_NET_WM_NAME')

    def new_window():
        for window in reversed(screen.root.query_tree().children):
            try:
                name = window.get_full_property(title, X.AnyPropertyType)
                if name and name.value.decode().startswith(prefix) and window.get_attributes().map_state == X.IsViewable:
                    return window
            except error.BadWindow:  # transient window disappeared between X requests
                continue
    window = wait_for(new_window, prefix)
    window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    return window


def capture_desktop(screen, suffix):
    if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
        from PIL import Image
        from Xlib import X
        area = screen.root.get_geometry()
        pixels = screen.root.get_image(0, 0, area.width, area.height, X.ZPixmap, 0xffffffff)
        Image.frombytes('RGB', (area.width, area.height), pixels.data, 'raw', 'BGRX').save(capture + suffix)


def focused_cell(screen, bus, events, key, name):
    from input.probe import type_keys
    from observer import read_node
    events.drain()
    type_keys(screen, [key])

    def focused():
        for address, kind in events.drain():
            if kind == 'focused':
                node = read_node(bus, address)
                if node.name == name:
                    return node
    cell = wait_for(focused, (key, 'result cell focus', name))
    assert cell.selected and cell.focused and cell.showing, cell
    return cell


def group_journey(screen, desk, bus, source, right, bottom):
    from Xlib import X
    from input.probe import type_keys
    from observer import prop, read_node, scan

    def focused(name, role=None):
        return wait_for(lambda: next((a for a, n in scan(bus)[0].items()
                         if n.showing and n.focused and n.name == name and (not role or role == n.role)), None), name)

    terminal = focused('Terminal ' + source)
    wait_for(lambda: 'Input enabled' in prop(read_node(bus, terminal).obj, 'Accessible', 'Description'), 'writer grant')
    type_keys(screen, ['a'])
    wait_for(lambda: 'a' in read_node(bus, terminal).text, 'original input')
    type_keys(screen, ['F6'])
    tab = wait_for(lambda: next((n for n in scan(bus)[0].values() if n.showing and n.focused and
                                 n.name.startswith('Terminal · ')), None), 'named map without a painted label')
    description = prop(tab.obj, 'Accessible', 'Description')
    assert description.startswith('Tab 1 of 1') and source in description and tab.name[-6:] in description, description
    type_keys(screen, ['j'])
    focus_window(screen, 'Search · Local')
    query = focused('Search local tasks and spaces')
    assert read_node(bus, query).text == 'tab:' + description.split(' · ID ')[-1]
    wait_for(lambda: '3 destinations' in prop(read_node(bus, query).obj, 'Accessible', 'Description'), 'no implicit split')
    type_keys(screen, ['Escape'])
    desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    focused(tab.name)
    type_keys(screen, ['Shift_L+r'])
    focus_window(screen, 'Set divider share')
    share = focused('Left share')
    def outcome():
        return prop(read_node(bus, share).obj, 'Accessible', 'Description')
    assert 'Divider 2' in outcome() and 'Left / Right' in outcome(), outcome()
    type_keys(screen, ['Control_L+a', '5', '6'])
    wait_for(lambda: '56% / 44%' in outcome(), 'percentage preview on physical left')
    import dbus
    from input.probe import AT
    replay = wait_for(lambda: next((n for n in scan(bus)[0].values() if n.showing and n.name == 'Replay change'), None),
                      'replay preview without applying')
    assert 'No panes or terminals resize' in prop(replay.obj, 'Accessible', 'Description')
    actions = dbus.Interface(replay.obj, AT + 'Action')
    press = [a[0].lower() for a in actions.GetActions(timeout=1)].index('press')
    assert actions.DoAction(press, timeout=1)
    assert read_node(bus, share).focused and '56% / 44%' in outcome()
    type_keys(screen, ['Shift_L+Tab'])
    focused('Divider 2 · Left / Right', 'combo-box')
    type_keys(screen, ['Down', 'Tab'])
    share = focused('Top share')
    assert 'Divider 3' in outcome() and 'Top / Bottom' in outcome(), outcome()
    type_keys(screen, ['Escape'])
    desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    wait_for(lambda: read_node(bus, terminal).focused, 'return after sizing preview')
    type_keys(screen, ['F6', 'a'])
    focus_window(screen, 'Rearrange panes')
    type_keys(screen, ['Alt_L+a'])
    # Qt exposes the current value as the combo's name. Its popup list
    # item can also report focus while hidden; require the control itself.
    focused('Rotate tab clockwise', 'combo-box')
    type_keys(screen, ['Down', 'Down', 'Down', 'Alt_L+g'])
    group = focused('Divider 3 · 2 panes', 'combo-box')
    detail = prop(read_node(bus, group).obj, 'Accessible', 'Description')
    assert 'Divider 3' in detail and '2 panes' in detail and right in detail and bottom in detail and source not in detail, detail
    wait_for(lambda: any(n.showing and 'outlined group' in n.name for n in scan(bus)[0].values()), 'group preview')
    wait_for(lambda: any(n.showing and 'layout fits' in n.name and 'minimum' in n.name and 'px' in n.name
                         for n in scan(bus)[0].values()), 'local fit visible to the reader')
    capture_desktop(screen, '.group.png')
    type_keys(screen, ['Alt_L+p'])
    focus_window(screen, 'Compare pane paths')
    pick = focused(source, 'combo-box')
    paths = prop(read_node(bus, pick).obj, 'Accessible', 'Description')
    assert 'Revision 3\nDivider 2 · Left' in paths and 'Revision 4\nDivider 4 · Right' in paths, paths
    type_keys(screen, ['End'])
    pick = focused(bottom, 'combo-box')
    paths = prop(read_node(bus, pick).obj, 'Accessible', 'Description')
    assert 'Divider 2 · Right\nDivider 3 · Bottom' in paths and 'Divider 4 · Left\nDivider 3 · Bottom' in paths, paths
    type_keys(screen, ['Tab'])
    text = focused('Before and after pane positions')
    assert paths in read_node(bus, text).text
    type_keys(screen, ['Escape'])
    focus_window(screen, 'Rearrange panes')
    focused('Pane paths…')
    type_keys(screen, ['Escape'])
    desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    wait_for(lambda: read_node(bus, terminal).focused, 'return to original pane')
    type_keys(screen, ['b'])
    wait_for(lambda: 'ab' in read_node(bus, terminal).text, 'returned input')


def watch_journey(screen, bus, events, cli, locations, focused, scoped):
    from input.probe import type_keys
    from observer import prop, read_node, scan

    first, second = locations
    if scoped:
        type_keys(screen, [*'pane', 'Shift_L+semicolon', *second['target']['pane']])
    label = 'Watch tab…' if scoped else 'Watch…'
    watch = wait_for(lambda: next((a for a, n in scan(bus)[0].items()
                     if n.name == label and n.showing), None), 'Watch in Activity')
    for _ in range(16):
        type_keys(screen, ['Tab'])
        if read_node(bus, watch).focused:
            break
    assert read_node(bus, watch).focused
    if scoped:
        assert second['tab'] in prop(read_node(bus, watch).obj, 'Accessible', 'Description')
    type_keys(screen, ['space'])
    focus_window(screen, 'Watch · Tab ' + second['tab'][:10] if scoped else 'Watch · Local activity')
    query = focused('Filter loaded events by name, sequence, address, operation or review')
    command = wait_for(lambda: next((a for a, n in scan(bus)[0].items()
                       if n.name == 'Copy feed command' and n.showing), None), 'copy continuous feed')
    description = prop(read_node(bus, command).obj, 'Accessible', 'Description')
    assert (second['tab'] if scoped else 'All tabs') in description and 'local filter' in description, description
    assert first['tab'] not in description and 'private-purpose' not in description, description

    def count(value):
        wait_for(lambda: prop(read_node(bus, query).obj, 'Accessible', 'Description').startswith(value + ' loaded'), value)

    def resize(place, width):
        sp.check_output([cli, 'resize', place['target']['pane'], str(width), '31'], timeout=4)
        return json.loads(sp.check_output([cli, 'events'], timeout=4))['snapshot']['cursor']['sequence']

    def enter(key, sequence, place, width, matches):
        cell = focused_cell(screen, bus, events, key, sequence)
        scope = prop(cell.obj, 'Accessible', 'Description')
        assert scope.startswith(f'Program observation · Event {sequence} · Tab {place["tab"]}'), scope
        assert 'private-purpose' not in scope and f'{width} × 31' in scope, scope
        assert all(place['target'][k] in scope for k in ('pane', 'run')), scope
        tree = bus.get_object(*prop(cell.obj, 'Accessible', 'Parent'), introspect=False)
        assert prop(tree, 'Table', 'NRows') == matches
        assert prop(tree, 'Table', 'NSelectedRows') == 1

    count('0 of 0')
    events.drain()
    events.announcements.clear()
    a, b = resize(first, 93), resize(second, 94)
    if scoped:
        count('1 of 1')
        info = prop(read_node(bus, query).obj, 'Accessible', 'Description')
        assert second['tab'] in info and first['tab'] not in info and 'private-purpose' not in info, info
        enter('Down', b, second, 94, 1)
        capture_desktop(screen, '.watch-tab.png')
        events.drain()
        assert not events.announcements, events.announcements
        return
    count('2 of 2')
    for place, sequence, width in ((second, b, 94), (first, a, 93)):
        type_keys(screen, ['Control_L+a', *'pane', 'Shift_L+semicolon', *place['target']['pane']])
        count('1 of 2')
        enter('Down', sequence, place, width, 1)
        type_keys(screen, ['Up'])
        wait_for(lambda: read_node(bus, query).focused, 'return to Watch filter')
    resize(second, 95)
    count('1 of 3')
    last = resize(first, 96)
    count('2 of 4')
    enter('Down', a, first, 93, 2)
    enter('Down', last, first, 96, 2)
    capture_desktop(screen, '.watch.png')
    events.drain()
    assert not events.announcements, events.announcements
    type_keys(screen, ['Escape'])
    wait_for(lambda: read_node(bus, query).focused and not read_node(bus, query).text, 'Watch filter cleared')
    count('4 of 4')


def actions_journey(screen, desk, bus, events, source, journey, locations, cli):
    from Xlib import X
    from input.probe import type_keys
    from observer import prop, read_node, scan

    def focused(name):
        return wait_for(lambda: next((a for a, n in scan(bus)[0].items()
                         if n.name == name and n.focused), None), name)

    def description(node):
        return prop(node.obj, 'Accessible', 'Description')

    terminal = focused('Terminal ' + source)
    wait_for(lambda: 'Input enabled' in description(read_node(bus, terminal)), 'writer grant')
    type_keys(screen, ['a'])
    wait_for(lambda: 'a' in read_node(bus, terminal).text, 'original input')
    if journey == 'tools':
        type_keys(screen, ['Alt_L+t'])
        focus_window(screen, 'New tab')
        query = focused('Search all tools')
        type_keys(screen, [*'task'])
        group = 'Task views  ›'
        focused_cell(screen, bus, events, 'Down', group)
        type_keys(screen, ['Return'])
        focused('Search task views')
        type_keys(screen, [*'activity'])
        wait_for(lambda: read_node(bus, query).text == 'activity', 'inner filter')
        type_keys(screen, ['Escape'])
        wait_for(lambda: not read_node(bus, query).text, 'cleared inner filter')
        # Refiltering retires inner cells. Require a focus event on the
        # newly published outer cell, not the address from before Return.
        events.drain()
        type_keys(screen, ['Escape'])
        wait_for(lambda: read_node(bus, query).text == 'task', 'outer filter')
        address = focused(group)
        wait_for(lambda: (address, 'focused') in events.drain(), 'restored group cell focus')
        restored = read_node(bus, address)
        assert restored.selected and restored.focused and restored.showing, restored
        assert 'without creating a tab' in description(restored)
        capture_desktop(screen, '.tools-return.png')
        type_keys(screen, ['Escape', 'Escape'])
        desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        screen.conn.sync()
        wait_for(lambda: read_node(bus, terminal).focused, 'returned terminal')
        type_keys(screen, ['b'])
        wait_for(lambda: 'ab' in read_node(bus, terminal).text, 'returned input')
        return
    type_keys(screen, ['Control_L+Shift_L+p'])
    focus_window(screen, 'Search · Local')
    type_keys(screen, ['Shift_L+period'])
    focus_window(screen, 'Actions and settings')
    query = focused('Find an action or setting by name or shortcut')
    if journey == 'methods':
        type_keys(screen, [*'show', 'space', *'op', 'Return'])
        focus_window(screen, 'Show operation · Local')
        query = focused('Filter negotiated methods or syntax')
        type_keys(screen, [*'pane', 'period'])
        def current():
            node = read_node(bus, query)
            if node.focused and 'Down to review' in description(node):
                return description(node).split(' · ')[0]
        first = wait_for(current, 'first matching pane operation')
        type_keys(screen, ['Control_L+j'])
        wait_for(lambda: current() not in (None, first), 'second pane operation, filter keeps focus')
        type_keys(screen, ['Control_L+k'])
        wait_for(lambda: current() == first, 'back to first pane operation')
        for capability, label, effect in [('tab.inspect', 'Read or preview', 'park-review'),
                                          ('terminal.input', 'Syntax only', 'no undo')]:
            group, name = capability.split('.')
            type_keys(screen, ['Control_L+a', *group, 'period', *name])
            wait_for(lambda: current() == capability, capability)
            cell = focused_cell(screen, bus, events, 'Down', capability)
            detail = description(cell)
            assert detail.startswith('Not blocked · ' + label) and effect in detail, detail
            assert 'private title' not in detail, detail
            if capability == 'tab.inspect': capture_desktop(screen, '.methods.png')
            type_keys(screen, ['Up'])
            wait_for(lambda: read_node(bus, query).focused, 'method filter')
        type_keys(screen, ['Shift_L+Tab'])
        focused('Inspect this window’s layout and local controls')
        type_keys(screen, ['space'])
        focus_window(screen, 'Inspect this window · Local')
        tree = focused('Spaces, tabs, panes and controls in this window at inspection')
        observed = read_node(bus, tree).text
        assert source in observed and 'writer here' in observed and 'private title' not in observed, observed
        assert 'Divider 2 · 3 panes · 2 on incoming side' in observed and 'Divider 3 · 2 panes' in observed, observed
        type_keys(screen, ['Escape'])
        focus_window(screen, 'Show operation · Local')
        type_keys(screen, ['Escape'])
        desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        screen.conn.sync()
        wait_for(lambda: read_node(bus, terminal).focused, 'returned terminal')
        type_keys(screen, ['b'])
        wait_for(lambda: 'ab' in read_node(bus, terminal).text, 'returned input')
        return
    type_keys(screen, [*'leader', 'space', 'f'])
    files = focused_cell(screen, bus, events, 'Down', 'Files')
    assert description(files) == 'Action · files.open · Leader → F', description(files)
    type_keys(screen, ['Up'])
    wait_for(lambda: read_node(bus, query).focused, 'return from shortcut match')
    type_keys(screen, ['Control_L+a', *'acvty'])
    abbreviated = focused_cell(screen, bus, events, 'Down', 'Activity')
    assert description(abbreviated) == 'Action · activity · Abbreviation match', description(abbreviated)
    type_keys(screen, ['Up'])
    wait_for(lambda: read_node(bus, query).focused, 'return from abbreviation match')
    type_keys(screen, ['Control_L+a', *'activity'])
    action = focused_cell(screen, bus, events, 'Down', 'Activity')
    assert description(action) == 'Action · activity', description(action)
    type_keys(screen, ['Up'])
    wait_for(lambda: read_node(bus, query).focused, 'return to action filter')
    type_keys(screen, ['Return'])
    focus_window(screen, 'Activity · Local')
    query = focused('Filter local program activity')
    if journey in ('watch', 'watch-tab', 'bell-wait'):
        wait_for(lambda: 'Program 1 of' in description(read_node(bus, query)), 'published Activity snapshot')
        if journey == 'bell-wait':
            type_keys(screen, [*'pane', 'Shift_L+semicolon', *locations[0]['target']['pane']])
            def tab_to(name):
                for _ in range(16):
                    type_keys(screen, ['Tab'])
                    if any(n.name == name and n.focused for n in scan(bus)[0].values()):
                        return
                raise AssertionError(name)
            tab_to('Wait…')
            type_keys(screen, ['space'])
            focus_window(screen, 'Wait · Local activity')
            type_keys(screen, ['Home', *['Down'] * 5, 'Tab'])
            mark = focused('Mark bells')
            assert 'without playing a sound' in description(read_node(bus, mark))
            type_keys(screen, ['space'])
            wait_for(lambda: 'Bell count at mark: 1.' in description(read_node(bus, mark)), 'count at mark')
            tab_to('Check now')
            type_keys(screen, ['space'])
            wait_for(lambda: any(n.showing and 'Not observed at this check' in n.name for n in scan(bus)[0].values()), 'quiet after mark')
            assert not any(n.showing and 'private-output' in n.name for n in scan(bus)[0].values())
            capture_desktop(screen, '.wait-bells.png')
        else:
            watch_journey(screen, bus, events, cli, locations, focused, journey == 'watch-tab')
        type_keys(screen, ['Escape'])
        desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        screen.conn.sync()
        wait_for(lambda: read_node(bus, terminal).focused, 'returned terminal')
        type_keys(screen, ['b'])
        wait_for(lambda: 'ab' in read_node(bus, terminal).text, 'returned input')
        return
    type_keys(screen, [*'name', 'Shift_L+semicolon', *'group'])

    def preview(value):
        wait_for(lambda: read_node(bus, query).focused and
                 value in description(read_node(bus, query)), ('program preview', value))

    def choose(key, position):
        cell = focused_cell(screen, bus, events, key, 'No exit observed')
        detail = description(cell)
        expected = locations[position - 1]
        assert detail.startswith(f'Program {position} of 2 · Output Open · Open · Local · Group'), detail
        for value in (expected['space'], expected['tab'], 'task:' + expected['task'], expected['target']['pane']):
            assert value in detail, (value, detail)
        tree = bus.get_object(*prop(cell.obj, 'Accessible', 'Parent'), introspect=False)
        assert prop(tree, 'Table', 'NRows') == 2
        assert prop(tree, 'Table', 'NSelectedRows') == 1
        return tree

    preview('Program 1 of 2')
    type_keys(screen, ['Control_L+End'])
    preview('Program 2 of 2')
    choose('Down', 2)
    tree = choose('Home', 1)
    type_keys(screen, ['Up'])
    preview('Program 1 of 2')
    type_keys(screen, ['Control_L+a', *'space', 'Shift_L+semicolon', *locations[0]['space']])
    preview('No program selected')
    assert prop(tree, 'Table', 'NSelectedRows') == 0
    choose('Down', 1)
    capture_desktop(screen, '.activity-list.png')
    # The visible slot stays the same while the physical program changes.
    for expected in reversed(locations):
        type_keys(screen, ['Up'])
        wait_for(lambda: read_node(bus, query).focused, 'return to program filter')
        type_keys(screen, ['Control_L+a', *'task', 'Shift_L+semicolon', *expected['task']])
        preview('Program 1 of 1')
        cell = focused_cell(screen, bus, events, 'Down', 'No exit observed')
        detail = description(cell)
        assert 'task:' + expected['task'] in detail and expected['target']['pane'] in detail, detail
        assert prop(tree, 'Table', 'NRows') == 1
    type_keys(screen, ['Escape'])
    desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    wait_for(lambda: read_node(bus, terminal).focused, 'returned terminal')
    type_keys(screen, ['b'])
    wait_for(lambda: 'ab' in read_node(bus, terminal).text, 'returned input')


def settings_journey(screen, desk, bus, events, source, alternate):
    from Xlib import X
    from input.probe import type_keys
    from observer import prop, read_node, scan

    def find(name):
        return wait_for(lambda: next((a for a, n in scan(bus)[0].items() if n.name == name and n.showing), None), name)

    def description(address):
        return prop(read_node(bus, address).obj, 'Accessible', 'Description')

    terminal = find('Terminal ' + source)
    wait_for(lambda: read_node(bus, terminal).focused and 'Input enabled' in description(terminal), 'writer grant')
    type_keys(screen, ['a'])
    wait_for(lambda: 'a' in read_node(bus, terminal).text, 'original input')
    type_keys(screen, ['Control_L+space', 'Shift_L+slash'])
    focus_window(screen, 'Shortcut help')
    help_filter = find('Filter active shortcuts')
    wait_for(lambda: read_node(bus, help_filter).focused, 'live shortcuts filter')
    type_keys(screen, [*'detach'])
    wait_for(lambda: description(help_filter).startswith('1 matching '), 'detach shortcut')
    key = focused_cell(screen, bus, events, 'Down', 'ctrl+shift+w')
    assert prop(key.obj, 'Accessible', 'Description').startswith('window.close · ')
    type_keys(screen, ['Up', 'Control_L+a', *'reload'])
    wait_for(lambda: read_node(bus, help_filter).text == 'reload', 'refresh filter')
    key = focused_cell(screen, bus, events, 'Down', 'Unbound')
    assert 'Reload the local profile' in prop(key.obj, 'Accessible', 'Description')

    def check_sequence(field):
        type_keys(screen, ['Control_L+a', *'ctrl', 'Shift_L+equal', 'a', 'space', 'f'])
        wait_for(lambda: read_node(bus, field).text == 'ctrl+a f' and description(field).startswith('1 matching '),
                 'exact alternate sequence')
        key = focused_cell(screen, bus, events, 'Down', 'Ctrl+A → F')
        detail = prop(key.obj, 'Accessible', 'Description')
        assert detail.startswith('tab.rename · ') and detail.endswith(' · profile'), detail
        type_keys(screen, ['Up'])
        wait_for(lambda: read_node(bus, field).focused, 'return to sequence filter')

    if alternate:
        type_keys(screen, ['Up'])
        wait_for(lambda: read_node(bus, help_filter).focused, 'return to help filter')
        check_sequence(help_filter)
        capture_desktop(screen, '.help-alternate.png')
    type_keys(screen, ['Escape'])
    desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    wait_for(lambda: read_node(bus, terminal).focused, 'terminal after shortcut help')
    type_keys(screen, ['Control_L+comma'])
    focus_window(screen, 'Settings · Profile')
    settings = find('Search keys, values and origins')
    wait_for(lambda: read_node(bus, settings).focused, 'settings filter')
    if not alternate:
        type_keys(screen, [*'zzzz'])
        wait_for(lambda: description(settings) == 'No matches', 'no settings')
        type_keys(screen, ['Down', 'Control_L+a', *'park', 'Shift_L+minus', *'seconds'])
        wait_for(lambda: description(settings).startswith('1 matching '), 'one setting')
        item = focused_cell(screen, bus, events, 'Down', 'navigation.park_seconds')
        assert prop(item.obj, 'Accessible', 'Description') == 'Origin · profile'
        tree = bus.get_object(*prop(item.obj, 'Accessible', 'Parent'), introspect=False)
        assert prop(tree, 'Table', 'NRows') == 1
        type_keys(screen, ['Up'])
        wait_for(lambda: read_node(bus, settings).focused, 'return to setting filter')
    type_keys(screen, ['Control_L+Tab'])
    shortcuts = find('Search shortcuts, actions and conflicts')
    for _ in range(7):
        if read_node(bus, shortcuts).focused:
            break
        type_keys(screen, ['Tab'])
    assert read_node(bus, shortcuts).focused
    if alternate:
        check_sequence(shortcuts)
        capture_desktop(screen, '.settings-alternate.png')
    else:
        type_keys(screen, [*'ctrl', 'Shift_L+equal', 'g'])
        wait_for(lambda: description(shortcuts).startswith('1 matching '), 'one shortcut')
        key = focused_cell(screen, bus, events, 'Down', 'ctrl+g')
        detail = prop(key.obj, 'Accessible', 'Description')
        assert detail.startswith('split.right · ') and detail.endswith(' · profile'), detail
        capture_desktop(screen, '.profile-filter.png')
        type_keys(screen, ['Up'])
        wait_for(lambda: read_node(bus, shortcuts).focused, 'return to shortcut filter')
    type_keys(screen, ['Escape'])
    desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    wait_for(lambda: read_node(bus, terminal).focused, 'returned terminal')
    type_keys(screen, ['b'])
    wait_for(lambda: 'ab' in read_node(bus, terminal).text, 'returned input')


def search_journey(screen, desk, bus, events, binary, source, locations, destination):
    from Xlib import X
    from input.probe import type_keys
    from observer import prop, read_node, scan

    terminal = wait_for(lambda: next((a for a, n in scan(bus)[0].items()
                        if n.name == 'Terminal ' + source and n.focused), None), 'initial terminal')
    wait_for(lambda: 'Input enabled' in prop(read_node(bus, terminal).obj, 'Accessible', 'Description'), 'writer grant')
    type_keys(screen, ['a'])
    wait_for(lambda: 'a' in read_node(bus, terminal).text, 'original input')
    type_keys(screen, ['Control_L+space', 'Shift_L+t'])
    focus_window(screen, 'Switch task · Local')
    quick = wait_for(lambda: next((a for a, n in scan(bus)[0].items()
                     if n.name == 'Filter open tasks across local spaces' and n.focused), None), 'switch query')
    type_keys(screen, [*'twin'])
    wait_for(lambda: 'Result 1 of 2' in prop(read_node(bus, quick).obj, 'Accessible', 'Description'), 'two quick matches')
    focused_cell(screen, bus, events, 'Down', 'Twin')
    for key in ('2', '1'):
        cell = focused_cell(screen, bus, events, key, 'Twin')
        detail = prop(cell.obj, 'Accessible', 'Description')
        assert detail.startswith(f'Result {key} of 2') and locations[int(key) - 1]['target']['pane'] in detail, detail
    capture_desktop(screen, '.switch-numbers.png')
    type_keys(screen, ['Escape'])
    desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    wait_for(lambda: read_node(bus, terminal).focused, 'cancelled switch')
    type_keys(screen, ['Control_L+Shift_L+p'])
    focus_window(screen, 'Search · Local')
    query = wait_for(lambda: next((a for a, n in scan(bus)[0].items()
                     if n.name == 'Search local tasks and spaces' and n.focused), None), 'focused search field')
    type_keys(screen, [*'twin', 'Left', 'Left', 'Control_L+k'])
    wait_for(lambda: read_node(bus, query).text == 'tw', 'field cut')
    type_keys(screen, ['Control_L+y'])
    wait_for(lambda: read_node(bus, query).text == 'twin' and 'Result 1 of 2' in
             prop(read_node(bus, query).obj, 'Accessible', 'Description'), 'restored query and first preview')

    def choose(key, position):
        cell = focused_cell(screen, bus, events, key, 'Twin')
        detail = prop(cell.obj, 'Accessible', 'Description')
        expected = locations[position - 1]
        assert detail.startswith(f'Result {position} of 2 · Local · Group · Open'), detail
        for value in (expected['space'], expected['tab'], 'task:' + expected['task'], expected['target']['pane']):
            assert value in detail, (value, detail)
        tree = bus.get_object(*prop(cell.obj, 'Accessible', 'Parent'), introspect=False)
        assert prop(tree, 'Table', 'NRows') == 2
        return tree

    choose('Down', 1)
    type_keys(screen, ['Up'])
    wait_for(lambda: read_node(bus, query).focused, 'return to search field')
    for expected in reversed(locations):
        text = 'task:' + expected['task']
        type_keys(screen, ['Control_L+a', *'task', 'Shift_L+semicolon', *expected['task']])
        wait_for(lambda: read_node(bus, query).text == text and 'Result 1 of 1' in
                 prop(read_node(bus, query).obj, 'Accessible', 'Description'), 'one exact twin')
        cell = focused_cell(screen, bus, events, 'Down', 'Twin')
        detail = prop(cell.obj, 'Accessible', 'Description')
        assert text in detail and expected['target']['pane'] in detail, detail
        type_keys(screen, ['Up'])
        wait_for(lambda: read_node(bus, query).focused, 'return from exact twin')
    type_keys(screen, ['Control_L+a', *'label', 'Shift_L+semicolon', 'Shift_L+t', *'win'])
    wait_for(lambda: read_node(bus, query).text == 'label:Twin' and
             'No destination selected · Ambiguous purpose · 2 matches' in
             prop(read_node(bus, query).obj, 'Accessible', 'Description'), 'explicit choice required')
    type_keys(screen, ['F1'])
    focus_window(screen, 'Explain address · Local')
    scope = wait_for(lambda: next((a for a, n in scan(bus)[0].items()
                     if n.name == 'Filter address matches by ID or state' and n.focused), None), 'address filter')
    wait_for(lambda: '2 of 2 tasks' in prop(read_node(bus, scope).obj, 'Accessible', 'Description'), 'both matching tasks')
    item = focused_cell(screen, bus, events, 'Down', 'open')
    identity = prop(item.obj, 'Accessible', 'Description')
    (summary, report), = events.announcements
    assert report == '2 of 2 tasks · All spaces and states, including removed panes. No output read.', report
    assert read_node(bus, summary).name == report
    assert locations[0]['task'] in identity and locations[0]['target']['pane'] in identity and 'Twin' not in identity, identity
    type_keys(screen, ['Escape'])
    focus_window(screen, 'Search · Local')
    wait_for(lambda: read_node(bus, query).focused and read_node(bus, query).text == 'label:Twin', 'unchanged query on cancel')
    choose('Down', 1)
    tree = choose('End', 2)
    capture_desktop(screen, '.search.png')
    # Move only the selected twin from another client. The dialog remains
    # focused; the former row number must not authorize the new location.
    def cli(*args):
        return json.loads(sp.check_output([Path(binary).with_name('gentrix'), *args], timeout=4))
    moving = locations[1]
    plan = cli('move-review', moving['tab'], moving['tabRevision'], destination)
    cli('move', moving['tab'], moving['tabRevision'], moving['space'], destination, plan['layout'])
    events.drain()
    type_keys(screen, ['F5'])
    def loss():
        events.drain()
        return events.announcements[1:]
    (label, message), = wait_for(loss, 'lost choice announcement')
    assert message == 'Previous destination unavailable · No replacement selected.', message
    assert read_node(bus, label).name == message
    assert prop(tree, 'Table', 'NSelectedRows') == 0
    assert not read_node(bus, terminal).focused
    capture_desktop(screen, '.search-lost.png')
    type_keys(screen, ['Return'])
    choose('Home', 1)
    assert events.announcements == [(summary, report), (label, message)]
    type_keys(screen, ['Escape'])
    desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    wait_for(lambda: read_node(bus, terminal).focused, 'returned terminal')
    type_keys(screen, ['b'])
    wait_for(lambda: 'ab' in read_node(bus, terminal).text, 'returned input')


def map_journey(screen, desk, bus, events, source):
    from Xlib import X
    from input.probe import type_keys
    from observer import prop, read_node, scan

    # Scan only the desk. A virtual library has 60,000 cells; follow event
    # addresses rather than recursively materializing every accessible object.
    terminal = wait_for(lambda: next((a for a, n in scan(bus)[0].items()
                        if n.name == 'Terminal ' + source and n.focused), None), 'initial terminal')
    wait_for(lambda: 'Input enabled' in prop(read_node(bus, terminal).obj, 'Accessible', 'Description'), 'writer grant')
    type_keys(screen, ['a'])
    wait_for(lambda: 'a' in read_node(bus, terminal).text, 'original input')

    type_keys(screen, ['Control_L+Shift_L+p'])
    focus_window(screen, 'Search · Local')
    type_keys(screen, ['Shift_L+period'])
    focus_window(screen, 'Actions and settings')
    type_keys(screen, ['m', 'a', 'p'])
    events.drain()
    type_keys(screen, ['Return'])
    focus_window(screen, 'Search · Import map')
    wait_for(lambda: any(kind == 'selected' for _, kind in events.drain()), 'initial map selection')

    def move(key, number, position, count):
        events.drain()
        type_keys(screen, [key])
        def target():
            for address, kind in events.drain():
                if kind == 'focused':
                    node = read_node(bus, address)
                    if node.name == 'Duplicate':
                        return node
        cell = wait_for(target, (key, 'map cell focus', position))
        assert cell.focused and cell.showing and cell.selected, (key, cell)
        description = prop(cell.obj, 'Accessible', 'Description')
        assert description == f'Entry {position} of {count} · Unresolved · no bookmark · ID {number:032x}', description
        tree = bus.get_object(*prop(cell.obj, 'Accessible', 'Parent'), introspect=False)
        assert prop(tree, 'Table', 'NRows') == count

    move('End', 10000, 10000, 10000)
    move('Home', 1, 1, 10000)
    move('End', 10000, 10000, 10000)
    type_keys(screen, ['Control_L+f', *'1388'])  # hexadecimal ID of entry 5,000
    move('Return', 5000, 1, 1)
    move('Escape', 5000, 5000, 10000)
    capture_desktop(screen, '.map.png')
    Path('other-map').replace(Path(os.environ['XDG_STATE_HOME']) / 'gentrix-desktop/session-map')
    events.drain()
    type_keys(screen, ['F5'])
    def notified():
        events.drain()
        return events.announcements
    wait_for(notified, 'missing bookmark selection announcement')
    (label, message), = events.announcements
    assert message == 'Previous entry unavailable or hidden. Choose an entry to continue.', message
    assert read_node(bus, label).name == message
    capture_desktop(screen, '.map-lost.png')
    move('Home', 17, 1, 2)
    move('Down', 43, 2, 2)
    assert events.announcements == [(label, message)]
    type_keys(screen, ['Escape'])
    desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    wait_for(lambda: read_node(bus, terminal).focused, 'returned terminal')
    type_keys(screen, ['b'])
    wait_for(lambda: 'ab' in read_node(bus, terminal).text, 'returned input')


def focus_journey(screen, bus, events, current, press, find, return_to_desk, announcements):
    import dbus
    from Xlib import X
    from input.probe import AT, Atspi, type_keys
    from observer import prop, read_node, scan

    type_keys(screen, ['a'])
    wait_for(lambda: 'a' in current().text, 'original draft')
    press('Focus', 'toggle')
    exit_button = find('Exit Focus')
    wait_for(lambda: read_node(bus, exit_button).focused and not current().showing, 'private empty desk')
    press('Sessions…')
    work = focus_window(screen, 'Work · Local Gents sessions')
    press('Gather all sessions…')
    focus_window(screen, 'Gather · All local Gents sessions')
    wait_for(lambda: any(n.showing and n.name == 'alpha' for n in scan(bus)[0].values()), 'Gents listing')
    type_keys(screen, ['Control_L+f', *'alpha'])
    cell = focused_cell(screen, bus, events, 'Down', 'alpha')
    description = prop(cell.obj, 'Accessible', 'Description')
    assert description.startswith('Read-only session 1 of 1') and 'Focus: Not linked' in description, description
    assert 'private-session-message' not in description
    type_keys(screen, ['space'])
    flags = dbus.Interface(cell.obj, AT + 'Accessible').GetState(timeout=1)[0]
    assert flags & (1 << int(Atspi.StateType.CHECKED)), flags
    press('Add to Focus · 1')
    wait_for(lambda: any('1 added' in message for message in announcements()), 'announced one new reader')
    assert 'Focus: Kept' in prop(cell.obj, 'Accessible', 'Description')
    assert not any('private-session-message' in message for message in announcements())
    capture_desktop(screen, '.gather.png')
    press('Release')
    wait_for(lambda: not any(n.showing and n.name == 'Release' for n in scan(bus)[0].values()), 'Gather closed')
    work.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    press('Close')
    wait_for(lambda: not any(n.showing and n.name == 'Gather all sessions…' for n in scan(bus)[0].values()), 'Work closed')
    return_to_desk()
    prefix = 'Sources at addition and exact identity of '
    def readers():
        return [addr for addr, node in scan(bus)[0].items() if node.showing and node.name.startswith(prefix)]
    address, = wait_for(readers, 'one retained reader')
    reader = read_node(bus, address)
    assert reader.name.startswith(prefix + 'alpha · ') and reader.text.startswith('Session: alpha\n'), reader
    assert 'private-session-message' not in reader.text and not current().showing
    flags = dbus.Interface(reader.obj, AT + 'Accessible').GetState(timeout=1)[0]
    assert not flags & (1 << int(Atspi.StateType.EDITABLE)), flags
    assert dbus.Interface(reader.obj, AT + 'Component').GrabFocus(timeout=1)
    wait_for(lambda: read_node(bus, address).focused, 'Focus reader keyboard focus')
    type_keys(screen, ['Control_L+a', 'x'])
    wait_for(lambda: read_node(bus, address).selection() == [0, len(reader.text)], 'read-only selection')
    assert read_node(bus, address).text == reader.text
    capture_desktop(screen, '.focus.png')
    type_keys(screen, ['Escape'])
    wait_for(lambda: current().focused and current().showing, 'original writer after Escape')
    press('Focus · 1', 'toggle')
    wait_for(lambda: read_node(bus, address).showing, 'same reader retained')
    assert read_node(bus, address).selection() == [0, len(reader.text)]
    press('Remove ' + reader.name.removeprefix(prefix) + ' from Focus only')
    wait_for(lambda: current().focused and current().showing, 'removing final reader restores writer')
    type_keys(screen, ['b'])
    wait_for(lambda: 'ab' in current().text, 'keystrokes reached only the writer')


def review_journey(screen, desk, bus, events, journey, source, tab, ended_pane=None):
    import dbus
    from Xlib import X
    from input.probe import AT, Atspi, type_keys
    from observer import prop, read_node, scan

    def find(name):
        def match():
            matches = [a for a, n in scan(bus)[0].items() if n.showing and n.name == name]
            if len(matches) == 1:
                return matches[0]
        return wait_for(match, name)

    def press(name, action='press'):
        node = read_node(bus, find(name))
        access = dbus.Interface(node.obj, AT + 'Accessible')
        wait_for(lambda: access.GetState(timeout=1)[0] & (1 << int(Atspi.StateType.ENABLED)), name + ' enabled')
        actions = dbus.Interface(node.obj, AT + 'Action')
        names = [a[0].lower() for a in actions.GetActions(timeout=1)]
        assert action in names, (name, names)
        assert actions.DoAction(names.index(action), timeout=1), name

    def return_to_desk():
        # Supply the X window manager's role only, never choose a child.
        desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        screen.conn.sync()

    def announcements():
        events.drain()
        return [message for _, message in events.announcements]

    def expect(messages):
        wait_for(lambda: len(announcements()) >= len(messages), messages)
        assert announcements() == messages, events.announcements
        address, message = events.announcements[-1]
        assert message in read_node(bus, address).name, (address, message)

    if journey == 'checkpoint':
        first, second = json.loads(source)
        press('Interrupted layout')
        focus_window(screen, 'Interrupted layout')
        query = find('Find saved pane by address')
        preview = find('Saved identity and placement')
        events.drain()
        events.announcements.clear()
        # Both filters leave exactly one visible child in the same slot.
        for place, side in ((second, 'right'), (first, 'Root')):
            target = place['target']
            pane = target['pane']
            type_keys(screen, ['Control_L+f'])
            wait_for(lambda: read_node(bus, query).focused, 'checkpoint address field')
            type_keys(screen, [*'pane', 'Shift_L+semicolon', *pane])
            wait_for(lambda: 'Choose a saved item' in read_node(bus, preview).text, 'no substitute')
            cell = focused_cell(screen, bus, events, 'Return', f'Pane {pane[:8]} · {side}')
            detail = prop(cell.obj, 'Accessible', 'Description')
            assert detail.startswith('Saved pane · Read only') and 'private-purpose' not in detail, detail
            for identity in [place['task'], place['tab'], place['space'], target['run'], pane]:
                assert identity in detail, detail
            assert pane in read_node(bus, preview).text
        messages = announcements()
        assert '1 saved pane' in messages and all('private-purpose' not in m and
            not any(p['target']['pane'][:8] in m or p['task'][:8] in m for p in (first, second)) for m in messages), messages
        capture_desktop(screen, '.saved-address.png')
        press('Check recovery evidence…')
        card = focus_window(screen, 'Recovery evidence · Local')
        press('Recovery folder…')
        focus_window(screen, 'Recovery folder · Local host')
        location = find('Private recovery folder and original task')
        find('Check now')
        assert first['task'] in read_node(bus, location).text and 'private-volume' in read_node(bus, location).text
        events.drain()
        events.announcements.clear()
        folder = Path('private-volume')
        missing = 'Folder missing. Check the mount, then check again. No directory created.'
        wrong = 'Different directory at the saved path. No substitute selected.'
        matched = 'Matches the saved location. Nothing started.'
        type_keys(screen, ['F5'])
        expect([missing])
        assert not folder.exists()
        folder.mkdir()
        press('Check now')
        expect([missing, wrong])
        assert not any(n.showing and n.name == 'Check one file…' for n in scan(bus)[0].values())
        folder.rmdir()
        Path('unmounted').rename(folder)
        type_keys(screen, ['F5'])
        expect([missing, wrong, matched])
        find('Check one file…')
        capture_desktop(screen, '.verified-folder.png')
        type_keys(screen, ['Escape'])
        card.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        screen.conn.sync()
        type_keys(screen, ['Escape'])
        focus_window(screen, 'Interrupted layout')
        type_keys(screen, ['Escape'])
        wait_for(lambda: not read_node(bus, query).text, 'address cleared before close')
        assert 'Choose a saved item' in read_node(bus, preview).text
        return

    terminal = find('Terminal ' + source)
    def current():
        return read_node(bus, terminal)
    def mode():
        return prop(current().obj, 'Accessible', 'Description')
    wait_for(lambda: current().focused and 'Input enabled' in mode(), 'writer ready')
    if journey == 'focus':
        return focus_journey(screen, bus, events, current, press, find, return_to_desk, announcements)
    if journey == 'overflow':
        ids, destination, pane = json.loads(tab)
        cli = ended_pane
        def move(ident, revision):
            plan = json.loads(sp.check_output([cli, 'move-review', ident, revision, destination], timeout=4))
            sp.check_output([cli, 'move', ident, revision, plan['source'], destination, plan['layout']], timeout=4)
        type_keys(screen, ['a'])
        wait_for(lambda: 'a' in current().text, 'original draft')
        desk.configure(width=1000)
        screen.conn.sync()
        type_keys(screen, ['F6', 'Next'])

        def row(ident, prefix=''):
            return next((a for a, n in scan(bus)[0].items() if n.showing and n.name.startswith(prefix)
                         and n.name.endswith(' · ' + ident)), None)
        nearest = wait_for(lambda: row(ids[1]), 'first hidden tab')
        wait_for(lambda: read_node(bus, nearest).focused and read_node(bus, nearest).selected, 'nearest highlighted')
        parent = prop(read_node(bus, nearest).obj, 'Accessible', 'Parent')
        assert read_node(bus, parent).name == 'Hidden on the right at opening · Nearest first'
        assert not current().focused and 'a' in current().text
        type_keys(screen, ['Escape', 'm', 'End'])
        selected = wait_for(lambda: row(ids[-1]), 'highlighted original ID')
        wait_for(lambda: read_node(bus, selected).focused and read_node(bus, selected).selected, 'last tab highlighted')
        listing = prop(read_node(bus, selected).obj, 'Accessible', 'Parent')
        def description():
            return prop(read_node(bus, listing).obj, 'Accessible', 'Description')
        wait_for(lambda: 'tabs hidden' in description(), 'narrow strip count')
        desk.configure(width=2300)
        screen.conn.sync()
        wait_for(lambda: description().startswith('All tabs visible'), 'wide strip count')
        desk.configure(width=1000)
        screen.conn.sync()
        wait_for(lambda: 'tabs hidden' in description(), 'overflow restored')
        move(ids[1], '1')
        wait_for(lambda: row(ids[1], 'Unavailable'), 'neighbor unavailable')
        assert read_node(bus, selected).focused and not announcements()
        sp.check_output([cli, 'split', pane, 'right', '1', '--', '/bin/cat'], timeout=4)
        wait_for(lambda: row(ids[-1], 'Updated'), 'revised split')
        wait_for(announcements, 'announced current layout change')
        assert read_node(bus, selected).focused
        move(ids[-1], '2')
        wait_for(lambda: row(ids[-1], 'Unavailable'), 'chosen tab unavailable')
        wait_for(lambda: len(announcements()) == 2, 'announced highlighted loss')
        assert announcements() == ['Highlighted tab layout updated. Review before opening.',
                                   'Highlighted tab unavailable. Choose another tab or press Escape.'], events.announcements
        type_keys(screen, ['Return'])
        assert read_node(bus, selected).showing and current().showing and not current().focused
        capture_desktop(screen, '.unavailable-tab.png')
        type_keys(screen, ['Escape', 'Escape'])
        wait_for(lambda: current().focused, 'original writer after dismissal')
        type_keys(screen, ['b'])
        wait_for(lambda: 'ab' in current().text, 'continued draft after tab loss')
        return
    if journey == 'docked':
        type_keys(screen, ['a'])
        wait_for(lambda: 'a' in current().text, 'original draft')
        type_keys(screen, ['Control_L+Shift_L+p'])
        focus_window(screen, 'Search · Local')
        query = find('Search local tasks and spaces')
        preview = find('Destination preview')
        positions = json.loads(ended_pane)
        type_keys(screen, list('group'))
        wait_for(lambda: 'Result 1 of 4' in prop(read_node(bus, query).obj, 'Accessible', 'Description'), 'one split tab')
        for number, (pane, route) in enumerate(positions.items(), 1):
            cell = focused_cell(screen, bus, events, 'Down', 'Terminal')
            detail = prop(cell.obj, 'Accessible', 'Description')
            assert detail.startswith(f'Result {number} of 4') and tab in detail and pane in detail, detail
            assert 'Docked: ' + route in detail and 'Docked: ' + route in read_node(bus, preview).text, detail
        capture_desktop(screen, '.docked-search.png')
        type_keys(screen, ['Up'] * len(positions))
        wait_for(lambda: read_node(bus, query).focused, 'back to filter')
        type_keys(screen, ['Control_L+a', *'pane', 'Shift_L+semicolon', *pane])
        wait_for(lambda: 'Result 1 of 1' in prop(read_node(bus, query).obj, 'Accessible', 'Description'), 'only one sibling matches')
        cell = focused_cell(screen, bus, events, 'Down', 'Terminal')
        detail = prop(cell.obj, 'Accessible', 'Description')
        assert pane in detail and 'Docked: Left › Bottom' in detail, detail
        type_keys(screen, ['Escape'])
        return_to_desk()
        wait_for(lambda: current().focused, 'original writer')
        type_keys(screen, ['b'])
        wait_for(lambda: 'ab' in current().text, 'original draft continued')
        return
    if journey == 'placement':
        type_keys(screen, ['a'])
        wait_for(lambda: 'a' in current().text, 'original draft')
        type_keys(screen, ['Control_L+g'])
        wait_for(announcements, 'tab placement')
        assert announcements() == ['New tab placed.'], events.announcements

        def shell():
            return next((a for a, n in scan(bus)[0].items() if a != terminal and n.showing and n.focused
                         and n.name.startswith('Terminal ') and 'Input enabled' in prop(n.obj, 'Accessible', 'Description')), None)
        other = wait_for(shell, 'focused new writer')
        assert not current().showing
        type_keys(screen, ['F6', 't'])
        focus_window(screen, 'Move pane to tab')
        stay = find('Move only')
        follow = find('Move and follow')
        for address, detail in ((stay, 'choose where to type'), (follow, 'confirming its new location')):
            assert detail in prop(read_node(bus, address).obj, 'Accessible', 'Description')
        press('Move only')
        # The X server has no window manager: deliberately withhold
        # activation until the move has already reached the desk.
        wait_for(lambda: current().showing and read_node(bus, other).showing, 'merged terminals')
        assert announcements() == ['New tab placed.'], events.announcements
        return_to_desk()
        capture_desktop(screen, '.paused-move.png')
        receipts = [(a, n.name) for a, n in scan(bus)[0].items() if n.showing and 'Pane moved' in n.name]
        assert len(receipts) == 1 and 'Operation ' in receipts[0][1], receipts
        expect(['New tab placed.', 'Pane moved · Input paused here. Select a pane or press F6'])
        assert events.announcements[-1][0] == receipts[0][0]
        assert not current().focused and not read_node(bus, other).focused
        type_keys(screen, list('notinput'))
        type_keys(screen, ['F6'])
        surviving_tab = find('Terminal · ' + tab[:6])
        wait_for(lambda: read_node(bus, surviving_tab).focused, 'F6 reaches the surviving tab')
        assert 'notinput' not in read_node(bus, other).text
        assert len(announcements()) == 2
        return
    if journey == 'pressure':
        cli, inode = tab, ended_pane
        type_keys(screen, ['a'])
        wait_for(lambda: 'a' in current().text, 'initial draft')
        # Keep this build within its small private scope for the actual
        # pressure sampler's dwell period. Never simulate a desktop event.
        deadline = time.monotonic() + 14
        while not announcements() and time.monotonic() < deadline:
            time.sleep(.05)
        expect(['Memory pressure · 1'])
        alert = events.announcements[0][0]
        def label():
            return read_node(bus, alert).name
        assert 'Build group ' + inode in label() and 'Near reclaim threshold' in label(), label()
        assert current().focused
        capture_desktop(screen, '.memory-warning.png')
        keeper = json.loads(sp.check_output([cli, 'build-gate'], timeout=2))['instance']
        for version, action in enumerate(('defer', 'allow')):
            sp.run([cli, 'build-gate', action, str(version), '--instance', keeper['boot'], keeper['keeper']],
                   check=True, timeout=2, stdout=sp.DEVNULL)
            wait_for(lambda: ('New Gentrix builds deferred' in label()) == (action == 'defer'), action)
            assert announcements() == ['Memory pressure · 1'] and current().focused, events.announcements
        press(label())
        focus_window(screen, 'Memory warnings · Local')
        affected = find('Memory warnings by scope')
        wait_for(lambda: read_node(bus, affected).focused, 'pressure rows focused')
        # Return only the build's private allocation, not the build itself.
        # The keeper should publish relief for the existing group, not its loss.
        Path('release-charge').touch()
        expect(['Memory pressure · 1', 'Memory easing · 1'])
        assert events.announcements[-1][0] != alert and read_node(bus, affected).focused
        assert 'Recovering' in label() and 'Build group ' + inode in label(), label()
        capture_desktop(screen, '.memory-easing.png')
        type_keys(screen, ['Escape'])
        return_to_desk()
        wait_for(lambda: current().focused, 'writer focus after memory review')
        type_keys(screen, ['b'])
        wait_for(lambda: 'ab' in current().text, 'uninterrupted draft')
        return
    if journey == 'output':
        first, second = json.loads(tab)
        type_keys(screen, ['a'])
        wait_for(lambda: 'a' in current().text, 'original draft')
        type_keys(screen, ['Control_L+Shift_L+p'])
        search = focus_window(screen, 'Search · Local')
        press('Find in output…')
        focus_window(screen, 'Find in terminal output · Local')
        query = find('Case-sensitive terminal text')
        wait_for(lambda: read_node(bus, query).focused, 'blank private search')
        type_keys(screen, [*'absent'])
        wait_for(lambda: read_node(bus, query).text == 'absent', 'not scanned until requested')
        assert announcements() == []
        type_keys(screen, ['Return'])
        messages = ['0 matched · 3 of 3 scanned']
        expect(messages)
        def rescan(text, count):
            type_keys(screen, ['Control_L+a', *text, 'Return'])
            messages.append(f'{count} matched · 3 of 3 scanned · Enter on a selected row reads the match')
            expect(messages)
            assert read_node(bus, query).focused
        def choose(place, rank, total):
            cell = focused_cell(screen, bus, events, 'Down', 'Twin')
            detail = prop(cell.obj, 'Accessible', 'Description')
            assert detail.startswith(f'Result {rank} of {total} · Local · Group · Open · Screen 1 · Frame '), detail
            for value in (place['space'], place['tab'], 'task:' + place['task'], place['target']['pane']):
                assert value in detail, (value, detail)
            assert 'privatecontent' not in detail and announcements() == messages, (detail, announcements())
        rescan('privatecontent', 2)
        choose(first, 1, 2)
        choose(second, 2, 2)
        capture_desktop(screen, '.output-matches.png')
        type_keys(screen, ['Up', 'Up'])
        wait_for(lambda: read_node(bus, query).focused, 'return to private query')
        rescan('privatecontenttwo', 1)
        choose(second, 1, 1)
        type_keys(screen, ['Escape'])
        search.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        screen.conn.sync()
        find('Search local tasks and spaces')
        type_keys(screen, ['Escape'])
        return_to_desk()
        wait_for(lambda: current().focused, 'original terminal')
        type_keys(screen, ['b'])
        wait_for(lambda: 'ab' in current().text, 'input continued on the writer')
        return
    if journey == 'processes':
        type_keys(screen, ['a'])
        wait_for(lambda: 'a' in current().text, 'original draft')
        type_keys(screen, ['Control_L+Shift_L+p'])
        focus_window(screen, 'Search · Local')
        query = find('Search local tasks and spaces')
        kind = wait_for(lambda: next((a for a, n in scan(bus)[0].items() if n.showing and
                         n.role == 'combo-box' and n.name == 'All destinations'), None), 'search type selector')
        def focus(address):
            for _ in range(8):
                if read_node(bus, address).focused:
                    return
                type_keys(screen, ['Tab' if address == kind else 'Shift_L+Tab'])
            assert read_node(bus, address).focused, read_node(bus, address)
        def detail(node):
            return prop(node.obj, 'Accessible', 'Description')
        worker_pid = tab
        wait_for(lambda: 'Result 1 of 2' in detail(read_node(bus, query)), 'initial search ready')
        focus(kind)
        type_keys(screen, ['Down', 'Down', 'Down'])
        find('Read processes')
        assert announcements() == []
        for _ in range(6):
            type_keys(screen, ['Tab'])
            if any(n.focused and n.role == 'combo-box' and n.name == 'All tabs in scope' for n in scan(bus)[0].values()):
                break
        else:
            raise AssertionError('Tab scope not reachable from search type')
        type_keys(screen, ['Down'])
        wait_for(lambda: any(n.focused and n.role == 'combo-box' and 'PrivateWorker' in n.name
                             for n in scan(bus)[0].values()), 'one tab selected without reading')
        assert announcements() == []
        focus(query)
        type_keys(screen, [*worker_pid])
        assert detail(read_node(bus, query)) == 'No destination selected'
        press('Read processes')
        expect(['Tasks checked: 1/1 · Processes observed: 1 · Jump opens the task, not the sampled PID.'])
        focus(query)
        wait_for(lambda: 'Result 1 of 1' in detail(read_node(bus, query)), 'sampled PID')
        worker = focused_cell(screen, bus, events, 'Down', 'PrivateWorker')
        assert 'Process at check: cat · PID ' + worker_pid in detail(worker) and source in detail(worker), detail(worker)
        capture_desktop(screen, '.process-scope.png')
        type_keys(screen, ['Up'])
        wait_for(lambda: read_node(bus, query).focused, 'back to the sampled query')
        focus(kind)
        type_keys(screen, ['End'])
        find('Read folders')
        focus(query)
        type_keys(screen, ['Control_L+a', *'privatepath'])
        assert detail(read_node(bus, query)) == 'No destination selected'
        press('Read folders')
        expect(['Tasks checked: 1/1 · Processes observed: 1 · Jump opens the task, not the sampled PID.',
                'Tasks checked: 1/1 · Jump opens the task, not the folder.'])
        focus(query)
        wait_for(lambda: 'Result 1 of 1' in detail(read_node(bus, query)), 'sampled folder')
        worker = focused_cell(screen, bus, events, 'Down', 'PrivateWorker')
        assert 'Matched folders: Starting, Original' in detail(worker), detail(worker)
        assert 'privatepath' not in detail(worker) and 'Process at check:' not in detail(worker)
        preview = find('Destination preview')
        assert 'privatepath' in read_node(bus, preview).text
        capture_desktop(screen, '.folder-scope.png')
        type_keys(screen, ['Up'])
        wait_for(lambda: read_node(bus, query).focused, 'back to the folder query')
        focus(kind)
        type_keys(screen, ['Home'])
        assert read_node(bus, query).text == '' and 'privatepath' not in read_node(bus, preview).text
        focus(query)
        type_keys(screen, ['Control_L+a', *'privateworker'])
        worker = focused_cell(screen, bus, events, 'Down', 'PrivateWorker')
        assert 'Process at check:' not in detail(worker) and source in detail(worker), detail(worker)
        assert 'Matched folders:' not in detail(worker) and len(announcements()) == 2
        type_keys(screen, ['Escape'])
        return_to_desk()
        wait_for(lambda: current().focused, 'returned terminal')
        type_keys(screen, ['b'])
        wait_for(lambda: 'ab' in current().text, 'returned input')
        return
    if journey == 'folders':
        type_keys(screen, ['a'])
        wait_for(lambda: 'a' in current().text, 'original draft')
        press('Projects')
        focus_window(screen, 'Projects')
        press('Add project')
        focus_window(screen, 'Add project')
        press('Import workspace…')
        focus_window(screen, 'Add project · Import workspace folders')
        file = find('Workspace file')
        wait_for(lambda: read_node(bus, file).focused, 'workspace file input')
        path = str(Path.cwd() / 'pair.code-workspace')
        keys = {'/': 'slash', '.': 'period', '-': 'minus', '_': 'Shift_L+minus'}
        type_keys(screen, [keys.get(c, c) for c in path] + ['Return'])
        query = find('Filter workspace folders by name, state or path')
        def count(n):
            return prop(read_node(bus, query).obj, 'Accessible', 'Description').startswith(f'{n} of 4')
        wait_for(lambda: count(4), 'both roots, alias and skipped folder loaded')
        type_keys(screen, ['Control_L+f', 'Tab', 'Down'])
        wait_for(lambda: count(2), 'only new folders, without their duplicate or skipped entry')
        type_keys(screen, ['Control_L+f', *'twin'])
        fresh = focused_cell(screen, bus, events, 'Down', '1')
        assert prop(fresh.obj, 'Accessible', 'Description').startswith('Result 1 of 2 · Workspace name: Twin · State: new')
        type_keys(screen, ['Up', 'Tab', 'Home', 'Control_L+f', *'linux'])
        wait_for(lambda: count(1), 'filter by skipped folder reason')
        skipped = focused_cell(screen, bus, events, 'Down', '4')
        reason = prop(skipped.obj, 'Accessible', 'Description')
        assert 'State: unsupported · Not a local Linux path' in reason and 'not-for-review' not in reason, reason
        type_keys(screen, ['Up'])
        for name, row, state in [('alias', '3', 'duplicate'), ('one/same', '1', 'new'), ('alias', '3', 'duplicate')]:
            wait_for(lambda: read_node(bus, query).focused, 'workspace filter')
            type_keys(screen, ['Control_L+a', *(keys.get(c, c) for c in name)])
            wait_for(lambda: count(1) and read_node(bus, query).text == name, 'one matching folder')
            cell = focused_cell(screen, bus, events, 'Down', row)
            detail = prop(cell.obj, 'Accessible', 'Description')
            assert detail.startswith('Result 1 of 1 · Workspace name: Twin · State: ' + state), detail
            assert 'Original path: ' + name in detail and 'not-for-review' not in detail, detail
            tree = bus.get_object(*prop(cell.obj, 'Accessible', 'Parent'), introspect=False)
            assert prop(tree, 'Table', 'NRows') == prop(tree, 'Table', 'NSelectedRows') == 1
            type_keys(screen, ['Up'])
        capture_desktop(screen, '.workspace-picker.png')
        focused_cell(screen, bus, events, 'Down', '3')
        # Returning to the original resets the filtered table. Qt retires
        # the old cell addresses; the new one must receive focus itself.
        events.drain()
        type_keys(screen, ['Return'])
        wait_for(lambda: count(4) and prop(tree, 'Table', 'NSelectedRows') == 1, 'unfiltered selection')
        selected = tuple(dbus.Interface(tree, AT + 'Table').GetAccessibleAt(1, 0, timeout=1))
        first = read_node(bus, selected)
        assert first.focused and first.selected and first.showing and first.name == '2', first
        wait_for(lambda: (selected, 'focused') in events.drain(), ('original cell focus', selected))
        detail = prop(first.obj, 'Accessible', 'Description')
        assert count(4) and detail.startswith('Result 2 of 4') and 'Original path: two/same' in detail, detail
        type_keys(screen, ['Return'])
        preview = find('Project review')
        wait_for(lambda: str(Path.cwd() / 'two/same') in read_node(bus, preview).text, 'review only the second root')
        focus_window(screen, 'Add project')
        type_keys(screen, ['Escape'])
        focus_window(screen, 'Projects')
        type_keys(screen, ['Escape'])
        return_to_desk()
        wait_for(lambda: current().focused, 'return to original writer')
        type_keys(screen, ['b'])
        wait_for(lambda: 'ab' in current().text, 'returned input')
        return
    if journey == 'panels':
        type_keys(screen, ['a'])
        wait_for(lambda: 'a' in current().text, 'initial draft')
        press('Files', 'toggle')
        files = find('Show hidden file and directory names')
        wait_for(lambda: read_node(bus, files).focused, 'Files focus')
        press('Changes', 'toggle')
        # Qt exposes the selected value as the combo's name on AT-SPI.
        changes = wait_for(lambda: next((a for a, n in scan(bus)[0].items() if n.showing and
                           n.role == 'combo-box' and n.name == 'Working'), None), 'Working changes')
        wait_for(lambda: read_node(bus, changes).focused and not read_node(bus, files).showing, 'Changes focus')
        from Xlib.ext import xtest
        handle = find('Changes panel width')
        obj = read_node(bus, handle).obj
        component = dbus.Interface(obj, AT + 'Component')
        assert component.GrabFocus(timeout=1)
        wait_for(lambda: read_node(bus, handle).focused, 'divider focus')
        def width():
            return int(prop(obj, 'Value', 'CurrentValue'))
        def detail():
            return prop(obj, 'Accessible', 'Description')
        low, high = [int(prop(obj, 'Value', f)) for f in ('MinimumValue', 'MaximumValue')]
        start = width()
        assert low < start < high
        events.drain()
        type_keys(screen, ['End'])
        wait_for(lambda: (handle, 'value') in events.drain() and width() == high, 'preferred maximum width')
        desk.configure(width=1000)
        screen.conn.sync()
        wait_for(lambda: 'Showing' in detail(), 'constrained width in the reader description')
        shown = int(detail().split('Showing ')[1].split()[0])
        assert low < shown < high and width() == high
        capture_desktop(screen, '.panels-constrained.png')
        x, y, w, h = component.GetExtents(0, timeout=2)
        x, y = int(x + w // 2), int(y + h // 2)
        xtest.fake_input(screen.conn, X.MotionNotify, x=x, y=y)
        xtest.fake_input(screen.conn, X.ButtonPress, 1)
        xtest.fake_input(screen.conn, X.MotionNotify, x=x + 20, y=y)
        screen.conn.sync()
        wait_for(lambda: width() == shown - 20, 'drag from the actual panel edge')
        type_keys(screen, ['Escape'])
        wait_for(lambda: width() == high, 'rollback to the unclamped preference')
        xtest.fake_input(screen.conn, X.ButtonRelease, 1)
        desk.configure(width=1340)
        screen.conn.sync()
        wait_for(lambda: 'Showing' not in detail() and width() == high, 'unconstrained width')
        type_keys(screen, ['Right'])
        wait_for(lambda: width() < high, 'keyboard width change')
        obj.Set(AT + 'Value', 'CurrentValue', dbus.Double(start, variant_level=1),
                dbus_interface=dbus.PROPERTIES_IFACE, timeout=2)
        wait_for(lambda: width() == start and read_node(bus, handle).focused, 'reader sets the original width')
        capture_desktop(screen, '.panels.png')
        press('Changes', 'toggle')
        wait_for(lambda: not read_node(bus, changes).showing and current().focused, 'original writer')
        type_keys(screen, ['b'])
        wait_for(lambda: 'ab' in current().text, 'draft resumed')
        return
    if ended_pane:
        press('Guided setup')
        focus_window(screen, 'Guided setup')
        steps = ['Preview a split', 'Two panes, one tab', 'Review a working change',
                 'Find the right question', 'Follow the linked task', 'Find the original pane',
                 'Back in Studio', 'Preview shortcut import']
        expect(steps[:1])
        for i in range(2, len(steps) + 1):
            press('Next')
            expect(steps[:i])
        type_keys(screen, ['Escape'])
        wait_for(lambda: not any(n.showing and n.name == 'Pause' for n in scan(bus)[0].values()), 'guide closed')
        return_to_desk()
        press('Parked · 1')
        focus_window(screen, 'Parked tabs · Local')
        preview = find('Selected tab and terminal observations')
        wait_for(lambda: ended_pane in read_node(bus, preview).text, 'reviewed original finished pane')
        press('Review End now for selected tab')
        focus_window(screen, 'End parked tab now?')
        press('I checked every pane and saved the work I need.', 'toggle')
        identity = find('Inspected pane and run')
        route = read_node(bus, identity).text
        assert route.startswith('Pane ' + ended_pane + ' · Run ') and route.endswith('Only pane'), route
        assert 'private-output' not in route
        assert announcements() == steps
        press('End now')
        result = steps + ['Tab ended. Already exited: 1.']
        expect(result)
        assert read_node(bus, identity).text == route
        capture_desktop(screen, '.ended.png')
        press('Close')
        wait_for(lambda: not any(n.showing and n.name == 'Parked · 1' for n in scan(bus)[0].values()), 'hold retired')
        assert announcements() == result
        return

    label = 'Terminal · ' + tab[:6]
    button = find(label)
    type_keys(screen, list('abc'))
    wait_for(lambda: current().text.startswith('abc'), 'terminal draft')
    type_keys(screen, ['Control_L+Shift_L+s'])
    wait_for(lambda: 'Output held' in mode(), 'held reader')
    events.drain()
    type_keys(screen, ['Shift_L+Left'])
    wait_for(lambda: (terminal, 'range') in events.drain(), 'keyboard selection event')
    assert current().selection() == [2, 3], current().selection()
    events.drain()
    result = current().select('abc', 0, 2)
    assert result.get('verified'), result
    wait_for(lambda: (terminal, 'range') in events.drain(), 'reader selection event')

    press('Park tab')
    focus_window(screen, 'Park whole tab')
    press('Park whole tab')
    wait_for(lambda: not current().showing, 'hidden parked terminal')
    return_to_desk()
    parked = find('Parked · 1')
    indicator = find('Park reviews: 0 of 1 timed holds due in this space')
    receipts = ['Parked tab ' + tab[:8], 'Recovered tab ' + tab[:8]]
    expect(receipts[:1])
    assert button not in scan(bus)[0] and not current().focused
    assert read_node(bus, parked).showing
    press('Parked · 1')
    focus_window(screen, 'Parked tabs · Local')
    preview = find('Selected tab and terminal observations')
    wait_for(lambda: source in read_node(bus, preview).text and 'No exit reported' in read_node(bus, preview).text,
             'verified original parked terminal')
    capture_desktop(screen, '.parked.png')
    read = find('Retained output…')
    assert source in prop(read_node(bus, read).obj, 'Accessible', 'Description')
    # AT-SPI press can activate a button without moving keyboard focus.
    assert dbus.Interface(read_node(bus, read).obj, AT + 'Component').GrabFocus(timeout=1)
    wait_for(lambda: read_node(bus, read).focused, 'focus retained output action')
    press('Retained output…')
    focus_window(screen, 'Retained output · Read only')
    retained = find('Retained terminal rows, read only')
    wait_for(lambda: read_node(bus, retained).text.strip() == 'abc', 'parked original text')
    assert not current().showing and current().selection() == [0, 2]
    capture_desktop(screen, '.held-reader.png')
    type_keys(screen, ['Escape'])
    focus_window(screen, 'Parked tabs · Local')
    wait_for(lambda: read_node(bus, read).focused, 'parked read action focus restored')
    events.drain()
    press('Recover selected tab')
    wait_for(lambda: current().showing, 'restored original terminal')
    return_to_desk()
    wait_for(lambda: (terminal, 'focused') in events.drain(), 'recovered terminal focus event')
    assert current().focused and current().selection() == [0, 2]
    assert find(label) != button and button not in scan(bus)[0]
    assert 'Output held' in mode()
    assert find('Park reviews: no parked tabs in this space') == indicator
    expect(receipts)
    capture_desktop(screen, '.recovered.png')
    type_keys(screen, ['Escape'])
    wait_for(lambda: 'Input enabled' in mode(), 'recovered writer ready')
    type_keys(screen, ['d'])
    wait_for(lambda: current().text.startswith('abcd'), 'continuation without replay')
    assert announcements() == receipts


def input_journey(screen, bus, original, sibling, accent):
    import dbus
    from Xlib import X
    from Xlib.ext import xtest
    from input.probe import AT, type_keys
    from observer import prop, read_node, scan

    def received(first, second):
        expected = [first.encode(), second.encode()]
        def match():
            seen = [Path(name).read_bytes() for name in ('first', 'second')]
            assert all(goal.startswith(data) for goal, data in zip(expected, seen)), seen
            return expected == seen
        wait_for(match, 'raw input on the intended PTY')

    def focus(address):
        obj = read_node(bus, address).obj
        x, y, w, h = dbus.Interface(obj, AT + 'Component').GetExtents(0, timeout=2)
        xtest.fake_input(screen.conn, X.MotionNotify, x=int(x + w // 2), y=int(y + h // 2))
        xtest.fake_input(screen.conn, X.ButtonPress, 1)
        xtest.fake_input(screen.conn, X.ButtonRelease, 1)
        screen.conn.sync()
        wait_for(lambda: read_node(bus, address).focused, 'focus reached selected terminal')

    def blur(address, closed):
        # Move X focus to an unrelated window, not another widget on the desk.
        desk = screen.conn.get_input_focus().focus
        sink = screen.root.create_window(0, 0, 1, 1, 0, X.CopyFromParent, X.InputOnly)
        sink.map()
        sink.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        screen.conn.sync()
        wait_for(lambda: not read_node(bus, address).focused and closed(), 'terminal lost X focus')
        desk.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
        sink.destroy()
        screen.conn.sync()
        wait_for(lambda: read_node(bus, address).focused, 'return to terminal')

    if accent:
        from engineering.input.controls import physical
        physical(screen, accent)
        type_keys(screen, ['e'])
        received('é', '')
        physical(screen, accent)
        focus(sibling)
        type_keys(screen, ['e'])
        received('é', 'e')
        physical(screen, accent)
        type_keys(screen, ['e'])
        received('é', 'eé')
        physical(screen, accent)
        blur(sibling, lambda: True)
        type_keys(screen, ['e'])
        received('é', 'eée')
        focus(original)
        # Operate Review without a keystroke or focus switch that could
        # consume the pending dead key independently of the mode change.
        controls = [n.obj for n in scan(bus)[0].values() if n.name == 'Review' and n.showing]
        assert len(controls) == 2
        left = min(controls, key=lambda obj: dbus.Interface(obj, AT + 'Component').GetExtents(0, timeout=2)[0])
        actions = dbus.Interface(left, AT + 'Action')
        press = [a[0].lower() for a in actions.GetActions(timeout=1)].index('press')
        physical(screen, accent)
        for mode in ('Output held', 'Input enabled'):
            assert actions.DoAction(press, timeout=1)
            wait_for(lambda: mode in prop(read_node(bus, original).obj, 'Accessible', 'Description'), mode)
            assert read_node(bus, original).focused
        type_keys(screen, ['e', 'x'])
        return received('éex', 'eée')

    from effects.study import remote, windows

    def candidates():
        return any(135 < rect.width < 830 and 12 < rect.height < 340 and window.get_attributes().override_redirect
                   for window, rect in windows(screen))

    def compose(letters):
        remote('-s', 'pinyin')
        wait_for(lambda: remote('-n') == 'pinyin', 'Pinyin active')
        type_keys(screen, letters)
        wait_for(candidates, 'Fcitx candidate list')
        for address in (original, sibling):
            assert read_node(bus, address).text.strip() == 'ready'

    def latin(key):
        remote('-c')
        wait_for(lambda: remote('-n') == 'keyboard-us', 'Latin input active')
        type_keys(screen, [key])

    latin('a')
    received('a', '')
    compose('ni')
    type_keys(screen, ['Escape'])
    wait_for(lambda: not candidates(), 'cancelled candidate')
    received('a', '')
    compose('hao')
    capture_desktop(screen, '.pinyin.png')
    type_keys(screen, ['space'])
    received('a好', '')
    latin('x')
    received('a好x', '')
    compose('ni')
    focus(sibling)
    wait_for(lambda: not candidates(), 'old candidate closed on focus change')
    latin('b')
    received('a好x', 'b')
    compose('hao')
    type_keys(screen, ['space'])
    received('a好x', 'b好')
    latin('y')
    received('a好x', 'b好y')
    compose('ni')
    blur(sibling, lambda: not candidates())
    latin('v')
    received('a好x', 'b好yv')
    focus(original)
    latin('z')
    received('a好xz', 'b好yv')


def reader(binary, journey, source, tab=None, other=None):
    if (not __debug__ or 'DISPLAY' in os.environ or 'WAYLAND_DISPLAY' in os.environ or
            Path.cwd() != Path.home() or Path(os.environ['XDG_RUNTIME_DIR']) != Path.cwd()):
        raise RuntimeError('run through the isolated test launcher')
    sys.path[:0] = [str(LAB), str(LAB / 'adaptation/access')]
    import dbus
    from Xlib import X
    from input.probe import AT, REGISTRY, accessibility, service_process, type_keys
    from observer import Signals, prop, read_node, scan

    class Events(Signals):
        def __init__(self):
            self.announcements = []
            super().__init__()

        def record(self, detail, first, *args, sender, path, member):
            if member == 'Announcement':
                self.announcements.append(((sender, path), str(args[1])))
            elif member == 'PropertyChange' and detail == 'accessible-value':
                self.events.append(((sender, path), 'value'))
            else:
                super().record(detail, first, *args, sender=sender, path=path, member=member)

    with private_screen() as screen, service_process('/usr/lib/at-spi-bus-launcher', '--launch-immediately'), accessibility() as bus:
        events = Events()
        registry = dbus.Interface(events.bus.get_object(REGISTRY[0], '/org/a11y/atspi/registry'), REGISTRY[0])
        registry.RegisterEvent('object:property-change:accessible-value', [], '', timeout=2)
        registry.RegisterEvent('object:announcement', [], '', timeout=2)
        engine = nullcontext()
        accent = None
        if journey == 'accent':
            from engineering.input.controls import layout
            from Xlib import XK
            accent = screen.conn.keysym_to_keycode(XK.string_to_keysym('apostrophe'))
            layout(screen, 'us', 'intl', accent, 0xfe51)
        if journey == 'pinyin':
            from effects.study import pinyin
            engine = pinyin(sys.stderr)
        with closing(events.bus), engine, service_process(binary):
            # No window manager on Xvfb. Give only the desk X focus, then
            # traverse its real input path without calling any widget methods.
            # A cold desk has no active tab ID in the title.
            window = focus_window(screen, 'Gentrix' if journey == 'checkpoint' else 'Gentrix · ')
            window.configure(width=1340, height=800)
            screen.conn.sync()
            if journey == 'group':
                return group_journey(screen, window, bus, source, tab, other)
            if journey == 'search':
                return search_journey(screen, window, bus, events, binary, source, json.loads(tab), other)
            if journey in ('activity', 'methods', 'tools', 'watch', 'watch-tab', 'bell-wait'):
                return actions_journey(screen, window, bus, events, source, journey, json.loads(tab) if tab else None, other)
            if journey in ('settings', 'alternate'):
                return settings_journey(screen, window, bus, events, source, journey == 'alternate')
            if journey == 'map':
                return map_journey(screen, window, bus, events, source)
            if journey in ('park', 'end', 'focus', 'panels', 'folders', 'processes', 'output', 'pressure', 'placement', 'docked', 'overflow', 'checkpoint'):
                return review_journey(screen, window, bus, events, journey, source, tab, other)
            assert journey in ('split', 'pinyin', 'accent')
            names = ['Terminal ' + source, 'Terminal ' + other, 'Terminal · ' + tab[:6], 'Column divider']

            def find():
                visible = {n.name: a for a, n in scan(bus)[0].items() if n.showing and n.name in names}
                if len(visible) == len(names):
                    return [visible[name] for name in names]

            original, sibling, button, handle = wait_for(find, 'two terminals, active tab and visible column divider')

            def key(name, address, kind='focused'):
                assert screen.conn.get_input_focus().focus == window
                events.drain()
                type_keys(screen, [name])
                wait_for(lambda: (address, kind) in events.drain(), (name, kind, address))
                target = read_node(bus, address)
                assert target.focused and target.showing and not target.defunct, (name, target)
                assert not any(read_node(bus, a).focused for a in (original, sibling, button, handle) if a != address)
                return target

            wait_for(lambda: read_node(bus, original).focused and 'ready' in (read_node(bus, original).text or ''), 'initial pane focus')
            wait_for(lambda: 'Input enabled' in prop(read_node(bus, original).obj, 'Accessible', 'Description'), 'writer grant')
            if journey in ('pinyin', 'accent'):
                wait_for(lambda: 'Input enabled' in prop(read_node(bus, sibling).obj, 'Accessible', 'Description'), 'second writer grant')
                return input_journey(screen, bus, original, sibling, accent)
            events.drain()
            type_keys(screen, ['a'])
            wait_for(lambda: (button, 'name') in events.drain(), 'reported title change on original tab object')
            wait_for(lambda: 'readya' in read_node(bus, original).text, 'first PTY echo')
            def description():
                return prop(read_node(bus, original).obj, 'Accessible', 'Description')
            wait_for(lambda: '1 inline image placement' in description(), 'inline image on the original terminal')
            assert 'inline image' not in read_node(bus, original).text
            active = key('F6', button)
            assert active.name == 'App · Build & Test: final verification across two terminals · ' + tab[:6], active.name
            detail = prop(active.obj, 'Accessible', 'Description')
            assert detail.startswith('Tab 1 of 1') and tab in detail and 'Reported title' in detail, detail
            # An icon-only edit must not turn the overlong live title into
            # a fixed label, or silently truncate it to make it fit.
            type_keys(screen, ['F2'])
            focus_window(screen, 'Rename tab')
            type_keys(screen, ['Tab'])
            wait_for(lambda: any(n.showing and n.focused and n.role == 'combo-box' for n in scan(bus)[0].values()),
                     'keyboard access to tab icon')
            type_keys(screen, ['Down', 'Shift_L+Tab', 'Return'])
            window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
            screen.conn.sync()
            wait_for(lambda: read_node(bus, button).focused and 'Circle icon' in
                     prop(read_node(bus, button).obj, 'Accessible', 'Description'), 'tab icon announced')
            assert read_node(bus, button).name == active.name
            # The long guest title isn't a valid fixed label. The reason
            # and full address must be available without leaving the field.
            for name, value in (('builder', 'builder · ' + tab[:6]), ('', active.name)):
                type_keys(screen, ['F2'])
                focus_window(screen, 'Rename tab')
                field = wait_for(lambda: next((n for n in scan(bus)[0].values() if n.focused and
                                 n.name == 'Fixed tab name in this window'), None), 'focused name field')
                note = prop(field.obj, 'Accessible', 'Description')
                assert tab in note and ('50 characters' if name else 'Fixed in this window') in note, note
                assert field.text == ('⠋ Build & Test: final verification across two terminals' if name else 'builder'), field.text
                clear = next((n for n in scan(bus)[0].values() if n.showing and n.name == 'Clear tab name'), None)
                if name:
                    assert not clear
                    type_keys(screen, list(name))
                else:
                    assert clear and 'alias' in prop(clear.obj, 'Accessible', 'Description')
                    action = dbus.Interface(clear.obj, AT + 'Action')
                    press = [item[0].lower() for item in action.GetActions(timeout=1)].index('press')
                    assert action.DoAction(press, timeout=1)
                wait_for(lambda: ('Fixed in this window' if name else 'Follow the focused pane') in
                         prop(field.obj, 'Accessible', 'Description'), 'updated name rule')
                type_keys(screen, ['Return'])
                window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
                screen.conn.sync()
                wait_for(lambda: read_node(bus, button).name == value and read_node(bus, button).focused,
                         'renamed original tab keeps keyboard focus')
            def status(mode):
                return next((a for a, n in scan(bus)[0].items() if n.showing and
                             n.name.startswith('View in this window: ' + mode + ', Active pane 1 of 2')), None)
            indicator = wait_for(lambda: status('Tiled'), 'status on original tab')
            def move_lock():
                return 'Pane moves locked in this window' in prop(read_node(bus, button).obj, 'Accessible', 'Description')
            type_keys(screen, ['l'])
            wait_for(move_lock, 'tab move lock announced')
            type_keys(screen, ['l'])
            wait_for(lambda: not move_lock() and read_node(bus, button).focused, 'same tab unlocked')
            type_keys(screen, ['z'])
            wait_for(lambda: status('Zoomed') == indicator and read_node(bus, original).focused, 'zoom status')
            type_keys(screen, ['Escape'])
            wait_for(lambda: status('Tiled') == indicator, 'restored layout status')
            key('F6', button)
            seam = key('r', handle)
            value = lambda field: int(prop(seam.obj, 'Value', field))
            low, here, high = map(value, ['MinimumValue', 'CurrentValue', 'MaximumValue'])
            assert low < here < high and value('MinimumIncrement') == 1, (low, here, high)
            type_keys(screen, ['l'])
            wait_for(lambda: 'Fixed share' in prop(seam.obj, 'Accessible', 'Description'), 'fixed share announced')
            assert value('MinimumValue') == value('MaximumValue') == here
            seam.obj.Set(AT + 'Value', 'CurrentValue', dbus.Double(high, variant_level=1),
                         dbus_interface=dbus.PROPERTIES_IFACE, timeout=2)
            assert value('CurrentValue') == here
            type_keys(screen, ['l'])
            wait_for(lambda: value('MaximumValue') == high and value('MinimumValue') == low, 'divider released')
            key('Right', handle, 'value')
            assert here < value('CurrentValue') <= high
            events.drain()
            # The uncached observer disables introspection. Set takes a
            # variant, not a bare double (which Qt can interpret as zero).
            seam.obj.Set(AT + 'Value', 'CurrentValue', dbus.Double(here, variant_level=1),
                         dbus_interface=dbus.PROPERTIES_IFACE, timeout=2)
            wait_for(lambda: (handle, 'value') in events.drain(), 'AT-SPI adjustment event')
            restored = value('CurrentValue')
            assert restored == here, (restored, here, low, high)
            assert read_node(bus, handle).focused
            if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
                from PIL import Image
                pixels = screen.root.get_image(0, 0, 1340, 800, X.ZPixmap, 0xffffffff)
                Image.frombytes('RGB', (1340, 800), pixels.data, 'raw', 'BGRX').save(capture)
            key('Escape', original)
            type_keys(screen, ['b'])
            wait_for(lambda: 'readyab' in read_node(bus, original).text, 'returned PTY echo')
            wait_for(lambda: 'inline image' not in description(), 'removed image on the original terminal')
            type_keys(screen, ['Control_L+space', 'v'])
            def quoted():
                events.drain()
                return any('Send one key to program' in message for _, message in events.announcements)
            wait_for(quoted, 'one-key forwarding announcement')
            assert read_node(bus, original).focused
            type_keys(screen, ['Escape'])
            key('F6', button)
            key('Escape', original)
            key('Alt_L+Right', sibling)
            from Xlib import XK
            from Xlib.ext import xtest
            ctrl = screen.conn.keysym_to_keycode(XK.string_to_keysym('Control_L'))
            xtest.fake_input(screen.conn, X.KeyPress, ctrl)
            try:
                type_keys(screen, ['Tab'])
                def recent():
                    events.drain()
                    return next((message for _, message in events.announcements if message.startswith('Recent tasks')), None)
                prompt = wait_for(recent, 'held recent task preview')
                assert '1 of 1' in prompt and 'Esc cancels' in prompt and source[:8] not in prompt and tab[:8] not in prompt
                assert read_node(bus, sibling).focused and not read_node(bus, original).focused
            finally:
                xtest.fake_input(screen.conn, X.KeyRelease, ctrl)
                screen.conn.sync()
            wait_for(lambda: read_node(bus, original).focused, 'modifier release returned to original terminal')


if __name__ == '__main__':
    if sys.argv[1:2] == ['--reader']:
        reader(*sys.argv[2:])
    else:
        unittest.main()
