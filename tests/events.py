"""Public event cursors, scope and negotiation across independent peers."""
import json
import socket
import subprocess as sp
import unittest

from runtime import BIN, LocalDesk, OP, stop


class Events(LocalDesk):
    def connect(self, required, optional=()):
        stream = socket.socket(socket.AF_UNIX)
        self.addCleanup(stream.close)
        stream.settimeout(6)
        stream.connect(str(self.root / 'gentrix/gentrix-node.sock'))
        reader = stream.makefile('rb')
        self.addCleanup(reader.close)

        def exchange(body):
            data = json.dumps(body).encode()
            stream.sendall(len(data).to_bytes(4, 'big') + data)
            header = reader.read(4)
            if not header:
                raise EOFError('channel closed without a response')
            self.assertEqual(len(header), 4)
            size = int.from_bytes(header, 'big')
            self.assertTrue(0 < size <= 65536)
            return json.loads(reader.read(size))

        limits = dict(control=65536, input=512, outstanding=1)
        welcome = exchange(dict(min=1, max=1, platform='linux', role='client', required=required,
                                optional=optional, limits=limits))['welcome']
        self.assertEqual(welcome['limits'], limits)
        seq = 0

        def request(**action):
            nonlocal seq
            seq += 1
            reply = exchange(dict(callId=str(seq), action=action))
            self.assertEqual(reply['callId'], str(seq))
            return reply['outcome']

        return request

    def events(self, *args):
        return json.loads(self.cli('events', *args))

    def test_negotiated_description_and_authority(self):
        rpc = self.connect(['describe'], ['events.subscribe', 'tab.end', 'future', 'storage.status'])
        info = rpc(describe={})['description']
        self.assertEqual(info['limits'], dict(control=65536, input=512, outstanding=1))
        self.assertEqual([m['capability'] for m in info['methods']],
                         ['describe', 'events.subscribe', 'storage.status'])
        self.assertEqual(rpc(keeper_witness={}), {'refused': 'denied'})
        cli = json.loads(self.cli('describe'))
        self.assertEqual(cli['instance'], info['instance'])
        self.assertIn('tab.end', [m['capability'] for m in cli['methods']])
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('open', failure='StorageBlocked')
        methods = {m['capability']: m for m in json.loads(self.cli('describe'))['methods']}
        self.assertTrue(methods['run.open']['blocked'])
        self.assertFalse(methods['events.subscribe']['blocked'])
        self.assertEqual(self.events()['snapshot']['programs'], [])

    def test_output_cursor_ignores_resize_and_survives_node_replacement(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'ready')
