"""Interactive guests through real outer PTYs, using no user startup files."""
import json
import os
import signal
import shutil
import subprocess as sp
import termios
import unittest

from runtime import LocalDesk, stop, until


class Applications(LocalDesk):
    def start(self, name, *argv):
        program = shutil.which(name)
        self.assertIsNotNone(program, f'install {name} to qualify this guest')
        pane = self.cli('open', '--', program, *argv)
        fd, _ = self.attach(pane)
        return pane, fd

    def finish(self, pane):
        result = json.loads(self.cli('wait', pane, '5'))
        self.assertEqual((result['exit'], result['eof']), (0, True))

    def test_browse_same_named_tasks_rechecks_placement_and_never_takes_input(self):
        other = self.cli('space-new', 'Other')
        self.cli('open', '--purpose', 'Build', '--', '/bin/sh', '-c', 'echo WRONG-TWIN; exec cat')
        pane = self.cli('open', '--purpose', 'Build', '--', '/bin/sh', '-i')
        self.cli('open', '--purpose', 'build', '--', '/bin/cat')
        row = json.loads(self.cli('address', pane))
        task = ('task:' + row['task']).encode()
        instance = row['target']['instance']
        fd, writer = self.attach(pane)
        until(fd, b'gx-ready>')
        os.write(fd, b'echo original-draft')
        until(fd, b'original-draft')
        before = self.status(pane)
        self.cli('attach', pane, failure='requires a terminal')
        self.cli('browse', '--instance', instance['boot'], 'f' * 32, failure='Stale')
        local, probe = self.terminal('browse', 'HOME   uILd')
        self.assertIn(b'3 panes', until(local, b'q Quit'))
        os.write(local, b'q')
        self.assertEqual(probe.wait(timeout=3), 0)
        local, probe = self.terminal('browse', 'TAB:' + row['tab'].upper())
        exact = until(local, b'q Quit')
        self.assertIn(b'1 pane', exact)
        self.assertNotIn(b'original-draft', exact)
        os.write(local, b'g')
        self.assertIn(task, until(local, b'q Quit'))
        os.write(local, b'q')
        self.assertEqual(probe.wait(timeout=3), 0)
        picker, process = self.terminal('browse', 'label:Build', '--instance', instance['boot'], instance['keeper'])
        initial = until(picker, b'q Quit')
        self.assertIn(b'2 panes', initial)
        self.assertNotIn(b'> open', initial)
        os.write(picker, b'\x1b[200~G\rq\x1b[201~\r')
        self.assertNotIn(b'original-draft', until(picker, b'Check the selection'))
        os.write(picker, b'g\x1b[')
        first = until(picker, b'q Quit')
        self.assertIn(b'> open', first)
        self.assertNotIn(task, first)
        os.write(picker, b'F')
        self.assertIn(task, until(picker, b'q Quit'))
        move = json.loads(self.cli('move-review', row['tab'], '1', other))
        self.cli('move', row['tab'], '1', row['space'], other, move['layout'])
        os.write(picker, b'\r')
        changed = until(picker, b'Placement changed')
        self.assertIn(b'Build | Other', changed)
        self.assertIn(task, changed)
        self.assertNotIn(b'original-draft', changed)
        os.write(picker, b'\r')
        shown = until(picker, b'Ctrl+] Back | Read only | ' + task)
        self.assertIn(b'original-draft', shown)
        self.assertNotIn(b'WRONG-TWIN', shown)
        termios.tcsetwinsize(picker, (3, 26))
        process.send_signal(signal.SIGWINCH)
        self.assertIn(b'original-draft', until(picker, b'\x1b[3;1H\x1b[2K\x1b[7mCtrl+] Back'))
        os.write(picker, b'not-for-guest\r\x1dq')
        until(picker, b'Enlarge to 40 x 5')
        termios.tcsetwinsize(picker, (5, 80))
        process.send_signal(signal.SIGWINCH)
        self.assertIn(task, until(picker, b'q Quit'))
        # More visits than the connection limit; no output wakes the reader.
        for _ in range(66):
            os.write(picker, b'\r')
            until(picker, b'Ctrl+] Back | Read only | ' + task)
            os.write(picker, b'\x1d')
            self.assertIn(task, until(picker, b'q Quit'))
        os.write(picker, b'q')
        self.assertIn(b'\x1b[?2004l', until(picker, b'\x1b[?1049l'))
        self.assertEqual(process.wait(timeout=3), 0)
        after = self.status(pane)
        for field in ('size', 'grants', 'frame', 'pid'):
            self.assertEqual(after[field], before[field])
        os.write(fd, b'-complete\r')
        until(fd, b'original-draft-complete')
        self.assertNotIn('not-for-guest', self.cli('capture', pane))
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=3), 0)

    def test_browse_matches_machine_and_task_without_using_the_host_as_an_address(self):
        machine = os.uname().nodename
        empty = self.cli('space-new', 'Vacant lab')
        pane = self.cli('open', '--purpose', 'Instrument sample', '--', '/bin/cat')
        self.cli('open', '--purpose', 'Unrelated service', '--', '/bin/cat')
        before = self.status(pane)
        query = 'name:' + machine.swapcase() + ' instrument sample'
        report = json.loads(self.cli('search', query))
        self.assertEqual([row['target'] for row in report['results']], [before['target']])
        self.assertFalse(report['emptySpaces'])
        places = json.loads(self.cli('search', 'name:vacant lab ' + machine))
        self.assertEqual(places['emptySpaces'], [dict(space=empty, spaceName='Vacant lab')])
        self.assertFalse(places['results'])
        if len(machine) == 32 and all(c in '0123456789ABCDEFabcdef' for c in machine):
            address = json.loads(self.cli('search', machine))
            self.assertFalse(address['results'] or address['emptySpaces'])
        picker, process = self.terminal('browse', query)
        listing = until(picker, b'q Quit')
        self.assertIn(b'1 pane |', listing)
        self.assertIn(b'Instrument sample', listing)
        self.assertNotIn(b'Unrelated service', listing)
        os.write(picker, b'q')
        self.assertEqual(process.wait(timeout=3), 0)
        self.assertEqual(self.status(pane)['grants'], before['grants'])

    def test_browse_filters_inside_the_pty_and_never_interprets_paste_as_commands(self):
        label = 'Private qgj/日'
        pane = self.cli('open', '--purpose', label, '--', '/bin/sh', '-i')
        twin = self.cli('open', '--purpose', label.lower(), '--', '/bin/cat')
        row = json.loads(self.cli('address', pane))
        task = ('task:' + row['task']).encode()
        fd, writer = self.attach(pane)
        until(fd, b'gx-ready>')
        os.write(fd, b'echo untouched-draft')
        until(fd, b'untouched-draft')
        before = [self.status(p) for p in (pane, twin)]
        picker, process = self.terminal('browse')
        self.assertIn(b'2 panes', until(picker, b'q Quit'))

        def enter(keys, expected=b'q Quit'):
            os.write(picker, keys)
            output = until(picker, expected)
            self.assertNotIn(b'untouched-draft', output)
            return output

        prompt = b'Ctrl+G Cancel'
        self.assertIn(task, enter(b'g'))
        self.assertIn(b'New filter', enter(b'/qgjr', prompt))
        self.assertIn(task, enter(b'\x07j\r'))
        # A paste split across three reads may contain every command key.
        enter(b'/\x1b[20', prompt)
        enter(b'0~label:Private qgj/\xe6', prompt)
        self.assertIn(label.encode(), enter(b'\x97\xa5\x1b[20', prompt))
        enter(b'1~\x1b[B', prompt)
        with open(f'/proc/{process.pid}/cmdline', 'rb') as argv:
            self.assertNotIn(label.encode(), argv.read())
        applied = enter(b'\rj\r')
        self.assertIn(b'1 pane', applied)
        self.assertNotIn(b'> open', applied)
        enter(b'\r', b'Check the selection')
        self.assertIn(task, enter(b'j'))
        # The end of the read containing Enter starts a paste in the
        # next surface. Neither Ctrl+] nor q inside it owns that surface.
        os.write(picker, b'\r\x1b[20')
        self.assertIn(b'untouched-draft', until(picker, b'Ctrl+] Back | Read only | ' + task))
        os.write(picker, b'0~\x1dq\x1b[201~\x1d\x1b[20')
        self.assertIn(task, until(picker, b'q Quit'))
        self.assertIn(task, enter(b'0~q\r\x1b[201~'))
        # UTF-8 erasure is by scalar, and a trailing space in a purpose
        # must not turn into a slightly different exact match.
        self.assertIn(b'No matching panes', enter(b'/label:' + label.encode() + b' \r'))
        self.assertIn(b'1 pane', enter(b'/label:' + label.encode() + '界'.encode() + b'\x7f\r'))
        self.assertIn(task, enter(b'g'))
        for bad in (b'j\rq', b'\x1b[2J', b'\xff', b'\xe6\x97', b'\xc2\x85', b'x' * 4097):
            enter(b'/\x1b[200~' + bad + b'\x1b[201~\r', b'Invalid UTF-8, control or >4096 bytes')
            self.assertIn(task, enter(b'\x07'))
        enter(b'/\x1b[200~q\nr\x1b[201~', b'Invalid UTF-8')
        self.assertIn(b'2 panes', enter(b'\x15\r'))
        self.assertIn(b'No matching panes', enter(b'/' + b'x' * 4096 + b'\r'))
        address = ('RUN:' + row['target']['run'].upper()).encode()
        enter(b'/' + address, prompt)
        termios.tcsetwinsize(picker, (4, 35))
        process.send_signal(signal.SIGWINCH)
        until(picker, b'Enlarge to 40 x 5')
        enter(b'\r', b'Enlarge to 40 x 5')
        termios.tcsetwinsize(picker, (5, 40))
        process.send_signal(signal.SIGWINCH)
        self.assertIn(address[-24:], until(picker, prompt))
        result = enter(b'\r')
        self.assertIn(b'1 pane', result)
        self.assertNotIn(b'> open', result)
        self.assertIn(task, enter(b'g'))
        os.write(picker, b'q')
        self.assertEqual(process.wait(timeout=3), 0)
        self.assertEqual([self.status(p) for p in (pane, twin)], before)
        os.write(fd, b'-complete\r')
        until(fd, b'untouched-draft-complete')
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=3), 0)

    def test_browse_inspects_the_listed_address_without_opening_a_screen(self):
        from layout import Layout
        label = 'Private build'
        done = self.cli('open', '--purpose', label, '--', '/bin/true')
        self.cli('wait', done, '3')
        pane = self.cli('split', done, 'right', '1', '--purpose', label, '--',
                        '/bin/sh', '-c', 'echo private-output; exec cat')
        self.cli('wait-output', pane, '3', '--screen', 'private-output')
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        review, close, _ = Layout.review(self, tab, done, command='close-pane')
        os.write(review, f'close {done}\n'.encode())
        close.communicate(timeout=4)
        self.assertEqual(close.returncode, 0)
        root = self.root / 'private-root'
        root.mkdir()
        plan = json.loads(self.cli('project-review', root))
        project = self.cli('project-add', root, plan['review'])
        other = self.cli('space-new', 'Elsewhere')
        peer = self.cli('project-open', project, other)
        row = json.loads(self.cli('address', pane))
        layout = json.loads(self.cli('tabs'))['layout']
        target = row['target']
        grants = self.status(pane)['grants']
        picker, process = self.terminal('browse')
        until(picker, b'q Quit')

        def inspect(key):
            os.write(picker, key)
            text = until(picker, b'i Back | q Quit').decode()
            for private in (label, 'private-output', 'private-root', 'Elsewhere'):
                self.assertNotIn(private, text)
            return text

        os.write(picker, b'i')
        until(picker, b'Check the selection')
        os.write(picker, b'g')
        until(picker, b'q Quit')
        text = inspect(b'i')
        for field in ('task', 'space', 'tab'):
            self.assertIn(field + ':' + row[field], text)
        for field in ('pane', 'run', 'attempt'):
            self.assertIn(field + ':' + target[field], text)
        for field, value in target['instance'].items():
            self.assertIn(field + ':' + value, text)
        self.assertIn('Same label: 2 (incl. removed)', text)
        self.assertIn('Tab revision: ' + row['tabRevision'], text)
        self.assertIn('Layout revision: ' + layout['revision'], text)
        self.assertIn('Occupant: ' + target['occupant'], text)
        self.assertNotIn('project:', text)
        self.cli('park', row['tab'], row['tabRevision'], 'unlimited')
        self.assertIn('Tab state: open', inspect(b'\r'))
        os.write(picker, b'i\r')
        self.assertNotIn(b'private-output', until(picker, b'q Quit'))
        os.write(picker, b'\r')
        self.assertNotIn(b'private-output', until(picker, b'Placement changed'))
        self.assertIn('Tab state: parked', inspect(b'i'))
        termios.tcsetwinsize(picker, (5, 40))
        process.send_signal(signal.SIGWINCH)
        self.assertIn(row['task'].encode(), until(picker, b'i Back | q Quit'))
        self.assertIn(row['tab'], inspect(b'\x1b[6~'))
        self.assertIn(target['instance']['keeper'], inspect(b'G'))
        self.assertIn(row['task'], inspect(b'g'))
        os.write(picker, b'\x1d')
        self.assertIn(row['task'].encode(), until(picker, b'q Quit'))
        os.write(picker, b'G')
        selection = until(picker, b'q Quit')
        self.assertIn(json.loads(self.cli('address', peer))['task'].encode(), selection)
        inspect(b'i')
        self.assertIn('project:' + project, inspect(b'fff'))
        os.write(picker, b'q')
        self.assertEqual(process.wait(timeout=3), 0)
        self.assertEqual(self.status(pane)['grants'], grants)
        self.assertTrue(json.loads(self.cli('address', pane))['parked'])

    def test_browse_retains_finished_parked_frame_and_never_follows_a_replaced_keeper(self):
        picker, process = self.terminal('browse')
        self.assertIn(b'No matching panes', until(picker, b'q Quit'))
        pane = self.cli('open', '--purpose', 'Result\u202e\u2066', '--', '/bin/sh', '-c', 'echo first-result; exit 23')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 23)
        row = json.loads(self.cli('address', pane))
        self.cli('park', row['tab'], '1', 'unlimited')
        before = self.status(pane)
        os.write(picker, b'r')
        listing = until(picker, b'q Quit')
        self.assertNotIn('\u202e'.encode(), listing)
        self.assertIn(b'parked', listing)
        os.write(picker, b'j\r')
        self.assertNotIn(b'first-result', until(picker, b'Check the selection'))
        os.write(picker, b'\r')
        self.assertIn(b'first-result', until(picker, b'Ctrl+] Back | Finished'))
        termios.tcsetwinsize(picker, (9, 60))
        process.send_signal(signal.SIGWINCH)
        self.assertIn(b'first-result', until(picker, b'\x1b[9;1H\x1b[2K\x1b[7mCtrl+] Back | Finished'))
        os.write(picker, b'\x1d')
        self.assertIn(b'> parked', until(picker, b'q Quit'))
        self.assertEqual(self.status(pane), before)
        self.assertTrue(json.loads(self.cli('address', pane))['parked'])
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.cli('open', '--purpose', 'Replacement', '--', '/bin/cat')
        os.write(picker, b'\r')
        self.assertNotIn(b'Replacement', until(picker, b'original keeper changed'))
        self.assertNotEqual(process.wait(timeout=3), 0)

    def test_browse_pans_one_reader_across_damage_resize_and_buffer_changes(self):
        code = r"""import os, tty
tty.setraw(0)
os.write(1, '日left'.encode() + b'\x1b[2;1Hsteady\x1b[9;54Hright')
os.read(0,1)
os.write(1, b'\x1b[1;1H\x1b[2Kchanged\x1b[10;52Hmoving')
os.read(0,1)
os.write(1, b'\x1b[?1049h\x1b[7;50Halternate')
os.read(0,1)
os.write(1, b'\x1b[?1049l\x1b[?25l\x1b[1;1Hhidden')
os.read(0,1)
os.write(1, b'\x1b[?25h\x1b[9;53Hfinal')
"""
        pane = self.cli('open', '--grid', '60x10', '--', '/usr/bin/python3', '-c', code)
        writer, owner = self.attach(pane)
        until(writer, b'right')
        before = self.status(pane)
        picker, process = self.terminal('browse', pane)
        until(picker, b'q Quit')
        termios.tcsetwinsize(picker, (5, 40))
        process.send_signal(signal.SIGWINCH)
        until(picker, b'q Quit')
        os.write(picker, b'j')
        until(picker, b'q Quit')
        os.write(picker, b'\r')
        follow = b'Ctrl+] Back | Read only'
        self.assertIn(b'right', until(picker, follow))
        os.write(picker, b'\x1b[H\x1b[5~\x1b[5~')
        corner = until(picker, b'Pan 1,1 | c Follow')
        self.assertIn('日left'.encode(), corner)
        self.assertIn(b'steady', corner)
        self.assertNotIn(b'\x1b[?25h', corner)
        os.write(picker, b'\x1b[C')
        clipped = until(picker, b'Pan 2,1')
        self.assertIn(b' left', clipped)
        self.assertNotIn('日'.encode(), clipped)
        for size, pos in [((12, 75), b'Pan 1,1'), ((5, 40), b'Pan 2,1')]:
            termios.tcsetwinsize(picker, size)
            process.send_signal(signal.SIGWINCH)
            until(picker, pos)
        os.write(picker, b'\x1b[D')
        until(picker, b'Pan 1,1')
        os.write(picker, b'\x1b[200~c\x1d\x1b[201~')
        os.write(writer, b'a')
        damage = until(picker, b'changed')
        self.assertNotIn(b'steady', damage)
        self.assertNotIn(b'moving', damage)
        os.write(picker, b'c')
        self.assertIn(b'moving', until(picker, follow))
        os.write(picker, b'g')
        until(picker, b'Pan 1,7')
        os.write(writer, b'b')
        self.assertIn(b'alternate', until(picker, follow))
        os.write(picker, b'\x1b[Ff')
        until(picker, b'Pan 21,7')
        os.write(writer, b'c')
        hidden = until(picker, follow)
        self.assertIn(b'hidden', hidden)
        self.assertNotIn(b'\x1b[?25h', hidden)
        os.write(picker, b'\x1b[B')
        until(picker, b'Pan 1,2')
        self.cli('resize', pane, '62', '12')
        self.assertIn(b'hidden', until(picker, follow))
        self.assertEqual(self.status(pane)['grants']['writer'], before['grants']['writer'])
        os.write(writer, b'd')
        self.assertIn(b'final', until(picker, b'Ctrl+] Back | Finished'))
        os.write(picker, b'gbb')
        self.assertIn(b'hidden', until(picker, b'Pan 1,1 | c Follow | Finished'))
        os.write(picker, b'\x1d')
        until(picker, b'q Quit')
        os.write(picker, b'q')
        self.assertEqual(process.wait(timeout=3), 0)
        self.assertEqual(owner.wait(timeout=3), 0)

    def test_capture_styles_cross_the_last_history_seam_and_clip_the_visible_cursor(self):
        pane = self.cli('open', '--grid', '12x3', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, ('omit\r\n0123456789\x1b[38;2;12;34;56mred&<\x1b[0m\r\n'
             '\x1b[8m界e\u0301\x1b[0m!\r\n\x1b[1mend<private\x1b[0m\x1b[3;4H').encode())
os.read(0, 1)
''')
        self.cli('wait-output', pane, '3', '--screen', 'private')
        held = self.status(pane)
        pin = ('--frame', held['frame'], '--target', json.dumps(held['target']))
        args = ('capture', pane, '--recent', '1', '--logical', '--format')
        ansi = sp.run([self.bin / 'gentrix', *args, 'ansi', *pin], env=self.env, cwd=self.root,
                      capture_output=True, check=True, timeout=4)
        self.assertIn(b'Earlier retained rows outside --recent: 1', ansi.stderr)
        self.assertNotIn(b'gap', ansi.stderr.lower())
        red = '\x1b[0;38;2;12;34;56m'
        self.assertEqual(ansi.stdout.decode(), f'0123456789{red}re\x1b[0m{red}d&<\x1b[0m\n'
                         '\x1b[0m   \x1b[0m!\n\x1b[0;1mend<private\x1b[0m\n')
        page = self.cli(*args, 'html', *pin)
        self.assertNotIn('omit', page)
        self.assertNotIn('界', page)
        self.assertIn('>re</span><span style="color:#0c2238;', page)
        self.assertIn('>d&amp;&lt;</span>\n', page)
        self.assertIn('>   </span>!\n', page)
        clipped = self.cli('capture', pane, '--before-cursor', '--format', 'html', *pin)
        self.assertNotIn('private', clipped)
        self.assertTrue(clipped.endswith('>end</span></span></pre>'))
        self.assertEqual(self.status(pane), held)
        self.cli('send', pane, data=b'q')
        self.finish(pane)

    def test_rescue_styles_are_local_and_concealed_cells_never_reach_the_outer_pty(self):
        code = r"""import os, tty
tty.setraw(0)
os.write(1, b'\x1b]2;unsafe-title\x07\x1b]52;c;Y2xpcA==\x07'
            b'\x1b]8;;https://unsafe.example\x1b\\link\x1b]8;;\x1b\\ '
            b'\x1b[1;3;4;7;9;38;2;255;0;0;48;2;8;8;8m' +
            '日e\u0301'.encode() + b'\x1b[0m!\x1b[8mhidden\x1b[0mready')
os.read(0,1)
"""
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', code)
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        before = self.status(pane)['grants']
        ansi = self.cli('capture', pane, '--trim-tail', '--format', 'ansi')
        page = self.cli('capture', pane, '--trim-tail', '--format', 'html')
        for display in (ansi, page):
            self.assertIn('link ', display)
            for unsafe in ('hidden', 'unsafe', 'Y2xpcA', '\x1b]'):
                self.assertNotIn(unsafe, display)
        self.assertIn('\x1b[0;1;3;4;7;9;38;2;255;0;0;48;2;8;8;8m日e\u0301\x1b[0m!', ansi)
        self.assertIn('color:#080808;background-color:#ff0000;', page)
        self.assertIn('font-weight:bold;font-style:italic;text-decoration: underline line-through;', page)
        self.assertNotIn('\x1b', page)
        for term, env, style in [
            ('xterm-256color', dict(COLORTERM='truecolor'), b';38;2;255;0;0;48;2;8;8;8'),
            ('xterm-256color', {}, b';38;5;196;48;5;232'),
            ('xterm-256color', dict(NO_COLOR='1', COLORTERM='24bit'), b''),
            ('dumb', {}, None),
        ]:
            with self.subTest(term=term, env=env):
                self.env.pop('COLORTERM', None)
                self.env.pop('NO_COLOR', None)
                self.env.update(env, TERM=term)
                fd, watcher = self.attach(pane, '--read-only')
                raw = until(fd, b'ready')
                self.assertIn(b'link ', raw)
                for unsafe in (b'hidden', b'unsafe', b'Y2xpcA', b'\x1b]'):
                    self.assertNotIn(unsafe, raw)
                text = '日e\u0301'.encode()
                if style is None:
                    self.assertIn(text + b'!      ready', raw)
                else:
                    self.assertIn(b'\x1b[0;1;3;4;7;9' + style + b'm' + text + b'\x1b[0m!', raw)
                os.write(fd, b'\x1d')
                self.assertEqual(watcher.wait(timeout=3), 0)
        self.assertEqual(self.status(pane)['grants'], before)
        self.cli('send', pane, data=b'x')
        self.finish(pane)

    def test_rescue_and_browse_flag_image_only_changes_without_replaying_pixels(self):
        code = r"""import os, tty
tty.setraw(0)
os.write(1, b'top\x1b[3;1Hbottom')
assert os.read(0, 1) == b'a'
os.write(1, b'\x1b_Ga=T,f=24,s=1,v=1,i=7,p=1,c=2,r=1,C=1,q=2;/wAA\x1b\\')
assert os.read(0, 1) == b'b'
os.write(1, b'\x1b_Ga=d,d=I,i=7,q=2;\x1b\\')
assert os.read(0, 1) == b'c'
"""
        pane = self.cli('open', '--grid', '30x3', '--', '/usr/bin/python3', '-c', code)
        self.cli('wait-output', pane, '3', '--screen', 'bottom')
        writer, owner = self.attach(pane)
        cursor = b'\x1b[3;7H\x1b[?25h'
        self.assertNotIn(b'Images omitted', until(writer, cursor))
        before = self.status(pane)
        os.write(writer, b'a')
        notice = b'Images omitted | Ctrl+] Detach'
        shown = until(writer, cursor)
        self.assertIn(notice, shown)
        self.assertNotIn(b'\x1b_G', shown)
        self.assertNotIn(b'/wAA', shown)
        reader, watcher = self.attach(pane, '--read-only')
        self.assertIn(notice, until(reader, cursor))
        for rows in (2, 1):
            termios.tcsetwinsize(reader, (rows, 40))
            watcher.send_signal(signal.SIGWINCH)
            small = until(reader, b'\x1b[1;7H\x1b[?25h')
            self.assertIn(b'bottom', small)
            self.assertEqual(notice in small, rows == 2)
        picker, browser = self.terminal('browse', pane)
        until(picker, b'q Quit')
        os.write(picker, b'j')
        until(picker, b'q Quit')
        os.write(picker, b'\r')
        self.assertIn(b'Images omitted | Ctrl+] Back', until(picker, cursor))
        self.assertEqual(self.status(pane)['grants'], before['grants'])
        self.assertEqual(self.status(pane)['size'], before['size'])
        os.write(writer, b'b')
        cleared = until(writer, cursor)
        self.assertIn(b'\x1b[2J', cleared)
        self.assertNotIn(notice, cleared)
        restored = until(picker, cursor)
        self.assertIn(b'\x1b[2K\x1b[7mCtrl+] Back | Read only', restored)
        self.assertNotIn(b'Images omitted', restored)
        os.write(picker, b'\x1d')
        until(picker, b'q Quit')
        os.write(picker, b'q')
        os.write(reader, b'\x1d')
        self.assertEqual(browser.wait(timeout=3), 0)
        self.assertEqual(watcher.wait(timeout=3), 0)
        os.write(writer, b'c')
        self.finish(pane)
        self.assertEqual(owner.wait(timeout=3), 0)

    def test_rescue_damage_and_local_resize_follow_the_cursor_not_a_size_grant(self):
        code = r"""import os, tty
tty.setraw(0)
os.write(1, b'unchanged\x1b[4;1Hreplace-me\x1b[6;1H' + '日ABC'.encode())
os.read(0,1)
os.write(1, b'\x1b[4;1H\x1b[2Kdone\x1b[6;6H')
os.read(0,1)
"""
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', code)
        self.cli('wait-output', pane, '3', '--screen', 'replace-me')
        fd, writer = self.attach(pane)
        shown = b'\x1b[?25h'
        self.assertIn(b'replace-me', until(fd, b'\x1b[6;6H' + shown))
        before = self.status(pane)
        os.write(fd, b'x')
        damage = until(fd, b'\x1b[6;6H' + shown)
        self.assertIn(b'\x1b[4;1H\x1b[2Kdone', damage)
        self.assertNotIn(b'unchanged', damage)
        self.assertNotIn(b'\x1b[2J', damage)
        # openpty() did not make this subprocess a foreground process group.
        quiet = self.status(pane)['frame']
        termios.tcsetwinsize(fd, (2, 5))
        writer.send_signal(signal.SIGWINCH)
        small = until(fd, b'\x1b[2;5H' + shown)
        self.assertIn(b'\r\n ABC', small)
        self.assertNotIn('日'.encode(), small)
        self.assertNotIn(b'done', small)
        termios.tcsetwinsize(fd, (24, 80))
        writer.send_signal(signal.SIGWINCH)
        restored = until(fd, b'\x1b[6;6H' + shown)
        self.assertIn(b'unchanged', restored)
        self.assertIn(b'done', restored)
        self.assertIn('日ABC'.encode(), restored)
        after = self.status(pane)
        self.assertEqual(after['frame'], quiet)
        for field in ('size', 'grants', 'pid'):
            self.assertEqual(after[field], before[field])
        os.write(fd, b'y')
        self.finish(pane)

    def test_vim_wide_and_combining_input(self):
        pane, fd = self.start('vim', '-Nu', 'NONE', '-N', '-n', '-i', 'NONE', 'note.txt')
        until(fd, b'note.txt')
        os.write(fd, b'i')
        until(fd, b'INSERT')
        text = 'wide 日本 and e\u0301'
        os.write(fd, text.encode())
        until(fd, '日本'.encode())
        os.write(fd, b'\x1b:wq\r')
        self.finish(pane)
        self.assertEqual((self.root / 'note.txt').read_bytes(), (text + '\n').encode())

    def test_pager_and_repl(self):
        (self.root / 'lines').write_text(''.join(f'line-{i:03d}\n' for i in range(120)))
        pane, fd = self.start('less', 'lines')
        until(fd, b'line-000')
        os.write(fd, b'G')
        until(fd, b'line-119')
        os.write(fd, b'q')
        self.finish(pane)
        pane, fd = self.start('python3', '-q', '-i', '-S')
        until(fd, b'>>>')
        os.write(fd, b'6*7\r')
        until(fd, b'42')
        os.write(fd, b'raise SystemExit(0)\r')
        self.finish(pane)

    def test_nested_session_keeps_its_own_prefix_and_draft(self):
        socket = str(self.root / 'inner.sock')
        args = ('-S', socket, '-f', '/dev/null')
        program = shutil.which('tmux')
        self.assertIsNotNone(program, 'install tmux to qualify nested sessions')
        self.addCleanup(sp.run, [program, *args, 'kill-server'], env=self.env, cwd=self.root,
                        stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=4)
        pane, fd = self.start('tmux', *args, 'new-session', '-s', 'inner', '/bin/sh', '-i')
        until(fd, b'gx-ready>')
        pid = sp.check_output([program, *args, 'display-message', '-p', '#{pane_pid}'],
                              env=self.env, cwd=self.root, timeout=4).strip()
        os.write(fd, b'echo $$ multi')
        until(fd, b'echo $$ multi')
        # Ctrl+B d belongs to the nested mux, not the Gentrix attachment.
        os.write(fd, b'\x02d')
        self.finish(pane)
        self.assertFalse((self.root / 'receipt').exists())
        stop(self.node)
        self.node = self.service('gentrix-node')
        replacement, fd = self.start('tmux', *args, 'attach-session', '-t', 'inner')
        until(fd, b'echo $$ multi')
        os.write(fd, b'plexer >> receipt; exit\r')
        self.finish(replacement)
        self.assertEqual((self.root / 'receipt').read_bytes(), pid + b' multiplexer\n')


if __name__ == '__main__':
    unittest.main(verbosity=2)