assert os.read(0, 1) == b'a'
os.write(1, b'\x1b[31m')
assert os.read(0, 1) == b'b'
os.write(1, b'closed')
''')
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        status = self.status(pane)
        target = status['target']
        task = 'task:' + json.loads(self.cli('address', pane))['task']
        cut = json.loads(self.cli('output-cursor', task))
        self.assertEqual(cut['parsed'], '5')
        self.assertEqual(cut['target'], target)
        self.assertFalse(cut['eof'])
        self.assertNotIn('ready', str(cut))
        rpc = self.connect(['output.wait'])
        def wait(mark, millis=0, who=target):
            return rpc(wait_output=dict(target=who, after=mark, millis=millis))
        self.assertEqual(wait({'parsed': '6'}), {'refused': 'gap'})
        self.assertEqual(wait({'frame': '999999'}), {'refused': 'gap'})
        self.assertEqual(wait(None, 5001), {'refused': 'invalid'})
        self.assertEqual(wait(None, who=dict(target, occupant='2')), {'refused': 'stale'})
        self.cli('resize', pane, '99', '32')
        advanced = wait({'frame': status['frame']}, 5000)['output']
        self.assertGreater(int(advanced['frame']), int(status['frame']))
        self.assertEqual(advanced['parsed'], '5')
        self.assertEqual(wait({'parsed': '5'}, 1)['output'], advanced)
        self.assertEqual(json.loads(self.cli('output-cursor', pane)), cut)
        self.cli('wait-output', pane, '0', '--after', cut['resume'], failure='timed out')
        self.cli('wait-output', pane, '0', '--after', cut['resume'][:-1] + '9', failure='Gap')
        other = self.cli('open', '--', '/bin/cat')
        self.cli('wait-output', other, '0', '--after', cut['resume'], failure='Stale')
        self.assertEqual(self.status(pane)['grants']['writer'], status['grants']['writer'])
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.cli('send', pane, data=b'a')
        delta = json.loads(self.cli('wait-output', task, '3', '--after', cut['resume']))
        self.assertEqual((delta['newBytes'], delta['parsed']), ('5', '10'))
        self.assertEqual(self.cli('capture', pane), 'ready')
        self.cli('send', pane, data=b'b')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        final = json.loads(self.cli('wait-output', pane, '0', '--after', delta['resume']))
        self.assertTrue(final['eof'])
        self.assertEqual(final['newBytes'], '6')
        self.cli('wait-output', pane, '5', '--after', final['resume'], failure='end of output')
        self.cli('wait-output', pane, '5', '--screen', 'absent', failure='end of output')
        self.assertTrue(json.loads(self.cli('wait-output', pane, '0', '--screen', 'closed'))['existing'])

    def test_output_scope_wraps_recent_rows_and_alternate_screen(self):
        pane = self.cli('open', '--grid', '12x3', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'old\r\n0123456789ABcd\r\nhard\r\nbreak')
assert os.read(0, 1) == b'g'
os.write(1, b'\x1b[?1049h\x1b[Halt-only')
assert os.read(0, 1) == b'q'
''')
        self.cli('wait-output', pane, '3', '--screen', 'break')
        before = self.status(pane)['grants']
        def match(*args):
            return json.loads(self.cli('wait-output', pane, '0', *args))
        def miss(*args):
            self.cli('wait-output', pane, '0', *args, failure='timed out')
        miss('--screen', 'ABcd')
        miss('--screen', 'hardbreak')
        miss('--recent', '1', 'old')
        miss('--recent', '1', 'ABcd', '--physical')
        miss('--recent', '1', 'ABcd', '--line')
        joined = match('--recent', '1', '0123456789ABcd', '--line')
        self.assertNotIn('0123456789ABcd', str(joined))
        self.assertTrue(joined['existing'])
        self.assertFalse(joined['historyGap'])
        self.assertEqual(joined['historyRows'], 1)
        self.assertEqual(match('--recent', '64', 'old')['historyRows'], 2)
        self.assertTrue(match('--recent', '1', '0123456789AB', '--line', '--physical')['physical'])
        self.assertEqual(self.status(pane)['grants'], before)
        for n in ('0', '65'):
            self.cli('wait-output', pane, '0', '--recent', n, 'x', failure='1..64')
        for text in ('', 'a\nb', 'a' * 4097):
            self.cli('wait-output', pane, '0', '--screen', text, failure='1..4096')
        self.cli('send', pane, data=b'g')
        self.cli('wait-output', pane, '3', '--screen', 'alt-only')
        alt = match('--recent', '64', 'alt-only')
        self.assertTrue(alt['alternate'])
        self.assertIsNone(alt['historyGap'])
        self.assertEqual(alt['historyRows'], 0)
        miss('--recent', '64', 'old')
        miss('--recent', '64', 'break')
        self.cli('send', pane, data=b'q')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)

    def test_waiting_observer_does_not_hold_control_or_replay_on_loss(self):
        pane = self.cli('open', '--', '/bin/cat')
        initial = self.status(pane)
        def waiting(*options):
            proc = sp.Popen([BIN / 'gentrix', 'wait-output', pane, '5', *options],
                            env=self.env, cwd=self.root, stdout=sp.PIPE, stderr=sp.PIPE)
            self.addCleanup(stop, proc)
            self.addCleanup(proc.stderr.close)
            with self.assertRaises(sp.TimeoutExpired):
                proc.wait(timeout=.25)
            return proc
        cursor = json.loads(self.cli('output-cursor', pane))['resume']
        watcher = waiting('--after', cursor)
        stop(self.node)
        out, err = watcher.communicate(timeout=3)
        self.assertNotEqual(watcher.returncode, 0)
        self.assertEqual(out, b'')
        self.assertNotIn(b'timed out', err)
        self.node = self.service('gentrix-node')
        watcher = waiting('--screen', 'later')
        self.assertEqual(self.status(pane)['grants'], initial['grants'])
        self.cli('send', pane, data=b'later\n')
        out, err = watcher.communicate(timeout=3)
        self.assertEqual(watcher.returncode, 0, err)
        self.assertFalse(json.loads(out)['existing'])
        self.cli('wait-output', pane, '1', '--screen', 'never', failure='timed out')
        self.assertEqual(self.status(pane)['pid'], initial['pid'])
        self.assertIsNone(self.status(pane)['exit'])
        self.assertTrue(int(json.loads(self.cli('wait-output', pane, '0', '--after', cursor))['newBytes']))
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        replacement = self.cli('open', '--', '/bin/cat')
        self.cli('wait-output', replacement, '0', '--after', cursor, failure='Stale')

    def test_negotiated_display_limits_before_launch(self):
        rpc = self.connect(['run.open', 'terminal.cell_pixels', 'describe'])
        description = rpc(describe={})['description']
        launch = dict(operation=OP, instance=description['instance'], program='/bin/true', args=[],
                      cwd=str(self.root), size=dict(cols=100, rows=40))
        for cell in [dict(width=656, height=1), dict(width=1, height=0), dict(width=1, height=1639)]:
            self.assertEqual(rpc(open=dict(launch, cellPixels=cell)), {'refused': 'invalid'})
        self.assertEqual(json.loads(self.cli('list')), [])
        target = rpc(open=dict(launch, cellPixels=dict(width=9, height=20)))['opened']
        self.assertEqual(self.status(target['pane'])['size'], launch['size'])

    def test_immediate_exit_order_and_cursor_lifetime(self):
        snap = self.events()
        pane = self.cli('open', '--operation', OP, '--purpose', 'private', '--', '/bin/sh', '-c',
                        'echo hidden-line; exit 23')
        final = json.loads(self.cli('wait', pane, '3'))
        stop(self.node)
        self.node = self.service('gentrix-node')
        changes = self.events('--after', snap['resume'])
        self.assertNotIn('hidden-line', str(changes))
        self.assertNotIn('private', str(changes))
        events = changes['events']
        self.assertEqual([e['sequence'] for e in events], ['1', '2', '3'])
        opened = events[0]['activity']['opened']
        self.assertEqual(opened['operation'], OP)
        self.assertEqual(opened['program']['target'], final['target'])
        self.assertEqual(events[-1]['activity']['program'],
                         {name: final[name] for name in ('target', 'exit', 'eof', 'size')})
        self.assertEqual(self.events('--after', changes['resume'], '--wait', '1')['events'], [])
        tab = events[0]['tab']
        self.cli('wait-close', tab, '0', failure='timed out')
        self.cli('events', '--after', changes['resume'], '--wait', '5001', failure='Invalid')
        keeper = changes['resume'].split(':')[0]
        self.cli('events', '--after', keeper + ':4', failure='Gap')
        self.cli('events', '--tab', 'e' * 32, failure='Missing')
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.cli('events', '--after', changes['resume'], failure='Stale')
        self.assertEqual(self.events()['snapshot']['programs'], [])

    def test_filter_reconnect_and_operation_idempotence(self):
        left = self.cli('open', '--', '/bin/cat')
        tab = json.loads(self.cli('address', left))['tab']
        other = self.cli('open', '--', '/bin/cat')
        cut = self.events('--tab', tab)
        self.assertNotIn(other, str(cut))
        self.assertEqual(len(cut['snapshot']['layout']['tasks']), 1)
        before = self.status(left)['grants']
        self.cli('resize', other, '100', '40')
        args = ('split', left, 'right', '1', '--operation', OP, '--', '/bin/cat')
        sibling = self.cli(*args)
        self.assertEqual(self.cli(*args), sibling)
        hold = json.loads(self.cli('park', tab, '2', 'unlimited'))['changed']['hold']
        self.cli('recover', tab, '3', hold['operation'])
        batch = self.events('--after', cut['resume'])
        self.assertNotIn(other, str(batch))
        opened, parked, recovered = [e['activity'] for e in batch['events']]
        self.assertEqual(opened['opened']['split'], [left, 'right'])
        self.assertEqual(opened['opened']['program']['target']['pane'], sibling)
        self.assertEqual(parked['changed']['hold'], hold)
        self.assertIsNone(recovered['changed']['hold'])
        self.assertFalse(recovered['changed']['ended'])
        self.assertEqual(self.status(left)['grants'], before)
        self.assertEqual(self.events('--after', cut['resume']), batch)

    def test_rewritten_layout_never_looks_append_only(self):
        left = self.cli('open', '--', '/bin/cat')
        right = self.cli('split', left, 'right', '1', '--', '/bin/cat')
        legacy = self.connect(['events.subscribe', 'tab.inspect', 'layout.saved', 'task.search',
                               'run.inspect', 'space.list'])
        before = legacy(tabs={})['tabs']['layout']
        tab = before['tabs'][0]['id']
        cursor = legacy(observe={'tab': tab})['observation']['cursor']
        cut = self.events('--tab', tab)['resume']
        request = ('arrange', tab, '2', '--operation', OP, 'swap', left, right)
        receipt = self.cli(*request)
        self.assertEqual(self.cli(*request), receipt)
        event, = self.events('--after', cut)['events']
        self.assertEqual(event['activity'], {'rearranged': dict(operation=OP, revision='3')})
        self.assertEqual(event['tab'], tab)
        for response in (legacy(tabs={}), legacy(saved={}), legacy(observe={'tab': tab}),
                         legacy(destinations={}), legacy(events=dict(after=cursor, millis=0))):
            self.assertEqual(response, {'refused': 'unsupported'})
        self.assertEqual({p['target']['pane'] for p in legacy(list={})['inventory']}, {left, right})
        projected = self.events('--tab', tab)['snapshot']
        self.assertEqual(projected['layout']['tabs'][0]['root']['pane'], right)
        self.assertEqual({p['target']['pane'] for p in projected['programs']}, {left, right})
        self.cli('wait-close', tab, '0', failure='timed out')

    def test_project_launch_requires_exact_catalog_record_and_preserves_old_clients(self):
        root = self.root / 'adopted'
        root.mkdir()
        review = json.loads(self.cli('project-review', root))
        project = self.cli('project-add', root, review['review'], '--operation', OP)
        legacy = self.connect(['tab.inspect', 'run.inspect', 'task.resolve', 'pane.split'])
        rpc = self.connect(['project.inspect', 'project.open'])
        record, = rpc(projects={})['projects']
        self.assertEqual(record['id'], project)
        self.assertEqual(legacy(inspect=dict(operation=OP)), {'refused': 'unsupported'})
        layout = legacy(tabs={})['tabs']['layout']
        launch = dict(operation='2' * 32, instance=layout['instance'], program='/bin/sh', args=[],
                      cwd=str(self.root), size=dict(cols=80, rows=24))
        forged = dict(record, root=str(self.root))
        self.assertEqual(rpc(open_project=dict(launch=launch, project=forged, space=layout['space'])),
                         {'refused': 'stale'})
        self.assertEqual(json.loads(self.cli('list')), [])
        pane = self.cli('project-open', project, layout['space'])
        self.assertNotIn('project', legacy(resolve=dict(pane=pane))['located'])
        before = legacy(tabs={})['tabs']['layout']
        self.assertNotIn('project', before['tasks'][0])
        tab, = before['tabs']
        placement = dict(tab=tab['id'], expected='1', anchor=tab['root'], side='right')
        launch['operation'] = '3' * 32
        self.assertEqual(legacy(split=dict(launch=launch, placement=placement)), {'refused': 'stale'})
        self.assertEqual(legacy(tabs={})['tabs']['layout'], before)
        self.assertEqual(json.loads(self.cli('address', pane))['project'], project)

    def test_space_creation_and_tab_move_have_distinct_scopes(self):
        legacy = self.connect(['events.subscribe', 'run.inspect', 'tab.inspect'])
        pane = self.cli('open', '--', '/bin/cat')
        before = legacy(tabs={})['tabs']['layout']
        self.assertNotIn('spaces', before)
        tab = before['tabs'][0]['id']
        home = before['space']
        global_cut = self.events()['resume']
        local_cut = self.events('--tab', tab)['resume']
        first = self.cli('space-new', 'Private destination')
        self.assertEqual(self.events('--after', local_cut)['events'], [])
        self.assertEqual(legacy(tabs={}), {'refused': 'unsupported'})
        self.assertEqual(legacy(list={})['inventory'][0]['target']['pane'], pane)
        args = ('move', tab, '1', home, first, '2', '--operation', OP)
        result = self.cli(*args)
        self.assertEqual(self.cli(*args), result)
        other = self.cli('space-new', 'Other space')
        full = self.events('--after', global_cut)['events']
        self.assertEqual([e['tab'] for e in full], [None, tab, None])
        self.assertEqual(full[0]['activity']['space_created']['space'], first)
        self.assertNotIn('Private destination', str(full))
        self.assertEqual(full[1]['activity']['moved'], dict(
            operation=OP, source=home, destination=first, revision='2'))
        self.assertEqual(self.events('--after', local_cut)['events'], [full[1]])
        scoped = self.events('--tab', tab)['snapshot']['layout']
        self.assertEqual(scoped['tabs'][0]['space'], first)
        self.assertNotIn(other, str(scoped))
        self.assertNotIn('Other space', str(scoped))

    def test_move_set_is_one_receipt_with_independent_tab_events(self):
        for _ in range(3):
            self.cli('open', '--', '/bin/cat')
        dest = self.cli('space-new', 'Private target')
        legacy = self.connect(['events.subscribe', 'run.inspect', 'tab.inspect', 'space.list', 'tab.move'])
        rpc = self.connect(['tab.move_many', 'run.inspect', 'tab.inspect', 'space.list'])
        layout = rpc(tabs={})['tabs']['layout']
        ids = [tab['id'] for tab in layout['tabs']]
        members = [dict(tab=ids[i], revision='1') for i in (2, 0)]
        request = dict(operation=OP, instance=layout['instance'], layout=layout['revision'],
                       source=layout['space'], destination=dest, tabs=members)
        cursor = self.events()['resume']
        scoped = [self.events('--tab', tab)['resume'] for tab in ids]
        for malformed in ([], members[:1], members * 2, [members[0], dict(members[1], revision='0')],
                          [dict(tab=f'{i:032x}', revision='1') for i in range(1, 130)]):
            self.assertEqual(rpc(move_tabs=dict(request, tabs=malformed)), {'refused': 'invalid'})
        self.assertEqual(rpc(inspect=dict(operation=OP)), {'refused': 'missing'})
        self.assertEqual(rpc(tabs={})['tabs']['layout'], layout)
        receipt = rpc(move_tabs=request)
        self.assertEqual(receipt, {'moved_tabs': dict(instance=layout['instance'], source=layout['space'],
                         destination=dest, layout=str(int(layout['revision']) + 2),
                         tabs=[dict(tab=m['tab'], revision='2') for m in members])})
        self.assertEqual(rpc(inspect=dict(operation=OP)), receipt)
        self.assertEqual(rpc(move_tabs=request), receipt)
        self.assertEqual(legacy(inspect=dict(operation=OP)), {'refused': 'unsupported'})
        self.assertEqual(legacy(tabs={})['tabs']['layout'], rpc(tabs={})['tabs']['layout'])
        events = self.events('--after', cursor)['events']
        self.assertEqual([e['tab'] for e in events], [ids[2], ids[0]])
        self.assertEqual(int(events[0]['sequence']) + 1, int(events[1]['sequence']))
        for event in events:
            self.assertEqual(event['activity'], {'moved': dict(operation=OP, revision='2',
                             source=layout['space'], destination=dest)})
        self.assertNotIn('Private target', str(events))
        self.assertEqual([self.events('--after', token)['events'] for token in scoped],
                         [[events[1]], [], [events[0]]])

    def test_park_set_has_scoped_events_and_one_inspectable_receipt(self):
        for _ in range(3):
            self.cli('open', '--', '/bin/cat')
        legacy = self.connect(['tab.inspect', 'run.inspect', 'tab.edit', 'tab.move_many'])
        rpc = self.connect(['tab.park_many', 'tab.inspect', 'run.inspect'])
        layout = rpc(tabs={})['tabs']['layout']
        ids = [t['id'] for t in layout['tabs']]
        members = [dict(tab=ids[i], revision='1') for i in (1, 0)]
        request = dict(operation=OP, instance=layout['instance'], source=layout['space'],
                       layout=layout['revision'], seconds=300, tabs=members)
        cursor = self.events()['resume']
        scoped = [self.events('--tab', tab)['resume'] for tab in ids]
        # An unnegotiated method is a framing error; drop that connection.
        with self.assertRaises(EOFError):
            self.connect(['tab.edit'])(park_tabs=request)
        for changes in (dict(seconds=0), dict(seconds=2147483648), dict(tabs=members * 2),
                        dict(tabs=members[:1]), dict(tabs=[])):
            self.assertEqual(rpc(park_tabs=dict(request, **changes)), {'refused': 'invalid'})
        self.assertEqual(rpc(inspect=dict(operation=OP)), {'refused': 'missing'})
        self.assertEqual(rpc(tabs={})['tabs']['layout'], layout)
        result = rpc(park_tabs=request)
        hold = result['parked_tabs']['hold']
        self.assertEqual(hold['operation'], OP)
        self.assertEqual(hold['seconds'], 300)
        self.assertEqual(int(hold['deadlineMs']) - int(hold['acceptedMs']), 300000)
        self.assertEqual(result, {'parked_tabs': dict(instance=layout['instance'], source=layout['space'],
                         layout=str(int(layout['revision']) + 2), hold=hold,
                         tabs=[dict(tab=m['tab'], revision='2') for m in members])})
        self.assertEqual(rpc(park_tabs=request), result)
        self.assertEqual(rpc(inspect=dict(operation=OP)), result)
        self.assertEqual(legacy(inspect=dict(operation=OP)), {'refused': 'unsupported'})
        events = self.events('--after', cursor)['events']
        self.assertEqual([e['tab'] for e in events], [ids[1], ids[0]])
        self.assertEqual(int(events[0]['sequence']) + 1, int(events[1]['sequence']))
        for event in events:
            self.assertEqual(event['activity'], {'changed': dict(
                operation=OP, revision='2', ended=False, hold=hold)})
        self.assertEqual([self.events('--after', token)['events'] for token in scoped],
                         [[events[1]], [events[0]], []])
        # Legacy individual recoveries still name the tab and revision as well as the shared ID.
        self.cli('recover', ids[0], '2', OP)
        old_tabs = legacy(tabs={})['tabs']['layout']['tabs']
        self.assertEqual([tab['hold'] for tab in old_tabs], [None, hold, None])
        self.assertEqual(rpc(park_tabs=request), result)
        self.assertEqual(rpc(tabs={})['tabs']['layout']['tabs'], old_tabs)

    def test_exact_compaction_boundary_and_unrelated_tab(self):
        pane = self.cli('open', '--', '/bin/cat')
        other = self.cli('open', '--', '/bin/cat')
        tab = json.loads(self.cli('address', other))['tab']
        unrelated = self.events('--tab', tab)['resume']
        target = self.status(pane)['target']
        rpc = self.connect(['view.attach', 'terminal.resize'])
        view = rpc(attach=dict(target=target))['attached']['view']
        generation = rpc(grant=dict(view=view, right='size', expected='0'))['granted']['generation']
        initial = self.events()['resume']
        for n in range(257):
            size = dict(cols=100 + n % 2, rows=27)
            result = rpc(resize=dict(view=view, generation=generation, size=size))
            self.assertEqual(result['status']['size'], size)
            if n == 255:
                first = self.events('--after', initial)
                self.assertEqual(len(first['events']), 64)
                self.assertEqual(first['events'][0]['sequence'], '3')
                self.assertEqual(first['events'][-1]['sequence'], '66')
        self.cli('events', '--after', initial, failure='Gap')
        second = self.events('--after', first['resume'])
        self.assertEqual(second['events'][0]['sequence'], '67')
        self.assertEqual(self.events('--after', unrelated)['events'], [])
        current = self.events()['snapshot']
        self.assertEqual(current['cursor']['sequence'], '259')
        self.assertEqual(current['programs'][0]['size'], size)
        self.assertIsNone(self.status(pane)['grants']['writer']['owner'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
